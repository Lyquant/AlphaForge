"""The venue clock used for calendar-keyed decisions.

Rebalance anchors, daily schedules and max-drawdown durations all need to know
which *trading day* a bar belongs to. Daily bars are stamped at 00:00 UTC by
convention; intraday bars are real instants and belong to the venue's local
day. One helper answers that question so the engine, the paper planner and the
code-strategy runtime cannot disagree.
"""

from __future__ import annotations

import time
from datetime import date, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

from backend.core.db import query
from backend.core.market_db import market_query

_CACHE: dict[tuple, tuple[float, list[date]]] = {}
_CACHE_TTL = 600


def sessions(market: str, interval: str, start: date, end: date) -> list[date]:
    """Every trading date the market actually traded in the window.

    A-share daily uses the whole ``daily_bar`` table (the venue calendar);
    every other market/interval uses the union of stored bars, so a date on
    which no symbol has a bar is a venue holiday, not a gap.
    """
    key = (market, interval, start, end)
    cached = _CACHE.get(key)
    if cached and time.time() - cached[0] < _CACHE_TTL:
        return cached[1]
    from backend.markets import spec

    market_spec = spec.get_market(market)
    if interval in ("1d", "1w") and market_spec.data_source == "daily_bar":
        rows = market_query(
            "SELECT DISTINCT trade_date AS d FROM public.daily_bar "
            "WHERE trade_date BETWEEN %s AND %s ORDER BY d",
            (start, end),
        )
    else:
        rows = query(
            "SELECT DISTINCT (b.ts AT TIME ZONE 'UTC')::date AS d "
            "FROM market_bars b JOIN market_instruments i USING (instrument_id) "
            "WHERE i.market=%s AND b.interval=%s "
            "AND b.ts >= %s::date AND b.ts < (%s::date + 1) ORDER BY d",
            (market_spec.key, interval, start, end),
        )
    values = [row["d"] for row in rows if row.get("d") is not None]
    _CACHE[key] = (time.time(), values)
    return values


def clear_cache() -> None:
    _CACHE.clear()


def instrument_quality(
    market: str,
    symbol: str,
    interval: str = "1d",
    days: int = 120,
) -> dict:
    """Missing sessions, staleness and bad rows for one instrument."""
    from backend.markets import bars, spec

    market_spec = spec.get_market(market)
    code = spec.normalize_symbol(market_spec.key, symbol)
    end = date.today()
    start = end - timedelta(days=max(7, min(730, int(days))))
    session_list = sessions(market_spec.key, interval, start, end)
    fields: list[str] = [
        field
        for field in ("close", "volume", "factor")
        if field in spec.available_fields(market_spec.key, interval)
    ]
    frame = bars.load_frame(market_spec.key, [code], interval, start, end, fields)
    if frame.empty:
        return {
            "market": market_spec.key,
            "symbol": code,
            "interval": interval,
            "rows": 0,
            "sessions": len(session_list),
            "missing_count": len(session_list),
            "missing_dates": [str(day) for day in session_list[:20]],
            "first_date": None,
            "last_date": None,
            "stale_days": None,
            "zero_volume": 0,
            "bad_factor": 0,
        }
    frame = frame.rename(columns={"trade_date": "ts"}).set_index("ts").sort_index()
    own = {
        (stamp.date() if hasattr(stamp, "date") else stamp)
        for stamp in frame.index
    }
    missing = [day for day in session_list if day not in own]
    last_own = max(own) if own else None
    last_session = session_list[-1] if session_list else None
    volumes = frame["volume"] if "volume" in frame.columns else None
    factors = frame["factor"] if "factor" in frame.columns else None
    return {
        "market": market_spec.key,
        "symbol": code,
        "interval": interval,
        "rows": int(len(frame)),
        "sessions": len(session_list),
        "missing_count": len(missing),
        "missing_dates": [str(day) for day in missing[:20]],
        "first_date": str(min(own)) if own else None,
        "last_date": str(last_own) if last_own else None,
        "stale_days": int((last_session - last_own).days) if last_own and last_session else None,
        "zero_volume": int((volumes == 0).sum()) if volumes is not None else 0,
        "bad_factor": (
            int(((factors.isna()) | (factors <= 0)).sum()) if factors is not None else 0
        ),
    }


def session_index(index: pd.DatetimeIndex, market: str, interval: str) -> pd.DatetimeIndex:
    """Timestamps in the market's local timezone for calendar keys."""
    if interval in ("1d", "1w"):
        return index
    from backend.markets.spec import get_market

    local = index.tz_localize("UTC") if index.tz is None else index
    return local.tz_convert(ZoneInfo(get_market(market).timezone))


def bar_label(value) -> str:
    """Stable API label for a bar: date for daily bars, date+time for intraday."""
    stamp = pd.Timestamp(value)
    if stamp.hour == 0 and stamp.minute == 0 and stamp.second == 0:
        return str(stamp.strftime("%Y-%m-%d"))
    return str(stamp.strftime("%Y-%m-%d %H:%M"))
