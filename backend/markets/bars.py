"""Bar access with source dispatch.

Two sources exist, behind one interface:

- **qlib** — the external read-only ``qlib_cn.daily_bar`` (A-share daily, the
  17 back-adjusted fields). Unchanged SQL; the app never writes there.
- **market_bars** — AlphaForge's own multi-asset store, keyed by
  ``(instrument_id, interval, ts)``.

Everything downstream (factor panels, indicators, strategies, backtests,
paper trading) calls this module, so a market means the same thing everywhere.
"""

from __future__ import annotations

import io
import logging
import threading
import time
from dataclasses import dataclass
from datetime import date, timedelta
from typing import cast

import numpy as np
import pandas as pd

from backend.core import db as app_db
from backend.core.db import Array
from backend.core.market_db import copy_bytes, market_query
from backend.markets import spec
from backend.markets.errors import MarketDataError

logger = logging.getLogger(__name__)

_MAX_LOOKBACK = 2500
_latest_lock = threading.Lock()
_latest_cache: dict[tuple[str, str], tuple[float, date]] = {}
_cache_ttl = 60.0


@dataclass(frozen=True)
class RawBar:
    """Unadjusted prices for execution (a broker quotes these)."""

    symbol: str
    open: float
    close: float
    pre_close: float
    limit_up: bool
    limit_down: bool
    suspended: bool


def _is_qlib(market: str, interval: str) -> bool:
    return spec.get_market(market).data_source == spec.SOURCE_QLIB and interval == "1d"


# ── calendar ───────────────────────────────────────────────────────────


def latest_bar_date(market: str, interval: str = "1d") -> date:
    """Newest bar date for that market/interval."""
    key = spec.get_market(market).key
    now = time.time()
    with _latest_lock:
        hit = _latest_cache.get((key, interval))
        if hit and now - hit[0] < _cache_ttl:
            return hit[1]

    latest: date | None
    if _is_qlib(key, interval):
        rows = market_query("SELECT max(trade_date) AS d FROM public.daily_bar")
        raw_latest = rows[0]["d"] if rows else None
        latest = cast(date, raw_latest) if raw_latest is not None else None
    else:
        rows = app_db.query(
            "SELECT max(ts) AS d FROM market_bars b "
            "JOIN market_instruments i ON i.instrument_id = b.instrument_id "
            "WHERE i.market=%s AND b.interval=%s",
            (key, interval),
        )
        stamp = rows[0]["d"] if rows else None
        latest = stamp.date() if stamp is not None else None

    if latest is None:
        raise MarketDataError(f"no {interval} bars stored for {spec.get_market(key).label}")
    with _latest_lock:
        _latest_cache[(key, interval)] = (now, latest)
    return latest


def shift_start(market: str, interval: str, start: date, lookback: int) -> date:
    """Move ``start`` back ``lookback`` bars so rolling windows are warm."""
    if lookback <= 0:
        return start
    lookback = min(lookback, _MAX_LOOKBACK)
    if _is_qlib(market, interval):
        rows = market_query(
            "SELECT DISTINCT trade_date FROM public.daily_bar "
            "WHERE trade_date < %s ORDER BY trade_date DESC LIMIT %s",
            (start, lookback),
        )
        return rows[-1]["trade_date"] if rows else start
    rows = app_db.query(
        "SELECT DISTINCT b.ts::date AS d FROM market_bars b "
        "JOIN market_instruments i ON i.instrument_id = b.instrument_id "
        "WHERE i.market=%s AND b.interval=%s AND b.ts < %s "
        "ORDER BY d DESC LIMIT %s",
        (spec.get_market(market).key, interval, start, lookback),
    )
    return rows[-1]["d"] if rows else start


def shift_end(market: str, interval: str, end: date, lookahead: int) -> date:
    """Move ``end`` forward ``lookahead`` bars (forward returns, fills)."""
    if lookahead <= 0:
        return end
    lookahead = min(lookahead, _MAX_LOOKBACK)
    if _is_qlib(market, interval):
        rows = market_query(
            "SELECT DISTINCT trade_date FROM public.daily_bar "
            "WHERE trade_date > %s ORDER BY trade_date ASC LIMIT %s",
            (end, lookahead),
        )
        return rows[-1]["trade_date"] if rows else end
    rows = app_db.query(
        "SELECT DISTINCT b.ts::date AS d FROM market_bars b "
        "JOIN market_instruments i ON i.instrument_id = b.instrument_id "
        "WHERE i.market=%s AND b.interval=%s AND b.ts > %s "
        "ORDER BY d ASC LIMIT %s",
        (spec.get_market(market).key, interval, end, lookahead),
    )
    return rows[-1]["d"] if rows else end


# ── loading ────────────────────────────────────────────────────────────


def load_frame(
    market: str,
    symbols: list[str],
    interval: str,
    start: date,
    end: date,
    fields: tuple[str, ...] | list[str],
) -> pd.DataFrame:
    """Load long-form bars: columns ``symbol, trade_date`` plus ``fields``."""
    if not symbols:
        return pd.DataFrame(columns=["symbol", "trade_date", *fields])
    key = spec.get_market(market).key
    missing = set(fields) - set(spec.available_fields(key))
    if missing:
        raise MarketDataError(
            f"fields {sorted(missing)} are not available for {spec.get_market(key).label}"
        )

    if _is_qlib(key, interval):
        sql = (
            "COPY (SELECT ts_code AS symbol, trade_date, "
            + ", ".join(fields)
            + " FROM public.daily_bar WHERE trade_date BETWEEN %s AND %s "
            "AND ts_code = ANY(%s)) TO STDOUT WITH (FORMAT csv, HEADER false)"
        )
        raw = copy_bytes(sql, (start, end, symbols))
    else:
        sql = (
            "COPY (SELECT i.symbol, (b.ts AT TIME ZONE 'UTC')::date AS trade_date, "
            + ", ".join(f"b.{f}" for f in fields)
            + " FROM market_bars b JOIN market_instruments i USING (instrument_id) "
            "WHERE i.market = %s AND b.interval = %s "
            "AND b.ts >= %s::date AND b.ts < (%s::date + 1) "
            "AND i.symbol = ANY(%s)) TO STDOUT WITH (FORMAT csv, HEADER false)"
        )
        raw = app_db.copy_bytes(sql, (key, interval, start, end, Array(symbols)))

    if not raw:
        return pd.DataFrame(columns=["symbol", "trade_date", *fields])
    frame = pd.read_csv(
        io.BytesIO(raw),
        names=["symbol", "trade_date", *fields],
        header=None,
        na_values=["", "\\N"],
        keep_default_na=True,
    )
    frame["trade_date"] = pd.to_datetime(frame["trade_date"])
    return frame


def wide_panel(
    market: str,
    symbols: list[str],
    interval: str,
    start: date,
    end: date,
    fields: tuple[str, ...],
) -> tuple[pd.DatetimeIndex, dict[str, pd.DataFrame]]:
    """Pivot long bars into ``date × symbol`` panels — the engine's contract."""
    frame = load_frame(market, symbols, interval, start, end, fields)
    if frame.empty:
        raise MarketDataError(
            f"no market rows for {market} {start}..{end}"
        )
    dates = pd.to_datetime(frame["trade_date"]).to_numpy()
    index = pd.DatetimeIndex(np.unique(dates))
    code_index = pd.Index(symbols)
    date_pos = index.get_indexer(dates)
    code_pos = code_index.get_indexer(frame["symbol"].to_numpy())
    if (date_pos < 0).any() or (code_pos < 0).any():
        raise MarketDataError("could not align market rows to the requested universe")

    panels: dict[str, pd.DataFrame] = {}
    for field in fields:
        values = frame[field].to_numpy(dtype=np.float32)
        matrix = np.full((len(index), len(code_index)), np.nan, dtype=np.float32)
        matrix[date_pos, code_pos] = values
        panels[field] = pd.DataFrame(matrix, index=index, columns=code_index)
    return index, panels


# ── execution prices ───────────────────────────────────────────────────


def raw_bars(
    market: str, trade_date: date, symbols: list[str], interval: str = "1d"
) -> dict[str, RawBar]:
    """Unadjusted OHLC plus tradability flags for one date."""
    if not symbols:
        return {}
    key = spec.get_market(market).key
    if _is_qlib(key, interval):
        rows = market_query(
            "SELECT ts_code AS symbol, COALESCE(raw_close, close) AS close, "
            "COALESCE(raw_open, open) AS open, COALESCE(raw_pre_close, pre_close) AS pre_close, "
            "is_limit_up, is_limit_down, is_suspended "
            "FROM public.daily_bar WHERE trade_date=%s AND ts_code = ANY(%s)",
            (trade_date, list(symbols)),
        )
    else:
        rows = app_db.query(
            "SELECT i.symbol, COALESCE(b.raw_close, b.close) AS close, "
            "COALESCE(b.raw_open, b.open) AS open, COALESCE(b.pre_close, b.close) AS pre_close, "
            "false AS is_limit_up, false AS is_limit_down, false AS is_suspended "
            "FROM market_bars b JOIN market_instruments i USING (instrument_id) "
            "WHERE i.market=%s AND b.interval=%s AND b.ts >= %s::date AND b.ts < (%s::date + 1) "
            "AND i.symbol = ANY(%s)",
            (key, interval, trade_date, trade_date, Array(symbols)),
        )
    out: dict[str, RawBar] = {}
    for row in rows:
        out[row["symbol"]] = RawBar(
            symbol=row["symbol"],
            open=float(row["open"]) if row["open"] is not None else float("nan"),
            close=float(row["close"]) if row["close"] is not None else float("nan"),
            pre_close=float(row["pre_close"]) if row["pre_close"] is not None else float("nan"),
            limit_up=bool(row["is_limit_up"] or 0),
            limit_down=bool(row["is_limit_down"] or 0),
            suspended=bool(row["is_suspended"] or 0),
        )
    return out


# ── coverage ───────────────────────────────────────────────────────────


def coverage(market: str, interval: str = "1d") -> dict:
    """Symbols, first/last date and row count for a market/interval."""
    key = spec.get_market(market).key
    if _is_qlib(key, interval):
        rows = market_query(
            "SELECT count(*) AS rows, count(DISTINCT ts_code) AS symbols, "
            "min(trade_date) AS first_date, max(trade_date) AS last_date FROM public.daily_bar"
        )
        row = rows[0] if rows else {}
        source = "qlib_cn.daily_bar"
    else:
        rows = app_db.query(
            "SELECT count(*) AS rows, count(DISTINCT b.instrument_id) AS symbols, "
            "min(b.ts)::date AS first_date, max(b.ts)::date AS last_date "
            "FROM market_bars b JOIN market_instruments i ON i.instrument_id = b.instrument_id "
            "WHERE i.market=%s AND b.interval=%s",
            (key, interval),
        )
        row = rows[0] if rows else {}
        source = "market_bars"
    return {
        "market": key,
        "interval": interval,
        "source": source,
        "rows": int(row.get("rows") or 0),
        "symbols": int(row.get("symbols") or 0),
        "first_date": row.get("first_date"),
        "last_date": row.get("last_date"),
    }


def default_window(market: str, interval: str = "1d", years: int = 2) -> tuple[date, date]:
    end = latest_bar_date(market, interval)
    try:
        start = end.replace(year=end.year - years)
    except ValueError:
        start = end - timedelta(days=365 * years)
    return start, end


def clear_cache() -> None:
    with _latest_lock:
        _latest_cache.clear()


__all__ = [
    "RawBar",
    "clear_cache",
    "coverage",
    "default_window",
    "latest_bar_date",
    "load_frame",
    "raw_bars",
    "shift_end",
    "shift_start",
    "wide_panel",
]
