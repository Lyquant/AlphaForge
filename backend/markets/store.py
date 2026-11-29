"""Writes into the multi-asset bar store (``market_bars``)."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta

import pandas as pd

from backend.core.db import execute, execute_values, query
from backend.markets import instruments, quality, spec

logger = logging.getLogger(__name__)

BAR_COLUMNS = (
    "open",
    "high",
    "low",
    "close",
    "pre_close",
    "volume",
    "amount",
    "vwap",
    "pct_chg",
    "raw_open",
    "raw_close",
    "factor",
)

# How long intraday history is kept. Daily bars are kept forever — they are the
# research store. Minutes are bounded because 24/7 markets grow without limit.
RETENTION_DAYS = {"1m": 90, "5m": 180, "15m": 365, "30m": 365, "1H": 730, "4H": 730}


def _ts(value) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=UTC)
    parsed = pd.Timestamp(value)
    moment: datetime = parsed.to_pydatetime()
    return moment.replace(tzinfo=parsed.tzinfo or UTC)


def upsert_bars(rows: list[dict], source: str = "") -> int:
    """Write bars. Each row needs market, symbol, interval, ts and any OHLC fields."""
    if not rows:
        return 0
    prepared = []
    for row in rows:
        market = spec.get_market(row["market"]).key
        symbol = spec.normalize_symbol(market, row["symbol"])
        interval = str(row.get("interval") or "1d")
        spec.check_interval(market, interval)
        values = {name: row.get(name) for name in BAR_COLUMNS}
        values["factor"] = 1.0 if row.get("factor") is None else row["factor"]
        prepared.append(
            {
                "instrument_id": spec.instrument_id(market, symbol),
                "market": market,
                "symbol": symbol,
                "interval": interval,
                "ts": row["ts"],
                **values,
            }
        )
    checked, skipped = quality.prepare_rows(prepared, strict=False)
    if skipped:
        logger.info("skipped %s empty bar rows before writing", skipped)
    payload = []
    for row in checked:
        payload.append(
            (
                row["instrument_id"],
                row["interval"],
                row["ts"],
                *[row.get(name) for name in BAR_COLUMNS],
                source or str(row.get("source") or ""),
            )
        )
    statement = (
        "INSERT INTO market_bars (instrument_id, interval, ts, "
        + ", ".join(BAR_COLUMNS)
        + ", source) VALUES %s ON CONFLICT (instrument_id, interval, ts) DO UPDATE SET "
        + ", ".join(f"{name}=EXCLUDED.{name}" for name in BAR_COLUMNS)
        + ", source=EXCLUDED.source, updated_at=NOW()"
    )
    execute_values(None, statement, payload)
    return len(payload)


def write_frame(market: str, symbol: str, interval: str, frame: pd.DataFrame, source: str = "") -> int:
    """Write a DataFrame indexed by bar time with OHLCV columns."""
    rows = []
    for stamp, bar in frame.iterrows():
        row = {"market": market, "symbol": symbol, "interval": interval, "ts": stamp}
        for name in BAR_COLUMNS:
            if name in frame.columns:
                value = bar[name]
                row[name] = None if pd.isna(value) else float(value)
        rows.append(row)
    return upsert_bars(rows, source=source)


def upsert_instruments(rows: list[dict]) -> int:
    return instruments.upsert_instruments(rows)


def apply_retention(market: str, interval: str) -> int:
    """Delete intraday bars older than the retention window for this interval."""
    days = RETENTION_DAYS.get(interval)
    if days is None:
        return 0
    key = spec.get_market(market).key
    cutoff = datetime.now(UTC) - timedelta(days=days)
    removed = execute(
        "DELETE FROM market_bars b USING market_instruments i "
        "WHERE i.instrument_id = b.instrument_id AND i.market=%s AND b.interval=%s "
        "AND b.ts < %s",
        (key, interval, cutoff),
    )
    if removed:
        logger.info("retention removed %s %s bars older than %s", removed, interval, cutoff.date())
    return removed


def delete_bars(market: str, symbol: str, interval: str = "1d") -> int:
    return execute(
        "DELETE FROM market_bars WHERE instrument_id=%s AND interval=%s",
        (spec.instrument_id(market, symbol), interval),
    )


def row_counts() -> list[dict]:
    return query(
        "SELECT i.market, b.interval, count(*) AS rows, count(DISTINCT b.instrument_id) AS symbols, "
        "min(b.ts)::date AS first_date, max(b.ts)::date AS last_date "
        "FROM market_bars b JOIN market_instruments i ON i.instrument_id = b.instrument_id "
        "GROUP BY i.market, b.interval ORDER BY i.market, b.interval"
    )


__all__ = [
    "BAR_COLUMNS",
    "RETENTION_DAYS",
    "apply_retention",
    "delete_bars",
    "row_counts",
    "upsert_bars",
    "upsert_instruments",
    "write_frame",
]
