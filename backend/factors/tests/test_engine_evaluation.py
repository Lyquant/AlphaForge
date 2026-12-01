"""Evaluation math tests on synthetic panels."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backend.factors.engine import evaluation


def _panel(values: list[list[float]], index: pd.DatetimeIndex, columns: list[str]) -> pd.DataFrame:
    return pd.DataFrame(values, index=index, columns=columns)


def test_ic_and_rank_ic_are_cross_sectional():
    index = pd.date_range("2026-01-01", periods=2)
    columns = ["a", "b", "c", "d"]
    factor = _panel([[1, 2, 3, 4], [4, 3, 2, 1]], index, columns)
    label = _panel([[1, 2, 3, 4], [1, 2, 3, 4]], index, columns)

    ic, rank_ic = evaluation.ic_series(factor, label)
    assert np.allclose(ic.dropna().to_numpy(), [1.0, -1.0])
    assert np.allclose(rank_ic.dropna().to_numpy(), [1.0, -1.0])

    summary = evaluation.summarize_ic(ic, rank_ic)
    assert summary["n_dates"] == 2
    assert summary["ic_mean"] == 0.0
    assert summary["ic_positive_ratio"] == 0.5


def test_long_short_uses_top_and_bottom_quantiles():
    index = pd.date_range("2026-01-01", periods=1)
    columns = ["a", "b", "c", "d"]
    factor = _panel([[1, 2, 3, 4]], index, columns)
    label = _panel([[0.01, 0.02, 0.03, 0.04]], index, columns)
    rows = evaluation.long_short(factor, label, quantile=0.25)
    assert len(rows) == 1
    assert rows[0]["long"] == 0.04
    assert rows[0]["short"] == 0.01
    assert abs(rows[0]["ls"] - 0.03) < 1e-12


def test_forward_returns_and_cumulative():
    index = pd.date_range("2026-01-01", periods=3)
    close = _panel([[10.0], [11.0], [12.1]], index, ["a"])
    fwd = evaluation.forward_returns(close, 1)
    assert abs(fwd.iloc[0, 0] - 0.1) < 1e-12
    rows = [{"date": index[0], "ls": 0.1}, {"date": index[1], "ls": -0.1}]
    cumulative, nav = evaluation.cumulative(rows)
    assert abs(cumulative[-1]["cumulative"] - (1.1 * 0.9 - 1)) < 1e-12
    assert abs(nav[-1]["LS"] - cumulative[-1]["cumulative"]) < 1e-12


def test_group_returns_follow_the_factor_order():
    index = pd.date_range("2026-01-01", periods=3)
    columns = [f"s{i}" for i in range(10)]
    factor = pd.DataFrame([list(range(10))] * 3, index=index, columns=columns, dtype=float)
    label = factor / 100.0

    rows = evaluation.group_returns(factor, label, n_groups=5)
    assert len(rows) == 3
    means = [rows[0][f"g{k}"] for k in range(1, 6)]
    assert means == sorted(means)
    assert evaluation.group_monotonicity(rows, 5) == pytest.approx(1.0)

    reversed_rows = evaluation.group_returns(-factor, label, n_groups=5)
    assert evaluation.group_monotonicity(reversed_rows, 5) == pytest.approx(-1.0)


def test_annualization_uses_the_requested_bars_per_year():
    returns = pd.Series([0.01, -0.005, 0.02, 0.0])
    daily = evaluation.leg_stats(returns, bars_per_year=252)
    hourly = evaluation.leg_stats(returns, bars_per_year=1008)
    assert hourly["sharpe"] == pytest.approx(daily["sharpe"] * 2)


def test_group_turnover_is_one_when_the_order_reverses():
    index = pd.date_range("2026-01-01", periods=2)
    columns = [f"s{i}" for i in range(10)]
    factor = pd.DataFrame(
        [list(range(10)), list(range(9, -1, -1))], index=index, columns=columns, dtype=float
    )
    label = factor / 100.0
    turnover = evaluation.group_turnover(factor, label, n_groups=5)
    # Reversing the cross-section maps the middle bucket onto itself and moves
    # every other bucket to a different one: (4×1 + 0)/5 = 0.8.
    assert turnover["average"] == pytest.approx(0.8)
    assert turnover["by_group"]["G3"] == pytest.approx(0.0)
    assert turnover["by_group"]["G1"] == pytest.approx(1.0)


def test_rolling_and_yearly_ic():
    index = pd.date_range("2024-01-01", periods=500, freq="D")
    ic = pd.Series(0.02, index=index)
    rolling = evaluation.rolling_ic(ic, window=60)
    assert rolling
    assert rolling[-1]["ic"] == pytest.approx(0.02)

    yearly = evaluation.yearly_stats(ic)
    assert [row["year"] for row in yearly] == [2024, 2025]
    assert sum(row["n_dates"] for row in yearly) == 500
    assert all(row["ic_mean"] == pytest.approx(0.02) for row in yearly)


def test_report_shape_and_quality_score():
    index = pd.date_range("2026-01-01", periods=30)
    columns = ["a", "b", "c", "d"]
    rng = np.random.default_rng(0)
    factor = pd.DataFrame(rng.normal(size=(30, 4)), index=index, columns=columns)
    close = pd.DataFrame(
        np.cumprod(1 + rng.normal(0.0005, 0.01, size=(30, 4)), axis=0),
        index=index,
        columns=columns,
    )
    payload = evaluation.report(factor=factor, close=close, forward_period=1)
    for key in ("ic_stats", "ic_series", "ls_cumulative", "group_summary", "risk", "stats"):
        assert key in payload
    assert 0 <= payload["ic_stats"]["quality_score"] <= 100
    assert payload["stats"]["total_dates"] > 0
