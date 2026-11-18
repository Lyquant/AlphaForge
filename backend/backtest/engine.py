"""Daily backtest simulation.

The portfolio is re-formed on the strategy's rebalance dates: the signal is
read at the close of the rebalance day and the orders are executed at the open
of the next trading day. A-share realities are enforced while executing:
lots of 100, T+1 (positions bought today are not sold today), ±10% price
limits, suspensions, commission, stamp duty and slippage.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from backend.backtest.metrics import compute_metrics, drawdown_series
from backend.factors.engine.panel import Panel
from backend.markets import spec as market_spec
from backend.strategies import signals
from backend.strategies.spec import StrategySpec

logger = logging.getLogger(__name__)


@dataclass
class BacktestResult:
    """The outcome of one simulation."""

    equity: pd.DataFrame
    trades: list[dict] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)


def _field(panel: Panel, name: str) -> pd.DataFrame | None:
    return panel.fields.get(name)


def _finite(value) -> bool:
    return value is not None and value == value and np.isfinite(value)


def _benchmark(close: pd.DataFrame, initial_cash: float) -> pd.Series:
    """Equal-weight universe index over the panel's dates."""
    returns = close.pct_change()
    daily = returns.mean(axis=1).fillna(0.0)
    return (1.0 + daily).cumprod() * initial_cash


def _round_qty(raw: float, lot: float, fractional: bool) -> float:
    if fractional:
        return round(float(raw), 6)
    lot = max(lot, 1e-9)
    return int(float(raw) / lot) * lot


def simulate(
    spec: StrategySpec,
    panel: Panel,
    weights: pd.DataFrame,
    *,
    initial_cash: float = 1_000_000.0,
) -> BacktestResult:
    """Replay the strategy over the panel and return equity, trades and metrics."""
    open_px = _field(panel, "open")
    if open_px is None:
        open_px = panel.close()
    close_px = panel.close()
    limit_up = _field(panel, "is_limit_up")
    limit_down = _field(panel, "is_limit_down")
    suspended = _field(panel, "is_suspended")

    index = panel.index
    analysis_start = panel.analysis_start
    analysis_end = panel.analysis_end
    rebalance = signals.rebalance_dates(index, spec.rebalance)
    slip = spec.cost_model.slippage_bps / 10_000.0

    cash = float(initial_cash)
    market_rules = market_spec.get_market(spec.market)
    lot = market_rules.lot_size
    fractional = market_rules.fractional
    holdings: dict[str, float] = {}
    avg_cost: dict[str, float] = {}

    rows: list[dict] = []
    trades: list[dict] = []

    for pos, stamp in enumerate(index):
        if stamp < analysis_start or stamp > analysis_end:
            continue

        turnover_today = 0.0
        if pos > 0:
            signal_date = index[pos - 1]
            if signal_date in rebalance and signal_date in weights.index:
                cash, turnover_today = _execute(
                    spec=spec,
                    stamp=stamp,
                    signal_date=signal_date,
                    weights=weights.loc[signal_date],
                    open_px=open_px,
                    close_px=close_px,
                    limit_up=limit_up,
                    limit_down=limit_down,
                    suspended=suspended,
                    cash=cash,
                    lot=lot,
                    fractional=fractional,
                    holdings=holdings,
                    avg_cost=avg_cost,
                    trades=trades,
                )

        position_value = 0.0
        for code, quantity in holdings.items():
            price = close_px.at[stamp, code] if code in close_px.columns else np.nan
            if _finite(price):
                position_value += quantity * float(price)
        equity = cash + position_value
        rows.append(
            {
                "trade_date": stamp,
                "equity": equity,
                "cash": cash,
                "position_value": position_value,
                "turnover": turnover_today,
                "holdings": len(holdings),
            }
        )

    equity_frame = pd.DataFrame(rows).set_index("trade_date") if rows else pd.DataFrame()
    if equity_frame.empty:
        return BacktestResult(equity=equity_frame, trades=trades, metrics={})

    equity_frame["drawdown"] = drawdown_series(equity_frame["equity"])
    benchmark = _benchmark(close_px.loc[analysis_start:analysis_end], float(initial_cash))
    equity_frame["benchmark"] = benchmark.reindex(equity_frame.index).ffill().fillna(initial_cash)

    years = max((index[-1] - index[0]).days / 365.25, 1 / 365.25)
    metrics = compute_metrics(
        equity_frame["equity"],
        equity_frame["benchmark"],
        trades,
        initial_cash=float(initial_cash),
        years=years,
        turnover=float(equity_frame["turnover"].sum()),
        avg_holdings=float(equity_frame["holdings"].mean()),
    )
    return BacktestResult(equity=equity_frame, trades=trades, metrics=metrics)


def _execute(
    *,
    spec: StrategySpec,
    stamp: pd.Timestamp,
    signal_date: pd.Timestamp,
    weights: pd.Series,
    open_px: pd.DataFrame,
    close_px: pd.DataFrame,
    limit_up: pd.DataFrame | None,
    limit_down: pd.DataFrame | None,
    suspended: pd.DataFrame | None,
    cash: float,
    lot: float,
    fractional: bool,
    holdings: dict[str, float],
    avg_cost: dict[str, float],
    trades: list[dict],
) -> tuple[float, float]:
    """Trade towards the target weights at the open of ``stamp``.

    Returns the updated cash balance and the turnover of the session.
    """
    prices = open_px.loc[stamp] if stamp in open_px.index else pd.Series(dtype=float)
    closes = close_px.loc[signal_date] if signal_date in close_px.index else pd.Series(dtype=float)

    portfolio_value = cash
    for code, quantity in holdings.items():
        price = closes.get(code, np.nan)
        if _finite(price):
            portfolio_value += quantity * float(price)
    if portfolio_value <= 0:
        return cash, 0.0

    target: dict[str, float] = {}
    for code, weight in weights.items():
        if not _finite(weight) or weight <= 0:
            continue
        price = prices.get(code, np.nan)
        if not _finite(price) or price <= 0:
            continue
        value = portfolio_value * float(weight)
        quantity = _round_qty(value / float(price), lot, fractional)
        if quantity > 0:
            target[code] = quantity

    turnover = 0.0

    # Sells first: they free up cash for the buys.
    for code in list(holdings.keys()):
        desired = target.get(code, 0)
        quantity = holdings[code] - desired
        if quantity <= 0:
            continue
        price = prices.get(code, np.nan)
        if not _finite(price) or price <= 0:
            trades.append(_trade(stamp, code, "sell", quantity, np.nan, 0.0, "skipped", "no price"))
            continue
        if suspended is not None and _finite(suspended.at[stamp, code]) and suspended.at[stamp, code] > 0:
            trades.append(_trade(stamp, code, "sell", quantity, price, 0.0, "skipped", "suspended"))
            continue
        if limit_down is not None and _finite(limit_down.at[stamp, code]) and limit_down.at[stamp, code] > 0:
            trades.append(_trade(stamp, code, "sell", quantity, price, 0.0, "skipped", "limit down"))
            continue

        execution_price = float(price) * (1.0 - spec.cost_model.slippage_bps / 10_000.0)
        amount = quantity * execution_price
        cost = spec.cost_model.sell_cost(amount)
        cash += amount - cost
        holdings[code] -= quantity
        if holdings[code] <= 0:
            holdings.pop(code, None)
            avg_cost.pop(code, None)
        turnover += amount / portfolio_value
        trades.append(_trade(stamp, code, "sell", quantity, execution_price, cost, "filled", "rebalance"))

    # Buys, largest target first, while cash allows.
    ordered = sorted(target.items(), key=lambda item: float(weights.get(item[0], 0.0)), reverse=True)
    for code, desired in ordered:
        quantity = desired - holdings.get(code, 0)
        if quantity <= 0:
            continue
        price = prices.get(code, np.nan)
        if not _finite(price) or price <= 0:
            trades.append(_trade(stamp, code, "buy", quantity, np.nan, 0.0, "skipped", "no price"))
            continue
        if suspended is not None and _finite(suspended.at[stamp, code]) and suspended.at[stamp, code] > 0:
            trades.append(_trade(stamp, code, "buy", quantity, price, 0.0, "skipped", "suspended"))
            continue
        if limit_up is not None and _finite(limit_up.at[stamp, code]) and limit_up.at[stamp, code] > 0:
            trades.append(_trade(stamp, code, "buy", quantity, price, 0.0, "skipped", "limit up"))
            continue

        execution_price = float(price) * (1.0 + spec.cost_model.slippage_bps / 10_000.0)
        affordable = _round_qty(
            max(0.0, cash - spec.cost_model.min_commission) / execution_price, lot, fractional
        )
        quantity = min(quantity, affordable)
        quantity = _round_qty(quantity, lot, fractional)
        if quantity <= 0:
            trades.append(_trade(stamp, code, "buy", 0, execution_price, 0.0, "skipped", "no cash"))
            continue

        amount = quantity * execution_price
        cost = spec.cost_model.buy_cost(amount)
        cash -= amount + cost
        previous = holdings.get(code, 0)
        previous_cost = avg_cost.get(code, 0.0) * previous
        holdings[code] = previous + quantity
        avg_cost[code] = (previous_cost + amount + cost) / holdings[code]
        turnover += amount / portfolio_value
        trades.append(_trade(stamp, code, "buy", quantity, execution_price, cost, "filled", "rebalance"))

    return cash, turnover


def _trade(
    stamp: pd.Timestamp,
    code: str,
    side: str,
    quantity: float,
    price: float,
    cost: float,
    status: str,
    reason: str,
) -> dict:
    amount = (quantity * price) if _finite(price) else 0.0
    return {
        "trade_date": stamp.strftime("%Y-%m-%d"),
        "symbol": code,
        "side": side,
        "shares": float(quantity),
        "price": float(price) if _finite(price) else 0.0,
        "amount": float(amount),
        "cost": float(cost),
        "status": status,
        "reason": reason,
    }


__all__ = ["BacktestResult", "simulate"]
