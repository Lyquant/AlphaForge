"""Universe resolution against the market-data database."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from datetime import date
from typing import cast

from backend.core.market_db import market_query
from backend.factors.engine.errors import MarketDataError, UniverseError

_CACHE_TTL = 600.0
_cache_lock = threading.Lock()
_universe_cache: OrderedDict[tuple[str, str, str], tuple[float, list[str]]] = OrderedDict()
_UNIVERSE_CACHE_MAX = 64
_latest_lock = threading.Lock()
_latest_cache: tuple[float, date] | None = None

_MARKETS = ("all", "stocks", "csi300")


def latest_trade_date() -> date:
    """Newest trade date in daily_bar, cached for an hour."""
    global _latest_cache
    now = time.time()
    with _latest_lock:
        if _latest_cache is not None and now - _latest_cache[0] < 60:
            return _latest_cache[1]
    rows = market_query("SELECT max(trade_date) AS d FROM public.daily_bar")
    value = rows[0]["d"] if rows else None
    if value is None:
        raise MarketDataError("public.daily_bar is empty")
    with _latest_lock:
        _latest_cache = (now, value)
    return cast(date, value)


def default_window(years: int = 2) -> tuple[date, date]:
    end = latest_trade_date()
    try:
        start = end.replace(year=end.year - years)
    except ValueError:  # Feb 29
        start = end.replace(year=end.year - years, day=28)
    return start, end


def resolve_universe(market: str, start: date, end: date) -> list[str]:
    if market not in _MARKETS:
        raise UniverseError(f"unknown market '{market}'; expected one of {list(_MARKETS)}")

    key = (market, start.isoformat(), end.isoformat())
    now = time.time()
    with _cache_lock:
        hit = _universe_cache.get(key)
        if hit and now - hit[0] < _CACHE_TTL:
            _universe_cache.move_to_end(key)
            return list(hit[1])

    codes = _csi300(start, end) if market == "csi300" else _all_stocks(start, end)

    if not codes:
        raise UniverseError(f"market '{market}' is empty for {start}..{end}")

    with _cache_lock:
        _universe_cache[key] = (now, codes)
        _universe_cache.move_to_end(key)
        while len(_universe_cache) > _UNIVERSE_CACHE_MAX:
            _universe_cache.popitem(last=False)
    return list(codes)


def _all_stocks(start: date, end: date) -> list[str]:
    # stocks == all: the market store's daily_bar contains only equities.
    rows = market_query(
        "SELECT b.ts_code "
        "FROM public.stock_basic b "
        "WHERE b.list_date <= %s "
        "  AND (b.delist_date IS NULL OR b.delist_date >= %s) "
        "  AND b.ts_code ~ '^[0-9]{6}\\.(SZ|SH|BJ)$' "
        "  AND EXISTS ("
        "    SELECT 1 FROM public.daily_bar d "
        "    WHERE d.ts_code = b.ts_code AND d.trade_date BETWEEN %s AND %s"
        "  ) "
        "ORDER BY b.ts_code",
        (end, start, start, end),
    )
    return [r["ts_code"] for r in rows]


def _csi300(start: date, end: date) -> list[str]:
    from backend.core.db import query

    rows = query(
        "SELECT DISTINCT ts_code FROM market_membership "
        "WHERE market = 'csi300' AND in_date <= %s "
        "  AND (out_date IS NULL OR out_date >= %s) "
        "ORDER BY ts_code",
        (end, start),
    )
    if not rows:
        raise UniverseError(
            "csi300 membership is empty; run scripts/seed_market_membership.py"
        )
    return [r["ts_code"] for r in rows]


def clear_cache() -> None:
    global _latest_cache
    with _cache_lock:
        _universe_cache.clear()
    with _latest_lock:
        _latest_cache = None


__all__ = [
    "clear_cache",
    "default_window",
    "latest_trade_date",
    "resolve_universe",
]
