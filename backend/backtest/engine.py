"""Daily backtest simulation.

The portfolio is re-formed on the strategy's rebalance dates: the signal is
read at the close of the rebalance day and the orders are executed at the open
of the next trading day. A-share realities are enforced while executing:
lots of 100, T+1 (positions bought today are not sold today), ±10% price
limits, suspensions, commission, stamp duty and slippage.
"""

from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from backend.backtest.metrics import compute_metrics, drawdown_series
from backend.factors.engine.panel import Panel
from backend.markets import spec as market_spec
from backend.strategies import signals
from backend.strategies.spec import StrategyError, StrategySpec

logger = logging.getLogger(__name__)

PARTICIPATION_RATE = float(os.getenv("BACKTEST_PARTICIPATION_RATE", "0.1"))


@dataclass
class BacktestResult:
    """The outcome of one simulation."""

    equity: pd.DataFrame
    trades: list[dict] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    targets: pd.DataFrame = field(default_factory=pd.DataFrame)


@dataclass
class PortfolioState:
    """Portfolio snapshot handed to a code strategy at a decision date."""

    signal_date: pd.Timestamp
    pos: int
    cash: float
    holdings: dict[str, float]
    avg_cost: dict[str, float]
    prices: dict[str, float]
    portfolio_value: float


@dataclass
class TargetDecision:
    """Target weights returned by a code strategy."""

    weights: pd.Series
    reasons: dict[str, str] = field(default_factory=dict)


def _benchmark_from_series(close: pd.Series, initial_cash: float) -> pd.Series | None:
    series = close.dropna()
    if series.empty:
        return None
    return series / float(series.iloc[0]) * float(initial_cash)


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


def _floor_qty(raw: float, lot: float, fractional: bool) -> float:
    """Round down so a cost-checked quantity can never exceed the cap."""
    if fractional:
        return math.floor(float(raw) * 1_000_000) / 1_000_000
    lot = max(lot, 1e-9)
    return int(float(raw) / lot) * lot


def affordable_quantity(
    cash: float,
    price: float,
    lot: float,
    fractional: bool,
    cost_model,
) -> float:
    """Largest quantity whose notional **plus commission** fits in cash.

    Reserving only ``min_commission`` overspends whenever the percentage
    commission exceeds it (large orders), which leaves a negative cash
    balance. Solve for both commission regimes instead.
    """
    min_commission = float(cost_model.min_commission)
    if cash <= min_commission:
        return 0.0
    rate = float(cost_model.commission_bps) / 10_000.0
    cap = cash / (1.0 + rate)
    if cap * rate < min_commission:
        cap = cash - min_commission
    return _floor_qty(cap / price, lot, fractional)


def simulate(
    spec: StrategySpec,
    panel: Panel,
    weights: pd.DataFrame | None = None,
    *,
    initial_cash: float = 1_000_000.0,
    target_provider=None,
    decision_dates: dict[pd.Timestamp, list[str]] | set[pd.Timestamp] | None = None,
    benchmark_close: pd.Series | None = None,
    should_stop=None,
    progress_callback=None,
) -> BacktestResult:
    """Replay the strategy over the panel and return equity, trades and metrics.

    Expression strategies pass ``weights``. Code strategies pass
    ``target_provider`` plus ``decision_dates``; the provider sees real
    holdings and returns target weights for the next open.
    """
    if target_provider is None and weights is None:
        raise StrategyError("simulate() needs either weights or a target provider")
    weights_frame = weights if weights is not None else pd.DataFrame()
    open_px = _field(panel, "open")
    if open_px is None:
        open_px = panel.close()
    close_px = panel.close()
    limit_up = _field(panel, "is_limit_up")
    limit_down = _field(panel, "is_limit_down")
    suspended = _field(panel, "is_suspended")
    volume = _field(panel, "volume")

    index = panel.index
    analysis_start = panel.analysis_start
    analysis_end = panel.analysis_end
    rebalance = (
        signals.rebalance_dates(index, spec.rebalance, start=analysis_start)
        if target_provider is None
        else set()
    )
    slip = spec.cost_model.slippage_bps / 10_000.0

    cash = float(initial_cash)
    market_rules = market_spec.get_market(spec.market)
    lot = market_rules.lot_size
    fractional = market_rules.fractional
    holdings: dict[str, float] = {}
    avg_cost: dict[str, float] = {}

    rows: list[dict] = []
    trades: list[dict] = []
    target_rows: list[tuple[pd.Timestamp, pd.Series]] = []

    for pos, stamp in enumerate(index):
        if stamp < analysis_start or stamp > analysis_end:
            continue
        if should_stop is not None and should_stop():
            raise StrategyError("backtest cancelled")
        if progress_callback is not None and pos % 20 == 0:
            progress_callback(pos, len(index))

        turnover_today = 0.0
        if pos > 0:
            signal_date = index[pos - 1]
            target_weights = None
            reasons = None
            if target_provider is not None:
                if decision_dates and signal_date in decision_dates:
                    callbacks = (
                        list(decision_dates[signal_date])
                        if isinstance(decision_dates, dict)
                        else []
                    )
                    closes = close_px.loc[signal_date] if signal_date in close_px.index else pd.Series(dtype=float)
                    prices = {
                        code: float(closes.get(code, np.nan)) for code in holdings
                    }
                    position_value = sum(
                        qty * price
                        for code, qty in holdings.items()
                        for price in [prices.get(code, np.nan)]
                        if _finite(price)
                    )
                    state = PortfolioState(
                        signal_date=signal_date,
                        pos=pos - 1,
                        cash=cash,
                        holdings=dict(holdings),
                        avg_cost=dict(avg_cost),
                        prices=prices,
                        portfolio_value=cash + position_value,
                    )
                    decision = target_provider(state, callbacks)
                    target_weights = decision.weights
                    reasons = decision.reasons
                    target_rows.append((signal_date, target_weights))
            elif signal_date in rebalance and signal_date in weights_frame.index:
                target_weights = weights_frame.loc[signal_date]
            if target_weights is not None:
                cash, turnover_today = _execute(
                    spec=spec,
                    stamp=stamp,
                    signal_date=signal_date,
                    weights=target_weights,
                    open_px=open_px,
                    close_px=close_px,
                    limit_up=limit_up,
                    limit_down=limit_down,
                    suspended=suspended,
                    volume=volume,
                    cash=cash,
                    lot=lot,
                    fractional=fractional,
                    holdings=holdings,
                    avg_cost=avg_cost,
                    trades=trades,
                    reasons=reasons,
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
    targets_frame = (
        pd.DataFrame({stamp: series for stamp, series in target_rows}).T
        if target_rows
        else pd.DataFrame()
    )
    if equity_frame.empty:
        return BacktestResult(equity=equity_frame, trades=trades, metrics={}, targets=targets_frame)

    equity_frame["drawdown"] = drawdown_series(equity_frame["equity"])
    if benchmark_close is not None:
        benchmark = _benchmark_from_series(
            benchmark_close.loc[analysis_start:analysis_end], float(initial_cash)
        )
    else:
        benchmark = None
    if benchmark is None:
        benchmark = _benchmark(close_px.loc[analysis_start:analysis_end], float(initial_cash))
    equity_frame["benchmark"] = benchmark.reindex(equity_frame.index).ffill().fillna(initial_cash)

    years = max((analysis_end - analysis_start).days / 365.25, 1 / 365.25)
    metrics = compute_metrics(
        equity_frame["equity"],
        equity_frame["benchmark"],
        trades,
        initial_cash=float(initial_cash),
        years=years,
        turnover=float(equity_frame["turnover"].sum()),
        avg_holdings=float(equity_frame["holdings"].mean()),
        periods_per_year=market_rules.bars_per_year,
    )
    return BacktestResult(
        equity=equity_frame, trades=trades, metrics=metrics, targets=targets_frame
    )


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
    volume: pd.DataFrame | None,
    cash: float,
    lot: float,
    fractional: bool,
    holdings: dict[str, float],
    avg_cost: dict[str, float],
    trades: list[dict],
    reasons: dict[str, str] | None = None,
) -> tuple[float, float]:
    """Trade towards the target weights at the open of ``stamp``.

    Returns the updated cash balance and the turnover of the session.
    """
    reasons = reasons or {}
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
            trades.append(
                _trade(stamp, code, "buy", 0, np.nan, 0.0, "skipped", "no price")
            )
            continue
        value = portfolio_value * float(weight)
        quantity = _round_qty(value / float(price), lot, fractional)
        if quantity > 0:
            target[code] = quantity
        else:
            trades.append(
                _trade(stamp, code, "buy", 0, price, 0.0, "skipped", "below one lot")
            )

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

        if volume is not None:
            available = volume.at[stamp, code] if code in volume.columns else np.nan
            if _finite(available) and float(available) * PARTICIPATION_RATE > 0:
                quantity = min(
                    quantity,
                    _floor_qty(float(available) * PARTICIPATION_RATE, lot, fractional),
                )
                if quantity <= 0:
                    trades.append(
                        _trade(stamp, code, "sell", 0, price, 0.0, "skipped", "no liquidity")
                    )
                    continue

        execution_price = float(price) * (1.0 - spec.cost_model.slippage_bps / 10_000.0)
        amount = quantity * execution_price
        cost = spec.cost_model.sell_cost(amount)
        pnl = amount - cost - avg_cost.get(code, 0.0) * quantity
        cash += amount - cost
        holdings[code] -= quantity
        if holdings[code] <= 0:
            holdings.pop(code, None)
            avg_cost.pop(code, None)
        turnover += amount / portfolio_value
        trades.append(
            _trade(
                stamp, code, "sell", quantity, execution_price, cost, "filled",
                reasons.get(code, "rebalance"), pnl=pnl,
            )
        )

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

        if volume is not None:
            available = volume.at[stamp, code] if code in volume.columns else np.nan
            if _finite(available) and float(available) * PARTICIPATION_RATE > 0:
                quantity = min(
                    quantity,
                    _floor_qty(float(available) * PARTICIPATION_RATE, lot, fractional),
                )
                if quantity <= 0:
                    trades.append(
                        _trade(stamp, code, "buy", 0, price, 0.0, "skipped", "no liquidity")
                    )
                    continue

        execution_price = float(price) * (1.0 + spec.cost_model.slippage_bps / 10_000.0)
        affordable = affordable_quantity(
            cash, execution_price, lot, fractional, spec.cost_model
        )
        quantity = min(quantity, affordable)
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
        trades.append(
            _trade(
                stamp, code, "buy", quantity, execution_price, cost, "filled",
                reasons.get(code, "rebalance"),
            )
        )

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
    pnl: float | None = None,
) -> dict:
    amount = (quantity * price) if _finite(price) else 0.0
    trade = {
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
    if pnl is not None:
        trade["pnl"] = float(pnl)
    return trade


__all__ = ["BacktestResult", "affordable_quantity", "simulate"]
