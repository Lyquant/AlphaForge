"""Strategy registry: persistence, and the shared signal computation."""

from __future__ import annotations

import logging
import uuid
from dataclasses import asdict, dataclass

import pandas as pd

from backend.core.db import execute, execute_one, query
from backend.factors.engine.ast import fields, lookback
from backend.factors.engine.errors import ExpressionError
from backend.factors.engine.evaluator import evaluate_frame
from backend.factors.engine.panel import Panel, load_panel
from backend.factors.engine.parser import compile_expression
from backend.strategies import signals
from backend.strategies.spec import StrategyError, StrategySpec

logger = logging.getLogger(__name__)

TRADING_FIELDS = {"close", "open", "volume", "amount", "is_limit_up"}


@dataclass
class SignalResult:
    """The panel, the raw signal values and the target weights."""

    panel: Panel
    values: pd.DataFrame
    weights: pd.DataFrame


def row_to_spec(row: dict) -> StrategySpec:
    return StrategySpec.from_dict(
        {
            "name": row["strategy_name"],
            "description": row["description"],
            "market": row["market"],
            "universe": row.get("universe") or "stocks",
            "interval": row.get("interval") or "1d",
            "expression": row["expression"],
            "factor_name": row["factor_name"],
            "direction": row["direction"],
            "rebalance": row["rebalance"],
            "selection": row.get("selection") or {},
            "weighting": row["weighting"],
            "constraints": row.get("constraints") or {},
            "cost_model": row.get("cost_model") or {},
        }
    )


def list_strategies(status: str = "") -> list[dict]:
    if status:
        return query(
            "SELECT * FROM strategies WHERE status=%s ORDER BY created_at DESC", (status,)
        )
    return query("SELECT * FROM strategies ORDER BY created_at DESC")


def get_strategy(strategy_id: str) -> dict | None:
    return execute_one("SELECT * FROM strategies WHERE strategy_id=%s", (strategy_id,))


def get_strategy_by_name(name: str) -> dict | None:
    return execute_one("SELECT * FROM strategies WHERE strategy_name=%s", (name,))


def create_strategy(spec: StrategySpec) -> dict:
    spec.validate()
    if get_strategy_by_name(spec.name):
        raise StrategyError(f"a strategy named '{spec.name}' already exists")
    strategy_id = f"st-{uuid.uuid4().hex[:10]}"
    execute(
        "INSERT INTO strategies (strategy_id, strategy_name, description, market, universe, "
        "interval, expression, factor_name, direction, rebalance, selection, weighting, "
        "constraints, cost_model, status) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'active')",
        (
            strategy_id,
            spec.name,
            spec.description,
            spec.market,
            spec.universe,
            spec.interval,
            spec.expression,
            spec.factor_name,
            spec.direction,
            spec.rebalance,
            _jsonb(asdict(spec.selection)),
            spec.weighting,
            _jsonb(asdict(spec.constraints)),
            _jsonb(asdict(spec.cost_model)),
        ),
    )
    return get_strategy(strategy_id) or {}


def update_strategy(strategy_id: str, spec: StrategySpec) -> dict | None:
    spec.validate()
    existing = get_strategy(strategy_id)
    if not existing:
        return None
    clash = get_strategy_by_name(spec.name)
    if clash and clash["strategy_id"] != strategy_id:
        raise StrategyError(f"a strategy named '{spec.name}' already exists")
    execute(
        "UPDATE strategies SET strategy_name=%s, description=%s, market=%s, universe=%s, "
        "interval=%s, expression=%s, factor_name=%s, direction=%s, rebalance=%s, selection=%s, "
        "weighting=%s, constraints=%s, cost_model=%s, updated_at=NOW() WHERE strategy_id=%s",
        (
            spec.name,
            spec.description,
            spec.market,
            spec.universe,
            spec.interval,
            spec.expression,
            spec.factor_name,
            spec.direction,
            spec.rebalance,
            _jsonb(asdict(spec.selection)),
            spec.weighting,
            _jsonb(asdict(spec.constraints)),
            _jsonb(asdict(spec.cost_model)),
            strategy_id,
        ),
    )
    return get_strategy(strategy_id)


def delete_strategy(strategy_id: str) -> bool:
    return (
        execute("DELETE FROM strategies WHERE strategy_id=%s", (strategy_id,)) > 0
    )


def load_spec(strategy_id: str) -> StrategySpec:
    row = get_strategy(strategy_id)
    if not row:
        raise StrategyError(f"unknown strategy '{strategy_id}'")
    return row_to_spec(row)


def _jsonb(value: dict):
    from psycopg.types.json import Jsonb

    return Jsonb(value)


def compute_signal(
    spec: StrategySpec,
    *,
    start=None,
    end=None,
    fields_needed: set[str] | list[str] | None = None,
) -> SignalResult:
    """Evaluate the strategy expression and build the target weights."""
    try:
        ast = compile_expression(spec.expression)
    except ExpressionError as exc:
        raise StrategyError(f"invalid expression: {exc}") from exc

    from backend.markets import spec as market_spec

    available = set(market_spec.available_fields(spec.market))
    wanted = (set(fields_needed or TRADING_FIELDS) | set(fields(ast))) & available
    wanted.add("close")
    panel = load_panel(
        spec.market,
        spec.universe,
        spec.interval,
        start=start,
        end=end,
        fields=wanted,
        lookback=max(lookback(ast), 20),
        forward=0,
    )
    values = evaluate_frame(ast, panel)
    liquidity = None
    if spec.constraints.min_amount > 0 and "amount" in panel.fields:
        liquidity = signals.liquidity_filter(panel.field("amount"))
    limit_up = panel.field("is_limit_up") if "is_limit_up" in panel.fields else None
    volatility = None
    if spec.weighting == "inverse_vol":
        volatility = signals.inverse_volatility(panel.close())
    weights = signals.target_weights(
        spec,
        values,
        liquidity=liquidity,
        limit_up=limit_up,
        volatility=volatility,
    )
    return SignalResult(panel=panel, values=values, weights=weights)


__all__ = [
    "SignalResult",
    "TRADING_FIELDS",
    "compute_signal",
    "create_strategy",
    "delete_strategy",
    "get_strategy",
    "get_strategy_by_name",
    "list_strategies",
    "load_spec",
    "row_to_spec",
    "update_strategy",
]
