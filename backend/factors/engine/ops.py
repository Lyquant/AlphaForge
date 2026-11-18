"""Vectorized operators over a date x instrument panel.

The panel is a wide DataFrame: index = trade dates, columns = ts_codes.
All rolling semantics follow pyqlib: `min_periods=1`, sample std, 1-based
IdxMax/IdxMin positions, and tail-aligned x positions for the regression ops.
"""

from __future__ import annotations

from typing import Any, TypeAlias, cast

import numpy as np
import pandas as pd

from backend.factors.engine.errors import ExpressionError

Frame: TypeAlias = pd.DataFrame


def _frame(value: Any, like: Frame | None = None) -> Frame:
    if isinstance(value, pd.DataFrame):  # type: ignore[misc]
        return value
    if like is None:
        raise ExpressionError("operator requires a panel-valued argument")
    return pd.DataFrame(float(value), index=like.index, columns=like.columns)


def _rolling(df: Frame, window: int) -> Any:
    return df.rolling(int(window), min_periods=1)


def ref(value: Any, lag: int) -> Any:
    if isinstance(value, Frame):  # type: ignore[misc]
        lag = int(lag)
        if lag == 0:
            first = value.iloc[0]
            return pd.DataFrame(
                np.tile(first.to_numpy(), (len(value), 1)),
                index=value.index,
                columns=value.columns,
            )
        return value.shift(lag)
    return value


def mean(value: Any, window: int) -> Frame:
    df = _frame(value)
    return cast(Frame, _rolling(df, window).mean())


def total(value: Any, window: int) -> Frame:
    df = _frame(value)
    return cast(Frame, _rolling(df, window).sum())


def maximum(value: Any, window: int) -> Frame:
    df = _frame(value)
    return cast(Frame, _rolling(df, window).max())


def minimum(value: Any, window: int) -> Frame:
    df = _frame(value)
    return cast(Frame, _rolling(df, window).min())


def std(value: Any, window: int) -> Frame:
    df = _frame(value)
    return cast(Frame, _rolling(df, window).std())


def quantile(value: Any, window: int, score: float) -> Frame:
    df = _frame(value)
    return cast(Frame, _rolling(df, window).quantile(float(score)))


def rank(value: Any, window: int) -> Frame:
    df = _frame(value)
    rolling = _rolling(df, window)
    if hasattr(rolling, "rank"):
        return cast(Frame, rolling.rank(pct=True))
    return cast(Frame, rolling.apply(_percentile_rank, raw=True))


def _percentile_rank(values: np.ndarray) -> float:
    if np.isnan(values[-1]):
        return np.nan
    valid = values[~np.isnan(values)]
    if valid.size == 0:
        return np.nan
    # pandas percentile rank (average method) / 100, matching pyqlib's fallback.
    s = pd.Series(valid)
    return float(s.rank(pct=True).iloc[-1])


def _rolling_sum(values: np.ndarray, window: int) -> np.ndarray:
    n = values.shape[0]
    cs = np.zeros((n + 1, values.shape[1]), dtype=np.float64)
    np.cumsum(values, axis=0, out=cs[1:])
    hi = np.arange(1, n + 1)
    lo = np.maximum(0, hi - window)
    return cast(np.ndarray, cs[hi] - cs[lo])


def _idx_extreme(values: np.ndarray, window: int, kind: str) -> np.ndarray:
    n, m = values.shape
    out = np.full((n, m), np.nan, dtype=np.float64)
    fn = np.argmax if kind == "max" else np.argmin
    if n >= window:
        windows = np.lib.stride_tricks.sliding_window_view(values, window, axis=0)
        out[window - 1 :] = fn(windows, axis=-1) + 1
    for t in range(min(window - 1, n)):
        out[t] = fn(values[: t + 1], axis=0) + 1
    valid = (~np.isnan(values)).astype(np.int64)
    counts = _rolling_sum(valid, window)
    out[counts == 0] = np.nan
    return out


def idxmax(value: Any, window: int) -> Frame:
    df = _frame(value)
    result = _idx_extreme(df.to_numpy(dtype=np.float64), int(window), "max")
    return pd.DataFrame(result, index=df.index, columns=df.columns)


def idxmin(value: Any, window: int) -> Frame:
    df = _frame(value)
    result = _idx_extreme(df.to_numpy(dtype=np.float64), int(window), "min")
    return pd.DataFrame(result, index=df.index, columns=df.columns)


def _regression(value: Any, window: int, kind: str) -> Frame:
    """Vectorized rolling OLS across all columns.

    x positions are tail-aligned: the newest observation has x=window and the
    oldest available in a partial window has x=window-count+1, matching
    pyqlib's incremental slope/resi/rsquare.
    """
    df = _frame(value)
    values = df.to_numpy(dtype=np.float64)
    n = values.shape[0]
    valid = ~np.isnan(values)
    vf = valid.astype(np.float64)
    j = np.arange(n, dtype=np.float64)[:, None]
    y = np.where(valid, values, 0.0)

    count = _rolling_sum(vf, window)
    sj = _rolling_sum(vf * j, window)
    sj2 = _rolling_sum(vf * j * j, window)
    sy = _rolling_sum(y, window)
    sy2 = _rolling_sum(y * y, window)
    sjy = _rolling_sum(y * j, window)

    base = (np.arange(n, dtype=np.float64) - window)[:, None]
    sx = sj - base * count
    sx2 = sj2 - 2.0 * base * sj + base * base * count
    sxy = sjy - base * sy
    denom = count * sx2 - sx * sx
    num = count * sxy - sx * sy

    with np.errstate(divide="ignore", invalid="ignore"):
        if kind == "slope":
            out = num / denom
        elif kind == "resi":
            slope = num / denom
            intercept = sy / count - slope * (sx / count)
            out = values - (slope * window + intercept)
        else:
            denom2 = denom * (count * sy2 - sy * sy)
            out = (num * num) / denom2
            rolling_std = df.rolling(window, min_periods=1).std().to_numpy()
            out[np.isclose(rolling_std, 0, atol=2e-05)] = np.nan

    out[~valid] = np.nan
    return pd.DataFrame(out, index=df.index, columns=df.columns)


def slope(value: Any, window: int) -> Frame:
    return _regression(value, window, "slope")


def resi(value: Any, window: int) -> Frame:
    return _regression(value, window, "resi")


def rsquare(value: Any, window: int) -> Frame:
    return _regression(value, window, "rsquare")


def corr(left: Any, right: Any, window: int) -> Frame:
    left_df = _frame(left)
    right_df = _frame(right, like=left_df)
    result = left_df.rolling(int(window), min_periods=1).corr(right_df)
    left_std = left_df.rolling(int(window), min_periods=1).std()
    right_std = right_df.rolling(int(window), min_periods=1).std()
    mask = np.isclose(left_std, 0, atol=2e-05) | np.isclose(right_std, 0, atol=2e-05)
    return result.mask(mask)


def delta(value: Any, lag: int) -> Any:
    if isinstance(value, Frame):  # type: ignore[misc]
        return value - value.shift(int(lag))
    return 0.0


def absolute(value: Any) -> Any:
    return np.abs(value)


def log(value: Any) -> Any:
    return np.log(value)


def sign(value: Any) -> Any:
    return np.sign(value)


def power(value: Any, exponent: Any) -> Any:
    return np.power(value, exponent)


def greater(left: Any, right: Any) -> Any:
    return np.maximum(left, right)


def less(left: Any, right: Any) -> Any:
    return np.minimum(left, right)


__all__ = [
    "absolute",
    "corr",
    "delta",
    "greater",
    "idxmax",
    "idxmin",
    "less",
    "log",
    "maximum",
    "mean",
    "minimum",
    "power",
    "quantile",
    "rank",
    "ref",
    "resi",
    "rsquare",
    "sign",
    "slope",
    "std",
    "total",
]
