"""Pool weight suggestions from a synthetic IC history."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backend.factors import pool_optimize, pools


def _snapshot() -> dict:
    return {
        "pool_id": "pool-test",
        "market": "cn_a",
        "universe": "all",
        "interval": "1d",
        "members": [
            {"factor_name": "high_ic", "direction": "higher_is_long"},
            {"factor_name": "low_ic", "direction": "higher_is_long"},
        ],
    }


def _frame(low_ic: float = 0.01) -> pd.DataFrame:
    index = pd.date_range("2026-01-01", periods=40)
    pattern = np.array([1, -1] * 20)
    high = 0.03 + 0.02 * pattern
    low = low_ic + 0.02 * np.roll(pattern, 1)
    return pd.DataFrame({"high_ic": high, "low_ic": low}, index=index)


def test_max_icir_favours_the_higher_ic_member(monkeypatch):
    monkeypatch.setattr(pool_optimize, "_ic_frame", lambda snapshot, names: _frame())
    weights, dates = pool_optimize.optimize_weights(_snapshot(), "max_icir")
    assert dates == 40
    assert weights.sum() == pytest.approx(1.0)
    assert weights[0] > weights[1]


def test_risk_parity_is_inverse_volatility(monkeypatch):
    index = pd.date_range("2026-01-01", periods=40)
    frame = pd.DataFrame(
        {
            "high_ic": 0.03 + 0.01 * np.array([1, -1] * 20),
            "low_ic": 0.01 + 0.02 * np.array([1, -1] * 20),
        },
        index=index,
    )
    monkeypatch.setattr(pool_optimize, "_ic_frame", lambda snapshot, names: frame)
    weights, _ = pool_optimize.optimize_weights(_snapshot(), "risk_parity")
    # The second member has twice the volatility, so it gets half the weight.
    assert weights[0] / weights[1] == pytest.approx(2.0, rel=1e-6)


def test_unknown_optimizer_is_rejected():
    with pytest.raises(pools.PoolError):
        pool_optimize.optimize_pool("pool-test", method="sharpe")


def test_apply_writes_manual_weights_as_a_new_pool_version():
    from datetime import date, timedelta

    from backend.core.db import execute

    for name in ("opt_a", "opt_b"):
        execute(
            "INSERT INTO factor_registry (factor_id, factor_name, expression) "
            "VALUES (%s, %s, '$close')",
            (f"FAC-{name.upper()}", name),
        )
    pool = pools.create_pool(
        "optimizer pool",
        market="cn_a",
        universe="stocks",
        interval="1d",
        members=[{"factor_name": "opt_a"}, {"factor_name": "opt_b"}],
    )
    start = date(2026, 1, 1)
    pattern = [1, -1] * 20
    for index, sign in enumerate(pattern):
        execute(
            "INSERT INTO factor_ic_timeseries "
            "(factor_name, market, universe, interval, date, ic_value) "
            "VALUES (%s, 'cn_a', 'stocks', '1d', %s, %s)",
            ("opt_a", start + timedelta(days=index), 0.03 + 0.01 * sign),
        )
        execute(
            "INSERT INTO factor_ic_timeseries "
            "(factor_name, market, universe, interval, date, ic_value) "
            "VALUES (%s, 'cn_a', 'stocks', '1d', %s, %s)",
            ("opt_b", start + timedelta(days=index), 0.01 + 0.02 * sign),
        )

    result = pool_optimize.optimize_pool(pool["pool_id"], method="risk_parity", apply=True)
    assert result["applied"] is True
    assert sum(member["weight"] for member in result["members"]) == pytest.approx(1.0)

    updated = pools.get_pool(pool["pool_id"])
    assert updated is not None
    assert updated["weighting"] == "manual"
    assert updated["current_version"] == 2
    weights = {member["factor_name"]: member["weight"] for member in updated["members"]}
    assert weights["opt_a"] == pytest.approx(2 / 3, abs=1e-4)
    assert weights["opt_b"] == pytest.approx(1 / 3, abs=1e-4)
