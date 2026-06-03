"""Technical indicator factors — fully NumPy vectorized.

Input: 2D arrays (n_dates, n_symbols) for close, high, low, volume.
Output: dict of 2D arrays (n_dates, n_symbols) with factor names.
"""

import numpy as np
from backend.factors.numpy_ops import (
    rolling_mean, rolling_std, ewm_mean, rolling_min, rolling_max,
    pct_change, diff, shift, sign, clip,
)


def compute_moving_averages_numpy(close: np.ndarray) -> dict[str, np.ndarray]:
    """Moving average-based factors."""
    factors = {}
    ma_dict = {}

    for window in [5, 10, 20, 30, 60]:
        ma_dict[window] = rolling_mean(close, window)
        factors[f"ma_{window}_ratio"] = close / (ma_dict[window] + 1e-8) - 1.0

    for window in [5, 20]:
        ma = ma_dict[window]
        ma_diff5 = diff(ma, 5)
        ma_shift5 = shift(ma, 5)
        factors[f"ma_slope_{window}"] = ma_diff5 / (ma_shift5 + 1e-8)

    factors["ma_bullish"] = ((ma_dict[5] > ma_dict[10]) & (ma_dict[10] > ma_dict[20])).astype(float)
    factors["ma_bearish"] = ((ma_dict[5] < ma_dict[10]) & (ma_dict[10] < ma_dict[20])).astype(float)

    return factors


def compute_macd_numpy(close: np.ndarray, fast: int = 12, slow: int = 26, signal: int = 9) -> dict[str, np.ndarray]:
    """MACD factor."""
    factors = {}

    ema_fast = ewm_mean(close, fast)
    ema_slow = ewm_mean(close, slow)
    dif = ema_fast - ema_slow
    dea = ewm_mean(dif, signal)
    macd = 2 * (dif - dea)

    factors["macd_dif"] = dif / (close + 1e-8)
    factors["macd_dea"] = dea / (close + 1e-8)
    factors["macd_hist"] = macd / (close + 1e-8)
    factors["macd_cross"] = sign(diff(macd, 1))

    return factors


def compute_rsi_numpy(close: np.ndarray, periods: list[int] = [6, 12, 24]) -> dict[str, np.ndarray]:
    """RSI (Relative Strength Index) factors."""
    factors = {}
    delta = diff(close, 1)

    for period in periods:
        gain = np.clip(delta, 0, None)
        loss = np.clip(-delta, 0, None)
        avg_gain = ewm_mean(gain, period * 2 - 1, min_periods=period)  # approximate alpha
        avg_loss = ewm_mean(loss, period * 2 - 1, min_periods=period)
        rs = avg_gain / (avg_loss + 1e-8)
        rsi = 100 - (100 / (1 + rs))
        factors[f"rsi_{period}"] = rsi / 100.0

    return factors


def compute_bollinger_numpy(close: np.ndarray, window: int = 20, num_std: float = 2.0) -> dict[str, np.ndarray]:
    """Bollinger Bands factors."""
    factors = {}

    ma = rolling_mean(close, window)
    std = rolling_std(close, window)
    upper = ma + num_std * std
    lower = ma - num_std * std
    width = upper - lower

    factors["bb_pct_b"] = (close - lower) / (width + 1e-8)
    factors["bb_width"] = width / (ma + 1e-8)
    width_ma = rolling_mean(width, 20)
    factors["bb_squeeze"] = ((width / (width_ma + 1e-8)) < 0.8).astype(float)

    return factors


def compute_kdj_numpy(high: np.ndarray, low: np.ndarray, close: np.ndarray, window: int = 9) -> dict[str, np.ndarray]:
    """KDJ indicator factors."""
    factors = {}

    lowest_low = rolling_min(low, window)
    highest_high = rolling_max(high, window)
    rsv = (close - lowest_low) / (highest_high - lowest_low + 1e-8)

    k = ewm_mean(rsv, 5)  # span=5 approximates alpha=1/3
    d = ewm_mean(k, 5)
    j = 3 * k - 2 * d

    factors["kdj_k"] = k
    factors["kdj_d"] = d
    factors["kdj_j"] = clip(j, 0, 100) / 100.0

    return factors


def compute_all_technical_numpy(
    close: np.ndarray, high: np.ndarray, low: np.ndarray
) -> dict[str, np.ndarray]:
    """Compute all technical factors."""
    factors = {}
    factors.update(compute_moving_averages_numpy(close))
    factors.update(compute_macd_numpy(close))
    factors.update(compute_rsi_numpy(close))
    factors.update(compute_bollinger_numpy(close))
    factors.update(compute_kdj_numpy(high, low, close))
    return factors
