from __future__ import annotations

import yfinance_service as _ys

from .base import MarketDataProvider, NewsItem, OHLCV

NSE_SUFFIX = ".NS"


def normalize_symbol(symbol: str) -> str:
    symbol = symbol.strip().upper()
    if not symbol.endswith((NSE_SUFFIX, ".BO")):
        symbol += NSE_SUFFIX
    return symbol


class YFinanceMarketDataProvider(MarketDataProvider):
    def get_ltp(self, symbol: str) -> float:
        return _ys.fetch_ltp(symbol)

    def get_ohlcv(self, symbol: str, period: str = "1y") -> list[OHLCV]:
        return [OHLCV(**row) for row in _ys.fetch_ohlcv(symbol, period)]

    def get_news(self, symbol: str, limit: int = 6) -> list[NewsItem]:
        return [NewsItem(**item) for item in _ys.fetch_news(symbol, limit)]