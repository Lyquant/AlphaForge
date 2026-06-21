"""WorldQuant Alpha101 factor implementations — NumPy vectorized.

Uses 2D numpy arrays (n_dates × n_symbols) for all computations.
Returns Dict[str, np.ndarray] matching the pipeline's numpy_compute interface.
"""

import numpy as np
from typing import Dict


def _roll_axis0(x: np.ndarray, n: int) -> np.ndarray:
    """Roll along axis=0 (dates). Positive n = look back."""
    result = np.empty_like(x)
    result[:n, :] = np.nan
    result[n:, :] = x[:-n, :]
    return result


def _delay(close: np.ndarray, d: int) -> np.ndarray:
    return _roll_axis0(close, d)


def _delta(x: np.ndarray, d: int) -> np.ndarray:
    return x - _delay(x, d)


def _rolling_sum(x: np.ndarray, d: int) -> np.ndarray:
    """Cumsum-based rolling sum along axis=0.
    NaN propagates: if any value in window is NaN, result is NaN."""
    n, m = x.shape
    result = np.full_like(x, np.nan, dtype=np.float64)
    if n < d:
        return result

    # Fill NaN with 0 for cumsum, track valid mask
    valid = ~np.isnan(x)
    filled = np.where(valid, x, 0.0)

    # Cumsum along axis 0
    cs = np.cumsum(filled, axis=0)
    # Pad with 0 at the top
    cs_padded = np.vstack([np.zeros((1, m), dtype=x.dtype), cs])
    s = cs_padded[d:, :] - cs_padded[:-d, :]

    # Count valid values in each window using cumsum on boolean mask
    valid_int = valid.astype(np.int32)
    vc = np.cumsum(valid_int, axis=0)
    vc_padded = np.vstack([np.zeros((1, m), dtype=np.int32), vc])
    valid_count = vc_padded[d:, :] - vc_padded[:-d, :]

    # Only set result where ALL values in window are valid
    mask = valid_count >= d
    result[d-1:, :] = np.where(mask, s, np.nan)
    return result


def _rolling_mean(x: np.ndarray, d: int) -> np.ndarray:
    return _rolling_sum(x, d) / d


def _rolling_std(x: np.ndarray, d: int) -> np.ndarray:
    """Welford-style rolling std."""
    s = _rolling_sum(x, d)
    s2 = _rolling_sum(x * x, d)
    var = (s2 - s * s / d) / (d - 1)
    var = np.where(var < 0, 0, var)
    return np.sqrt(var)


def _rolling_min(x: np.ndarray, d: int) -> np.ndarray:
    n, m = x.shape
    result = np.full_like(x, np.nan)
    for i in range(d - 1, n):
        result[i, :] = np.nanmin(x[i - d + 1:i + 1, :], axis=0)
    return result


def _rolling_max(x: np.ndarray, d: int) -> np.ndarray:
    n, m = x.shape
    result = np.full_like(x, np.nan)
    for i in range(d - 1, n):
        result[i, :] = np.nanmax(x[i - d + 1:i + 1, :], axis=0)
    return result


def _rolling_corr(x: np.ndarray, y: np.ndarray, d: int) -> np.ndarray:
    """Rolling Pearson correlation along axis=0."""
    sx = _rolling_sum(x, d)
    sy = _rolling_sum(y, d)
    sxx = _rolling_sum(x * x, d)
    syy = _rolling_sum(y * y, d)
    sxy = _rolling_sum(x * y, d)
    n = d
    num = n * sxy - sx * sy
    den = np.sqrt((n * sxx - sx * sx) * (n * syy - sy * sy))
    return np.where(den > 1e-12, num / den, np.nan)


def _rolling_cov(x: np.ndarray, y: np.ndarray, d: int) -> np.ndarray:
    sx = _rolling_sum(x, d)
    sy = _rolling_sum(y, d)
    sxy = _rolling_sum(x * y, d)
    return (sxy - sx * sy / d) / (d - 1)


def _ts_rank(x: np.ndarray, d: int) -> np.ndarray:
    """Time-series rank: percentile rank of current value within rolling window.
    Vectorized using broadcasting — no Python loops over symbols."""
    n, m = x.shape
    result = np.full_like(x, np.nan, dtype=np.float64)
    if n < d:
        return result

    # Create rolling windows: (n-d+1, d, m)
    # Use stride tricks for memory efficiency
    strides = (x.strides[0], x.strides[0], x.strides[1])
    shape = (n - d + 1, d, m)
    windows = np.lib.stride_tricks.as_strided(x, shape=shape, strides=strides)

    # For each position, compare last value against preceding window values
    # windows[:, :-1, :] = all but last value in window (d-1, m)
    # windows[:, -1, :] = last value (m,)
    last_val = windows[:, -1, :]  # (n-d+1, m)
    prev_vals = windows[:, :-1, :]  # (n-d+1, d-1, m)

    # Count how many previous values are less than last
    count_less = np.sum(prev_vals < last_val[:, np.newaxis, :], axis=1)  # (n-d+1, m)
    count_equal = np.sum(prev_vals == last_val[:, np.newaxis, :], axis=1)

    # Rank = (less + 0.5 * equal + 1) / d
    rank = (count_less + 0.5 * count_equal + 1) / d

    result[d - 1:, :] = rank
    return result


def _ts_argmax(x: np.ndarray, d: int) -> np.ndarray:
    """Index of max value within rolling window (0-based from end).
    Vectorized."""
    n, m = x.shape
    result = np.full_like(x, np.nan, dtype=np.float64)
    if n < d:
        return result

    strides = (x.strides[0], x.strides[0], x.strides[1])
    shape = (n - d + 1, d, m)
    windows = np.lib.stride_tricks.as_strided(x, shape=shape, strides=strides)
    result[d - 1:, :] = np.argmax(windows, axis=1)
    return result


def _ts_argmin(x: np.ndarray, d: int) -> np.ndarray:
    """Index of min value within rolling window (0-based from end).
    Vectorized."""
    n, m = x.shape
    result = np.full_like(x, np.nan, dtype=np.float64)
    if n < d:
        return result

    strides = (x.strides[0], x.strides[0], x.strides[1])
    shape = (n - d + 1, d, m)
    windows = np.lib.stride_tricks.as_strided(x, shape=shape, strides=strides)
    result[d - 1:, :] = np.argmin(windows, axis=1)
    return result


def _rank(x: np.ndarray) -> np.ndarray:
    """Cross-sectional rank (percentile within each date)."""
    n, m = x.shape
    result = np.full_like(x, np.nan, dtype=np.float64)
    for i in range(n):
        row = x[i, :]
        valid = ~np.isnan(row)
        if valid.sum() < 2:
            result[i, :] = row
            continue
        # Percentile rank
        sorted_vals = np.sort(row[valid])
        ranks = np.searchsorted(sorted_vals, row[valid], side='right').astype(np.float64) / valid.sum()
        result[i, valid] = ranks
        result[i, ~valid] = np.nan
    return result


def _scale(x: np.ndarray) -> np.ndarray:
    """Cross-sectional scale so sum of abs = 1."""
    s = np.nansum(np.abs(x), axis=1, keepdims=True)
    return x / (s + 1e-12)


def _decay_linear(x: np.ndarray, d: int) -> np.ndarray:
    """Linearly-decaying weighted moving average along axis=0."""
    n, m = x.shape
    result = np.full_like(x, np.nan, dtype=np.float64)
    weights = np.arange(1, d + 1, dtype=np.float64)
    for i in range(d - 1, n):
        window = x[i - d + 1:i + 1, :]  # (d, m)
        # Weighted average
        valid = ~np.isnan(window)
        w = np.where(valid, weights[:, None], 0.0)
        wsum = w.sum(axis=0)
        result[i, :] = np.where(wsum > 0,
                                np.nansum(window * w, axis=0) / wsum,
                                np.nan)
    return result


def _signed_power(x: np.ndarray, a: float) -> np.ndarray:
    return np.sign(x) * np.power(np.abs(x), a)


def compute_alpha101_numpy(
    close: np.ndarray,
    open_: np.ndarray,
    high: np.ndarray,
    low: np.ndarray,
    volume: np.ndarray,
    amount: np.ndarray,
) -> Dict[str, np.ndarray]:
    """Compute all Alpha101 factors from 2D numpy arrays (n_dates × n_symbols).

    Returns Dict[str, np.ndarray].
    """
    factors: Dict[str, np.ndarray] = {}

    # Derived fields
    vwap = amount / (volume + 1e-12)
    returns = close / _delay(close, 1) - 1

    # Average daily dollar volume (advN)
    dv = close * volume
    adv5 = _rolling_mean(dv, 5)
    adv15 = _rolling_mean(dv, 15)
    adv20 = _rolling_mean(dv, 20)
    adv30 = _rolling_mean(dv, 30)
    adv40 = _rolling_mean(dv, 40)
    adv50 = _rolling_mean(dv, 50)
    adv60 = _rolling_mean(dv, 60)
    adv120 = _rolling_mean(dv, 120)
    adv180 = _rolling_mean(dv, 180)

    # Alpha#001
    try:
        cond = returns < 0
        base = np.where(cond, _rolling_std(returns, 20), close)
        factors["alpha_001"] = _rank(_ts_argmax(_signed_power(base, 2.0), 5)) - 0.5
    except Exception:
        factors["alpha_001"] = np.full_like(close, 0.0)

    # Alpha#002
    try:
        factors["alpha_002"] = -1 * _rolling_corr(
            _rank(_delta(np.log(volume), 2)),
            _rank((close - open_) / (open_ + 1e-12)),
            6)
    except Exception:
        factors["alpha_002"] = np.full_like(close, 0.0)

    # Alpha#003
    try:
        factors["alpha_003"] = -1 * _rolling_corr(_rank(open_), _rank(volume), 10)
    except Exception:
        factors["alpha_003"] = np.full_like(close, 0.0)

    # Alpha#004
    try:
        factors["alpha_004"] = -1 * _ts_rank(_rank(low), 9)
    except Exception:
        factors["alpha_004"] = np.full_like(close, 0.0)

    # Alpha#005
    try:
        vw10 = _rolling_mean(vwap, 10)
        factors["alpha_005"] = _rank(open_ - vw10) * (-1 * _rank(np.abs(close - vwap)))
    except Exception:
        factors["alpha_005"] = np.full_like(close, 0.0)

    # Alpha#006
    try:
        factors["alpha_006"] = -1 * _rolling_corr(open_, volume, 10)
    except Exception:
        factors["alpha_006"] = np.full_like(close, 0.0)

    # Alpha#007
    try:
        dc7 = _delta(close, 7)
        factors["alpha_007"] = np.where(
            adv20 < volume,
            (-1 * _ts_rank(np.abs(dc7), 60)) * np.sign(dc7),
            -1.0)
    except Exception:
        factors["alpha_007"] = np.full_like(close, 0.0)

    # Alpha#008
    try:
        s5o = _rolling_sum(open_, 5)
        s5r = _rolling_sum(returns, 5)
        prod = s5o * s5r
        factors["alpha_008"] = -1 * _rank(prod - _delay(prod, 10))
    except Exception:
        factors["alpha_008"] = np.full_like(close, 0.0)

    # Alpha#009
    try:
        dc1 = _delta(close, 1)
        mn5 = _rolling_min(dc1, 5)
        mx5 = _rolling_max(dc1, 5)
        factors["alpha_009"] = np.where(mn5 > 0, dc1, np.where(mx5 < 0, dc1, -1 * dc1))
    except Exception:
        factors["alpha_009"] = np.full_like(close, 0.0)

    # Alpha#010
    try:
        dc1 = _delta(close, 1)
        mn4 = _rolling_min(dc1, 4)
        mx4 = _rolling_max(dc1, 4)
        inner = np.where(mn4 > 0, dc1, np.where(mx4 < 0, dc1, -1 * dc1))
        factors["alpha_010"] = _rank(inner)
    except Exception:
        factors["alpha_010"] = np.full_like(close, 0.0)

    # Alpha#011
    try:
        diff = vwap - close
        factors["alpha_011"] = (_rank(_rolling_max(diff, 3)) + _rank(_rolling_min(diff, 3))) * _rank(_delta(volume, 3))
    except Exception:
        factors["alpha_011"] = np.full_like(close, 0.0)

    # Alpha#012
    try:
        factors["alpha_012"] = np.sign(_delta(volume, 1)) * (-1 * _delta(close, 1))
    except Exception:
        factors["alpha_012"] = np.full_like(close, 0.0)

    # Alpha#013
    try:
        factors["alpha_013"] = -1 * _rank(_rolling_cov(_rank(close), _rank(volume), 5))
    except Exception:
        factors["alpha_013"] = np.full_like(close, 0.0)

    # Alpha#014
    try:
        factors["alpha_014"] = (-1 * _rank(_delta(returns, 3))) * _rolling_corr(open_, volume, 10)
    except Exception:
        factors["alpha_014"] = np.full_like(close, 0.0)

    # Alpha#015
    try:
        factors["alpha_015"] = -1 * _rolling_sum(_rank(_rolling_corr(_rank(high), _rank(volume), 3)), 3)
    except Exception:
        factors["alpha_015"] = np.full_like(close, 0.0)

    # Alpha#016
    try:
        factors["alpha_016"] = -1 * _rank(_rolling_cov(_rank(high), _rank(volume), 5))
    except Exception:
        factors["alpha_016"] = np.full_like(close, 0.0)

    # Alpha#017
    try:
        factors["alpha_017"] = (-1 * _rank(_ts_rank(close, 10))) * _rank(_delta(_delta(close, 1), 1)) * _rank(_ts_rank(volume / (adv20 + 1e-12), 5))
    except Exception:
        factors["alpha_017"] = np.full_like(close, 0.0)

    # Alpha#018
    try:
        co = close - open_
        factors["alpha_018"] = -1 * _rank(_rolling_std(np.abs(co), 5) + co + _rolling_corr(close, open_, 10))
    except Exception:
        factors["alpha_018"] = np.full_like(close, 0.0)

    # Alpha#019
    try:
        factors["alpha_019"] = (-1 * np.sign((close - _delay(close, 7)) + _delta(close, 7))) * (1 + _rank(1 + _rolling_sum(returns, 250)))
    except Exception:
        factors["alpha_019"] = np.full_like(close, 0.0)

    # Alpha#020
    try:
        factors["alpha_020"] = (-1 * _rank(open_ - _delay(high, 1))) * _rank(open_ - _delay(close, 1)) * _rank(open_ - _delay(low, 1))
    except Exception:
        factors["alpha_020"] = np.full_like(close, 0.0)

    # Alpha#021
    try:
        s8 = _rolling_mean(close, 8)
        s2 = _rolling_mean(close, 2)
        sd8 = _rolling_std(close, 8)
        c1 = (s8 + sd8) < s2
        c2 = s2 < (s8 - sd8)
        c3 = (volume / (adv20 + 1e-12)) > 1
        factors["alpha_021"] = np.where(c1, -1.0, np.where(c2, 1.0, np.where(c3, 1.0, -1.0)))
    except Exception:
        factors["alpha_021"] = np.full_like(close, 0.0)

    # Alpha#022
    try:
        factors["alpha_022"] = -1 * (_delta(_rolling_corr(high, volume, 5), 5) * _rank(_rolling_std(close, 20)))
    except Exception:
        factors["alpha_022"] = np.full_like(close, 0.0)

    # Alpha#023
    try:
        s20 = _rolling_mean(high, 20)
        factors["alpha_023"] = np.where(s20 < high, -1 * _delta(high, 2), 0.0)
    except Exception:
        factors["alpha_023"] = np.full_like(close, 0.0)

    # Alpha#024
    try:
        s100 = _rolling_mean(close, 100)
        dc100 = _delta(s100, 100) / (_delay(close, 100) + 1e-12)
        factors["alpha_024"] = np.where(dc100 <= 0.05, -1 * (close - _rolling_min(close, 100)), -1 * _delta(close, 3))
    except Exception:
        factors["alpha_024"] = np.full_like(close, 0.0)

    # Alpha#025
    try:
        factors["alpha_025"] = _rank(((-1 * returns) * adv20) * vwap * (high - close))
    except Exception:
        factors["alpha_025"] = np.full_like(close, 0.0)

    # Alpha#026
    try:
        factors["alpha_026"] = -1 * _rolling_max(_rolling_corr(_ts_rank(volume, 5), _ts_rank(high, 5), 5), 3)
    except Exception:
        factors["alpha_026"] = np.full_like(close, 0.0)

    # Alpha#027
    try:
        c6 = _rolling_corr(_rank(volume), _rank(vwap), 6)
        factors["alpha_027"] = np.where(_rank(_rolling_sum(c6, 2) / 2.0) > 0.5, -1.0, 1.0)
    except Exception:
        factors["alpha_027"] = np.full_like(close, 0.0)

    # Alpha#028
    try:
        factors["alpha_028"] = _scale(_rolling_corr(adv20, low, 5) + (high + low) / 2 - close)
    except Exception:
        factors["alpha_028"] = np.full_like(close, 0.0)

    # Alpha#029
    try:
        t1a_29 = _rank(_rank(_decay_linear(_rolling_corr(_rank(close), _rank(volume), 5), 5)))
        t1b_29 = _rank(_rank(_decay_linear(_delta(_rank(close), 2), 5))) - _rank(_decay_linear(_rolling_corr(adv20, low, 12), 6))
        term1_29 = np.minimum(t1a_29, t1b_29)
        term2_29 = _rank(_rank(_decay_linear(_rolling_corr(_rank(close), _rank(_rolling_mean(volume, 20)), 7), 4))) - _rank(_rank(_decay_linear(_rolling_corr(_rank(close), _rank(volume), 7), 6)))
        factors["alpha_029"] = term1_29 * term2_29
    except Exception:
        factors["alpha_029"] = np.full_like(close, 0.0)

    # Alpha#030
    try:
        s3 = np.sign(close - _delay(close, 1)) + np.sign(_delay(close, 1) - _delay(close, 2)) + np.sign(_delay(close, 2) - _delay(close, 3))
        factors["alpha_030"] = ((1.0 - _rank(s3)) * _rolling_sum(volume, 5)) / (_rolling_sum(volume, 20) + 1e-12)
    except Exception:
        factors["alpha_030"] = np.full_like(close, 0.0)

    # Alpha#031
    try:
        d = _decay_linear(-1 * _rank(_rank(_delta(close, 10))), 10)
        factors["alpha_031"] = _rank(_rank(_rank(d))) + _rank(-1 * _delta(close, 3)) + np.sign(_scale(_rolling_corr(adv20, low, 12)))
    except Exception:
        factors["alpha_031"] = np.full_like(close, 0.0)

    # Alpha#032
    try:
        s7 = _rolling_mean(close, 7)
        factors["alpha_032"] = _scale(s7 / 7 - close) + 20 * _scale(_rolling_corr(vwap, _delay(close, 5), 230))
    except Exception:
        factors["alpha_032"] = np.full_like(close, 0.0)

    # Alpha#033
    try:
        factors["alpha_033"] = _rank(-1 * (1 - open_ / (close + 1e-12)))
    except Exception:
        factors["alpha_033"] = np.full_like(close, 0.0)

    # Alpha#034
    try:
        sr = _rolling_std(returns, 2) / (_rolling_std(returns, 5) + 1e-12)
        factors["alpha_034"] = _rank((1 - _rank(sr)) + (1 - _rank(_delta(close, 1))))
    except Exception:
        factors["alpha_034"] = np.full_like(close, 0.0)

    # Alpha#035
    try:
        factors["alpha_035"] = _ts_rank(volume, 32) * (1 - _ts_rank(close + high - low, 16)) * (1 - _ts_rank(returns, 32))
    except Exception:
        factors["alpha_035"] = np.full_like(close, 0.0)

    # Alpha#036
    try:
        term1 = 2.21 * _rank(_rolling_corr(close - open_, _delay(volume, 1), 15))
        term2 = 0.7 * _rank(open_ - close)
        term3 = 0.73 * _rank(_ts_rank(_delay(-1 * returns, 6), 5))
        term4 = _rank(np.abs(_rolling_corr(vwap, adv20, 6)))
        term5 = 0.6 * _rank((_rolling_mean(close, 200) - open_) * (close - open_))
        factors["alpha_036"] = term1 + term2 + term3 + term4 + term5
    except Exception:
        factors["alpha_036"] = np.full_like(close, 0.0)

    # Alpha#037
    try:
        factors["alpha_037"] = _rank(_rolling_corr(_delay(open_ - close, 1), close, 200)) + _rank(open_ - close)
    except Exception:
        factors["alpha_037"] = np.full_like(close, 0.0)

    # Alpha#038
    try:
        factors["alpha_038"] = (-1 * _rank(_ts_rank(close, 10))) * _rank(close / (open_ + 1e-12))
    except Exception:
        factors["alpha_038"] = np.full_like(close, 0.0)

    # Alpha#039
    try:
        dc7 = _delta(close, 7)
        dl9 = _decay_linear(volume / (adv20 + 1e-12), 9)
        factors["alpha_039"] = (-1 * _rank(dc7 * (1 - _rank(dl9)))) * (1 + _rank(_rolling_sum(returns, 250)))
    except Exception:
        factors["alpha_039"] = np.full_like(close, 0.0)

    # Alpha#040
    try:
        factors["alpha_040"] = (-1 * _rank(_rolling_std(high, 10))) * _rolling_corr(high, volume, 10)
    except Exception:
        factors["alpha_040"] = np.full_like(close, 0.0)

    # Alpha#041
    try:
        factors["alpha_041"] = np.sqrt(high * low) - vwap
    except Exception:
        factors["alpha_041"] = np.full_like(close, 0.0)

    # Alpha#042
    try:
        factors["alpha_042"] = _rank(vwap - close) / (_rank(vwap + close) + 1e-12)
    except Exception:
        factors["alpha_042"] = np.full_like(close, 0.0)

    # Alpha#043
    try:
        factors["alpha_043"] = _ts_rank(volume / (adv20 + 1e-12), 20) * _ts_rank(-1 * _delta(close, 7), 8)
    except Exception:
        factors["alpha_043"] = np.full_like(close, 0.0)

    # Alpha#044
    try:
        factors["alpha_044"] = -1 * _rolling_corr(high, _rank(volume), 5)
    except Exception:
        factors["alpha_044"] = np.full_like(close, 0.0)

    # Alpha#045
    try:
        s20d5 = _rolling_sum(_delay(close, 5), 20) / 20
        factors["alpha_045"] = -1 * (_rank(s20d5) * _rolling_corr(close, volume, 2) * _rank(_rolling_corr(_rolling_sum(close, 5), _rolling_sum(close, 20), 2)))
    except Exception:
        factors["alpha_045"] = np.full_like(close, 0.0)

    # Alpha#046
    try:
        d1 = (_delay(close, 20) - _delay(close, 10)) / 10
        d2 = (_delay(close, 10) - close) / 10
        diff = d1 - d2
        factors["alpha_046"] = np.where(diff > 0.25, -1.0, np.where(diff < 0, 1.0, -1 * (close - _delay(close, 1))))
    except Exception:
        factors["alpha_046"] = np.full_like(close, 0.0)

    # Alpha#047
    try:
        term1 = (_rank(1 / (close + 1e-12)) * volume) / (adv20 + 1e-12)
        term2 = (high * _rank(high - close)) / (_rolling_mean(high, 5) + 1e-12)
        factors["alpha_047"] = term1 * term2 - _rank(vwap - _delay(vwap, 5))
    except Exception:
        factors["alpha_047"] = np.full_like(close, 0.0)

    # Alpha#048 — simplified (skip indneutralize)
    try:
        s3_48 = np.sign(close - _delay(close, 1)) + np.sign(_delay(close, 1) - _delay(close, 2)) + np.sign(_delay(close, 2) - _delay(close, 3))
        rank_s3_48 = _rank(s3_48)
        term_ratio_48 = (rank_s3_48 * _rolling_sum(volume, 5)) / (_rolling_sum(volume, 20) + 1e-12)
        corr_h_adv30_48 = _rolling_corr(high, _rank(adv30), 5)
        vol_ratio_48 = _rank(volume) / (_rank(volume + _delay(volume, 1)) + 1e-12)
        factors["alpha_048"] = -1 * term_ratio_48 * (corr_h_adv30_48 / (vol_ratio_48 + 1e-12))
    except Exception:
        factors["alpha_048"] = np.full_like(close, 0.0)

    # Alpha#049
    try:
        d1 = (_delay(close, 20) - _delay(close, 10)) / 10
        d2 = (_delay(close, 10) - close) / 10
        diff = d1 - d2
        factors["alpha_049"] = np.where(diff < -0.1, 1.0, -1 * (close - _delay(close, 1)))
    except Exception:
        factors["alpha_049"] = np.full_like(close, 0.0)

    # Alpha#050
    try:
        factors["alpha_050"] = -1 * _rolling_max(_rolling_corr(_rank(volume), _rank(vwap), 5), 5)
    except Exception:
        factors["alpha_050"] = np.full_like(close, 0.0)

    # Alpha#051
    try:
        d1 = (_delay(close, 20) - _delay(close, 10)) / 10
        d2 = (_delay(close, 10) - close) / 10
        diff = d1 - d2
        factors["alpha_051"] = np.where(diff < -0.05, 1.0, -1 * (close - _delay(close, 1)))
    except Exception:
        factors["alpha_051"] = np.full_like(close, 0.0)

    # Alpha#052
    try:
        tmin5 = _rolling_min(low, 5)
        sr = (_rolling_sum(returns, 240) - _rolling_sum(returns, 20)) / 220
        factors["alpha_052"] = ((-1 * tmin5) + _delay(tmin5, 5)) * _rank(sr) * _ts_rank(volume, 5)
    except Exception:
        factors["alpha_052"] = np.full_like(close, 0.0)

    # Alpha#053
    try:
        inner = ((close - low) - (high - close)) / (close - low + 1e-12)
        factors["alpha_053"] = -1 * _delta(inner, 9)
    except Exception:
        factors["alpha_053"] = np.full_like(close, 0.0)

    # Alpha#054
    try:
        factors["alpha_054"] = (-1 * (low - close) * np.power(open_, 5)) / ((low - high + 1e-12) * np.power(close, 5))
    except Exception:
        factors["alpha_054"] = np.full_like(close, 0.0)

    # Alpha#055
    try:
        tmin12 = _rolling_min(low, 12)
        tmax12 = _rolling_max(high, 12)
        inner = (close - tmin12) / (tmax12 - tmin12 + 1e-12)
        factors["alpha_055"] = -1 * _rolling_corr(_rank(inner), _rank(volume), 6)
    except Exception:
        factors["alpha_055"] = np.full_like(close, 0.0)

    # Alpha#056 — uses cap, substitute volume
    try:
        sr10 = _rolling_sum(returns, 10)
        sr2r = _rolling_sum(_rolling_sum(returns, 2), 3)
        factors["alpha_056"] = -(1 * (_rank(sr10 / (sr2r + 1e-12))) * _rank(returns * volume))
    except Exception:
        factors["alpha_056"] = np.full_like(close, 0.0)

    # Alpha#057
    try:
        tam = _ts_argmax(close, 30)
        dl2 = _decay_linear(_rank(tam), 2)
        factors["alpha_057"] = -(close - vwap) / (dl2 + 1e-12)
    except Exception:
        factors["alpha_057"] = np.full_like(close, 0.0)

    # Alpha#058 — simplified (skip indneutralize)
    try:
        factors["alpha_058"] = -1 * _ts_rank(_decay_linear(_rolling_corr(vwap, volume, 4), 8), 6)
    except Exception:
        factors["alpha_058"] = np.full_like(close, 0.0)

    # Alpha#059 — simplified (skip indneutralize)
    try:
        factors["alpha_059"] = -1 * _ts_rank(_decay_linear(_rolling_corr((vwap - close) / (vwap + 1e-12), volume, 4), 8), 6)
    except Exception:
        factors["alpha_059"] = np.full_like(close, 0.0)

    # Alpha#060
    try:
        inner = ((close - low) - (high - close)) / (high - low + 1e-12) * volume
        factors["alpha_060"] = -(2 * _scale(_rank(inner)) - _scale(_rank(_ts_argmax(close, 10))))
    except Exception:
        factors["alpha_060"] = np.full_like(close, 0.0)

    # Alpha#061
    try:
        tmin16 = _rolling_min(vwap, 16)
        factors["alpha_061"] = np.where((_rank(vwap - tmin16) < _rank(_rolling_corr(vwap, adv180, 17))).astype(np.float64), -1.0, 1.0)
    except Exception:
        factors["alpha_061"] = np.full_like(close, 0.0)

    # Alpha#062
    try:
        cr_62 = _rolling_corr(_rolling_sum(close, 5), _rolling_sum(close, 20), 2)
        cr2_62 = _rolling_corr(high, volume, 5)
        factors["alpha_062"] = np.where((_rank(cr_62) < _rank(cr2_62)).astype(np.float64), -1.0, 1.0)
    except Exception:
        factors["alpha_062"] = np.full_like(close, 0.0)

    # Alpha#063 — simplified (skip indneutralize)
    try:
        factors["alpha_063"] = (_rank(_decay_linear(_delta(close, 2), 8)) - _rank(_decay_linear(_rolling_corr((vwap - close) / (vwap + 1e-12), volume, 3), 7))) * -1
    except Exception:
        factors["alpha_063"] = np.full_like(close, 0.0)

    # Alpha#064 — float windows (rounded)
    try:
        inner64 = (open_ * 0.178404) + (low * (1 - 0.178404))
        sum64a = _rolling_sum(inner64, 13)
        sum64b = _rolling_sum(close, 13)
        corr64 = _rolling_corr(sum64a, sum64b, 17)
        delta64 = _delta(((high + low) / 2) * 0.178404 + vwap * (1 - 0.178404), 4)
        factors["alpha_064"] = np.where((_rank(corr64) < _rank(delta64)).astype(np.float64), -1.0, 1.0)
    except Exception:
        factors["alpha_064"] = np.full_like(close, 0.0)

    # Alpha#065 — float windows (rounded)
    try:
        inner65 = (open_ * 0.00817205) + (vwap * (1 - 0.00817205))
        corr65 = _rolling_corr(inner65, _rolling_sum(close, 9), 6)
        diff65 = open_ - _rolling_min(open_, 12)
        factors["alpha_065"] = np.where((_rank(corr65) < _rank(diff65)).astype(np.float64), -1.0, 1.0)
    except Exception:
        factors["alpha_065"] = np.full_like(close, 0.0)

    # Alpha#066 — float windows (rounded)
    try:
        d1_66 = _decay_linear(_delta(vwap, 4), 7)
        d2_66 = ((low * 0.96633) + (low * (1 - 0.96633))) - vwap
        d2d_66 = _ts_rank(_decay_linear(d2_66, 6), 20)
        factors["alpha_066"] = (_rank(d1_66) + d2d_66) * -1
    except Exception:
        factors["alpha_066"] = np.full_like(close, 0.0)

    # Alpha#067 — float windows + simplified (skip indneutralize)
    try:
        r1_67 = _rank(high - _rolling_min(high, 2))
        cr_67 = _rolling_corr(vwap, volume, 6)
        factors["alpha_067"] = np.power(r1_67, _rank(cr_67)) * -1
    except Exception:
        factors["alpha_067"] = np.full_like(close, 0.0)

    # Alpha#068 — float windows (rounded)
    try:
        cr_68 = _rolling_corr(_rank(high), _rank(adv15), 9)
        tr_68 = _ts_rank(cr_68, 14)
        inner68 = (close * 0.518371) + (low * (1 - 0.518371))
        d_68 = _delta(inner68, 3)
        cond68 = (tr_68 < _rank(d_68)).astype(np.float64)
        factors["alpha_068"] = np.where(cond68, -1.0, 1.0)
    except Exception:
        factors["alpha_068"] = np.full_like(close, 0.0)

    # Alpha#069 — float windows + simplified (skip indneutralize)
    try:
        d_69 = _delta(vwap, 3)
        tmax_69 = _rolling_max(d_69, 5)
        inner69 = (close * 0.490655) + (vwap * (1 - 0.490655))
        cr_69 = _rolling_corr(inner69, adv20, 5)
        tr_69 = _ts_rank(cr_69, 9)
        factors["alpha_069"] = np.power(_rank(tmax_69), tr_69) * -1
    except Exception:
        factors["alpha_069"] = np.full_like(close, 0.0)

    # Alpha#070 — float windows + simplified (skip indneutralize)
    try:
        d1_70 = _delta(vwap, 1)
        cr_70 = _rolling_corr(close, volume, 18)
        tr_70 = _ts_rank(cr_70, 18)
        factors["alpha_070"] = np.power(_rank(d1_70), tr_70) * -1
    except Exception:
        factors["alpha_070"] = np.full_like(close, 0.0)

    # Alpha#071 — float windows (rounded)
    try:
        t1_71 = _ts_rank(_decay_linear(_rolling_corr(_ts_rank(close, 3), _ts_rank(adv180, 12), 18), 4), 16)
        t2_71 = _ts_rank(_decay_linear(np.power(_rank(((low + open_) - (vwap + vwap))), 2), 16), 4)
        factors["alpha_071"] = np.maximum(t1_71, t2_71)
    except Exception:
        factors["alpha_071"] = np.full_like(close, 0.0)

    # Alpha#072 — float windows (rounded)
    try:
        hl_72 = (high + low) / 2
        d1_72 = _decay_linear(_rolling_corr(hl_72, adv30, 8), 9)
        cr_72 = _rolling_corr(_rank(high), _rank(adv15), 4)
        tr_72 = _ts_rank(cr_72, 11)
        cond72 = (_rank(d1_72) < tr_72).astype(np.float64)
        factors["alpha_072"] = np.where(cond72, -1.0, 1.0)
    except Exception:
        factors["alpha_072"] = np.full_like(close, 0.0)

    # Alpha#073 — float windows (rounded)
    try:
        cr_73 = _rolling_corr(close, volume, 10)
        d1_73 = _decay_linear(_decay_linear(cr_73, 16), 4)
        tr_73 = _ts_rank(d1_73, 5)
        d2_73 = _decay_linear(_rolling_corr(vwap, adv30, 4), 3)
        factors["alpha_073"] = (tr_73 - _rank(d2_73)) * -1
    except Exception:
        factors["alpha_073"] = np.full_like(close, 0.0)

    # Alpha#074 — float windows (rounded)
    try:
        cr1_74 = _rolling_corr(close, _rolling_sum(adv30, 15), 10)
        inner74 = (high * 0.0261661) + (vwap * (1 - 0.0261661))
        cr2_74 = _rolling_corr(_rank(inner74), _rank(volume), 5)
        cond74 = (_rank(cr1_74) < _rank(cr2_74)).astype(np.float64)
        factors["alpha_074"] = np.where(cond74, -1.0, 1.0)
    except Exception:
        factors["alpha_074"] = np.full_like(close, 0.0)

    # Alpha#075
    try:
        c4 = _rolling_corr(vwap, volume, 4)
        c12 = _rolling_corr(_rank(low), _rank(adv50), 12)
        cond75 = (_rank(c4) < _rank(_rank(c12))).astype(np.float64)
        factors["alpha_075"] = np.where(cond75, -1.0, 1.0)
    except Exception:
        factors["alpha_075"] = np.full_like(close, 0.0)

    # Alpha#076 — float windows + simplified (skip indneutralize)
    try:
        d1_76 = _decay_linear(_delta(vwap, 1), 6)
        cr_76 = _rolling_corr(low, volume, 5)
        d2_76 = _decay_linear(cr_76, 4)
        factors["alpha_076"] = np.power(_rank(d1_76), _rank(d2_76)) * -1
    except Exception:
        factors["alpha_076"] = np.full_like(close, 0.0)

    # Alpha#077
    try:
        hl = (high + low) / 2
        t1 = _decay_linear(((hl + high) - (vwap + high)), 20)
        t2 = _decay_linear(_rolling_corr(hl, _rolling_mean(dv, 40), 3), 5)
        factors["alpha_077"] = np.minimum(_rank(t1), _rank(t2))
    except Exception:
        factors["alpha_077"] = np.full_like(close, 0.0)

    # Alpha#078
    try:
        s19 = _rolling_sum((low * 0.352233) + (vwap * (1 - 0.352233)), 19)
        sa40 = _rolling_sum(_rolling_mean(dv, 40), 19)
        c1 = _rank(_rolling_corr(s19, sa40, 6))
        c2 = _rank(_rank(_rolling_corr(vwap, volume, 5)))
        factors["alpha_078"] = _signed_power(c1, c2)
    except Exception:
        factors["alpha_078"] = np.full_like(close, 0.0)

    # Alpha#079 — float windows + simplified (skip indneutralize)
    try:
        inner79 = (close - open_) / (_rolling_mean(close, 5) + 1e-12)
        d1_79 = _decay_linear(_delta(inner79, 3), 7)
        inner79b = (vwap - close) / (_rolling_mean(close, 5) + 1e-12)
        cr_79 = _rolling_corr(inner79b, volume, 6)
        d2_79 = _decay_linear(cr_79, 9)
        cond79 = (_rank(d1_79) < _rank(d2_79)).astype(np.float64)
        factors["alpha_079"] = np.where(cond79, -1.0, 1.0)
    except Exception:
        factors["alpha_079"] = np.full_like(close, 0.0)

    # Alpha#080 — float windows + simplified (skip indneutralize)
    try:
        cr_80 = _rolling_corr(open_ + close, volume, 8)
        d1_80 = _decay_linear(cr_80, 6)
        d2_80 = _decay_linear(_delay(-1 * _rank(_delta(close, 5)), 8), 5)
        cond80 = (_rank(d1_80) < d2_80).astype(np.float64)
        factors["alpha_080"] = np.where(cond80, -1.0, 1.0)
    except Exception:
        factors["alpha_080"] = np.full_like(close, 0.0)

    # Alpha#081 — float windows (rounded)
    try:
        cr_81 = _rolling_corr(vwap, adv120, 5)
        d1_81 = _decay_linear(cr_81, 4)
        cr2_81 = _rolling_corr(_rank(vwap - close), _rank(volume), 5)
        cond81 = (_rank(d1_81) < _rank(cr2_81)).astype(np.float64)
        factors["alpha_081"] = np.where(cond81, -1.0, 1.0)
    except Exception:
        factors["alpha_081"] = np.full_like(close, 0.0)

    # Alpha#082 — float windows + simplified (skip indneutralize)
    try:
        d1_82 = _decay_linear(_delta(open_, 1), 6)
        inner82 = (open_ * 0.627635) + (open_ * (1 - 0.627635))
        cr_82 = _rolling_corr(volume, inner82, 7)
        d2_82 = _decay_linear(cr_82, 5)
        factors["alpha_082"] = np.power(_rank(d1_82), _rank(d2_82)) * -1
    except Exception:
        factors["alpha_082"] = np.full_like(close, 0.0)

    # Alpha#083
    try:
        hl5 = (high - low) / (_rolling_mean(close, 5) + 1e-12)
        d2 = _delay(hl5, 2)
        factors["alpha_083"] = (_rank(_rank(d2) * _rank(_rank(volume))) / (hl5 / (vwap - close + 1e-12)))
    except Exception:
        factors["alpha_083"] = np.full_like(close, 0.0)

    # Alpha#084
    try:
        tmax15 = _rolling_max(vwap, 15)
        tr = _ts_rank(vwap - tmax15, 20)
        factors["alpha_084"] = _signed_power(tr, _delta(close, 4))
    except Exception:
        factors["alpha_084"] = np.full_like(close, 0.0)

    # Alpha#085
    try:
        inner = (high * 0.876703) + (close * (1 - 0.876703))
        c1 = _rank(_rolling_corr(inner, _rolling_mean(dv, 30), 9))
        hl = (high + low) / 2
        c2 = _rank(_rolling_corr(_ts_rank(hl, 3), _ts_rank(volume, 10), 7))
        factors["alpha_085"] = _signed_power(c1, c2)
    except Exception:
        factors["alpha_085"] = np.full_like(close, 0.0)

    # Alpha#086
    try:
        s14 = _rolling_sum(adv20, 14)
        c6 = _ts_rank(_rolling_corr(close, s14, 6), 20)
        inner = (open_ + close) - (vwap + open_)
        cond86 = (c6 < _rank(inner)).astype(np.float64)
        factors["alpha_086"] = np.where(cond86, -1.0, 1.0)
    except Exception:
        factors["alpha_086"] = np.full_like(close, 0.0)

    # Alpha#087 — float windows + simplified (skip indneutralize)
    try:
        d1_87 = _decay_linear(_delta(vwap, 4), 7)
        inner87 = (low * 0.91273) + (vwap * (1 - 0.91273))
        d2_87 = _decay_linear(inner87 - vwap, 5)
        tr_87 = _ts_rank(d2_87, 16)
        factors["alpha_087"] = (_rank(d1_87) - tr_87) * -1
    except Exception:
        factors["alpha_087"] = np.full_like(close, 0.0)

    # Alpha#088
    try:
        t1 = _decay_linear((_rank(open_) + _rank(low) - _rank(high) - _rank(close)), 8)
        c8 = _ts_rank(close, 8)
        c20 = _ts_rank(_rolling_mean(dv, 60), 20)
        c_corr = _rolling_corr(c8, c20, 8)
        t2 = _ts_rank(_decay_linear(c_corr, 6), 2)
        factors["alpha_088"] = np.minimum(_rank(t1), t2)
    except Exception:
        factors["alpha_088"] = np.full_like(close, 0.0)

    # Alpha#089 — float windows + simplified (skip indneutralize)
    try:
        inner89 = (low * 0.967285) + (low * (1 - 0.967285))
        cr_89 = _rolling_corr(inner89, adv30, 6)
        d1_89 = _decay_linear(cr_89, 5)
        d2_89 = _decay_linear(_delta(vwap, 4), 10)
        factors["alpha_089"] = (_rank(d1_89) + _rank(d2_89)) * -1
    except Exception:
        factors["alpha_089"] = np.full_like(close, 0.0)

    # Alpha#090 — float windows + simplified (skip indneutralize)
    try:
        diff_90 = close - _rolling_max(close, 5)
        cr_90 = _rolling_corr(adv40, low, 5)
        factors["alpha_090"] = np.power(_rank(diff_90), _rank(cr_90)) * -1
    except Exception:
        factors["alpha_090"] = np.full_like(close, 0.0)

    # Alpha#091 — float windows (skip indneutralize)
    try:
        cr_91 = _rolling_corr(close, volume, 10)
        d1_91 = _decay_linear(_decay_linear(cr_91, 16), 4)
        tr_91 = _ts_rank(d1_91, 5)
        d2_91 = _decay_linear(_rolling_corr(vwap, adv30, 4), 3)
        factors["alpha_091"] = (tr_91 - _rank(d2_91)) * -1
    except Exception:
        factors["alpha_091"] = np.full_like(close, 0.0)

    # Alpha#092 — simplified
    try:
        hl = (high + low) / 2
        cond = (((hl + close) < (low + open_))).astype(np.float64)
        t1 = _ts_rank(_rolling_sum(cond, 14), 18)
        t2 = _ts_rank(_decay_linear(_rolling_corr(_rank(low), _rank(adv50), 7), 6), 6)
        factors["alpha_092"] = np.minimum(t1, t2)
    except Exception:
        factors["alpha_092"] = np.full_like(close, 0.0)

    # Alpha#093 — float windows + simplified (skip indneutralize)
    try:
        d1_93 = _decay_linear(_delta(vwap, 2), 8)
        inner93 = (close * 0.493289) + (vwap * (1 - 0.493289))
        cr_93 = _rolling_corr(inner93, volume, 4)
        d2_93 = _decay_linear(cr_93, 7)
        factors["alpha_093"] = (_rank(d1_93) - _rank(d2_93)) * -1
    except Exception:
        factors["alpha_093"] = np.full_like(close, 0.0)

    # Alpha#094 — float windows (rounded)
    try:
        cr1_94 = _rolling_corr(vwap, adv60, 7)
        d1_94 = _decay_linear(cr1_94, 6)
        inner94 = (high * 0.493289) + (low * (1 - 0.493289))
        d2_94 = _decay_linear(_delta(inner94, 8), 7)
        cr2_94 = _rolling_corr(_rank(volume), _rank(vwap), 7)
        d3_94 = _decay_linear(cr2_94, 7)
        factors["alpha_094"] = _rank(d1_94) + _rank(d2_94) - _rank(d3_94)
    except Exception:
        factors["alpha_094"] = np.full_like(close, 0.0)

    # Alpha#095 — float windows (rounded)
    try:
        cr1_95 = _rolling_corr(_rank(open_), _rank(volume), 10)
        d1_95 = _decay_linear(cr1_95, 6)
        cr2_95 = _rolling_corr(volume, low, 7)
        d2_95 = _decay_linear(cr2_95, 4)
        factors["alpha_095"] = _rank(d1_95) - _rank(d2_95)
    except Exception:
        factors["alpha_095"] = np.full_like(close, 0.0)

    # Alpha#096 — float windows (rounded)
    try:
        cr_96 = _rolling_corr(vwap, volume, 3)
        d1_96 = _decay_linear(cr_96, 5)
        inner96 = (close * 0.214404) + (open_ * (1 - 0.214404))
        d2_96 = _decay_linear(_delta(inner96, 9), 3)
        factors["alpha_096"] = _rank(d1_96) + _rank(d2_96)
    except Exception:
        factors["alpha_096"] = np.full_like(close, 0.0)

    # Alpha#097 — float windows + simplified (skip indneutralize)
    try:
        inner97 = (low * 0.721001) + (vwap * (1 - 0.721001))
        d1_97 = _decay_linear(_delta(inner97, 3), 6)
        cr_97 = _rolling_corr(low, volume, 6)
        d2_97 = _decay_linear(cr_97, 6)
        factors["alpha_097"] = (_rank(d1_97) - _rank(d2_97)) * -1
    except Exception:
        factors["alpha_097"] = np.full_like(close, 0.0)

    # Alpha#098
    try:
        s5 = _rolling_sum(_rolling_mean(dv, 5), 26)
        c1 = _rank(_decay_linear(_rolling_corr(vwap, s5, 4), 7))
        c15 = _rolling_corr(_rank(open_), _rank(_rolling_mean(dv, 15)), 20)
        c2 = _rank(_decay_linear(_ts_argmin(c15, 8), 6))
        factors["alpha_098"] = c1 - c2
    except Exception:
        factors["alpha_098"] = np.full_like(close, 0.0)

    # Alpha#099
    try:
        hl = (high + low) / 2
        s19 = _rolling_sum(hl, 19)
        sa60 = _rolling_sum(adv60, 19)
        c1 = _rank(_rolling_corr(s19, sa60, 8))
        c2 = _rank(_rolling_corr(low, volume, 6))
        cond99 = (c1 < c2).astype(np.float64)
        factors["alpha_099"] = np.where(cond99, -1.0, 1.0)
    except Exception:
        factors["alpha_099"] = np.full_like(close, 0.0)

    # Alpha#100 — simplified (skip indneutralize)
    try:
        inner100 = ((close - low) - (high - close)) / (high - low + 1e-12) * volume
        r_100 = _rank(inner100)
        cr_100 = _rolling_corr(close, _rank(adv20), 5)
        tam_100 = _ts_argmin(close, 30)
        factors["alpha_100"] = (1.5 * _scale(r_100) - _scale(cr_100 - _rank(tam_100))) * (volume / (adv20 + 1e-12))
    except Exception:
        factors["alpha_100"] = np.full_like(close, 0.0)

    # Alpha#101
    try:
        factors["alpha_101"] = (close - open_) / (high - low + 0.001)
    except Exception:
        factors["alpha_101"] = np.full_like(close, 0.0)

    return factors
