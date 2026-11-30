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
                row.get("delist_date"),
                str(row.get("source") or ""),
                Jsonb(row.get("meta") or {}),
            )
        )
    from backend.core.db import execute_values

    execute_values(
        None,
        "INSERT INTO market_instruments (instrument_id, market, symbol, name, exchange_id, "
        "market_type, currency, tradable, delist_date, source, meta) VALUES %s "
        "ON CONFLICT (instrument_id) DO UPDATE SET name=EXCLUDED.name, "
        "exchange_id=EXCLUDED.exchange_id, market_type=EXCLUDED.market_type, "
        "currency=EXCLUDED.currency, tradable=EXCLUDED.tradable, "
        "delist_date=COALESCE(EXCLUDED.delist_date, market_instruments.delist_date), "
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


# Names traders type that do not appear in the venue's own instrument label.
# Stored futures names are mostly Chinese ("COMEX黄金") and FX symbols are bare
# codes, so "gold" or "silver" would otherwise return nothing.
SEARCH_ALIASES: dict[str, dict[str, str]] = {
    "futures": {
        "gold": "GC",
        "xau": "GC",
        "xauusd": "GC",
        "silver": "SI",
        "xag": "SI",
        "copper": "HG",
        "crude": "CL",
        "oil": "CL",
        "wti": "CL",
        "platinum": "PL",
        "palladium": "PA",
        "natgas": "NG",
    },
    "forex": {
        "gold": "XAUUSD",
        "xau": "XAUUSD",
        "xauusd": "XAUUSD",
        "silver": "XAGUSD",
        "xag": "XAGUSD",
        "xagusd": "XAGUSD",
        "rmb": "CNH",
        "cny": "CNH",
        "人民币": "USDCNH",
    },
}

# Spot metals are not in Eastmoney's FX list (m:119): they sit in its metals
# venue (m:122) as XAU/XAG crosses. Register them under forex so ``XAUUSD`` is
# searchable and its bars read the stored secid instead of 119.XAUUSD.
SPOT_METALS: tuple[dict, ...] = (
    {
        "market": "forex",
        "symbol": "XAUUSD",
        "name": "黄金/美元",
        "exchange_id": "FX",
        "market_type": "spot",
        "currency": "USD",
        "source": "eastmoney",
        "meta": {"eastmoney_secid": "122.XAU"},
    },
    {
        "market": "forex",
        "symbol": "XAGUSD",
        "name": "白银/美元",
        "exchange_id": "FX",
        "market_type": "spot",
        "currency": "USD",
        "source": "eastmoney",
        "meta": {"eastmoney_secid": "122.XAG"},
    },
)

# Offshore renminbi crosses live in a third venue (m:133), not in m:119.
CNH_PAIRS: tuple[tuple[str, str], ...] = (
    ("USDCNH", "美元兑离岸人民币"),
    ("CNHUSD", "离岸人民币兑美元"),
    ("EURCNH", "欧元兑离岸人民币"),
    ("CNHEUR", "离岸人民币兑欧元"),
    ("GBPCNH", "英镑兑离岸人民币"),
    ("CNHGBP", "离岸人民币兑英镑"),
    ("JPYCNH", "100日元兑离岸人民币"),
    ("CNHJPY", "离岸人民币兑日元"),
    ("AUDCNH", "澳元兑离岸人民币"),
    ("CNHAUD", "离岸人民币兑澳元"),
    ("NZDCNH", "新西兰元兑离岸人民币"),
    ("CNHNZD", "离岸人民币兑新西兰元"),
    ("CADCNH", "加元兑离岸人民币"),
    ("CNHCAD", "离岸人民币兑加元"),
    ("CHFCNH", "瑞士法郎兑离岸人民币"),
    ("CNHCHF", "离岸人民币兑瑞士法郎"),
    ("HKDCNH", "港币兑离岸人民币"),
    ("CNHHKD", "离岸人民币兑港币"),
    ("SGDCNH", "新加坡元兑离岸人民币"),
    ("CNHSGD", "离岸人民币兑新加坡元"),
)

EXTRA_FOREX: tuple[dict, ...] = SPOT_METALS + tuple(
    {
        "market": "forex",
        "symbol": symbol,
        "name": name,
        "exchange_id": "FX",
        "market_type": "spot",
        "currency": "USD",
        "source": "eastmoney",
        "meta": {"eastmoney_secid": f"133.{symbol}"},
    }
    for symbol, name in CNH_PAIRS
)


def seed_forex_extras() -> int:
    """Register the FX venues' instruments the m:119 list does not carry."""
    rows = [
        dict(row) for row in EXTRA_FOREX if get_instrument(row["market"], row["symbol"]) is None
    ]
    if rows:
        upsert_instruments(rows)
    return len(rows)


def search(market: str, text: str = "", limit: int = 50) -> list[dict]:
    """Search one market's instruments by code or name."""
    from backend.core.db import query as db_query

    key = spec.get_market(market).key
    term = (text or "").strip()
    like = f"%{term}%"
    prefix = f"{term}%"
    alias = SEARCH_ALIASES.get(key, {}).get(term.lower())
    alias_pattern = f"{alias}%" if alias else ""
    rows = db_query(
        "SELECT instrument_id, market, symbol, name, exchange_id, market_type, currency "
        "FROM market_instruments WHERE market=%s AND "
        "(%s = '%%' OR symbol ILIKE %s OR name ILIKE %s "
        "OR (%s::text IS NOT NULL AND symbol ILIKE %s)) "
        "ORDER BY CASE "
        "WHEN (%s::text IS NOT NULL AND symbol ILIKE %s) THEN 0 "
        "WHEN upper(symbol) = upper(%s) THEN 1 "
        "WHEN symbol ILIKE %s THEN 2 ELSE 3 END, symbol "
        "LIMIT %s",
        (
            key,
            term,
            like,
            like,
            alias,
            alias_pattern,
            alias,
            alias_pattern,
            term,
            prefix,
            int(limit),
        ),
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
    "CNH_PAIRS",
    "EXTRA_FOREX",
    "SPOT_METALS",
    "count_by_market",
    "delete_instrument",
    "get_instrument",
    "search",
    "seed_forex_extras",
    "upsert_instruments",
]
