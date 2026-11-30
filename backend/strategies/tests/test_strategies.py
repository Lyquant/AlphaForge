"""Tests for the strategies module — specification rules and target weights."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backend.strategies import signals
from backend.strategies.spec import StrategyError, StrategySpec


def make_spec(**overrides) -> StrategySpec:
    payload = {
        "name": "test",
        "expression": "Mean($close, 5)",
        "market": "cn_a",
        "universe": "stocks",
        "direction": "higher_is_long",
        "rebalance": "weekly",
        "selection": {"mode": "top_n", "top_n": 2},
        "weighting": "equal",
        "constraints": {"max_weight": 1.0, "max_holdings": 10},
        "cost_model": {
            "commission_bps": 0,
            "min_commission": 0,
            "stamp_duty_bps": 0,
            "slippage_bps": 0,
        },
    }
    payload.update(overrides)
    return StrategySpec.from_dict(payload)


@pytest.fixture
def values() -> pd.DataFrame:
    index = pd.date_range("2026-01-01", periods=4, freq="B")
    columns = ["A", "B", "C", "D"]
    frame = pd.DataFrame(
        [
            [1.0, 2.0, 3.0, 4.0],
            [4.0, 3.0, 2.0, 1.0],
            [1.0, np.nan, 3.0, 4.0],
            [2.0, 2.0, 2.0, 2.0],
        ],
        index=index,
        columns=columns,
    )
    return frame


# ── specification ──────────────────────────────────────────────────────


def test_spec_defaults_are_complete():
    spec = StrategySpec.from_dict({"name": "s", "expression": "Mean($close, 5)"})
    spec.validate()
    assert spec.selection.mode == "top_n"
    assert spec.weighting == "equal"
    assert spec.rebalance == "weekly"
    assert spec.cost_model.commission_bps == 2.5


def test_spec_rejects_invalid_values():
    with pytest.raises(StrategyError):
        make_spec(direction="sideways").validate()
    with pytest.raises(StrategyError):
        make_spec(rebalance="hourly").validate()
    with pytest.raises(StrategyError):
        make_spec(weighting="magic").validate()
    with pytest.raises(StrategyError):
        make_spec(expression="Mean($close, 5").validate()
    with pytest.raises(StrategyError):
        make_spec(expression="").validate()
    with pytest.raises(StrategyError):
        make_spec(selection={"mode": "top_n", "top_n": 0}).validate()
    with pytest.raises(StrategyError):
        make_spec(constraints={"max_weight": 0}).validate()


def test_spec_round_trips():
    spec = make_spec()
    payload = spec.to_dict()
    again = StrategySpec.from_dict(payload)
    assert again.to_dict() == payload


def test_cost_model_costs():
    spec = make_spec(
        cost_model={
            "commission_bps": 2.5,
            "min_commission": 5.0,
            "stamp_duty_bps": 5.0,
            "slippage_bps": 0,
        }
    )
    assert spec.cost_model.buy_cost(100_000) == pytest.approx(25.0)
    assert spec.cost_model.sell_cost(100_000) == pytest.approx(75.0)
    assert spec.cost_model.buy_cost(100) == pytest.approx(5.0)


# ── signals ────────────────────────────────────────────────────────────


def test_rebalance_dates_frequency():
    index = pd.date_range("2026-01-01", periods=40, freq="B")
    assert len(signals.rebalance_dates(index, "daily")) == 40
    weekly = sorted(signals.rebalance_dates(index, "weekly"))
    assert len(weekly) == 9
    assert len({(s.isocalendar().year, s.isocalendar().week) for s in weekly}) == 9
    monthly = sorted(signals.rebalance_dates(index, "monthly"))
    assert len(monthly) == 2
    # The first trading day of each month in the window.
    assert monthly[0] == index[0]
    assert monthly[1].month == 2


def test_intraday_intervals_are_validated_against_the_market():
    from backend.strategies.spec import StrategyError

    make_spec(interval="1H").validate()
    with pytest.raises(StrategyError):
        make_spec(market="cn_a", interval="4H").validate()


def test_intraday_rebalance_anchors_once_per_trading_day():
    index = pd.DatetimeIndex(
        [
            "2026-01-05 01:30",
            "2026-01-05 02:30",
            "2026-01-05 03:30",
            "2026-01-06 01:30",
            "2026-01-06 02:30",
            "2026-01-12 01:30",
        ]
    )
    daily = signals.rebalance_dates(index, "daily", market="cn_a", interval="1H")
    assert sorted(daily) == [index[0], index[3], index[5]]
    weekly = signals.rebalance_dates(index, "weekly", market="cn_a", interval="1H")
    assert sorted(weekly) == [index[0], index[5]]
    monthly = signals.rebalance_dates(index, "monthly", market="cn_a", interval="1H")
    assert sorted(monthly) == [index[0]]


def test_intraday_rebalance_uses_the_venue_day_not_the_utc_day():
    # 16:30 UTC is 00:30 the next day in Shanghai; both bars belong to one
    # trading day on the venue clock.
    index = pd.DatetimeIndex(["2026-01-05 16:30", "2026-01-06 01:30"])
    daily = signals.rebalance_dates(index, "daily", market="cn_a", interval="1H")
    assert sorted(daily) == [index[0]]


def test_target_weights_respect_a_point_in_time_membership_mask():
    index = pd.date_range("2026-01-05", periods=2, freq="B")
    values = pd.DataFrame({"A": [1.0, 1.0], "B": [2.0, 2.0]}, index=index)
    eligible = pd.DataFrame({"A": [True, True], "B": [False, True]}, index=index)
    weights = signals.target_weights(make_spec(), values, eligible=eligible)
    assert weights.loc[index[0], "B"] == 0
    assert weights.loc[index[0], "A"] == pytest.approx(1.0)
    assert weights.loc[index[1], "A"] == pytest.approx(0.5)


def test_hong_kong_stamp_duty_applies_to_buys_as_well():
    spec = make_spec(
        market="hk",
        cost_model={
            "commission_bps": 0,
            "min_commission": 0,
            "stamp_duty_bps": 10,
            "slippage_bps": 0,
        },
    )
    assert spec.cost_model.stamp_duty_both_sides is True
    assert spec.cost_model.buy_cost(10_000) == pytest.approx(10.0)
    assert spec.cost_model.sell_cost(10_000) == pytest.approx(10.0)


def test_adjusted_lot_rounding_uses_raw_shares():
    from backend.markets.rules import TradingRules

    rules = TradingRules(market="cn_a", symbol="600000.SH", lot_size=100)
    for method in (rules.round_adjusted_qty, rules.floor_adjusted_qty):
        quantity = method(155.0, 1.5)
        assert (quantity * 1.5) % 100 == pytest.approx(0)
        assert (quantity * 1.5) <= 232.5


def test_research_state_projects_a_raw_book_into_adjusted_units():
    from backend.backtest.engine import PortfolioState
    from backend.factors.engine.panel import Panel
    from backend.strategies import service

    index = pd.DatetimeIndex(["2026-01-05"])
    close = pd.DataFrame({"A": [10.0]}, index=index)
    panel = Panel(
        market="cn_a",
        fields={"close": close},
        index=index,
        columns=["A"],
        analysis_start=index[0],
        analysis_end=index[-1],
    )
    state = PortfolioState(
        signal_date=index[0],
        pos=0,
        cash=1000.0,
        holdings={"A": 100.0},
        avg_cost={"A": 4.0},
        prices={"A": 5.0},
        portfolio_value=1500.0,
    )
    converted = service.research_state(state, panel)
    assert converted.holdings["A"] == pytest.approx(50.0)
    assert converted.avg_cost["A"] == pytest.approx(8.0)
    assert converted.prices["A"] == pytest.approx(10.0)
    assert converted.cash == 1000.0
    # The economic value is unchanged: raw 100 × 5 == research 50 × 10.
    assert converted.holdings["A"] * converted.prices["A"] == pytest.approx(500.0)


def test_scheduled_daily_callback_fires_once_per_intraday_day():
    from backend.strategies import code_runtime

    index = pd.DatetimeIndex(
        ["2026-01-05 01:30", "2026-01-05 02:30", "2026-01-06 01:30", "2026-01-06 02:30"]
    )
    manifest = {"schedules": [{"kind": "daily", "callback": "rebalance"}]}
    dates = code_runtime.scheduled_dates(index, manifest, market="cn_a", interval="1H")
    assert sorted(dates) == [index[0], index[2]]
    assert dates[index[0]] == ["rebalance"]


def test_target_weights_pick_the_top_names(values):
    spec = make_spec()
    weights = signals.target_weights(spec, values)
    first = weights.iloc[0]
    assert set(first[first > 0].index) == {"C", "D"}
    assert first["C"] == pytest.approx(0.5)
    assert first["D"] == pytest.approx(0.5)
    assert first["A"] == 0.0


def test_target_weights_follow_the_direction(values):
    spec = make_spec(direction="lower_is_long")
    weights = signals.target_weights(spec, values)
    first = weights.iloc[0]
    assert set(first[first > 0].index) == {"A", "B"}


def test_quantile_selection(values):
    spec = make_spec(selection={"mode": "quantile", "quantile": 0.5})
    weights = signals.target_weights(spec, values)
    first = weights.iloc[0]
    # 4 valid names, top half → the two best.
    assert set(first[first > 0].index) == {"C", "D"}


def test_max_weight_caps_the_exposure(values):
    spec = make_spec(
        selection={"mode": "top_n", "top_n": 2},
        constraints={"max_weight": 0.3, "max_holdings": 10},
    )
    weights = signals.target_weights(spec, values)
    assert weights.to_numpy().max() <= 0.3 + 1e-9
    # Two names cannot absorb 100% under a 30% cap — the rest stays in cash.
    assert weights.iloc[0].sum() == pytest.approx(0.6, abs=1e-6)


def test_nan_values_are_not_selected(values):
    spec = make_spec(selection={"mode": "top_n", "top_n": 4})
    weights = signals.target_weights(spec, values)
    third = weights.iloc[2]
    assert third["B"] == 0.0
    # Three valid names on that date (B is NaN).
    assert third["A"] == pytest.approx(1 / 3)


def test_liquidity_filter_removes_illiquid_names(values):
    liquidity = pd.DataFrame(1e9, index=values.index, columns=values.columns)
    liquidity["D"] = 1.0
    spec = make_spec(
        selection={"mode": "top_n", "top_n": 2},
        constraints={"max_weight": 1.0, "max_holdings": 10, "min_amount": 1000},
    )
    weights = signals.target_weights(spec, values, liquidity=liquidity)
    assert "D" not in weights.columns[weights.iloc[0] > 0]


def test_limit_up_names_are_skipped(values):
    limit_up = pd.DataFrame(0.0, index=values.index, columns=values.columns)
    limit_up["D"] = 1.0
    spec = make_spec(
        selection={"mode": "top_n", "top_n": 2},
        constraints={"max_weight": 1.0, "max_holdings": 10, "skip_limit_moved": True},
    )
    weights = signals.target_weights(spec, values, limit_up=limit_up)
    assert "D" not in weights.columns[weights.iloc[0] > 0]


def test_score_weighting_is_proportional(values):
    spec = make_spec(
        selection={"mode": "top_n", "top_n": 2},
        weighting="score",
        constraints={"max_weight": 1.0, "max_holdings": 10},
    )
    weights = signals.target_weights(spec, values)
    first = weights.iloc[0]
    # Scores 3 and 4 → shifted to 0 and 1 → all weight on the best name.
    assert first["D"] == pytest.approx(1.0)
    assert first["C"] == pytest.approx(0.0)


def test_inverse_volatility_weighting_prefers_calmer_names():
    index = pd.date_range("2026-01-01", periods=40, freq="B")
    columns = ["A", "B"]
    close = pd.DataFrame(10.0, index=index, columns=columns)
    close["A"] = 10 + np.linspace(0, 1, 40) + np.random.default_rng(1).normal(0, 0.01, 40)
    close["B"] = 10 + np.random.default_rng(2).normal(0, 0.4, 40).cumsum()
    volatility = signals.inverse_volatility(close, window=20)
    values = pd.DataFrame(1.0, index=index, columns=columns)
    spec = make_spec(
        selection={"mode": "top_n", "top_n": 2},
        weighting="inverse_vol",
        constraints={"max_weight": 1.0, "max_holdings": 10},
    )
    weights = signals.target_weights(spec, values, volatility=volatility)
    last = weights.iloc[-1]
    assert last["A"] > last["B"]


def test_registry_keeps_the_market_dimensions():
    from backend.strategies import service

    row = service.create_strategy(
        StrategySpec.from_dict(
            {
                "name": "us round trip",
                "expression": "Mean($close, 5)",
                "market": "us",
                "universe": "all",
                "interval": "1d",
                "selection": {"mode": "top_n", "top_n": 3},
                "cost_model": {"commission_bps": 0, "min_commission": 0, "stamp_duty_bps": 0},
            }
        )
    )
    try:
        spec = service.load_spec(row["strategy_id"])
        assert (spec.market, spec.universe, spec.interval) == ("us", "all", "1d")
    finally:
        service.delete_strategy(row["strategy_id"])


def test_weekly_rebalance_dates_are_calendar_anchored():
    index = pd.date_range("2025-11-03", periods=80, freq="B")
    start = pd.Timestamp("2026-01-05")
    short = signals.rebalance_dates(index[-50:], "weekly", start=start)
    long = signals.rebalance_dates(index, "weekly", start=start)
    assert short == long
    assert start in long
    assert all(stamp >= start for stamp in long)
    weeks = {(stamp.isocalendar().year, stamp.isocalendar().week) for stamp in long}
    assert len(weeks) == len(long)


def test_monthly_rebalance_deploys_when_the_window_starts_mid_month():
    index = pd.date_range("2025-11-03", periods=80, freq="B")
    start = pd.Timestamp("2026-01-14")
    dates = signals.rebalance_dates(index, "monthly", start=start)
    assert start in dates
    assert pd.Timestamp("2026-02-02") in dates


def test_is_rebalance_day_uses_calendar_anchors_not_every_tick():
    from backend.factors.engine.panel import Panel
    from backend.strategies import service

    index = pd.date_range("2026-01-05", periods=10, freq="B")  # two full weeks
    close = pd.DataFrame(1.0, index=index, columns=["A"])
    panel = Panel(
        market="cn_a",
        fields={"close": close},
        index=index,
        columns=["A"],
        analysis_start=index[0],
        analysis_end=index[-1],
    )
    spec = make_spec(rebalance="weekly")
    assert service.is_rebalance_day(spec, panel, index[0])
    assert not service.is_rebalance_day(spec, panel, index[1])
    assert service.is_rebalance_day(spec, panel, index[5])


def test_sector_cap_limits_each_industry_and_keeps_cash_when_needed():
    weights = pd.DataFrame([[0.5, 0.3, 0.2]], columns=["A", "B", "C"])
    capped = signals._apply_sector_cap(weights, {"A": "bank", "B": "bank", "C": "tech"}, 0.4)
    assert float(capped[["A", "B"]].sum(axis=1).iloc[0]) <= 0.4 + 1e-9
    assert float(capped["C"].iloc[0]) <= 0.4 + 1e-9
    assert float(capped.sum(axis=1).iloc[0]) <= 1.0 + 1e-9


def test_spec_carries_benchmark_and_sector_cap():
    spec = StrategySpec.from_dict(
        {
            "name": "sector",
            "expression": "$close",
            "benchmark": "000300.SH",
            "constraints": {"max_sector_weight": 0.25},
        }
    )
    spec.validate()
    assert spec.benchmark == "000300.SH"
    assert spec.constraints.max_sector_weight == 0.25


def test_spec_rejects_invalid_sector_cap():
    spec = StrategySpec.from_dict(
        {
            "name": "sector",
            "expression": "$close",
            "constraints": {"max_sector_weight": 1.5},
        }
    )
    with pytest.raises(StrategyError):
        spec.validate()
