from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Iterable

from curl_cffi import requests as creq

NSE_SUFFIX = ".NS"

_BASE_URL = "https://query1.finance.yahoo.com"
_CHART_URL = f"{_BASE_URL}/v8/finance/chart"
_SEARCH_URL = f"{_BASE_URL}/v1/finance/search"
_RSS_URL = "https://feeds.finance.yahoo.com/rss/2.0/headline"
_IMPERSONATE = "chrome"
_TIMEOUT = 20
_RETRY_STATUSES = {429, 500, 502, 503, 504}


def _normalize(symbol: str) -> str:
    symbol = symbol.strip().upper()
    if not symbol.endswith((NSE_SUFFIX, ".BO")):
        symbol += NSE_SUFFIX
    return symbol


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


def _session() -> creq.Session:
    return creq.Session(impersonate=_IMPERSONATE)


def _get_json(session, url: str, params: dict) -> dict | None:
    for attempt in range(2):
        try:
            response = session.get(url, params=params, timeout=_TIMEOUT)
        except Exception:
            if attempt == 0:
                time.sleep(0.5)
                continue
            return None
        if response.status_code == 200:
            try:
                return response.json()
            except Exception:
                return None
        if response.status_code in _RETRY_STATUSES and attempt == 0:
            time.sleep(0.5)
            continue
        return None
    return None


def _chart_result(payload: dict | None) -> dict | None:
    if not isinstance(payload, dict):
        return None
    results = (payload.get("chart") or {}).get("result") or []
    if results and isinstance(results[0], dict):
        return results[0]
    return None


def _price_from_chart(payload: dict | None, symbol: str) -> tuple[float, float | None]:
    result = _chart_result(payload)
    if result is None:
        raise ValueError(f"No price data for {symbol}")
    meta = result.get("meta") or {}
    last = _num(meta.get("regularMarketPrice"))
    change = _num(meta.get("regularMarketChangePercent"))
    previous = _num(meta.get("chartPreviousClose"))

    if last is None or last <= 0:
        closes = [
            value
            for value in (
                _num(close)
                for close in (
                    ((result.get("indicators") or {}).get("quote") or [{}])[0].get("close")
                    or []
                )
            )
            if value is not None
        ]
        if not closes:
            raise ValueError(f"No price data for {symbol}")
        last = closes[-1]
        if previous is None and len(closes) > 1:
            previous = closes[-2]

    if change is None and previous is not None and previous > 0:
        change = (last - previous) / previous * 100.0
    return float(last), change


def _price_from_session(session, symbol: str) -> tuple[float, float | None]:
    payload = _get_json(
        session,
        f"{_CHART_URL}/{_normalize(symbol)}",
        {"range": "1d", "interval": "1d"},
    )
    return _price_from_chart(payload, symbol)


def fetch_ltp(symbol: str) -> float:
    return fetch_ltp_with_change(symbol)[0]


def fetch_ltp_with_change(symbol: str) -> tuple[float, float | None]:
    session = _session()
    try:
        return _price_from_session(session, symbol)
    finally:
        session.close()


def fetch_sector(symbol: str) -> str | None:
    session = _session()
    try:
        payload = _get_json(
            session,
            _SEARCH_URL,
            {"q": _normalize(symbol), "quotesCount": 1, "newsCount": 0},
        )
    finally:
        session.close()
    if not isinstance(payload, dict):
        return None
    quotes = [q for q in (payload.get("quotes") or []) if isinstance(q, dict)]
    quotes.sort(key=lambda q: 0 if q.get("quoteType") == "EQUITY" else 1)
    for quote in quotes:
        sector = quote.get("sector")
        if sector:
            text = str(sector).strip()
            if text:
                return text
    return None


def fetch_ltps(
    symbols: Iterable[str],
) -> tuple[dict[str, float], dict[str, str]]:
    prices: dict[str, float] = {}
    errors: dict[str, str] = {}
    session = _session()
    try:
        for symbol in symbols:
            try:
                prices[symbol] = _price_from_session(session, symbol)[0]
            except Exception as exc:
                errors[symbol] = str(exc)
    finally:
        session.close()
    return prices, errors


def fetch_price_data(
    symbols: Iterable[str],
) -> tuple[dict[str, float], dict[str, float | None], dict[str, str]]:
    prices: dict[str, float] = {}
    changes: dict[str, float | None] = {}
    errors: dict[str, str] = {}
    session = _session()
    try:
        for symbol in symbols:
            try:
                price, change = _price_from_session(session, symbol)
                prices[symbol] = price
                changes[symbol] = change
            except Exception as exc:
                errors[symbol] = str(exc)
    finally:
        session.close()
    return prices, changes, errors


def fetch_ohlcv(symbol: str, period: str = "1y") -> list[dict]:
    session = _session()
    try:
        payload = _get_json(
            session,
            f"{_CHART_URL}/{_normalize(symbol)}",
            {"range": period, "interval": "1d"},
        )
    finally:
        session.close()
    result = _chart_result(payload)
    if result is None:
        return []
    timestamps = result.get("timestamp") or []
    quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    opens = quote.get("open") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    closes = quote.get("close") or []
    volumes = quote.get("volume") or []
    bars: list[dict] = []
    for index, timestamp in enumerate(timestamps):
        close = _num(closes[index] if index < len(closes) else None)
        if close is None:
            continue
        bars.append(
            {
                "date": datetime.fromtimestamp(timestamp, tz=timezone.utc).date(),
                "open": _num(opens[index] if index < len(opens) else None) or close,
                "high": _num(highs[index] if index < len(highs) else None) or close,
                "low": _num(lows[index] if index < len(lows) else None) or close,
                "close": close,
                "volume": _num(volumes[index] if index < len(volumes) else None) or 0.0,
            }
        )
    return bars


def _parse_rss(xml_text: str, limit: int) -> list[dict]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    items: list[dict] = []
    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        summary = (item.findtext("description") or "").strip() or None
        items.append(
            {
                "title": title,
                "publisher": None,
                "link": (item.findtext("link") or "").strip() or None,
                "published_at": (item.findtext("pubDate") or "").strip() or None,
                "summary": summary,
            }
        )
        if len(items) >= limit:
            break
    return items


def fetch_news(symbol: str, limit: int = 6) -> list[dict]:
    session = _session()
    try:
        try:
            response = session.get(
                _RSS_URL,
                params={"s": _normalize(symbol), "region": "US", "lang": "en-US"},
                timeout=_TIMEOUT,
            )
        except Exception:
            return []
    finally:
        session.close()
    if response.status_code != 200:
        return []
    return _parse_rss(response.text, limit)