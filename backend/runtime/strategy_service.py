"""Run a user-authored Python strategy through the existing backtest engine."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pandas as pd

from backend.backtest.engine import simulate
from backend.factors.engine.panel import load_panel
from backend.markets import spec as market_spec
from backend.runtime import sandbox
from backend.strategies import signals
from backend.strategies.spec import CostModel, StrategySpec

TRADING_FIELDS = {"close", "open", "volume", "amount", "is_limit_up"}


class StrategyRunError(ValueError):
    """Raised when a Python strategy cannot be replayed."""


def _declared_fields(script: dict[str, Any]) -> set[str]:
    declared: set[str] = set()
    for requirement in script.get("requires") or []:
        text = str(requirement)
        if text.startswith("panel:"):
            declared.add(text.split(":", 1)[1])
    return declared


def _json_number(value: Any) -> Any:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return value
    return number if number == number else None


def run_backtest(
    script: dict[str, Any],
    *,
    start: date | None = None,
    end: date | None = None,
    initial_cash: float = 1_000_000.0,
    params: dict[str, Any] | None = None,
    timeout: float = sandbox.DEFAULT_STRATEGY_TIMEOUT,
) -> dict[str, Any]:
    """Compute target weights in the sandbox, then replay them in the backtest engine."""
    meta = script.get("meta") or {}
    market = str(meta.get("market") or "cn_a")
    universe = str(meta.get("universe") or "stocks")
    rebalance = str(meta.get("rebalance") or "weekly")
    rules = market_spec.get_market(market)

    available = set(market_spec.available_fields(market))
    declared = _declared_fields(script)
    unknown = declared - available
    if unknown:
        raise StrategyRunError(f"fields {sorted(unknown)} are not available for {rules.label}")
    fields = (TRADING_FIELDS | declared) & available
    panel = load_panel(
        market,
        universe,
        "1d",
        start=start,
        end=end,
        fields=fields,
        lookback=250,
        forward=1,
    )
    dates = [stamp.strftime("%Y-%m-%d") for stamp in panel.index]
    symbols = list(panel.columns)
    panels = {
        name: panel.field(name).to_numpy(dtype=float) for name in fields if name in panel.fields
    }
    rebalance_ts = sorted(
        stamp
        for stamp in signals.rebalance_dates(panel.index, rebalance)
        if panel.analysis_start <= stamp <= panel.analysis_end
    )
    rebalance_dates = [stamp.strftime("%Y-%m-%d") for stamp in rebalance_ts]

    outcome = sandbox.run_strategy(
        source=script["source"],
        panels=panels,
        dates=dates,
        symbols=symbols,
        rebalance_dates=rebalance_dates,
        input_values=params,
        timeout=timeout,
    )

    weights = pd.DataFrame(0.0, index=pd.DatetimeIndex(rebalance_ts), columns=symbols)
    returned = outcome.get("weights") or {}
    for date_text, mapping in returned.items():
        stamp = pd.Timestamp(date_text)
        if stamp not in weights.index:
            continue
        for symbol, weight in mapping.items():
            if symbol in weights.columns:
                weights.loc[stamp, symbol] = float(weight)

    constraints = meta.get("constraints") or {}
    max_weight = float(constraints.get("max_weight") or 1.0)
    max_holdings = int(constraints.get("max_holdings") or 0)
    for stamp in weights.index:
        row = weights.loc[stamp]
        positive = row[row > 0].sort_values(ascending=False)
        if max_holdings > 0:
            positive = positive.head(max_holdings)
        if max_weight > 0:
            positive = positive.clip(upper=max_weight)
        weights.loc[stamp] = 0.0
        weights.loc[stamp, positive.index] = positive.to_numpy()

    spec = StrategySpec(
        name=script["name"],
        expression="",
        market=market,
        universe=universe,
        interval="1d",
        rebalance=rebalance,
        cost_model=CostModel(**rules.default_cost_model),
    )
    from backend.markets import rules as trading_rules

    simulation = simulate(
        spec,
        panel,
        weights,
        initial_cash=initial_cash,
        rules=trading_rules.resolve_many(spec.market, panel.columns),
    )

    equity = [
        {
            "date": stamp.strftime("%Y-%m-%d"),
            "equity": float(row["equity"]),
            "cash": float(row["cash"]),
            "position_value": float(row["position_value"]),
            "drawdown": float(row["drawdown"]),
            "benchmark": float(row["benchmark"]),
            "turnover": float(row["turnover"]),
            "holdings": int(row["holdings"]),
        }
        for stamp, row in simulation.equity.iterrows()
    ]
    metrics = {key: _json_number(value) for key, value in simulation.metrics.items()}
    return {
        "meta": outcome.get("meta") or meta,
        "market": market,
        "universe": universe,
        "rebalance": rebalance,
        "metrics": metrics,
        "equity": equity,
        "trades": simulation.trades[:1000],
        "weights": returned,
        "inputs": outcome.get("inputs") or {},
        "logs": (outcome.get("logs") or [])[:200],
    }


def latest_weights(
    script: dict[str, Any],
    *,
    end: date | None = None,
    params: dict[str, Any] | None = None,
    days: int = 400,
) -> pd.DataFrame:
    """Target weights from the latest rebalance on or before ``end`` (paper trading)."""
    meta = script.get("meta") or {}
    market = str(meta.get("market") or "cn_a")
    universe = str(meta.get("universe") or "stocks")
    rebalance = str(meta.get("rebalance") or "weekly")
    rules = market_spec.get_market(market)
    available = set(market_spec.available_fields(market))
    declared = _declared_fields(script)
    unknown = declared - available
    if unknown:
        raise StrategyRunError(f"fields {sorted(unknown)} are not available for {rules.label}")
    fields = (TRADING_FIELDS | declared) & available
    start = (end - timedelta(days=days)) if end else None
    panel = load_panel(
        market,
        universe,
        "1d",
        start=start,
        end=end,
        fields=fields,
        lookback=0,
        forward=0,
    )
    dates = [stamp.strftime("%Y-%m-%d") for stamp in panel.index]
    symbols = list(panel.columns)
    panels = {
        name: panel.field(name).to_numpy(dtype=float) for name in fields if name in panel.fields
    }
    rebalance_ts = sorted(
        stamp
        for stamp in signals.rebalance_dates(panel.index, rebalance)
        if panel.analysis_start <= stamp <= panel.analysis_end
    )
    if not rebalance_ts:
        raise StrategyRunError("no rebalance date in the window")
    outcome = sandbox.run_strategy(
        source=script["source"],
        panels=panels,
        dates=dates,
        symbols=symbols,
        rebalance_dates=[stamp.strftime("%Y-%m-%d") for stamp in rebalance_ts],
        input_values=params,
    )
    returned = outcome.get("weights") or {}
    if not returned:
        raise StrategyRunError("the strategy returned no weights")
    last_date = max(returned, key=lambda text: pd.Timestamp(text))
    mapping = {symbol: float(weight) for symbol, weight in returned[last_date].items()}
    constraints = meta.get("constraints") or {}
    max_weight = float(constraints.get("max_weight") or 1.0)
    max_holdings = int(constraints.get("max_holdings") or 0)
    ordered = sorted(
        ((symbol, weight) for symbol, weight in mapping.items() if weight > 0),
        key=lambda pair: pair[1],
        reverse=True,
    )
    if max_holdings > 0:
        ordered = ordered[:max_holdings]
    if max_weight > 0:
        ordered = [(symbol, min(weight, max_weight)) for symbol, weight in ordered]
    if not ordered:
        raise StrategyRunError("the strategy selected no names")
    return pd.DataFrame([dict(ordered)], index=[pd.Timestamp(last_date)])


__all__ = ["StrategyRunError", "latest_weights", "run_backtest"]
