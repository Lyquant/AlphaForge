"""Instrument registry — the (market, symbol) identity used everywhere."""

from __future__ import annotations

import logging

from psycopg.types.json import Jsonb

from backend.core.db import execute
from backend.markets import spec

logger = logging.getLogger(__name__)


def upsert_instruments(rows: list[dict]) -> int:
    """Insert or refresh instruments.

    Each row needs ``market`` and ``symbol``; ``name``, ``exchange_id``,
    ``market_type``, ``currency``, ``tradable``, ``source`` and ``meta`` are
    optional. The instrument id is derived, never supplied.
    """
    if not rows:
        return 0
    payload = []
    for row in rows:
        market = spec.get_market(row["market"]).key
        symbol = spec.normalize_symbol(market, row["symbol"])
        payload.append(
            (
                spec.instrument_id(market, symbol),
                market,
                symbol,
                str(row.get("name") or ""),
                str(row.get("exchange_id") or ""),
                str(row.get("market_type") or "spot"),
                str(row.get("currency") or ""),
                bool(row.get("tradable", True)),
                str(row.get("source") or ""),
                Jsonb(row.get("meta") or {}),
            )
        )
    from backend.core.db import execute_values

    execute_values(
        None,
        "INSERT INTO market_instruments (instrument_id, market, symbol, name, exchange_id, "
        "market_type, currency, tradable, source, meta) VALUES %s "
        "ON CONFLICT (instrument_id) DO UPDATE SET name=EXCLUDED.name, "
        "exchange_id=EXCLUDED.exchange_id, market_type=EXCLUDED.market_type, "
        "currency=EXCLUDED.currency, tradable=EXCLUDED.tradable, "
        "source=EXCLUDED.source, meta=EXCLUDED.meta, updated_at=NOW()",
        payload,
    )
    return len(payload)


def get_instrument(market: str, symbol: str) -> dict | None:
    from backend.core.db import execute_one

    return execute_one(
        "SELECT * FROM market_instruments WHERE instrument_id=%s",
        (spec.instrument_id(market, symbol),),
    )


def search(market: str, text: str = "", limit: int = 50) -> list[dict]:
    """Search one market's instruments by code or name."""
    from backend.core.db import query as db_query

    key = spec.get_market(market).key
    like = f"%{(text or '').strip()}%"
    rows = db_query(
        "SELECT instrument_id, market, symbol, name, exchange_id, market_type, currency "
        "FROM market_instruments WHERE market=%s AND (%s = '%%' OR symbol ILIKE %s OR name ILIKE %s) "
        "ORDER BY symbol LIMIT %s",
        (key, (text or "").strip(), like, like, int(limit)),
    )
    return rows


def count_by_market() -> dict[str, int]:
    from backend.core.db import query as db_query

    rows = db_query("SELECT market, count(*) AS n FROM market_instruments GROUP BY market")
    return {row["market"]: int(row["n"]) for row in rows}


def delete_instrument(market: str, symbol: str) -> bool:
    return (
        execute(
            "DELETE FROM market_instruments WHERE instrument_id=%s",
            (spec.instrument_id(market, symbol),),
        )
        > 0
    )


__all__ = [
    "count_by_market",
    "delete_instrument",
    "get_instrument",
    "search",
    "upsert_instruments",
]
