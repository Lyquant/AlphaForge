"""Per-instrument trading rules, resolved once and shared by both engines.

`MarketSpec` only knows a market's defaults. Real venues differ by instrument:
HK board lots, A-share board limits, futures contract multipliers and margin,
per-symbol tick sizes. `instrument_rules` is a sparse override table keyed by
``(market, symbol)`` (``symbol = '*'`` is a market-wide row); a missing field
inherits the market default, so an unchanged system behaves exactly as before.

The backtest runner resolves a `RuleSet` once and injects it into
``simulate()``, which keeps the engine free of database access.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from backend.core import db
from backend.core.db import Array
from backend.markets import spec as market_spec

_CACHE_TTL = 60.0
_cache_lock = threading.Lock()
_cache: dict[tuple[str, str], tuple[float, TradingRules]] = {}

_FIELDS = (
    "lot_size",
    "tick_size",
    "price_limit_pct",
    "multiplier",
    "margin_rate",
    "maintenance_margin_rate",
    "t_plus_one",
    "shortable",
    "tradable",
)

_CN_GROWTH_BOARDS = ("300", "301", "688", "689")
_CN_BEIJING_BOARDS = ("4", "8")

# Hong Kong's tick table is price-banded; a single tick_size would be wrong.
_HK_TICK_BANDS = (
    (0.25, 0.001),
    (0.5, 0.005),
    (10.0, 0.01),
    (20.0, 0.02),
    (100.0, 0.05),
    (200.0, 0.1),
    (500.0, 0.2),
    (1000.0, 0.5),
    (2000.0, 1.0),
    (5000.0, 2.0),
    (float("inf"), 5.0),
)


def _float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _default_price_limit(market: str, symbol: str) -> float | None:
    ms = market_spec.get_market(market)
    if not ms.price_limits:
        return None
    if ms.key == "cn_a":
        code = str(symbol).split(".")[0]
        if code.startswith(_CN_GROWTH_BOARDS):
            return 0.20
        if code.startswith(_CN_BEIJING_BOARDS):
            return 0.30
        return 0.10
    return None


def _apply_row(base: TradingRules, row: Mapping[str, Any], symbol: str) -> TradingRules:
    values: dict[str, Any] = {}
    for field in _FIELDS:
        value = row.get(field)
        if value is None:
            continue
        if field in ("t_plus_one", "shortable", "tradable"):
            values[field] = bool(value)
        else:
            number = _float(value)
            if number is None:
                continue
            if field == "price_limit_pct":
                values[field] = None if number <= 0 else number
            else:
                values[field] = number
    lot = values.get("lot_size", base.lot_size)
    values["fractional"] = bool(base.fractional or lot < 1)
    values["source"] = "instrument"
    values["symbol"] = symbol
    return replace(base, **values)


@dataclass(frozen=True)
class TradingRules:
    """Everything execution needs to know about one instrument."""

    market: str
    symbol: str
    lot_size: float = 1.0
    fractional: bool = False
    tick_size: float | None = None
    price_limit_pct: float | None = None
    t_plus_one: bool = False
    multiplier: float = 1.0
    margin_rate: float = 0.0
    maintenance_margin_rate: float = 0.0
    shortable: bool = False
    tradable: bool = True
    source: str = "market"

    def __post_init__(self) -> None:
        rate = float(self.margin_rate or 0.0)
        if rate > 0 and not self.maintenance_margin_rate:
            object.__setattr__(self, "maintenance_margin_rate", round(rate * 0.8, 10))

    @property
    def is_margin(self) -> bool:
        return self.margin_rate > 0

    def round_qty(self, raw: float) -> float:
        if self.fractional:
            return round(float(raw), 6)
        lot = max(float(self.lot_size), 1e-9)
        return int(float(raw) / lot) * lot

    def floor_qty(self, raw: float) -> float:
        if self.fractional:
            return math.floor(float(raw) * 1_000_000) / 1_000_000
        lot = max(float(self.lot_size), 1e-9)
        return int(float(raw) / lot) * lot

    def round_adjusted_qty(self, quantity: float, factor: float = 1.0) -> float:
        """Round an adjusted-share quantity to whole raw lots.

        The backtest holds adjusted shares (price = raw × factor), but the
        venue's lot applies to raw shares. Converting first keeps the order a
        valid real-world size.
        """
        scale = float(factor) if factor and factor > 0 else 1.0
        return self.round_qty(float(quantity) * scale) / scale

    def floor_adjusted_qty(self, quantity: float, factor: float = 1.0) -> float:
        scale = float(factor) if factor and factor > 0 else 1.0
        return self.floor_qty(float(quantity) * scale) / scale

    def tick_for(self, raw_price: float) -> float | None:
        """Tick in raw price space; Hong Kong uses price-banded ticks."""
        if self.tick_size and self.tick_size > 0:
            return float(self.tick_size)
        if self.market == "hk":
            price = abs(float(raw_price))
            for upper, tick in _HK_TICK_BANDS:
                if price < upper:
                    return tick
        return None

    def round_price(self, price: float, factor: float = 1.0) -> float:
        """Round an adjusted price to the instrument's tick, in raw space."""
        scale = float(factor) if factor and factor > 0 else 1.0
        raw = float(price) / scale
        tick = self.tick_for(raw)
        if not tick:
            return float(price)
        return round(raw / tick) * tick * scale

    def limit_prices(
        self, pre_close: float, factor: float = 1.0
    ) -> tuple[float | None, float | None]:
        """Derived up/down limit prices in panel (adjusted) units."""
        pct = self.price_limit_pct
        if not pct or pct <= 0:
            return None, None
        scale = float(factor) if factor and factor > 0 else 1.0
        raw_pre = float(pre_close) / scale
        tick = self.tick_for(raw_pre) or 1e-6
        up = round(raw_pre * (1.0 + pct) / tick) * tick
        down = round(raw_pre * (1.0 - pct) / tick) * tick
        return up * scale, down * scale

    def as_dict(self) -> dict:
        return {
            "market": self.market,
            "symbol": self.symbol,
            "lot_size": self.lot_size,
            "fractional": self.fractional,
            "tick_size": self.tick_size,
            "price_limit_pct": self.price_limit_pct,
            "t_plus_one": self.t_plus_one,
            "multiplier": self.multiplier,
            "margin_rate": self.margin_rate,
            "maintenance_margin_rate": self.maintenance_margin_rate,
            "shortable": self.shortable,
            "tradable": self.tradable,
            "source": self.source,
        }


@dataclass(frozen=True)
class RuleSet:
    market: str
    defaults: TradingRules
    overrides: Mapping[str, TradingRules]

    def for_symbol(self, symbol: str) -> TradingRules:
        found = self.overrides.get(str(symbol))
        if found is not None:
            return found
        return replace(self.defaults, symbol=str(symbol))


def market_defaults(market: str, symbol: str = "*") -> TradingRules:
    ms = market_spec.get_market(market)
    lot = float(ms.lot_size)
    return TradingRules(
        market=ms.key,
        symbol=str(symbol),
        lot_size=lot,
        fractional=bool(ms.fractional or lot < 1),
        tick_size=ms.tick_size,
        price_limit_pct=_default_price_limit(ms.key, symbol),
        t_plus_one=bool(ms.t_plus_one),
        multiplier=1.0,
        margin_rate=0.0,
        maintenance_margin_rate=0.0,
        shortable=False,
        tradable=True,
        source="market",
    )


def pure_ruleset(market: str, symbols: Sequence[str] = ()) -> RuleSet:
    """Market defaults only — no database, for tests and pure callers."""
    key = market_spec.get_market(market).key
    return RuleSet(
        market=key,
        defaults=market_defaults(key),
        overrides={str(symbol): market_defaults(key, str(symbol)) for symbol in symbols},
    )


def _query(sql: str, params: tuple) -> list[dict]:
    try:
        return db.query(sql, params)
    except Exception:  # noqa: BLE001 - the table may not exist before migrate
        return []


def _rules_rows(market: str, symbols: Sequence[str] | None) -> dict[str, dict]:
    if symbols:
        rows = _query(
            "SELECT * FROM instrument_rules WHERE market=%s AND symbol = ANY(%s)",
            (market, Array(["*", *[str(s) for s in symbols]])),
        )
    else:
        rows = _query("SELECT * FROM instrument_rules WHERE market=%s", (market,))
    return {str(row["symbol"]): row for row in rows}


def _tradable_rows(market: str, symbols: Sequence[str] | None) -> dict[str, bool]:
    if not symbols:
        return {}
    rows = _query(
        "SELECT symbol, tradable FROM market_instruments WHERE market=%s AND symbol = ANY(%s)",
        (market, Array([str(s) for s in symbols])),
    )
    return {str(row["symbol"]): bool(row["tradable"]) for row in rows}


def _apply_tradable(base: TradingRules, rows: Mapping[str, bool], symbol: str) -> TradingRules:
    if symbol in rows:
        return replace(base, tradable=rows[symbol])
    return base


def resolve_many(market: str, symbols: Sequence[str] = ()) -> RuleSet:
    key = market_spec.get_market(market).key
    wanted = [str(symbol) for symbol in symbols]
    rules_rows = _rules_rows(key, wanted)
    tradable_rows = _tradable_rows(key, wanted)
    market_row = rules_rows.get("*")

    def build(symbol: str) -> TradingRules:
        base = _apply_tradable(market_defaults(key, symbol), tradable_rows, symbol)
        if market_row:
            base = _apply_row(base, market_row, symbol)
        row = rules_rows.get(symbol)
        if row and symbol != "*":
            base = _apply_row(base, row, symbol)
        return base

    defaults = build("*")
    overrides = {symbol: build(symbol) for symbol in wanted}
    return RuleSet(market=key, defaults=defaults, overrides=overrides)


def resolve(market: str, symbol: str) -> TradingRules:
    key = market_spec.get_market(market).key
    symbol = str(symbol)
    now = time.time()
    with _cache_lock:
        hit = _cache.get((key, symbol))
        if hit and now - hit[0] < _CACHE_TTL:
            return hit[1]
    rules = resolve_many(key, [symbol]).for_symbol(symbol)
    with _cache_lock:
        _cache[(key, symbol)] = (now, rules)
        while len(_cache) > 4096:
            _cache.pop(next(iter(_cache)))
    return rules


def clear_cache(market: str | None = None) -> None:
    with _cache_lock:
        if market is None:
            _cache.clear()
            return
        key = market_spec.get_market(market).key
        for item in [item for item in _cache if item[0] == key]:
            _cache.pop(item, None)


def _clean_values(values: Mapping[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for field in _FIELDS:
        value = values.get(field)
        if field in ("t_plus_one", "shortable", "tradable"):
            cleaned[field] = None if value is None else bool(value)
            continue
        number = _float(value)
        if number is None:
            cleaned[field] = None
            continue
        if field == "lot_size" and number <= 0:
            raise ValueError("lot_size must be positive")
        if field == "tick_size" and number <= 0:
            raise ValueError("tick_size must be positive")
        if field == "price_limit_pct" and (number < 0 or number >= 1):
            raise ValueError("price_limit_pct must be within [0, 1)")
        if field == "multiplier" and number <= 0:
            raise ValueError("multiplier must be positive")
        if field in ("margin_rate", "maintenance_margin_rate") and (number < 0 or number > 1):
            raise ValueError(f"{field} must be within [0, 1]")
        cleaned[field] = number
    return cleaned


# Exchange-level facts for the continuous contracts the data module ingests.
# Margin is a conservative default the operator can override per symbol.
DEFAULT_RULES = (
    ("futures", "GC00Y", {"tick_size": 0.1, "multiplier": 100, "margin_rate": 0.10}),
    ("futures", "SI00Y", {"tick_size": 0.005, "multiplier": 5000, "margin_rate": 0.12}),
    ("futures", "CL00Y", {"tick_size": 0.01, "multiplier": 1000, "margin_rate": 0.12}),
    ("futures", "NG00Y", {"tick_size": 0.001, "multiplier": 10000, "margin_rate": 0.15}),
    ("futures", "HG00Y", {"tick_size": 0.0005, "multiplier": 25000, "margin_rate": 0.12}),
)


def seed_defaults() -> int:
    """Insert known contract rules once; an operator override is never replaced."""
    written = 0
    for market, symbol, values in DEFAULT_RULES:
        try:
            existing = db.query(
                "SELECT 1 FROM instrument_rules WHERE market=%s AND symbol=%s",
                (market, symbol),
            )
        except Exception:  # noqa: BLE001 - table may not exist before migrate
            return written
        if existing:
            continue
        try:
            upsert_rules(market, symbol, values)
            written += 1
        except ValueError:
            continue
    return written


def list_rules(market: str, q: str = "", limit: int = 100, offset: int = 0) -> dict:
    """Stored overrides for one market, newest market-wide row first."""
    key = market_spec.get_market(market).key
    clauses = ["market=%s"]
    params: list[Any] = [key]
    text = str(q or "").strip()
    if text:
        clauses.append("symbol ILIKE %s")
        params.append(f"%{text}%")
    where = " AND ".join(clauses)
    rows = db.query(
        f"SELECT * FROM instrument_rules WHERE {where} "
        "ORDER BY (symbol = '*') DESC, symbol LIMIT %s OFFSET %s",
        (*params, max(1, min(500, int(limit))), max(0, int(offset))),
    )
    total = db.query(f"SELECT count(*) AS n FROM instrument_rules WHERE {where}", tuple(params))
    return {
        "market": key,
        "rows": rows,
        "total": int(total[0]["n"]) if total else 0,
        "defaults": market_defaults(key).as_dict(),
    }


def delete_rules(market: str, symbol: str) -> bool:
    key = market_spec.get_market(market).key
    symbol = str(symbol or "").strip()
    if not symbol:
        raise ValueError("symbol is required")
    if symbol != "*":
        symbol = market_spec.normalize_symbol(key, symbol)
    deleted = db.execute(
        "DELETE FROM instrument_rules WHERE market=%s AND symbol=%s", (key, symbol)
    )
    clear_cache(key)
    return bool(deleted)


def upsert_rules(market: str, symbol: str, values: Mapping[str, Any]) -> TradingRules:
    key = market_spec.get_market(market).key
    symbol = str(symbol or "").strip()
    if not symbol:
        raise ValueError("symbol is required")
    if symbol != "*":
        symbol = market_spec.normalize_symbol(key, symbol)
    payload = _clean_values(values)

    def value(field: str) -> Any:
        if field in ("t_plus_one", "shortable", "tradable"):
            return payload.get(field)
        number = payload.get(field)
        return None if number is None else float(number)

    db.execute(
        """
        INSERT INTO instrument_rules
            (market, symbol, lot_size, tick_size, price_limit_pct, multiplier,
             margin_rate, maintenance_margin_rate, t_plus_one, shortable, tradable)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (market, symbol) DO UPDATE SET
            lot_size = EXCLUDED.lot_size,
            tick_size = EXCLUDED.tick_size,
            price_limit_pct = EXCLUDED.price_limit_pct,
            multiplier = EXCLUDED.multiplier,
            margin_rate = EXCLUDED.margin_rate,
            maintenance_margin_rate = EXCLUDED.maintenance_margin_rate,
            t_plus_one = EXCLUDED.t_plus_one,
            shortable = EXCLUDED.shortable,
            tradable = EXCLUDED.tradable,
            updated_at = NOW()
        """,
        (
            key,
            symbol,
            value("lot_size"),
            value("tick_size"),
            value("price_limit_pct"),
            value("multiplier"),
            value("margin_rate"),
            value("maintenance_margin_rate"),
            payload.get("t_plus_one"),
            payload.get("shortable"),
            payload.get("tradable"),
        ),
    )
    clear_cache(key)
    return resolve(key, symbol)


__all__ = [
    "RuleSet",
    "TradingRules",
    "clear_cache",
    "delete_rules",
    "list_rules",
    "market_defaults",
    "pure_ruleset",
    "resolve",
    "resolve_many",
    "seed_defaults",
    "upsert_rules",
]
