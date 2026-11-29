"""Tick prints — ``market_ticks`` and the per-month import ledger.

A year of one FX/metal symbol is tens of millions of prints, so ticks live in
their own table and are written a month at a time from a provider archive.
``tick_imports`` records what each archive covered, which makes a re-run a
no-op and gives the UI a cheap coverage view.

Nothing on the chart or backtest path reads this table: reads are explicit
range requests, capped so one call cannot pull a whole month into memory.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime

from backend.core import db
from backend.markets import spec
from backend.markets.providers import histdata

logger = logging.getLogger(__name__)

SOURCE = "histdata"
MAX_READ_TICKS = 200_000
_COPY_BATCH = 20_000


def month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
    """The UTC window covered by a histdata month file (EST-based months)."""
    start = datetime(year, month, 1, tzinfo=UTC) + histdata.EST_OFFSET
    if month == 12:
        end = datetime(year + 1, 1, 1, tzinfo=UTC) + histdata.EST_OFFSET
    else:
        end = datetime(year, month + 1, 1, tzinfo=UTC) + histdata.EST_OFFSET
    return start, end


def import_month(
    market: str,
    symbol: str,
    year: int,
    month: int,
    *,
    force: bool = False,
) -> dict:
    """Fetch and store one month of prints. Returns a summary dict."""
    key = spec.get_market(market).key
    symbol = spec.normalize_symbol(key, symbol)
    instrument = spec.instrument_id(key, symbol)
    period = f"{year}-{month:02d}"

    existing = db.execute_one(
        "SELECT period, rows, first_ts, last_ts FROM tick_imports "
        "WHERE instrument_id=%s AND period=%s",
        (instrument, period),
    )
    if existing and not force:
        return {"period": period, "skipped": True, **dict(existing)}

    payload = histdata.fetch_month(symbol, year, month)
    start, end = month_bounds(year, month)
    stamp = datetime.now(UTC)
    rows = 0
    first_ts: datetime | None = None
    last_ts: datetime | None = None
    batch: list[str] = []

    def flush(copy) -> None:
        if batch:
            copy.write("".join(batch))
            batch.clear()

    with db.transaction() as conn, conn.cursor() as cursor:
        cursor.execute(
            "DELETE FROM market_ticks WHERE instrument_id=%s AND ts >= %s AND ts < %s",
            (instrument, start, end),
        )
        with cursor.copy(
            "COPY market_ticks (instrument_id, ts, bid, ask, bid_volume, ask_volume, source) "
            "FROM STDIN"
        ) as copy:
            for ts, bid, ask, bid_volume, ask_volume in histdata.parse_ticks(payload):
                if first_ts is None:
                    first_ts = ts
                last_ts = ts
                batch.append(
                    f"{instrument}\t{ts.isoformat()}\t{bid}\t{ask}\t"
                    f"{bid_volume}\t{ask_volume}\t{SOURCE}\n"
                )
                rows += 1
                if len(batch) >= _COPY_BATCH:
                    flush(copy)
            flush(copy)
        cursor.execute(
            "INSERT INTO tick_imports "
            "(instrument_id, period, source, rows, first_ts, last_ts, imported_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (instrument_id, period) DO UPDATE SET "
            "source=EXCLUDED.source, rows=EXCLUDED.rows, first_ts=EXCLUDED.first_ts, "
            "last_ts=EXCLUDED.last_ts, imported_at=EXCLUDED.imported_at",
            (instrument, period, SOURCE, rows, first_ts, last_ts, stamp),
        )

    logger.info("imported %s ticks for %s %s", rows, instrument, period)
    return {
        "period": period,
        "skipped": False,
        "rows": rows,
        "first_ts": first_ts.isoformat() if first_ts else None,
        "last_ts": last_ts.isoformat() if last_ts else None,
    }


def _window(start: str | date | None, end: str | date | None) -> tuple[datetime, datetime]:
    start_dt = (
        datetime.combine(date.fromisoformat(start), datetime.min.time(), tzinfo=UTC)
        if isinstance(start, str) and start
        else datetime(1970, 1, 1, tzinfo=UTC)
    )
    end_dt = (
        datetime.combine(date.fromisoformat(end), datetime.max.time(), tzinfo=UTC)
        if isinstance(end, str) and end
        else datetime.now(UTC)
    )
    return start_dt, end_dt


def load_ticks(
    market: str,
    symbol: str,
    *,
    start: str = "",
    end: str = "",
    limit: int = 1_000,
) -> list[dict]:
    """Tick prints in ``[start, end]`` (inclusive dates), oldest first."""
    key = spec.get_market(market).key
    instrument = spec.instrument_id(key, spec.normalize_symbol(key, symbol))
    start_dt, end_dt = _window(start or None, end or None)
    capped = max(1, min(int(limit), MAX_READ_TICKS))
    return db.query(
        "SELECT ts, bid, ask, bid_volume, ask_volume, source FROM ("
        "  SELECT ts, bid, ask, bid_volume, ask_volume, source FROM market_ticks"
        "  WHERE instrument_id=%s AND ts >= %s AND ts <= %s ORDER BY ts LIMIT %s"
        ") AS bounded ORDER BY ts",
        (instrument, start_dt, end_dt, capped),
    )


def coverage(market: str, symbol: str) -> dict:
    """Imported months for one instrument, plus row totals."""
    key = spec.get_market(market).key
    instrument = spec.instrument_id(key, spec.normalize_symbol(key, symbol))
    months = db.query(
        "SELECT period, rows, first_ts, last_ts, imported_at FROM tick_imports "
        "WHERE instrument_id=%s ORDER BY period",
        (instrument,),
    )
    total = db.execute_one(
        "SELECT count(*) AS rows, min(ts) AS first_ts, max(ts) AS last_ts "
        "FROM market_ticks WHERE instrument_id=%s",
        (instrument,),
    ) or {}
    return {
        "instrument_id": instrument,
        "months": [dict(row) for row in months],
        "rows": int(total.get("rows") or 0),
        "first_ts": total.get("first_ts"),
        "last_ts": total.get("last_ts"),
    }


__all__ = [
    "MAX_READ_TICKS",
    "coverage",
    "import_month",
    "load_ticks",
    "month_bounds",
]
