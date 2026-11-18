"""Operator semantics tests against pandas/known values."""

from __future__ import annotations

import numpy as np
import pandas as pd

from backend.factors.engine import ops


def _frame(values: list[list[float]]) -> pd.DataFrame:
    return pd.DataFrame(values, index=pd.date_range("2026-01-01", periods=len(values)), columns=["a", "b"])


def test_rolling_ops_use_min_periods_one():
    df = _frame([[1.0, 2.0], [2.0, 4.0], [3.0, 6.0]])
    expected = df.rolling(3, min_periods=1).mean()
    pd.testing.assert_frame_equal(ops.mean(df, 3), expected)
    pd.testing.assert_frame_equal(ops.std(df, 3), df.rolling(3, min_periods=1).std())


def test_ref_and_delta():
    df = _frame([[1.0, 2.0], [2.0, 4.0], [3.0, 6.0]])
    assert np.isnan(ops.ref(df, 1).iloc[0, 0])
    assert ops.ref(df, 1).iloc[1, 0] == 1.0
    assert ops.delta(df, 1).iloc[2, 0] == 1.0


def test_greater_is_maximum_and_less_is_minimum():
    left = _frame([[3.0, 1.0], [2.0, 5.0]])
    right = _frame([[1.0, 4.0], [2.0, 2.0]])
    pd.testing.assert_frame_equal(ops.greater(left, right), pd.DataFrame([[3.0, 4.0], [2.0, 5.0]], index=left.index, columns=left.columns))
    pd.testing.assert_frame_equal(ops.less(left, right), pd.DataFrame([[1.0, 1.0], [2.0, 2.0]], index=left.index, columns=left.columns))


def test_idxmax_is_one_based():
    df = _frame([[1.0, 5.0], [3.0, 4.0], [2.0, 6.0]])
    result = ops.idxmax(df, 3)
    assert result.iloc[1, 0] == 2.0  # 3.0 is the max of [1,3]
    assert result.iloc[2, 0] == 2.0  # 3.0 is still the max of [1,3,2]


def test_slope_resi_rsquare_on_a_line():
    df = pd.DataFrame({"a": [1.0, 2.0, 3.0, 4.0], "b": [4.0, 3.0, 2.0, 1.0]})
    slope = ops.slope(df, 4)
    resi = ops.resi(df, 4)
    rsq = ops.rsquare(df, 4)
    assert slope.iloc[-1, 0] == 1.0
    assert slope.iloc[-1, 1] == -1.0
    assert abs(resi.iloc[-1, 0]) < 1e-9
    assert rsq.iloc[-1, 0] == 1.0


def test_rank_matches_pandas_ties():
    df = pd.DataFrame({"a": [1.0, 2.0, 2.0], "b": [5.0, 4.0, 3.0]})
    expected = df.rolling(3, min_periods=1).rank(pct=True)
    pd.testing.assert_frame_equal(ops.rank(df, 3), expected)


def test_corr_masks_constant_windows():
    df = pd.DataFrame({"a": [1.0, 1.0, 1.0], "b": [1.0, 2.0, 3.0]})
    result = ops.corr(df, df, 3)
    assert result["a"].isna().all()


def test_ref_zero_returns_first_value():
    df = _frame([[1.0, 10.0], [2.0, 20.0], [3.0, 30.0]])
    result = ops.ref(df, 0)
    assert result["a"].tolist() == [1.0, 1.0, 1.0]
    assert result["b"].tolist() == [10.0, 10.0, 10.0]


def test_process_inf_replaces_inf_and_keeps_nan():
    from backend.factors.engine.processors import apply_processors

    frame = pd.DataFrame({"a": [1.0, np.inf, np.nan], "b": [2.0, 4.0, 6.0]})
    result = apply_processors(frame, ["process_inf"])
    assert result.iloc[1, 0] == 4.0  # cross-sectional mean of finite values on that date
    assert np.isnan(result.iloc[2, 0])
    assert result.iloc[0, 0] == 1.0
