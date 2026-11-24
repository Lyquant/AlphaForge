"""Tests for the backtest module — simulation mechanics and metrics."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backend.backtest import engine, metrics
from backend.factors.engine.panel import Panel
from backend.strategies.spec import StrategySpec


def make_spec(**overrides) -> StrategySpec:
    payload = {
        "name": "bt",
        "expression": "Mean($close, 5)",
        "market": "cn_a",
        "universe": "stocks",
        "rebalance": "daily",
        "selection": {"mode": "top_n", "top_n": 2},
        "weighting": "equal",
        "constraints": {"max_weight": 1.0, "max_holdings": 10, "skip_limit_moved": False},
        "cost_model": {"commission_bps": 0, "min_commission": 0, "stamp_duty_bps": 0, "slippage_bps": 0},
    }
    payload.update(overrides)
    return StrategySpec.from_dict(payload)


def make_panel(*, days: int = 10, drift: bool = True) -> Panel:
    index = pd.date_range("2026-01-01", periods=days, freq="B")
    columns = pd.Index(["A", "B"])
    step = np.arange(days, dtype=float)
    a = 10.0 + step * (0.1 if drift else 0.0)
    b = 10.0 - step * (0.05 if drift else 0.0)
    close = pd.DataFrame({"A": a, "B": b}, index=index)
    open_px = close * 1.001
    frames = {"close": close, "open": open_px}
    return Panel(
        market="cn_a",
        fields=frames,
        index=index,
        columns=list(columns),
        analysis_start=index[0],
        analysis_end=index[-1],
    )


def weights_all_top(panel: Panel) -> pd.DataFrame:
    """Hold both names equally on every date."""
    frame = pd.DataFrame(0.5, index=panel.index, columns=panel.columns)
    return frame


# ── metrics ────────────────────────────────────────────────────────────


def test_metrics_on_a_flat_line():
    index = pd.date_range("2026-01-01", periods=252, freq="B")
    equity = pd.Series(100.0, index=index)
    result = metrics.compute_metrics(equity, initial_cash=100.0)
    assert result["total_return"] == pytest.approx(0.0)
    assert result["max_drawdown"] == pytest.approx(0.0)
    assert result["sharpe"] == pytest.approx(0.0)


def test_metrics_capture_a_drawdown():
    index = pd.date_range("2026-01-01", periods=4, freq="B")
    equity = pd.Series([100.0, 120.0, 60.0, 90.0], index=index)
    result = metrics.compute_metrics(equity, initial_cash=100.0, years=1.0)
    assert result["max_drawdown"] == pytest.approx(-0.5)
    assert result["total_return"] == pytest.approx(-0.1)
    assert result["calmar"] < 0


def test_metrics_against_a_benchmark():
    index = pd.date_range("2026-01-01", periods=5, freq="B")
    equity = pd.Series([100.0, 101.0, 103.0, 104.0, 106.0], index=index)
    bench = pd.Series([100.0, 100.5, 101.0, 101.5, 102.0], index=index)
    result = metrics.compute_metrics(equity, bench, initial_cash=100.0, years=1.0)
    assert result["benchmark_return"] == pytest.approx(0.02)
    assert result["excess_return"] == pytest.approx(result["total_return"] - 0.02)


def test_metrics_win_rate_counts_symbols():
    index = pd.date_range("2026-01-01", periods=5, freq="B")
    equity = pd.Series([100.0, 101.0, 102.0, 101.0, 103.0], index=index)
    trades = [
        {"symbol": "000001.SZ", "side": "buy", "amount": 100.0, "cost": 0.0, "status": "filled"},
        {"symbol": "000001.SZ", "side": "sell", "amount": 120.0, "cost": 0.0, "status": "filled"},
        {"symbol": "000002.SZ", "side": "buy", "amount": 100.0, "cost": 0.0, "status": "filled"},
        {"symbol": "000002.SZ", "side": "sell", "amount": 80.0, "cost": 0.0, "status": "filled"},
        {"side": "buy", "amount": 10.0, "cost": 0.0, "status": "filled"},
    ]
    result = metrics.compute_metrics(equity, trades=trades, initial_cash=100.0, years=1.0)
    assert result["closed_positions"] == 2
    assert result["win_rate"] == pytest.approx(0.5)


def test_drawdown_series_never_positive():
    index = pd.date_range("2026-01-01", periods=5, freq="B")
    equity = pd.Series([10.0, 12.0, 9.0, 11.0, 8.0], index=index)
    drawdown = metrics.drawdown_series(equity)
    assert (drawdown <= 0).all()
    assert drawdown.min() == pytest.approx(8.0 / 12.0 - 1.0)


# ── simulation ─────────────────────────────────────────────────────────


def test_simulation_grows_equity_on_a_rising_market():
    panel = make_panel(days=12, drift=True)
    spec = make_spec()
    result = engine.simulate(spec, panel, weights_all_top(panel), initial_cash=100_000.0)
    assert not result.equity.empty
    assert result.equity["equity"].iloc[-1] > 100_000.0
    assert result.metrics["trade_count"] > 0
    assert "benchmark" in result.equity.columns
    assert result.equity["holdings"].max() <= 2


def test_simulation_respects_lots_of_100():
    panel = make_panel(days=6)
    spec = make_spec()
    result = engine.simulate(spec, panel, weights_all_top(panel), initial_cash=100_000.0)
    for trade in result.trades:
        assert trade["shares"] % 100 == 0


def test_simulation_skips_limit_up_buys():
    panel = make_panel(days=6)
    limit_up = pd.DataFrame(0.0, index=panel.index, columns=panel.columns)
    limit_up["A"] = 1.0
    panel.fields["is_limit_up"] = limit_up
    spec = make_spec()
    result = engine.simulate(spec, panel, weights_all_top(panel), initial_cash=100_000.0)
    buys = [t for t in result.trades if t["side"] == "buy" and t["symbol"] == "A"]
    assert buys
    assert all(t["status"] == "skipped" for t in buys)


def test_simulation_skips_suspended_sells():
    panel = make_panel(days=8)
    suspended = pd.DataFrame(0.0, index=panel.index, columns=panel.columns)
    suspended.loc[panel.index[3]:, "A"] = 1.0
    panel.fields["is_suspended"] = suspended
    spec = make_spec()
    weights = weights_all_top(panel).copy()
    weights.loc[panel.index[3]:, "A"] = 0.0
    weights.loc[panel.index[3]:, "B"] = 1.0
    result = engine.simulate(spec, panel, weights, initial_cash=100_000.0)
    # Rebalancing trims A before the suspension starts; every sell while it is
    # suspended must be refused.
    sells = [t for t in result.trades if t["side"] == "sell" and t["symbol"] == "A"]
    assert sells
    suspended_sells = [t for t in sells if t["trade_date"] >= panel.index[4].strftime("%Y-%m-%d")]
    assert suspended_sells
    assert all(t["status"] == "skipped" for t in suspended_sells)


def test_simulation_charges_costs():
    panel = make_panel(days=8)
    spec = make_spec(
        cost_model={
            "commission_bps": 10,
            "min_commission": 5,
            "stamp_duty_bps": 10,
            "slippage_bps": 20,
        }
    )
    result = engine.simulate(spec, panel, weights_all_top(panel), initial_cash=100_000.0)
    filled = [t for t in result.trades if t["status"] == "filled"]
    assert filled
    assert all(t["cost"] > 0 for t in filled)
    assert result.metrics["end_value"] < 100_000.0 * 1.5


def test_simulation_with_empty_weights():
    panel = make_panel(days=5)
    weights = pd.DataFrame(0.0, index=panel.index, columns=panel.columns)
    result = engine.simulate(make_spec(), panel, weights, initial_cash=50_000.0)
    assert result.equity["equity"].iloc[-1] == pytest.approx(50_000.0)
    assert result.trades == []


def test_buy_never_overspends_when_commission_exceeds_minimum():
    index = pd.date_range("2026-01-01", periods=4, freq="B")
    close = pd.DataFrame({"AAA": 10.0}, index=index)
    panel = Panel(
        market="us",
        fields={"open": close.copy(), "close": close},
        index=index,
        columns=["AAA"],
        analysis_start=index[0],
        analysis_end=index[-1],
    )
    spec = make_spec(
        market="us",
        universe="all",
        constraints={"max_weight": 1.0, "max_holdings": 1},
        cost_model={
            "commission_bps": 2.5,
            "min_commission": 5,
            "stamp_duty_bps": 0,
            "slippage_bps": 0,
        },
    )
    weights = pd.DataFrame({"AAA": 1.0}, index=index)
    result = engine.simulate(spec, panel, weights, initial_cash=1_000_000.0)
    assert (result.equity["cash"] >= 0).all()
    filled = [t for t in result.trades if t["status"] == "filled"]
    assert len(filled) == 1
    assert filled[0]["amount"] + filled[0]["cost"] <= 1_000_000.0


def test_sell_records_realized_pnl():
    panel = make_panel(days=8, drift=True)
    spec = make_spec()
    weights = weights_all_top(panel).copy()
    weights.loc[panel.index[4]:, "A"] = 0.0
    weights.loc[panel.index[4]:, "B"] = 1.0
    result = engine.simulate(spec, panel, weights, initial_cash=100_000.0)
    sells = [
        t for t in result.trades
        if t["side"] == "sell" and t["symbol"] == "A" and t["status"] == "filled"
    ]
    assert sells
    assert "pnl" in sells[0]
    assert sells[0]["pnl"] > 0
    assert result.metrics["win_rate"] == pytest.approx(1.0)


def test_metrics_annualize_with_market_bars_per_year():
    index = pd.date_range("2026-01-01", periods=5, freq="B")
    equity = pd.Series([100.0, 101.0, 100.0, 102.0, 101.0], index=index)
    us = metrics.compute_metrics(equity, initial_cash=100.0, periods_per_year=252)
    crypto = metrics.compute_metrics(equity, initial_cash=100.0, periods_per_year=365)
    assert crypto["volatility"] > us["volatility"]
    assert crypto["volatility"] / us["volatility"] == pytest.approx((365 / 252) ** 0.5)


def test_simulation_caps_fills_at_the_participation_rate():
    panel = make_panel(days=8)
    volume = pd.DataFrame(1000.0, index=panel.index, columns=panel.columns)
    panel.fields["volume"] = volume
    result = engine.simulate(make_spec(), panel, weights_all_top(panel), initial_cash=100_000.0)
    buys = [t for t in result.trades if t["side"] == "buy" and t["status"] == "filled"]
    assert buys
    assert all(t["shares"] <= 100 for t in buys)


def test_expression_strategies_load_all_execution_flags():
    from backend.strategies.service import TRADING_FIELDS

    assert {"is_limit_up", "is_limit_down", "is_suspended"} <= TRADING_FIELDS
