"""The venue clock used for calendar-keyed decisions.

Rebalance anchors, daily schedules and max-drawdown durations all need to know
which *trading day* a bar belongs to. Daily bars are stamped at 00:00 UTC by
convention; intraday bars are real instants and belong to the venue's local
day. One helper answers that question so the engine, the paper planner and the
code-strategy runtime cannot disagree.
"""

from __future__ import annotations

from zoneinfo import ZoneInfo

import pandas as pd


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
