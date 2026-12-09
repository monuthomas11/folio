from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from curl_cffi import requests as creq

from ..market_data.yfinance_provider import normalize_symbol
from .base import FundamentalsProvider, FundamentalsSnapshot
from .cache import with_cache

logger = logging.getLogger(__name__)

_BASE_URL = "https://query1.finance.yahoo.com"
_SEARCH_URL = f"{_BASE_URL}/v1/finance/search"
_CHART_URL = f"{_BASE_URL}/v8/finance/chart"
_TIMESERIES_URL = f"{_BASE_URL}/ws/fundamentals-timeseries/v1/finance/timeseries"
_IMPERSONATE = "chrome"
_TIMEOUT = 15
_PERIOD1 = 1483228800

_TIMESERIES_TYPES = (
    "annualPeRatio",
    "annualPbRatio",
    "annualPsRatio",
    "trailingEnterprisesValueEBITDARatio",
    "annualOperatingRevenue",
    "annualTotalRevenue",
    "annualOperatingIncome",
    "annualNetIncome",
    "annualNormalizedEBITDA",
    "annualEBITDA",
    "annualStockholdersEquity",
    "annualTotalDebt",
    "annualCashAndCashEquivalents",
    "annualCurrentAssets",
    "annualCurrentLiabilities",
    "annualFreeCashFlow",
    "annualOperatingCashFlow",
    "annualOrdinarySharesNumber",
)

_USABLE_FIELDS = (
    "market_cap",
    "pe_trailing",
    "pb",
    "ev_to_ebitda",
    "roe",
    "net_profit_margin",
    "operating_margin",
    "revenue_growth",
    "earnings_growth",
    "total_debt",
    "free_cashflow",
    "operating_cashflow",
)


def _num(value: object) -> float | None:
    if value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if result != result or result in (float("inf"), float("-inf")):
        return None
    return result


def _ratio(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator is None or denominator == 0:
        return None
    return numerator / denominator


def _latest(values: list[float] | None) -> float | None:
    return values[-1] if values else None


def _prior(values: list[float] | None) -> float | None:
    return values[-2] if values and len(values) >= 2 else None


def _growth(values: list[float] | None) -> float | None:
    latest, prior = _latest(values), _prior(values)
    if latest is None or prior is None or prior == 0:
        return None
    return latest / prior - 1.0


def _first_series(
    series: dict[str, list[float]], *keys: str
) -> list[float] | None:
    for key in keys:
        values = series.get(key)
        if values:
            return values
    return None


def parse_timeseries(payload: dict | None) -> dict[str, list[float]]:
    series: dict[str, list[float]] = {}
    if not isinstance(payload, dict):
        return series
    results = (payload.get("timeseries") or {}).get("result") or []
    for item in results:
        if not isinstance(item, dict):
            continue
        for key, points in item.items():
            if key in ("meta", "timestamp") or not isinstance(points, list):
                continue
            values: list[float] = []
            for point in points:
                if not isinstance(point, dict):
                    continue
                raw = _num((point.get("reportedValue") or {}).get("raw"))
                if raw is not None:
                    values.append(raw)
            if values:
                series[key] = values
    return series


def _search_fields(
    payload: dict | None,
) -> tuple[str | None, str | None, str | None]:
    if not isinstance(payload, dict):
        return None, None, None
    quotes = [q for q in (payload.get("quotes") or []) if isinstance(q, dict)]
    quotes.sort(key=lambda q: 0 if q.get("quoteType") == "EQUITY" else 1)
    for quote in quotes:
        name = quote.get("longname") or quote.get("shortname")
        if name or quote.get("sector"):
            return name, quote.get("sector"), quote.get("industry")
    return None, None, None


def _chart_meta(payload: dict | None) -> dict:
    if not isinstance(payload, dict):
        return {}
    results = (payload.get("chart") or {}).get("result") or []
    if results and isinstance(results[0], dict):
        meta = results[0].get("meta")
        if isinstance(meta, dict):
            return meta
    return {}


def _trailing_dividend_total(payload: dict | None) -> float | None:
    if not isinstance(payload, dict):
        return None
    results = (payload.get("chart") or {}).get("result") or []
    if not results or not isinstance(results[0], dict):
        return None
    events = results[0].get("events") or {}
    dividends = events.get("dividends") if isinstance(events, dict) else None
    if not isinstance(dividends, dict):
        return None
    total = 0.0
    seen = 0
    for entry in dividends.values():
        if not isinstance(entry, dict):
            continue
        amount = _num(entry.get("amount"))
        if amount is not None:
            total += amount
            seen += 1
    return total if seen else None


def is_usable(snapshot: FundamentalsSnapshot | None) -> bool:
    if snapshot is None:
        return False
    return any(getattr(snapshot, field) is not None for field in _USABLE_FIELDS)


def build_snapshot(
    symbol: str,
    search: dict | None,
    chart: dict | None,
    timeseries: dict | None,
) -> FundamentalsSnapshot | None:
    series = parse_timeseries(timeseries)
    meta = _chart_meta(chart)
    name, sector, industry = _search_fields(search)
    name = name or meta.get("longName") or meta.get("shortName")

    price = _num(meta.get("regularMarketPrice"))
    currency = meta.get("currency")
    dividend_total = _trailing_dividend_total(chart)
    dividend_yield = (
        dividend_total / price * 100.0
        if dividend_total is not None and price
        else None
    )
    shares = _latest(series.get("annualOrdinarySharesNumber"))
    revenue_series = _first_series(
        series, "annualOperatingRevenue", "annualTotalRevenue"
    )
    ebitda_series = _first_series(
        series, "annualNormalizedEBITDA", "annualEBITDA"
    )
    revenue = _latest(revenue_series)
    ebitda = _latest(ebitda_series)
    ps_ratio = _latest(series.get("annualPsRatio"))
    if price is not None and shares is not None:
        market_cap = price * shares
    else:
        market_cap = (
            ps_ratio * revenue
            if ps_ratio is not None and revenue is not None
            else None
        )

    equity = _latest(series.get("annualStockholdersEquity"))
    net_income = _latest(series.get("annualNetIncome"))
    operating_income = _latest(series.get("annualOperatingIncome"))
    total_debt = _latest(series.get("annualTotalDebt"))
    total_cash = _latest(series.get("annualCashAndCashEquivalents"))
    current_assets = _latest(series.get("annualCurrentAssets"))
    current_liabilities = _latest(series.get("annualCurrentLiabilities"))

    derived: list[str] = []
    pe_trailing = _latest(series.get("annualPeRatio"))
    if pe_trailing is None and market_cap is not None and net_income and net_income > 0:
        pe_trailing = market_cap / net_income
        derived.append("pe_trailing")
    pb = _latest(series.get("annualPbRatio"))
    if pb is None and market_cap is not None and equity and equity > 0:
        pb = market_cap / equity
        derived.append("pb")
    ev_to_ebitda = _latest(series.get("trailingEnterprisesValueEBITDARatio"))
    if ev_to_ebitda is None and market_cap is not None and ebitda and ebitda > 0:
        enterprise_value = market_cap + (total_debt or 0.0) - (total_cash or 0.0)
        ev_to_ebitda = enterprise_value / ebitda
        derived.append("ev_to_ebitda")

    return FundamentalsSnapshot(
        symbol=symbol.strip().upper(),
        company_name=name,
        sector=sector,
        industry=industry,
        market_cap=market_cap,
        currency=currency,
        pe_trailing=pe_trailing,
        pe_forward=None,
        pb=pb,
        ev_to_ebitda=ev_to_ebitda,
        dividend_yield=dividend_yield,
        peg=None,
        roe=_ratio(net_income, equity),
        net_profit_margin=_ratio(net_income, revenue),
        operating_margin=_ratio(operating_income, revenue),
        revenue_growth=_growth(revenue_series),
        earnings_growth=_growth(series.get("annualNetIncome")),
        debt_to_equity=_ratio(total_debt, equity),
        current_ratio=_ratio(current_assets, current_liabilities),
        total_cash=total_cash,
        total_debt=total_debt,
        free_cashflow=_latest(series.get("annualFreeCashFlow")),
        operating_cashflow=_latest(series.get("annualOperatingCashFlow")),
        fifty_two_week_high=_num(meta.get("fiftyTwoWeekHigh")),
        fifty_two_week_low=_num(meta.get("fiftyTwoWeekLow")),
        beta=None,
        derived_fields=derived,
        source="yahoo",
        observed_at=datetime.now(timezone.utc),
    )


_RETRY_STATUSES = {429, 500, 502, 503, 504}


def _get_json(session, url: str, params: dict) -> dict | None:
    last_reason = "unknown error"
    for attempt in range(2):
        try:
            response = session.get(url, params=params, timeout=_TIMEOUT)
        except Exception as exc:
            last_reason = f"{type(exc).__name__}: {exc}"
            if attempt == 0:
                time.sleep(0.5)
                continue
            logger.warning("Yahoo request failed for %s: %s", url, last_reason)
            return None
        if response.status_code == 200:
            try:
                return response.json()
            except Exception as exc:
                logger.warning("Yahoo response for %s was not JSON: %s", url, exc)
                return None
        last_reason = f"HTTP {response.status_code}"
        if response.status_code in _RETRY_STATUSES and attempt == 0:
            time.sleep(0.5)
            continue
        logger.warning("Yahoo request %s returned %s", url, last_reason)
        return None
    logger.warning("Yahoo request %s failed: %s", url, last_reason)
    return None


class YahooCrumbFreeProvider(FundamentalsProvider):
    def get_snapshot(self, symbol: str) -> FundamentalsSnapshot | None:
        return with_cache(self._load, symbol)

    def _load(self, symbol: str) -> FundamentalsSnapshot | None:
        normalized = normalize_symbol(symbol)
        session = creq.Session(impersonate=_IMPERSONATE)
        try:
            search = _get_json(
                session,
                _SEARCH_URL,
                {"q": normalized, "quotesCount": 1, "newsCount": 0},
            )
            chart = _get_json(
                session,
                f"{_CHART_URL}/{normalized}",
                {"range": "1y", "interval": "1d", "events": "div"},
            )
            timeseries = _get_json(
                session,
                f"{_TIMESERIES_URL}/{normalized}",
                {
                    "symbol": normalized,
                    "type": ",".join(_TIMESERIES_TYPES),
                    "period1": _PERIOD1,
                    "period2": int(time.time()),
                },
            )
        finally:
            session.close()

        snapshot = build_snapshot(symbol, search, chart, timeseries)
        if not is_usable(snapshot):
            logger.warning(
                "Yahoo fundamentals unavailable for %s: no usable fields returned",
                symbol,
            )
            return None
        return snapshot
