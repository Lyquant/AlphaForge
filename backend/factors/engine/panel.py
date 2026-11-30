"""Load a date × instrument panel for a (market, universe, interval).

The panel is the engine's only view of market data. Which store serves it is
decided by ``backend.markets.bars``: A-share daily comes from the
``daily_bar`` store, everything else from AlphaForge's own
``market_bars``. The contract downstream is unchanged — wide float32 panels
indexed by bar time with one column per symbol.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, replace
from datetime import date, timedelta

import pandas as pd

from backend.markets import bars, spec, universes
from backend.markets.errors import MarketDataError

logger = logging.getLogger(__name__)

_CACHE_TTL = float(os.getenv("COMPUTE_PANEL_CACHE_TTL", "600"))
_CACHE_SIZE = int(os.getenv("COMPUTE_PANEL_CACHE_SIZE", "2"))
_LOADERS = threading.BoundedSemaphore(int(os.getenv("COMPUTE_MAX_CONCURRENT_LOADERS", "2")))
_cache_lock = threading.Lock()
_cache: OrderedDict[tuple, tuple[float, Panel]] = OrderedDict()


@dataclass
class Panel:
    """Wide panels keyed by bar time, with one column per symbol."""

    market: str
    fields: dict[str, pd.DataFrame]
    index: pd.DatetimeIndex
    columns: list[str]
    analysis_start: pd.Timestamp
    analysis_end: pd.Timestamp
    universe: str = "all"
    interval: str = "1d"

    def field(self, name: str) -> pd.DataFrame:
        try:
            return self.fields[name]
        except KeyError:
            raise MarketDataError(
                f"field '{name}' is not available for {spec.get_market(self.market).label}"
            ) from None

    def slice(self, frame: pd.DataFrame) -> pd.DataFrame:
        return frame.loc[self.analysis_start : self.analysis_end]

    def close(self) -> pd.DataFrame:
        return self.field("close")


# A default window for an intraday panel, in days. Asking for two years of 1m
# bars silently would mean tens of millions of rows; the request has to be
# explicit instead.
_INTRADAY_DEFAULT_DAYS = {"1m": 3, "5m": 10, "15m": 30, "30m": 60, "1H": 180, "4H": 365}


def _normalise_window(
    market: str, interval: str, start: date | None, end: date | None, years: int
) -> tuple[date, date]:
    if end is None:
        end = bars.latest_bar_date(market, interval)
    if start is None:
        if interval in _INTRADAY_DEFAULT_DAYS:
            start = end - timedelta(days=_INTRADAY_DEFAULT_DAYS[interval])
        else:
            try:
                start = end.replace(year=end.year - years)
            except ValueError:
                start = end.replace(year=end.year - years, day=28)
    if start > end:
        raise MarketDataError(f"start_date {start} is after end_date {end}")
    if interval in _INTRADAY_DEFAULT_DAYS:
        max_days = int(os.getenv("COMPUTE_MAX_INTRADAY_DAYS", "730"))
        if (end - start).days > max_days:
            raise MarketDataError(f"intraday window exceeds COMPUTE_MAX_INTRADAY_DAYS={max_days}")
    else:
        max_years = int(os.getenv("COMPUTE_MAX_YEARS", "5"))
        if (end - start).days > max_years * 366:
            raise MarketDataError(f"date window exceeds COMPUTE_MAX_YEARS={max_years}")
    return start, end


def _cache_key(
    market: str,
    universe: str,
    interval: str,
    start: date,
    end: date,
    fields: tuple[str, ...],
    symbols: list[str],
) -> tuple:
    return (
        market,
        universe,
        interval,
        start.isoformat(),
        end.isoformat(),
        fields,
        hash(tuple(symbols)),
        bars.latest_bar_date(market, interval).isoformat(),
    )


def _load(
    market: str,
    symbols: list[str],
    interval: str,
    start: date,
    end: date,
    fields: tuple[str, ...],
    daily_fields: tuple[str, ...] = (),
) -> tuple[pd.DatetimeIndex, dict[str, pd.DataFrame]]:
    index, panels = bars.wide_panel(market, symbols, interval, start, end, fields)
    if daily_fields:
        try:
            _daily_index, daily = bars.wide_panel(market, symbols, "1d", start, end, daily_fields)
        except MarketDataError:
            daily = {}
        day_keys = pd.DatetimeIndex(index).normalize()
        for name, frame in daily.items():
            panels[name] = frame.reindex(day_keys).set_axis(index)

    non_empty = panels["close"].notna().any(axis=0)
    if not bool(non_empty.all()):
        keep = [col for col in symbols if non_empty.loc[col]]
        panels = {name: frame.loc[:, keep] for name, frame in panels.items()}
    return index, panels


def load_panel(
    market: str,
    universe: str = "all",
    interval: str = "1d",
    *,
    start: date | None = None,
    end: date | None = None,
    fields: set[str] | list[str] | None = None,
    lookback: int = 0,
    forward: int = 1,
    years: int | None = None,
    symbols: list[str] | None = None,
) -> Panel:
    """Load (or reuse) a panel with warm-up before ``start`` and rows after ``end``."""
    market_spec = spec.get_market(market)
    interval = spec.check_interval(market_spec.key, interval)
    if years is None:
        years = int(os.getenv("COMPUTE_LOOKBACK_YEARS", "2"))
    start, end = _normalise_window(market_spec.key, interval, start, end, years)

    available = set(spec.panel_fields(market_spec.key, interval))
    requested = set(fields or {"close"})
    requested.add("close")
    unknown = requested - available
    if unknown:
        raise MarketDataError(
            f"fields {sorted(unknown)} are not available for {market_spec.label}; "
            f"available: {sorted(available)}"
        )
    ordered_fields = tuple(f for f in market_spec.fields if f in requested)
    daily_fields = tuple(
        field for field in spec.daily_only_fields(market_spec.key, interval) if field in requested
    )
    bar_fields = tuple(field for field in ordered_fields if field not in daily_fields)

    load_start = bars.shift_start(market_spec.key, interval, start, lookback)
    load_end = bars.shift_end(market_spec.key, interval, end, max(forward, 0) + 2)
    if symbols is not None:
        symbols = list(dict.fromkeys(str(s) for s in symbols if s))
        if not symbols:
            raise MarketDataError("an explicit symbol list must not be empty")
    else:
        symbols = universes.resolve(market_spec.key, universe, interval, load_start, load_end)
    key = _cache_key(
        market_spec.key, universe, interval, load_start, load_end, ordered_fields, symbols
    )

    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < _CACHE_TTL:
            _cache.move_to_end(key)
            return replace(
                hit[1],
                analysis_start=pd.Timestamp(start),
                analysis_end=pd.Timestamp(end),
            )

    with _LOADERS:
        index, panels = _load(
            market_spec.key,
            symbols,
            interval,
            load_start,
            load_end,
            bar_fields,
            daily_fields=daily_fields,
        )
    columns = [str(col) for col in panels["close"].columns]
    panel = Panel(
        market=market_spec.key,
        fields=panels,
        index=index,
        columns=columns,
        analysis_start=pd.Timestamp(start),
        analysis_end=pd.Timestamp(end),
        universe=universe,
        interval=interval,
    )
    logger.info(
        "Loaded panel market=%s universe=%s interval=%s %s..%s dates=%d symbols=%d",
        market_spec.key,
        universe,
        interval,
        load_start,
        load_end,
        len(index),
        len(columns),
    )

    with _cache_lock:
        _cache[key] = (now, panel)
        _cache.move_to_end(key)
        while len(_cache) > max(1, _CACHE_SIZE):
            _cache.popitem(last=False)
    return panel


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()
    universes.clear_cache()
    bars.clear_cache()


__all__ = ["Panel", "clear_cache", "load_panel"]
