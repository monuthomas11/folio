from __future__ import annotations

import logging
from datetime import datetime, timezone

import yfinance as yf

from ..market_data.yfinance_provider import normalize_symbol
from .base import FundamentalsProvider, FundamentalsSnapshot
from .cache import with_cache

logger = logging.getLogger(__name__)

_USABLE_FIELDS = (
    "market_cap",
    "pe_trailing",
    "pb",
    "roe",
    "net_profit_margin",
    "operating_margin",
    "revenue_growth",
    "earnings_growth",
    "debt_to_equity",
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


def is_usable(snapshot: FundamentalsSnapshot | None) -> bool:
    if snapshot is None:
        return False
    return any(getattr(snapshot, field) is not None for field in _USABLE_FIELDS)


class YFinanceFundamentalsProvider(FundamentalsProvider):
    def get_snapshot(self, symbol: str) -> FundamentalsSnapshot | None:
        snapshot = with_cache(self._load, symbol)
        return snapshot if isinstance(snapshot, FundamentalsSnapshot) else None

    def _load(self, symbol: str) -> FundamentalsSnapshot | None:
        try:
            info = yf.Ticker(normalize_symbol(symbol)).info or {}
        except Exception as exc:
            logger.warning(
                "yfinance fundamentals failed for %s: %s: %s",
                symbol,
                type(exc).__name__,
                exc,
            )
            return None

        snapshot = FundamentalsSnapshot(
            symbol=symbol.strip().upper(),
            company_name=info.get("longName") or info.get("shortName"),
            sector=info.get("sector"),
            industry=info.get("industry"),
            market_cap=_num(info.get("marketCap")),
            currency=info.get("currency"),
            pe_trailing=_num(info.get("trailingPE")),
            pe_forward=_num(info.get("forwardPE")),
            pb=_num(info.get("priceToBook")),
            ev_to_ebitda=_num(info.get("enterpriseToEbitda")),
            dividend_yield=_num(info.get("dividendYield")),
            peg=_num(info.get("pegRatio")),
            roe=_num(info.get("returnOnEquity")),
            net_profit_margin=_num(info.get("profitMargins")),
            operating_margin=_num(info.get("operatingMargins")),
            revenue_growth=_num(info.get("revenueGrowth")),
            earnings_growth=_num(info.get("earningsGrowth")),
            debt_to_equity=_num(info.get("debtToEquity")),
            current_ratio=_num(info.get("currentRatio")),
            total_cash=_num(info.get("totalCash")),
            total_debt=_num(info.get("totalDebt")),
            free_cashflow=_num(info.get("freeCashflow")),
            operating_cashflow=_num(info.get("operatingCashflow")),
            fifty_two_week_high=_num(info.get("fiftyTwoWeekHigh")),
            fifty_two_week_low=_num(info.get("fiftyTwoWeekLow")),
            beta=_num(info.get("beta")),
            source="yfinance",
            observed_at=datetime.now(timezone.utc),
        )
        if not is_usable(snapshot):
            logger.warning(
                "yfinance fundamentals unavailable for %s: no usable fields returned",
                symbol,
            )
            return None
        return snapshot