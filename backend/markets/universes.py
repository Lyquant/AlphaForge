"""Universe resolution — a named basket inside one market.

``(market, universe)`` is the key; a universe never spans markets. Three kinds
exist:

- ``all`` — every instrument of the market that has bars in the window;
- ``symbols`` — a static list in ``market_universes.definition``;
- ``index`` / ``custom`` — dated membership in ``universe_membership``.

A-share keeps its historical semantics exactly (``all``/``stocks`` from
``stock_basic``, ``csi300`` from membership), so existing results do not move.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import date

import pandas as pd

from backend.core.db import Array, execute, query
from backend.core.market_db import market_query
from backend.markets import spec
from backend.markets.errors import UniverseError

logger = logging.getLogger(__name__)

_CACHE_TTL = 600.0
_CACHE_MAX = 128
_lock = threading.Lock()
_cache: dict[tuple, tuple[float, list[str]]] = {}


def list_universes(market: str) -> list[dict]:
    key = spec.get_market(market).key
    rows = query(
        "SELECT market, universe, display_name, kind, definition, source "
        "FROM market_universes WHERE market=%s ORDER BY universe",
        (key,),
    )
    known = {row["universe"] for row in rows}
    for name in spec.get_market(key).universes:
        if name not in known:
            rows.append(
                {
                    "market": key,
                    "universe": name,
                    "display_name": name.replace("_", " ").title(),
                    "kind": "all" if name in ("all", "stocks") else "static",
                    "definition": {},
                    "source": "",
                }
            )
    return rows


def register_universe(
    market: str,
    universe: str,
    *,
    display_name: str = "",
    kind: str = "symbols",
    definition: dict | None = None,
    source: str = "",
) -> None:
    key = spec.get_market(market).key
    if kind not in ("all", "index", "static", "symbols", "custom"):
        raise UniverseError(f"unknown universe kind '{kind}'")
    from psycopg.types.json import Jsonb

    execute(
        "INSERT INTO market_universes (market, universe, display_name, kind, definition, source) "
        "VALUES (%s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (market, universe) DO UPDATE SET display_name=EXCLUDED.display_name, "
        "kind=EXCLUDED.kind, definition=EXCLUDED.definition, source=EXCLUDED.source, "
        "updated_at=NOW()",
        (key, universe, display_name or universe, kind, Jsonb(definition or {}), source),
    )
    clear_cache()


def resolve(market: str, universe: str, interval: str, start: date, end: date) -> list[str]:
    """Return the symbols of ``universe`` that have bars in ``start..end``."""
    market_spec = spec.get_market(market)
    key = market_spec.key
    name = (universe or market_spec.default_universe).strip()

    cache_key = (key, name, interval, start.isoformat(), end.isoformat())
    now = time.time()
    with _lock:
        hit = _cache.get(cache_key)
        if hit and now - hit[0] < _CACHE_TTL:
            return list(hit[1])

    if key == "cn_a":
        symbols = _resolve_cn(name, start, end)
    else:
        symbols = _resolve_bars(key, name, interval, start, end)

    if not symbols:
        raise UniverseError(
            f"universe '{name}' is empty for {market_spec.label} {start}..{end}"
        )

    with _lock:
        _cache[cache_key] = (now, symbols)
        while len(_cache) > _CACHE_MAX:
            _cache.pop(next(iter(_cache)))
    return list(symbols)


def _resolve_cn(name: str, start: date, end: date) -> list[str]:
    """A-share universes, unchanged from the single-market implementation."""
    if name in ("all", "stocks"):
        rows = market_query(
            "SELECT b.ts_code AS symbol "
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
        return [r["symbol"] for r in rows]
    rows = query(
        "SELECT DISTINCT symbol FROM universe_membership "
        "WHERE market='cn_a' AND universe=%s AND in_date <= %s "
        "  AND (out_date IS NULL OR out_date >= %s) "
        "ORDER BY symbol",
        (name, end, start),
    )
    if not rows:
        raise UniverseError(
            f"universe '{name}' has no membership rows; run scripts/seed_market_membership.py"
        )
    return [r["symbol"] for r in rows]


def _resolve_bars(
    market: str, name: str, interval: str, start: date, end: date
) -> list[str]:
    row = query(
        "SELECT kind, definition FROM market_universes WHERE market=%s AND universe=%s",
        (market, name),
    )
    kind = row[0]["kind"] if row else ("all" if name == "all" else "static")
    definition = (row[0]["definition"] if row else {}) or {}

    if kind == "all":
        rows = query(
            "SELECT DISTINCT i.symbol FROM market_bars b "
            "JOIN market_instruments i ON i.instrument_id = b.instrument_id "
            "WHERE i.market=%s AND b.interval=%s AND i.tradable "
            "  AND b.ts >= %s::date AND b.ts < (%s::date + 1) "
            "ORDER BY i.symbol",
            (market, interval, start, end),
        )
        return [r["symbol"] for r in rows]

    if kind in ("symbols", "static") and definition.get("symbols"):
        wanted = [str(s) for s in definition["symbols"]]
        rows = query(
            "SELECT i.symbol FROM market_instruments i "
            "WHERE i.market=%s AND i.symbol = ANY(%s) ORDER BY i.symbol",
            (market, Array(wanted)),
        )
        return [r["symbol"] for r in rows]

    rows = query(
        "SELECT DISTINCT symbol FROM universe_membership "
        "WHERE market=%s AND universe=%s AND in_date <= %s "
        "  AND (out_date IS NULL OR out_date >= %s) "
        "ORDER BY symbol",
        (market, name, end, start),
    )
    return [r["symbol"] for r in rows]


def point_in_time_mask(market: str, universe: str, index, symbols) -> pd.DataFrame | None:
    """Per-date membership for an index/custom universe.

    Resolving a universe returns every symbol that belonged to it at some point
    in the window; that union would let a name added mid-window be selected
    before it joined (survivorship/look-ahead). This mask restores the
    point-in-time constraint. Static and ``all`` universes need no mask.
    """
    key = spec.get_market(market).key
    name = (universe or spec.get_market(key).default_universe).strip()
    if name == "all":
        return None
    rows = query(
        "SELECT kind FROM market_universes WHERE market=%s AND universe=%s", (key, name)
    )
    if not rows:
        return None
    if str(rows[0].get("kind") or "") in ("all", "static", "symbols"):
        return None
    members = query(
        "SELECT symbol, in_date, out_date FROM universe_membership "
        "WHERE market=%s AND universe=%s",
        (key, name),
    )
    if not members:
        return None
    frame = pd.DataFrame(False, index=pd.DatetimeIndex(index), columns=list(symbols))
    dates = frame.index.normalize()
    for row in members:
        symbol = str(row["symbol"])
        if symbol not in frame.columns:
            continue
        mask = dates >= pd.Timestamp(row["in_date"]).normalize()
        if row.get("out_date") is not None:
            mask &= dates <= pd.Timestamp(row["out_date"]).normalize()
        frame.loc[mask, symbol] = True
    return frame


def is_valid(market: str, universe: str) -> bool:
    try:
        key = spec.get_market(market).key
    except spec.MarketError:
        return False
    names = {row["universe"] for row in list_universes(key)}
    names.update(spec.get_market(key).universes)
    return (universe or "") in names


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def membership(market: str, universe: str, start: date, end: date) -> list[dict]:
    """Dated membership rows, for auditing what a universe held."""
    return query(
        "SELECT market, universe, symbol, in_date, out_date, source FROM universe_membership "
        "WHERE market=%s AND universe=%s AND in_date <= %s "
        "  AND (out_date IS NULL OR out_date >= %s) ORDER BY symbol",
        (spec.get_market(market).key, universe, end, start),
    )


def replace_membership(
    market: str, universe: str, rows: list[tuple[str, date]], source: str = ""
) -> int:
    """Replace a universe's membership with (symbol, in_date) pairs."""
    from backend.core.db import execute_values

    key = spec.get_market(market).key
    register_universe(key, universe, kind="index", source=source)
    execute(
        "DELETE FROM universe_membership WHERE market=%s AND universe=%s", (key, universe)
    )
    payload = [(key, universe, symbol, in_date, None, source) for symbol, in_date in rows]
    if payload:
        execute_values(
            None,
            "INSERT INTO universe_membership (market, universe, symbol, in_date, out_date, source) "
            "VALUES %s ON CONFLICT DO NOTHING",
            payload,
        )
    clear_cache()
    return len(payload)


__all__ = [
    "clear_cache",
    "is_valid",
    "list_universes",
    "membership",
    "point_in_time_mask",
    "register_universe",
    "replace_membership",
    "resolve",
]
