"""Tests for the backtest module — simulation mechanics and metrics."""

from __future__ import annotations

from types import SimpleNamespace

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
        "cost_model": {
            "commission_bps": 0,
            "min_commission": 0,
            "stamp_duty_bps": 0,
            "slippage_bps": 0,
        },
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
    suspended.loc[panel.index[3] :, "A"] = 1.0
    panel.fields["is_suspended"] = suspended
    spec = make_spec()
    weights = weights_all_top(panel).copy()
    weights.loc[panel.index[3] :, "A"] = 0.0
    weights.loc[panel.index[3] :, "B"] = 1.0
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
    weights.loc[panel.index[4] :, "A"] = 0.0
    weights.loc[panel.index[4] :, "B"] = 1.0
    result = engine.simulate(spec, panel, weights, initial_cash=100_000.0)
    sells = [
        t
        for t in result.trades
        if t["side"] == "sell" and t["symbol"] == "A" and t["status"] == "filled"
    ]
    assert sells
    assert "pnl" in sells[0]
    assert sells[0]["pnl"] > 0
    assert result.metrics["win_rate"] == pytest.approx(1.0)


def test_intraday_a_share_sell_waits_for_the_next_trading_day():
    index = pd.date_range("2026-01-05 01:30", periods=6, freq="1h")
    close = pd.DataFrame({"A": 10.0}, index=index)
    panel = Panel(
        market="cn_a",
        fields={"close": close, "open": close},
        index=index,
        columns=["A"],
        analysis_start=index[0],
        analysis_end=index[-1],
        interval="1H",
    )
    spec = make_spec(interval="1H")
    calls = []

    def provider(state, callbacks):
        calls.append(state.signal_date)
        weight = 1.0 if len(calls) == 1 else 0.0
        return SimpleNamespace(weights={"A": weight}, reasons={})

    result = engine.simulate(
        spec,
        panel,
        None,
        target_provider=provider,
        decision_dates={index[0]: [], index[2]: []},
    )
    fills = [t for t in result.trades if t["status"] == "filled"]
    locked = [t for t in result.trades if t["status"] == "skipped" and t["reason"] == "t+1 lock"]
    assert [t["side"] for t in fills] == ["buy"]
    assert locked and all(t["side"] == "sell" for t in locked)


def test_intraday_a_share_sell_fills_on_the_next_trading_day():
    index = pd.DatetimeIndex(
        [
            "2026-01-05 01:30",
            "2026-01-05 02:30",
            "2026-01-05 03:30",
            "2026-01-05 04:30",
            "2026-01-06 01:30",
            "2026-01-06 02:30",
            "2026-01-06 03:30",
            "2026-01-06 04:30",
        ]
    )
    close = pd.DataFrame({"A": 10.0}, index=index)
    panel = Panel(
        market="cn_a",
        fields={"close": close, "open": close},
        index=index,
        columns=["A"],
        analysis_start=index[0],
        analysis_end=index[-1],
        interval="1H",
    )
    spec = make_spec(interval="1H")

    def provider(state, callbacks):
        weight = 1.0 if state.signal_date == index[0] else 0.0
        return SimpleNamespace(weights={"A": weight}, reasons={})

    result = engine.simulate(
        spec,
        panel,
        None,
        target_provider=provider,
        decision_dates={index[0]: [], index[4]: []},
    )
    fills = [t for t in result.trades if t["status"] == "filled"]
    assert [t["side"] for t in fills] == ["buy", "sell"]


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


def test_missing_bar_marks_the_position_at_its_last_close():
    panel = make_panel(days=8)
    close = panel.fields["close"].copy()
    close.iloc[4, close.columns.get_loc("B")] = np.nan
    panel.fields["close"] = close
    weights = pd.DataFrame({"A": 0.0, "B": 1.0}, index=panel.index)
    result = engine.simulate(make_spec(), panel, weights, initial_cash=100_000.0)
    equity = result.equity["equity"]
    gap_day = panel.index[4]
    assert equity.loc[gap_day] > 0.9 * equity.iloc[3]
    assert result.metrics["max_drawdown"] > -0.5


def test_run_warnings_flag_a_strategy_that_never_trades():
    from backend.backtest.runner import run_warnings

    panel = make_panel(days=6)
    flat = pd.DataFrame(0.0, index=panel.index, columns=panel.columns)
    result = engine.simulate(make_spec(), panel, flat, initial_cash=100_000.0)
    warnings = run_warnings(result)
    assert any("no trades" in item for item in warnings)
    assert any("always flat" in item for item in warnings)

    traded = engine.simulate(make_spec(), panel, weights_all_top(panel), initial_cash=100_000.0)
    assert run_warnings(traded) == []


# ── execution pricing and limits ───────────────────────────────────────


def _with_limit_prices(panel, *, code="A", up=None, down=None, factor=1.0):
    frames = pd.DataFrame(np.inf, index=panel.index, columns=panel.columns)
    if up is not None:
        frames[code] = up
    panel.fields["limit_up_price"] = frames
    lows = pd.DataFrame(-np.inf, index=panel.index, columns=panel.columns)
    if down is not None:
        lows[code] = down
    panel.fields["limit_down_price"] = lows
    panel.fields["factor"] = pd.DataFrame(float(factor), index=panel.index, columns=panel.columns)
    return panel


def test_buy_is_allowed_when_the_open_is_below_the_limit_even_if_the_close_is_at_it():
    panel = make_panel(days=8)
    limit_up = pd.DataFrame(0.0, index=panel.index, columns=panel.columns)
    limit_up["A"] = 1.0  # A closes limit-up every day
    panel.fields["is_limit_up"] = limit_up
    # ... but it opened 5% below the limit, so the opening auction was tradable.
    _with_limit_prices(panel, up=panel.fields["open"]["A"] * 1.05)

    result = engine.simulate(make_spec(), panel, weights_all_top(panel), initial_cash=100_000.0)

    buys = [t for t in result.trades if t["side"] == "buy" and t["symbol"] == "A"]
    assert buys
    assert any(t["status"] == "filled" for t in buys)


def test_buy_is_refused_when_the_open_is_at_the_limit_price():
    panel = make_panel(days=8)
    _with_limit_prices(panel, up=panel.fields["open"]["A"])

    result = engine.simulate(make_spec(), panel, weights_all_top(panel), initial_cash=100_000.0)

    buys = [t for t in result.trades if t["side"] == "buy" and t["symbol"] == "A"]
    assert buys
    assert all(t["status"] == "skipped" and t["reason"] == "limit up" for t in buys)


def test_sell_is_allowed_when_the_open_is_above_the_limit_down_price():
    panel = make_panel(days=8)
    limit_down = pd.DataFrame(0.0, index=panel.index, columns=panel.columns)
    limit_down["A"] = 1.0  # A closes limit-down every day
    panel.fields["is_limit_down"] = limit_down
    _with_limit_prices(panel, down=panel.fields["open"]["A"] * 0.95)
    weights = weights_all_top(panel).copy()
    weights.loc[panel.index[3] :, "A"] = 0.0
    weights.loc[panel.index[3] :, "B"] = 1.0

    result = engine.simulate(make_spec(), panel, weights, initial_cash=100_000.0)

    sells = [
        t
        for t in result.trades
        if t["side"] == "sell" and t["symbol"] == "A" and t["status"] == "filled"
    ]
    assert sells


def test_participation_cap_measures_raw_volume_in_adjusted_shares():
    panel = make_panel(days=8)
    panel.fields["volume"] = pd.DataFrame(1000.0, index=panel.index, columns=panel.columns)
    _with_limit_prices(panel, factor=0.5)  # adjusted price is half the raw price

    result = engine.simulate(make_spec(), panel, weights_all_top(panel), initial_cash=100_000.0)

    buys = [t for t in result.trades if t["side"] == "buy" and t["status"] == "filled"]
    assert buys
    # 1,000 raw shares × 10% ÷ 0.5 = 200 adjusted shares, not 100.
    assert max(t["shares"] for t in buys) == pytest.approx(200.0)


def test_metrics_annualize_over_the_equity_span_not_the_requested_window():
    panel = make_panel(days=6)
    panel.analysis_end = panel.index[-1] + pd.Timedelta(days=365)

    result = engine.simulate(make_spec(), panel, weights_all_top(panel), initial_cash=100_000.0)

    span = (panel.index[-1] - panel.index[0]).days / 365.25
    assert result.metrics["years"] == pytest.approx(span, rel=1e-6)


def test_run_warnings_note_a_window_the_data_does_not_cover():
    from backend.backtest.runner import run_warnings

    panel = make_panel(days=6)
    result = engine.simulate(make_spec(), panel, weights_all_top(panel), initial_cash=100_000.0)

    warnings = run_warnings(result, requested_end=panel.index[-1] + pd.Timedelta(days=30))

    assert any("before the requested end" in item for item in warnings)


# ── pending orders, cash scaling, delisting ────────────────────────────


def _flat_panel(days=8, *, price=10.0, market="cn_a"):
    index = pd.date_range("2026-01-05", periods=days, freq="B")
    columns = ["A", "B"]
    close = pd.DataFrame(price, index=index, columns=columns)
    return Panel(
        market=market,
        fields={"close": close, "open": close.copy()},
        index=index,
        columns=columns,
        analysis_start=index[0],
        analysis_end=index[-1],
    )


def test_a_blocked_buy_is_retried_on_the_next_bar():
    panel = _flat_panel(days=8)
    suspended = pd.DataFrame(0.0, index=panel.index, columns=panel.columns)
    suspended.loc[panel.index[1], "A"] = 1.0
    panel.fields["is_suspended"] = suspended
    weights = pd.DataFrame(0.5, index=panel.index, columns=panel.columns)
    spec = make_spec(rebalance="monthly")

    result = engine.simulate(spec, panel, weights, initial_cash=100_000.0)

    first = [t for t in result.trades if t["symbol"] == "A" and t["side"] == "buy"]
    assert first[0]["trade_date"] == panel.index[1].strftime("%Y-%m-%d")
    assert first[0]["status"] == "skipped" and first[0]["reason"] == "suspended"
    filled = [t for t in result.trades if t["symbol"] == "A" and t["status"] == "filled"]
    assert filled
    assert filled[0]["trade_date"] == panel.index[2].strftime("%Y-%m-%d")


def test_a_pending_order_expires_after_the_retry_window(monkeypatch):
    monkeypatch.setattr(engine, "PENDING_DAYS", 2)
    panel = _flat_panel(days=8)
    suspended = pd.DataFrame(0.0, index=panel.index, columns=panel.columns)
    suspended.loc[panel.index[1] :, "A"] = 1.0
    panel.fields["is_suspended"] = suspended
    weights = pd.DataFrame(0.5, index=panel.index, columns=panel.columns)

    result = engine.simulate(make_spec(rebalance="monthly"), panel, weights, initial_cash=100_000.0)

    buys = [t for t in result.trades if t["symbol"] == "A" and t["side"] == "buy"]
    assert buys
    assert all(t["status"] == "skipped" for t in buys)
    # first attempt plus PENDING_DAYS retries, then the order is dropped
    assert len(buys) == 3


def test_buys_are_scaled_together_when_cash_cannot_cover_them_all():
    index = pd.date_range("2026-01-05", periods=6, freq="B")
    columns = ["A", "B"]
    close = pd.DataFrame(10.0, index=index, columns=columns)
    close.loc[index[2] :, :] = 20.0
    open_px = close.copy()
    open_px.loc[index[1], :] = 10.0
    limit_up = pd.DataFrame(np.inf, index=index, columns=columns)
    limit_up.loc[index[1], :] = 10.0
    panel = Panel(
        market="us",
        fields={
            "close": close,
            "open": open_px,
            "limit_up_price": limit_up,
            "factor": pd.DataFrame(1.0, index=index, columns=columns),
        },
        index=index,
        columns=columns,
        analysis_start=index[0],
        analysis_end=index[-1],
    )
    weights = pd.DataFrame(0.0, index=index, columns=columns)
    weights.loc[index[0], :] = 0.5

    result = engine.simulate(
        make_spec(
            market="us",
            universe="all",
            rebalance="monthly",
            constraints={"max_weight": 1.0, "max_holdings": 10, "skip_limit_moved": False},
            cost_model={
                "commission_bps": 0,
                "min_commission": 0,
                "stamp_duty_bps": 0,
                "slippage_bps": 0,
            },
        ),
        panel,
        weights,
        initial_cash=1_000.0,
    )

    # Day 1 was limit-up at the open, so nothing filled. On day 2 the open
    # doubled; the fixed 50-share orders would need 2,000 but only 1,000 is
    # left, so both are scaled to 25 instead of the first one taking all cash.
    filled = [t for t in result.trades if t["status"] == "filled"]
    assert {t["symbol"] for t in filled} == {"A", "B"}
    assert all(t["shares"] == pytest.approx(25.0) for t in filled)
    assert all(t["trade_date"] == index[2].strftime("%Y-%m-%d") for t in filled)


def test_a_holding_past_its_delist_date_is_closed_at_the_last_close():
    panel = _flat_panel(days=8)
    weights = pd.DataFrame(0.5, index=panel.index, columns=panel.columns)
    spec = make_spec(rebalance="monthly")

    result = engine.simulate(
        spec,
        panel,
        weights,
        initial_cash=100_000.0,
        delist_dates={"A": panel.index[3]},
    )

    exits = [
        t
        for t in result.trades
        if t["symbol"] == "A" and t["side"] == "sell" and t["reason"] == "delisted"
    ]
    assert exits
    assert exits[0]["trade_date"] == panel.index[4].strftime("%Y-%m-%d")
    assert exits[0]["price"] == pytest.approx(10.0)
    assert any("delisted" in item for item in result.warnings)
    assert result.equity["holdings"].iloc[-1] == 1


def test_a_holding_with_no_bar_for_a_long_time_is_reported(monkeypatch):
    monkeypatch.setattr(engine, "STALE_WARN_BARS", 5)
    panel = _flat_panel(days=12)
    close = panel.fields["close"].copy()
    close.loc[panel.index[6] :, "A"] = np.nan
    panel.fields["close"] = close
    weights = pd.DataFrame(0.5, index=panel.index, columns=panel.columns)

    result = engine.simulate(make_spec(rebalance="monthly"), panel, weights, initial_cash=100_000.0)

    assert any("has no bar since" in item for item in result.warnings)


# ── per-instrument rules: multiplier, margin, shorts ────────────────────


def _ruleset(panel, **overrides):
    from dataclasses import replace

    from backend.markets.rules import RuleSet, pure_ruleset

    base = pure_ruleset(panel.market, panel.columns)
    return RuleSet(
        market=panel.market,
        defaults=base.defaults,
        overrides={
            str(code): replace(base.for_symbol(str(code)), **overrides) for code in panel.columns
        },
    )


def _panel_for(prices, market="us", columns=("A",)):
    index = pd.date_range("2026-01-05", periods=len(prices), freq="B")
    close = pd.DataFrame({column: [float(p) for p in prices] for column in columns}, index=index)
    return Panel(
        market=market,
        fields={"close": close, "open": close.copy()},
        index=index,
        columns=list(columns),
        analysis_start=index[0],
        analysis_end=index[-1],
    )


def _flat_spec(market="us", **constraints):
    base = {
        "max_weight": 1.0,
        "max_holdings": 10,
        "skip_limit_moved": False,
    }
    base.update(constraints)
    return make_spec(
        market=market,
        universe="all",
        rebalance="monthly",
        constraints=base,
        cost_model={
            "commission_bps": 0,
            "min_commission": 0,
            "stamp_duty_bps": 0,
            "slippage_bps": 0,
        },
    )


def test_a_contract_multiplier_scales_pnl_not_cash():
    panel = _panel_for([2000, 2000, 2010, 2020, 2030, 2040], market="futures")
    ruleset = _ruleset(panel, lot_size=1, fractional=True, multiplier=100, margin_rate=0.1)
    weights = pd.DataFrame(0.0, index=panel.index, columns=panel.columns)
    weights.loc[panel.index[0], "A"] = 1.0

    result = engine.simulate(
        _flat_spec("futures"), panel, weights, initial_cash=1_000_000.0, rules=ruleset
    )

    buy = [t for t in result.trades if t["side"] == "buy" and t["status"] == "filled"][0]
    assert buy["shares"] == pytest.approx(5.0)  # 1,000,000 / (2,000 × 100)
    assert buy["amount"] == pytest.approx(1_000_000.0)
    assert result.equity["margin_used"].iloc[-1] > 0
    assert result.equity["equity"].iloc[-1] == pytest.approx(
        1_000_000.0 + (2040 - 2000) * 5.0 * 100
    )


def test_a_negative_target_opens_a_short_when_allowed():
    panel = _panel_for([10, 10, 9, 8, 7, 6])
    ruleset = _ruleset(panel, lot_size=1, fractional=True, shortable=True)
    weights = pd.DataFrame(0.0, index=panel.index, columns=panel.columns)
    weights.loc[panel.index[0], "A"] = -0.5

    result = engine.simulate(
        _flat_spec(allow_short=True, max_short_exposure=1.0),
        panel,
        weights,
        initial_cash=100_000.0,
        rules=ruleset,
    )

    sells = [t for t in result.trades if t["status"] == "filled" and t["side"] == "sell"]
    assert sells and sells[0]["position_effect"] == "open"
    assert result.equity["equity"].iloc[-1] > 100_000.0  # price fell, short profits


def test_a_negative_target_is_refused_when_the_instrument_is_not_shortable():
    panel = _panel_for([10, 10, 9, 8, 7, 6])
    ruleset = _ruleset(panel, lot_size=1, fractional=True, shortable=False)
    weights = pd.DataFrame(0.0, index=panel.index, columns=panel.columns)
    weights.loc[panel.index[0], "A"] = -0.5

    result = engine.simulate(
        _flat_spec(allow_short=True), panel, weights, initial_cash=100_000.0, rules=ruleset
    )

    assert not [t for t in result.trades if t["status"] == "filled"]
    assert any(t["reason"] == "short not allowed" for t in result.trades)


def test_margin_admission_refuses_an_order_the_equity_cannot_back():
    panel = _panel_for([20, 20, 20, 20, 20, 20], market="futures")
    ruleset = _ruleset(panel, lot_size=100, fractional=False, multiplier=1, margin_rate=1.0)
    weights = pd.DataFrame(0.0, index=panel.index, columns=panel.columns)
    weights.loc[panel.index[0], "A"] = 2.0

    result = engine.simulate(
        _flat_spec("futures"), panel, weights, initial_cash=1_000.0, rules=ruleset
    )

    assert not [t for t in result.trades if t["status"] == "filled"]
    assert any(t["reason"] == "insufficient margin" for t in result.trades)


def test_a_derived_limit_blocks_an_open_above_the_band(monkeypatch):
    monkeypatch.setattr(engine, "PENDING_DAYS", 0)
    panel = _panel_for([10, 11.5, 11.5, 11.5, 11.5, 11.5])
    ruleset = _ruleset(panel, lot_size=1, fractional=True, price_limit_pct=0.10)
    weights = pd.DataFrame(0.5, index=panel.index, columns=panel.columns)

    result = engine.simulate(_flat_spec(), panel, weights, initial_cash=100_000.0, rules=ruleset)

    first = [t for t in result.trades if t["side"] == "buy"][0]
    assert first["status"] == "skipped" and first["reason"] == "limit up"


def test_an_untradable_instrument_is_never_bought():
    panel = _panel_for([10, 10, 10, 10, 10, 10])
    ruleset = _ruleset(panel, lot_size=1, fractional=True, tradable=False)
    weights = pd.DataFrame(0.5, index=panel.index, columns=panel.columns)

    result = engine.simulate(_flat_spec(), panel, weights, initial_cash=100_000.0, rules=ruleset)

    assert any(t["reason"] == "not tradable" for t in result.trades)
    assert not [t for t in result.trades if t["status"] == "filled"]


def test_a_per_instrument_lot_controls_the_share_count():
    panel = _panel_for([100, 100, 100, 100, 100, 100], market="hk")
    ruleset = _ruleset(panel, lot_size=500, fractional=False)
    weights = pd.DataFrame(0.5, index=panel.index, columns=panel.columns)

    result = engine.simulate(
        _flat_spec("hk"), panel, weights, initial_cash=100_000.0, rules=ruleset
    )

    filled = [t for t in result.trades if t["status"] == "filled"]
    assert filled
    assert all(t["shares"] % 500 == 0 for t in filled)


def test_a_margin_call_liquidates_the_position():
    panel = _panel_for([2000, 2000, 100, 100, 100, 100], market="futures")
    ruleset = _ruleset(panel, lot_size=1, fractional=True, multiplier=100, margin_rate=0.1)
    weights = pd.DataFrame(0.0, index=panel.index, columns=panel.columns)
    weights.loc[panel.index[0], "A"] = 5.0  # 5× leverage

    result = engine.simulate(
        _flat_spec("futures"), panel, weights, initial_cash=100_000.0, rules=ruleset
    )

    assert any("margin call" in item for item in result.warnings)
    assert any(t["reason"] == "margin call" for t in result.trades)
