"""NumPy-native rolling operations for factor computation.

All functions operate on 2D arrays of shape (n_dates, n_symbols).
Returns arrays of the same shape with NaN/inf handled appropriately.

These replace pandas groupby().rolling() operations which are 5-20x slower
due to MultiIndex overhead and repeated groupby dispatch.
"""

import numpy as np


def rolling_mean(data: np.ndarray, window: int) -> np.ndarray:
    """Rolling mean along axis=0 (dates). Handles NaN values."""
    n_dates, n_symbols = data.shape
    result = np.full_like(data, np.nan)

    # Handle NaN values — cumsum with NaN propagates, so fill NaN with 0
    valid = ~np.isnan(data)
    data_filled = np.where(valid, data, 0.0)

    cumsum = np.zeros((n_dates + 1, n_symbols), dtype=np.float64)
    cumsum[0] = 0
    np.cumsum(data_filled, axis=0, out=cumsum[1:])

    cum_valid = np.zeros((n_dates + 1, n_symbols), dtype=np.float64)
    np.cumsum(valid.astype(np.float64), axis=0, out=cum_valid[1:])

    sum_x = cumsum[window:] - cumsum[:-window]
    count = cum_valid[window:] - cum_valid[:-window]

    mask = count >= 1
    mean = np.full_like(sum_x, np.nan)
    mean[mask] = sum_x[mask] / count[mask]
    result[window - 1:] = mean
    return result


def rolling_std(data: np.ndarray, window: int) -> np.ndarray:
    """Rolling std along axis=0 (dates). Uses cumsum of x and x^2."""
    n_dates, n_symbols = data.shape
    result = np.full_like(data, np.nan)

    # Handle NaN values
    valid = ~np.isnan(data)
    data_filled = np.where(valid, data, 0.0)
    data_sq = data_filled ** 2

    cum_x = np.zeros((n_dates + 1, n_symbols), dtype=np.float64)
    cum_x2 = np.zeros((n_dates + 1, n_symbols), dtype=np.float64)
    cum_valid = np.zeros((n_dates + 1, n_symbols), dtype=np.float64)

    np.cumsum(data_filled, axis=0, out=cum_x[1:])
    np.cumsum(data_sq, axis=0, out=cum_x2[1:])
    np.cumsum(valid.astype(np.float64), axis=0, out=cum_valid[1:])

    sum_x = cum_x[window:] - cum_x[:-window]
    sum_x2 = cum_x2[window:] - cum_x2[:-window]
    count = cum_valid[window:] - cum_valid[:-window]

    mask = count >= 2
    mean = sum_x / (count + 1e-10)
    variance = sum_x2 / (count + 1e-10) - mean ** 2
    variance = np.maximum(variance, 0)
    result[window - 1:][mask] = np.sqrt(variance[mask])
    return result


def rolling_var(data: np.ndarray, window: int) -> np.ndarray:
    """Rolling variance along axis=0."""
    std = rolling_std(data, window)
    return std ** 2


def rolling_min(data: np.ndarray, window: int) -> np.ndarray:
    """Rolling min along axis=0 (dates). Uses a simple but correct approach."""
    n_dates, n_symbols = data.shape
    result = np.full_like(data, np.nan)
    for i in range(window - 1, n_dates):
        result[i] = np.nanmin(data[i - window + 1:i + 1], axis=0)
    return result


def rolling_max(data: np.ndarray, window: int) -> np.ndarray:
    """Rolling max along axis=0 (dates)."""
    n_dates, n_symbols = data.shape
    result = np.full_like(data, np.nan)
    for i in range(window - 1, n_dates):
        result[i] = np.nanmax(data[i - window + 1:i + 1], axis=0)
    return result


def rolling_sum(data: np.ndarray, window: int) -> np.ndarray:
    """Rolling sum along axis=0."""
    n_dates, n_symbols = data.shape
    result = np.full_like(data, np.nan)
    cumsum = np.zeros((n_dates + 1, n_symbols), dtype=np.float64)
    np.cumsum(np.where(np.isnan(data), 0, data), axis=0, out=cumsum[1:])
    valid_count = np.zeros((n_dates + 1, n_symbols), dtype=np.float64)
    np.cumsum(~np.isnan(data).astype(np.float64), axis=0, out=valid_count[1:])
    count = valid_count[window:] - valid_count[:-window]
    mask = count >= window
    result[window - 1:][mask] = (cumsum[window:] - cumsum[:-window])[mask]
    return result


def pct_change(data: np.ndarray, period: int = 1) -> np.ndarray:
    """Percentage change along axis=0."""
    result = np.full_like(data, np.nan)
    result[period:] = (data[period:] - data[:-period]) / (data[:-period] + 1e-10)
    return result


def diff(data: np.ndarray, period: int = 1) -> np.ndarray:
    """Difference along axis=0."""
    result = np.full_like(data, np.nan)
    result[period:] = data[period:] - data[:-period]
    return result


def shift(data: np.ndarray, period: int = 1) -> np.ndarray:
    """Shift along axis=0."""
    result = np.full_like(data, np.nan)
    if period > 0:
        result[period:] = data[:-period]
    elif period < 0:
        result[:period] = data[-period:]
    else:
        result[:] = data
    return result


def ewm_mean(data: np.ndarray, span: int, min_periods: int = 1) -> np.ndarray:
    """Exponential weighted mean along axis=0 (dates).
    Pure numpy implementation — O(n_dates × n_symbols) with minimal Python overhead.
    """
    alpha = 2.0 / (span + 1)
    n_dates, n_symbols = data.shape
    result = np.full_like(data, np.nan)

    # Find first valid value for each column
    valid = ~np.isnan(data)
    first_valid = np.where(valid.any(axis=0), valid.argmax(axis=0), n_dates)

    # Initialize with first valid value or 0
    result[0] = np.where(first_valid == 0, data[0], 0.0)

    for i in range(1, n_dates):
        mask = i >= first_valid
        result[i] = np.where(mask,
                             alpha * np.where(valid[i], data[i], result[i - 1])
                             + (1 - alpha) * result[i - 1],
                             np.nan)

    # Set values before min_periods to NaN
    for col in range(n_symbols):
        fv = first_valid[col]
        if fv < n_dates:
            result[fv:fv + min_periods - 1, col] = np.nan

    return result


def rolling_corr(x: np.ndarray, y: np.ndarray, window: int) -> np.ndarray:
    """Rolling correlation between x and y along axis=0.
    Uses cumsum-based formula: corr = (E[XY] - E[X]E[Y]) / (std_X * std_Y)
    """
    n_dates = x.shape[0]
    result = np.full_like(x, np.nan)

    valid = ~np.isnan(x) & ~np.isnan(y)
    x_filled = np.where(valid, x, 0.0)
    y_filled = np.where(valid, y, 0.0)
    xy = x_filled * y_filled

    cum_x = np.zeros((n_dates + 1, x.shape[1]), dtype=np.float64)
    cum_y = np.zeros((n_dates + 1, x.shape[1]), dtype=np.float64)
    cum_x2 = np.zeros((n_dates + 1, x.shape[1]), dtype=np.float64)
    cum_y2 = np.zeros((n_dates + 1, x.shape[1]), dtype=np.float64)
    cum_xy = np.zeros((n_dates + 1, x.shape[1]), dtype=np.float64)
    cum_valid = np.zeros((n_dates + 1, x.shape[1]), dtype=np.float64)

    np.cumsum(x_filled, axis=0, out=cum_x[1:])
    np.cumsum(y_filled, axis=0, out=cum_y[1:])
    np.cumsum(x_filled ** 2, axis=0, out=cum_x2[1:])
    np.cumsum(y_filled ** 2, axis=0, out=cum_y2[1:])
    np.cumsum(xy, axis=0, out=cum_xy[1:])
    np.cumsum(valid.astype(np.float64), axis=0, out=cum_valid[1:])

    sum_x = cum_x[window:] - cum_x[:-window]
    sum_y = cum_y[window:] - cum_y[:-window]
    sum_x2 = cum_x2[window:] - cum_x2[:-window]
    sum_y2 = cum_y2[window:] - cum_y2[:-window]
    sum_xy = cum_xy[window:] - cum_xy[:-window]
    count = cum_valid[window:] - cum_valid[:-window]

    mask = count >= 2
    mean_x = sum_x / (count + 1e-10)
    mean_y = sum_y / (count + 1e-10)
    var_x = sum_x2 / (count + 1e-10) - mean_x ** 2
    var_y = sum_y2 / (count + 1e-10) - mean_y ** 2
    cov_xy = sum_xy / (count + 1e-10) - mean_x * mean_y

    var_x = np.maximum(var_x, 0)
    var_y = np.maximum(var_y, 0)
    denom = np.sqrt(var_x * var_y)
    denom = np.where(denom < 1e-10, 1e-10, denom)

    result[window - 1:][mask] = cov_xy[mask] / denom[mask]
    return result


def cumsum(data: np.ndarray) -> np.ndarray:
    """Cumulative sum along axis=0."""
    result = np.full_like(data, np.nan)
    valid = ~np.isnan(data)
    data_filled = np.where(valid, data, 0.0)

    cum = np.zeros(data.shape, dtype=np.float64)
    cum[0] = data_filled[0]
    for i in range(1, data.shape[0]):
        cum[i] = data_filled[i] + np.where(valid[i], cum[i - 1], cum[i - 1])
    result = cum
    # Set NaN where data was NaN at first valid
    for col in range(data.shape[1]):
        fv = np.where(valid[:, col])[0]
        if len(fv) == 0:
            result[:, col] = np.nan
        else:
            result[:fv[0], col] = np.nan
    return result


def sign(data: np.ndarray) -> np.ndarray:
    """Sign of values along axis=0."""
    return np.sign(data)


def clip(data: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Clip values."""
    return np.clip(data, lo, hi)


def abs(data: np.ndarray) -> np.ndarray:
    """Absolute values."""
    return np.abs(data)


def to_float(data) -> np.ndarray:
    """Convert to float64, handling pandas Series with MultiIndex."""
    if hasattr(data, 'values'):
        arr = data.values.astype(np.float64)
    else:
        arr = np.asarray(data, dtype=np.float64)
    if arr.ndim == 1:
        return arr
    return arr
