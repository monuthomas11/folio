from __future__ import annotations

import threading
import time
from typing import Callable

from ...config import settings

_lock = threading.Lock()
_cache: dict[str, tuple[float, object, float]] = {}
_overrides: dict[str, object] = {}


def _healthy_ttl() -> float:
    return float(settings.fundamentals_cache_ttl_seconds)


def _failure_ttl() -> float:
    return float(settings.fundamentals_failure_ttl_seconds)


def _peek(symbol: str) -> tuple[bool, object]:
    override = _overrides.get(symbol)
    if override is not None:
        return True, override
    with _lock:
        entry = _cache.get(symbol)
    if entry is None:
        return False, None
    ts, value, ttl = entry
    if time.monotonic() - ts > ttl:
        with _lock:
            _cache.pop(symbol, None)
        return False, None
    return True, value


def get_cached(symbol: str) -> object | None:
    found, value = _peek(symbol)
    return value if found else None


def put_cached(symbol: str, value: object, ttl: float | None = None) -> None:
    if symbol in _overrides:
        return
    if ttl is None:
        ttl = _healthy_ttl() if value is not None else _failure_ttl()
    with _lock:
        _cache[symbol] = (time.monotonic(), value, ttl)


def set_override(symbol: str, value: object) -> None:
    _overrides[symbol] = value


def clear_overrides() -> None:
    _overrides.clear()


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def with_cache(loader: Callable[[str], object], symbol: str) -> object:
    found, cached = _peek(symbol)
    if found:
        return cached
    value = loader(symbol)
    ttl = _healthy_ttl() if value is not None else _failure_ttl()
    put_cached(symbol, value, ttl)
    return value
