"""Price-volume factor computation — fully NumPy vectorized.

Input: dict of 2D arrays (n_dates, n_symbols) with column names:
  close, open, high, low, volume, [amount]

Output: dict of 2D arrays (n_dates, n_symbols) with factor names.
"""

import numpy as np
from backend.factors.numpy_ops import (
    rolling_mean, rolling_std, rolling_min, rolling_max,
    rolling_corr, rolling_var,
    pct_change, diff, shift, ewm_mean, cumsum, sign, clip, abs as np_abs,
)


def compute_momentum_numpy(close: np.ndarray) -> dict[str, np.ndarray]:
    """Momentum factors — ROC over various windows."""
    factors = {}
    for window in [5, 10, 20, 30, 60]:
        factors[f"roc_{window}"] = pct_change(close, window)
    return factors


def compute_reversal_numpy(
    close: np.ndarray, open_: np.ndarray, high: np.ndarray, low: np.ndarray
) -> dict[str, np.ndarray]:
    """Short-term reversal factors."""
    factors = {}
    factors["reversal_5"] = -pct_change(close, 5)

    body = np_abs(close - open_)
    upper_shadow = high - np.maximum(open_, close)
    lower_shadow = np.minimum(open_, close) - low
    factors["upper_shadow_ratio"] = upper_shadow / (body + 1e-8)
    factors["lower_shadow_ratio"] = lower_shadow / (body + 1e-8)

    return factors


def compute_volatility_numpy(
    close: np.ndarray, high: np.ndarray, low: np.ndarray
) -> dict[str, np.ndarray]:
    """Volatility factors."""
    factors = {}
    returns = pct_change(close)

    for window in [5, 10, 20, 60]:
        factors[f"volatility_{window}"] = rolling_std(returns, window)

    prev_close = shift(close, 1)
    tr = np.maximum(high - low, np.maximum(np_abs(high - prev_close), np_abs(low - prev_close)))
    for window in [5, 10, 20]:
        factors[f"atr_{window}"] = rolling_mean(tr, window) / (close + 1e-8)

    return factors


def compute_turnover_numpy(
    volume: np.ndarray, close: np.ndarray, amount: np.ndarray = None
) -> dict[str, np.ndarray]:
    """Turnover and volume-related factors."""
    factors = {}

    for window in [5, 10, 20]:
        vol_ma = rolling_mean(volume, window)
        factors[f"vol_ma_ratio_{window}"] = volume / (vol_ma + 1e-8)

    vol_20 = rolling_mean(volume, 20)
    vol_60 = rolling_mean(volume, 60)
    factors["vol_trend_20"] = vol_20 / (vol_60 + 1e-8)

    if amount is not None:
        factors["avg_price_ratio"] = (amount / (volume + 1e-8)) / close

    return factors


def compute_volume_price_numpy(
    close: np.ndarray, volume: np.ndarray, amount: np.ndarray = None
) -> dict[str, np.ndarray]:
    """Volume-price correlation factors."""
    factors = {}
    returns = pct_change(close)
    vol_chg = pct_change(volume)

    for window in [10, 20, 60]:
        factors[f"vol_ret_corr_{window}"] = rolling_corr(returns, vol_chg, window)

    direction = sign(diff(close, 1))
    obv = cumsum(volume * direction)
    obv_diff = diff(obv, 20)
    obv_std = rolling_std(obv, 20)
    factors["obv_slope_20"] = obv_diff / (obv_std + 1e-8)

    if amount is not None:
        vwap = amount / (volume + 1e-8)
        factors["vwap_deviation"] = (close - vwap) / (vwap + 1e-8)

    return factors


def compute_all_price_volume_numpy(
    close: np.ndarray, open_: np.ndarray, high: np.ndarray, low: np.ndarray,
    volume: np.ndarray, amount: np.ndarray = None
) -> dict[str, np.ndarray]:
    """Compute all price-volume factors."""
    factors = {}
    factors.update(compute_momentum_numpy(close))
    factors.update(compute_reversal_numpy(close, open_, high, low))
    factors.update(compute_volatility_numpy(close, high, low))
    factors.update(compute_turnover_numpy(volume, close, amount))
    factors.update(compute_volume_price_numpy(close, volume, amount))
    return factors
