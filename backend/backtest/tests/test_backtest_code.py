"""Backtest engine seam for code strategies (target provider)."""

from __future__ import annotations

import pandas as pd
import pytest

from backend.backtest import engine
from backend.factors.engine.panel import Panel
from backend.strategies import code_runtime
from backend.strategies.spec import StrategyError, StrategySpec


def _panel(days: int = 8) -> Panel:
    index = pd.date_range("2024-01-01", periods=days, freq="B")
    columns = ["600000.SH", "600001.SH"]
    close = pd.DataFrame(
        {
            "600000.SH": [10 + i for i in range(days)],
            "600001.SH": [20 + i for i in range(days)],
        },
        index=index,
    )
    return Panel(
        market="cn_a",
        fields={"close": close, "open": close.copy()},
        index=index,
        columns=columns,
        analysis_start=index[0],
        analysis_end=index[-1],
    )


def _spec() -> StrategySpec:
    return StrategySpec.from_dict({"name": "code-seam", "expression": "close"})


def test_provider_runs_only_on_decision_dates_and_executes_next_open():
    panel = _panel()
    spec = _spec()
    calls: list[engine.PortfolioState] = []
    decision_dates = {panel.index[2]: ["handle_data"], panel.index[4]: ["handle_data"]}

    def provider(state, callbacks):
        calls.append(state)
        assert callbacks == ["handle_data"]
        return engine.TargetDecision(
            weights=pd.Series({"600000.SH": 0.5}, dtype=float),
            reasons={"600000.SH": "trend"},
        )

    result = engine.simulate(
        spec,
        panel,
        None,
        initial_cash=100_000.0,
        target_provider=provider,
        decision_dates=decision_dates,
    )

    assert [state.signal_date for state in calls] == [panel.index[2], panel.index[4]]
    dates = {trade["trade_date"] for trade in result.trades}
    assert panel.index[3].strftime("%Y-%m-%d") in dates
    assert panel.index[5].strftime("%Y-%m-%d") in dates
    filled = [trade for trade in result.trades if trade["status"] == "filled"]
    assert filled and all(trade["reason"] == "trend" for trade in filled)
    assert not result.targets.empty
    assert result.targets.loc[panel.index[2], "600000.SH"] == pytest.approx(0.5)


def test_provider_sees_holdings_after_the_previous_execution():
    panel = _panel()
    spec = _spec()
    seen: list[dict] = []
    decision_dates = {panel.index[2]: ["handle_data"], panel.index[4]: ["handle_data"]}

    def provider(state, callbacks):
        seen.append(dict(state.holdings))
        return engine.TargetDecision(weights=pd.Series({"600000.SH": 0.5}, dtype=float))

    engine.simulate(
        spec,
        panel,
        None,
        initial_cash=100_000.0,
        target_provider=provider,
        decision_dates=decision_dates,
    )

    assert seen[0] == {}
    assert seen[1].get("600000.SH", 0) > 0


def test_provider_failure_stops_the_run():
    panel = _panel()
    spec = _spec()

    def provider(state, callbacks):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        engine.simulate(
            spec,
            panel,
            None,
            initial_cash=100_000.0,
            target_provider=provider,
            decision_dates={panel.index[2]: ["handle_data"]},
        )


def test_should_stop_cancels_before_the_next_decision():
    panel = _panel()
    spec = _spec()

    def provider(state, callbacks):
        return engine.TargetDecision(weights=pd.Series({"600000.SH": 0.5}, dtype=float))

    with pytest.raises(StrategyError, match="cancelled"):
        engine.simulate(
            spec,
            panel,
            None,
            initial_cash=100_000.0,
            target_provider=provider,
            decision_dates={panel.index[2]: ["handle_data"]},
            should_stop=lambda: True,
        )


CODE = """
def initialize(context):
    g.symbol = "600000.SH"
    context.set_universe([g.symbol])
    context.set_warmup(2)

def handle_data(context, data):
    bars = get_history(2, "1d", "close", g.symbol)
    if len(bars) < 2:
        return
    order_target_percent(g.symbol, 0.5, reason="code")
"""


def test_simulate_end_to_end_with_a_real_code_runtime():
    panel = _panel()
    manifest = code_runtime.compile_manifest(CODE, market="cn_a", interval="1d")

    spec = StrategySpec.from_dict({"name": "code-e2e", "expression": "close"})
    spec.engine = "code"
    spec.code = CODE
    spec.manifest = manifest
    runtime = code_runtime.CodeRuntime(spec, panel)
    try:
        dates = code_runtime.scheduled_dates(
            panel.index, manifest, warmup=2, start=panel.index[0], end=panel.index[-1]
        )
        result = engine.simulate(
            spec,
            panel,
            None,
            initial_cash=100_000.0,
            target_provider=runtime.decide,
            decision_dates=dates,
        )
    finally:
        runtime.close()

    assert not result.equity.empty
    assert result.metrics["trade_count"] > 0
    assert any(trade["reason"] == "code" for trade in result.trades)


INDICATOR_CODE = """
def initialize(context):
    g.symbol = "600000.SH"
    context.set_universe([g.symbol])
    context.subscribe(frequency="1d", fields=["close"])
    context.use_indicator("ma", {"window": 3})
    context.set_warmup(1)

def handle_data(context, data):
    ma = get_indicator("ma", g.symbol)
    if len(ma) == 0:
        return
    close = data.current(g.symbol, "close")
    target = 0.5 if close > float(ma["ma"].iloc[-1]) else 0.0
    order_target_percent(g.symbol, target, reason="ma_trend")
"""


def test_code_strategy_trades_on_a_library_indicator():
    panel = _panel(10)
    manifest = code_runtime.compile_manifest(INDICATOR_CODE)
    spec = StrategySpec(
        name="indicator-seam",
        expression="",
        engine="code",
        code=INDICATOR_CODE,
        code_hash=code_runtime.hash_code(INDICATOR_CODE),
        manifest=manifest,
    )
    runtime = code_runtime.CodeRuntime(spec, panel)
    try:
        decisions = code_runtime.scheduled_dates(panel.index, manifest, warmup=1)
        result = engine.simulate(
            spec,
            panel,
            None,
            initial_cash=100_000.0,
            target_provider=runtime.decide,
            decision_dates=decisions,
        )
    finally:
        runtime.close()
    assert not result.targets.empty
    assert result.targets["600000.SH"].max() > 0


def test_provider_values_a_gapped_holding_at_its_last_close():
    panel = _panel()
    close = panel.fields["close"].copy()
    close.loc[panel.index[3], "600000.SH"] = float("nan")
    panel.fields["close"] = close
    seen: dict = {}

    def provider(state, callbacks):
        if state.signal_date == panel.index[3]:
            seen["prices"] = dict(state.prices)
            seen["value"] = state.portfolio_value
        return engine.TargetDecision(weights=pd.Series({"600000.SH": 0.5}, dtype=float))

    engine.simulate(
        _spec(),
        panel,
        None,
        initial_cash=100_000.0,
        target_provider=provider,
        decision_dates={panel.index[1]: ["handle_data"], panel.index[3]: ["handle_data"]},
    )

    # The bar for the decision day is missing; the holding is still worth its
    # last close, exactly as the equity curve marks it.
    assert seen["prices"]["600000.SH"] == pytest.approx(close.loc[panel.index[2], "600000.SH"])
    assert seen["value"] > 95_000.0
