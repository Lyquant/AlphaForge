"""Sector (industry) lookup used by portfolio constraints.

A-share sector data comes from ``stock_basic.industry`` in the market
database. Markets without a sector source return an empty map and sector
constraints become a no-op there rather than inventing groups.
"""

from __future__ import annotations

import threading
import time

from backend.core.market_db import market_query

_CACHE_TTL = 600.0
_lock = threading.Lock()
_cache: dict[str, tuple[float, dict[str, str]]] = {}


def industry_map(market: str) -> dict[str, str]:
    key = str(market or "")
    if key != "cn_a":
        return {}
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < _CACHE_TTL:
            return dict(hit[1])
    rows = market_query(
        "SELECT ts_code, industry FROM public.stock_basic "
        "WHERE industry IS NOT NULL AND industry <> ''"
    )
    mapping = {str(row["ts_code"]): str(row["industry"]) for row in rows}
    with _lock:
        _cache[key] = (now, dict(mapping))
    return mapping


def clear_cache() -> None:
    with _lock:
        _cache.clear()


__all__ = ["clear_cache", "industry_map"]
