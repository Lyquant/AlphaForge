"""Load a date x instrument panel from the market-data PostgreSQL database."""

from __future__ import annotations

import io
import logging
import os
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, replace
from datetime import date

import numpy as np
import pandas as pd

from backend.core.market_db import copy_bytes, market_query
from backend.factors.engine.errors import MarketDataError
from backend.factors.engine.universe import (
    latest_trade_date,
    resolve_universe,
)

logger = logging.getLogger(__name__)

_AVAILABLE_FIELDS = (
    "open",
    "high",
    "low",
    "close",
    "pre_close",
    "volume",
    "amount",
    "factor",
    "vwap",
    "turn",
    "pct_chg",
    "is_limit_up",
    "is_limit_down",
    "is_suspended",
)

_CACHE_TTL = float(os.getenv("COMPUTE_PANEL_CACHE_TTL", "600"))
_CACHE_SIZE = int(os.getenv("COMPUTE_PANEL_CACHE_SIZE", "2"))
_MAX_LOOKBACK = 2500
_LOADERS = threading.BoundedSemaphore(int(os.getenv("COMPUTE_MAX_CONCURRENT_LOADERS", "2")))
_cache_lock = threading.Lock()
_cache: OrderedDict[tuple, tuple[float, Panel]] = OrderedDict()


@dataclass
class Panel:
    """Wide panels keyed by trade date, with one column per instrument."""

    market: str
    fields: dict[str, pd.DataFrame]
    index: pd.DatetimeIndex
    columns: list[str]
    analysis_start: pd.Timestamp
    analysis_end: pd.Timestamp

    def field(self, name: str) -> pd.DataFrame:
        try:
            return self.fields[name]
        except KeyError:
            raise MarketDataError(f"field '{name}' was not loaded") from None

    def slice(self, frame: pd.DataFrame) -> pd.DataFrame:
        return frame.loc[self.analysis_start : self.analysis_end]

    def close(self) -> pd.DataFrame:
        return self.field("close")


def _normalise_window(
    start: date | None, end: date | None, years: int
) -> tuple[date, date]:
    if end is None:
        end = latest_trade_date()
    if start is None:
        try:
            start = end.replace(year=end.year - years)
        except ValueError:
            start = end.replace(year=end.year - years, day=28)
    if start > end:
        raise MarketDataError(f"start_date {start} is after end_date {end}")
    max_years = int(os.getenv("COMPUTE_MAX_YEARS", "5"))
    if (end - start).days > max_years * 366:
        raise MarketDataError(f"date window exceeds COMPUTE_MAX_YEARS={max_years}")
    return start, end


def _extend_start(start: date, lookback: int) -> date:
    if lookback <= 0:
        return start
    rows = market_query(
        "SELECT DISTINCT trade_date FROM public.daily_bar "
        "WHERE trade_date < %s ORDER BY trade_date DESC LIMIT %s",
        (start, min(lookback, _MAX_LOOKBACK)),
    )
    return rows[-1]["trade_date"] if rows else start


def _extend_end(end: date, lookahead: int) -> date:
    if lookahead <= 0:
        return end
    rows = market_query(
        "SELECT DISTINCT trade_date FROM public.daily_bar "
        "WHERE trade_date > %s ORDER BY trade_date ASC LIMIT %s",
        (end, lookahead),
    )
    return rows[-1]["trade_date"] if rows else end


def _cache_key(
    market: str, start: date, end: date, fields: tuple[str, ...], universe: list[str]
) -> tuple:
    return (
        market,
        start.isoformat(),
        end.isoformat(),
        fields,
        hash(tuple(universe)),
        latest_trade_date().isoformat(),
    )


def _load_from_db(
    market: str,
    start: date,
    end: date,
    fields: tuple[str, ...],
    universe: list[str],
) -> Panel:
    field_list = ", ".join(fields)
    sql = (
        "COPY ("
        f"SELECT ts_code, trade_date, {field_list} "
        "FROM public.daily_bar "
        "WHERE trade_date BETWEEN %s AND %s AND ts_code = ANY(%s)"
        ") TO STDOUT WITH (FORMAT csv, HEADER false)"
    )
    raw_bytes = copy_bytes(sql, (start, end, universe))
    if not raw_bytes:
        raise MarketDataError(f"no market rows for {market} {start}..{end}")

    names = ["ts_code", "trade_date", *fields]
    frame = pd.read_csv(
        io.BytesIO(raw_bytes),
        names=names,
        header=None,
        na_values=["", "\\N"],
        keep_default_na=True,
        dtype={name: "float32" for name in fields},
    )
    del raw_bytes
    if frame.empty:
        raise MarketDataError(f"no market rows for {market} {start}..{end}")

    dates = pd.to_datetime(frame["trade_date"]).to_numpy()
    date_index = pd.DatetimeIndex(np.unique(dates))
    code_index = pd.Index(universe)
    date_pos = date_index.get_indexer(dates)
    code_pos = code_index.get_indexer(frame["ts_code"].to_numpy())

    if (date_pos < 0).any() or (code_pos < 0).any():
        raise MarketDataError("could not align market rows to the requested universe")

    panels: dict[str, pd.DataFrame] = {}
    for field in fields:
        values = frame[field].to_numpy(dtype=np.float32)
        matrix = np.full((len(date_index), len(code_index)), np.nan, dtype=np.float32)
        matrix[date_pos, code_pos] = values
        panels[field] = pd.DataFrame(matrix, index=date_index, columns=code_index)

    # Drop symbols with no data at all in the loaded range.
    non_empty = panels["close"].notna().any(axis=0)
    if not bool(non_empty.all()):
        columns = [col for col in universe if non_empty.loc[col]]
        panels = {name: df.loc[:, columns] for name, df in panels.items()}
    else:
        columns = list(universe)

    calendar = date_index
    del frame

    logger.info(
        "Loaded panel market=%s %s..%s dates=%d symbols=%d fields=%s",
        market,
        start,
        end,
        len(calendar),
        len(columns),
        ",".join(fields),
    )
    return Panel(
        market=market,
        fields=panels,
        index=calendar,
        columns=columns,
        analysis_start=pd.Timestamp(start),
        analysis_end=pd.Timestamp(end),
    )


def load_panel(
    market: str,
    *,
    start: date | None = None,
    end: date | None = None,
    fields: set[str] | list[str] | None = None,
    lookback: int = 0,
    forward: int = 1,
    years: int | None = None,
) -> Panel:
    """Load (or reuse) a panel with warm-up before ``start`` and future rows after ``end``."""
    if years is None:
        years = int(os.getenv("COMPUTE_LOOKBACK_YEARS", "2"))
    start, end = _normalise_window(start, end, years)

    requested = set(fields or {"close"})
    requested.add("close")
    unknown = requested - set(_AVAILABLE_FIELDS)
    if unknown:
        raise MarketDataError(f"unknown market fields: {sorted(unknown)}")
    ordered_fields = tuple(f for f in _AVAILABLE_FIELDS if f in requested)

    load_start = _extend_start(start, lookback)
    load_end = _extend_end(end, max(forward, 0) + 2)
    universe = resolve_universe(market, load_start, load_end)
    key = _cache_key(market, load_start, load_end, ordered_fields, universe)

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
        panel = _load_from_db(market, load_start, load_end, ordered_fields, universe)
        panel = replace(
            panel,
            analysis_start=pd.Timestamp(start),
            analysis_end=pd.Timestamp(end),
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


__all__ = ["Panel", "clear_cache", "load_panel"]
