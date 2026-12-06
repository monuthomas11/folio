from __future__ import annotations

from ...config import settings
from .base import FundamentalsProvider
from .yahoo_crumb_free import YahooCrumbFreeProvider
from .yfinance_provider import YFinanceFundamentalsProvider

_PROVIDERS: dict[str, type[FundamentalsProvider]] = {
    "yahoo_crumb_free": YahooCrumbFreeProvider,
    "yfinance": YFinanceFundamentalsProvider,
}


def get_fundamentals_provider() -> FundamentalsProvider:
    name = settings.fundamentals_provider.strip().lower()
    provider_cls = _PROVIDERS.get(name)
    if provider_cls is None:
        raise ValueError(
            f"Unknown FUNDAMENTALS_PROVIDER={settings.fundamentals_provider!r}; "
            f"expected one of {sorted(_PROVIDERS)}"
        )
    return provider_cls()