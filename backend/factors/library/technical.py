"""Technical indicator factors — vectorized across all symbols.

Functions accept either:
- MultiIndex DataFrame with (date, symbol) index → vectorized compute
- Single-stock DataFrame → per-stock compute (backward compatible)
"""

import numpy as np
import pandas as pd
from typing import Dict


def _is_grouped(df: pd.DataFrame) -> bool:
    """Check if df has MultiIndex with symbol level."""
    return isinstance(df.index, pd.MultiIndex) and "symbol" in df.index.names


def compute_moving_averages(df: pd.DataFrame) -> Dict[str, pd.Series]:
    """Moving average-based factors."""
    factors = {}
    close = df["close"]

    if _is_grouped(df):
        # Compute all rolling means once, reuse for ratio/slope/bullish
        ma_dict = {}
        for window in [5, 10, 20, 30, 60]:
            ma_dict[window] = close.groupby(level="symbol").rolling(window).mean().droplevel(0)

        for window, ma in ma_dict.items():
            factors[f"ma_{window}_ratio"] = close / (ma + 1e-8) - 1.0

        for window in [5, 20]:
            ma = ma_dict[window]
            ma_diff5 = ma.groupby(level="symbol").diff(5)
            ma_shift5 = ma.groupby(level="symbol").shift(5)
            factors[f"ma_slope_{window}"] = ma_diff5 / (ma_shift5 + 1e-8)

        factors["ma_bullish"] = ((ma_dict[5] > ma_dict[10]) & (ma_dict[10] > ma_dict[20])).astype(float)
        factors["ma_bearish"] = ((ma_dict[5] < ma_dict[10]) & (ma_dict[10] < ma_dict[20])).astype(float)
    else:
        for window in [5, 10, 20, 30, 60]:
            ma = close.rolling(window).mean()
            factors[f"ma_{window}_ratio"] = close / (ma + 1e-8) - 1.0

        for window in [5, 20]:
            ma = close.rolling(window).mean()
            factors[f"ma_slope_{window}"] = ma.diff(5) / (ma.shift(5) + 1e-8)

        ma5 = close.rolling(5).mean()
        ma10 = close.rolling(10).mean()
        ma20 = close.rolling(20).mean()
        factors["ma_bullish"] = ((ma5 > ma10) & (ma10 > ma20)).astype(float)
        factors["ma_bearish"] = ((ma5 < ma10) & (ma10 < ma20)).astype(float)

    return factors


def compute_macd(df: pd.DataFrame, fast: int = 12, slow: int = 26, signal: int = 9) -> Dict[str, pd.Series]:
    """MACD factor."""
    factors = {}
    close = df["close"]

    if _is_grouped(df):
        ema_fast = close.groupby(level="symbol").ewm(span=fast, adjust=False).mean()
        ema_slow = close.groupby(level="symbol").ewm(span=slow, adjust=False).mean()
        dif = ema_fast - ema_slow
        dea = dif.groupby(level="symbol").ewm(span=signal, adjust=False).mean()
        macd = 2 * (dif - dea)

        factors["macd_dif"] = dif / (close + 1e-8)
        factors["macd_dea"] = dea / (close + 1e-8)
        factors["macd_hist"] = macd / (close + 1e-8)
        factors["macd_cross"] = np.sign(macd - macd.groupby(level="symbol").shift(1))
    else:
        ema_fast = close.ewm(span=fast, adjust=False).mean()
        ema_slow = close.ewm(span=slow, adjust=False).mean()
        dif = ema_fast - ema_slow
        dea = dif.ewm(span=signal, adjust=False).mean()
        macd = 2 * (dif - dea)

        factors["macd_dif"] = dif / (close + 1e-8)
        factors["macd_dea"] = dea / (close + 1e-8)
        factors["macd_hist"] = macd / (close + 1e-8)
        factors["macd_cross"] = np.sign(macd - macd.shift(1))

    return factors


def compute_rsi(df: pd.DataFrame, periods: list[int] = [6, 12, 24]) -> Dict[str, pd.Series]:
    """RSI (Relative Strength Index) factors."""
    factors = {}
    close = df["close"]
    delta = close.groupby(level="symbol").diff() if _is_grouped(df) else close.diff()

    for period in periods:
        gain = delta.clip(lower=0)
        loss = (-delta).clip(lower=0)
        if _is_grouped(df):
            avg_gain = gain.groupby(level="symbol").ewm(alpha=1/period, min_periods=period, adjust=False).mean()
            avg_loss = loss.groupby(level="symbol").ewm(alpha=1/period, min_periods=period, adjust=False).mean()
        else:
            avg_gain = gain.ewm(alpha=1/period, min_periods=period, adjust=False).mean()
            avg_loss = loss.ewm(alpha=1/period, min_periods=period, adjust=False).mean()
        rs = avg_gain / (avg_loss + 1e-8)
        rsi = 100 - (100 / (1 + rs))
        factors[f"rsi_{period}"] = rsi / 100.0

    return factors


def compute_bollinger(df: pd.DataFrame, window: int = 20, num_std: float = 2.0) -> Dict[str, pd.Series]:
    """Bollinger Bands factors."""
    factors = {}
    close = df["close"]

    if _is_grouped(df):
        ma = close.groupby(level="symbol").rolling(window).mean().droplevel(0)
        std = close.groupby(level="symbol").rolling(window).std().droplevel(0)
        width_ma = std.groupby(level="symbol").rolling(20).mean().droplevel(0) * num_std * 2
    else:
        ma = close.rolling(window).mean()
        std = close.rolling(window).std()
        width_ma = std.rolling(20).mean() * num_std * 2

    upper = ma + num_std * std
    lower = ma - num_std * std
    width = upper - lower

    factors["bb_pct_b"] = (close - lower) / (width + 1e-8)
    factors["bb_width"] = width / (ma + 1e-8)
    factors["bb_squeeze"] = ((width / (width_ma + 1e-8)) < 0.8).astype(float)

    return factors


def compute_kdj(df: pd.DataFrame, window: int = 9) -> Dict[str, pd.Series]:
    """KDJ indicator factors."""
    factors = {}
    high = df["high"]
    low = df["low"]
    close = df["close"]

    if _is_grouped(df):
        lowest_low = low.groupby(level="symbol").rolling(window).min().droplevel(0)
        highest_high = high.groupby(level="symbol").rolling(window).max().droplevel(0)
        rsv = (close - lowest_low) / (highest_high - lowest_low + 1e-8)
        k = rsv.groupby(level="symbol").ewm(alpha=1/3, adjust=False).mean()
        d = k.groupby(level="symbol").ewm(alpha=1/3, adjust=False).mean()
    else:
        lowest_low = low.rolling(window).min()
        highest_high = high.rolling(window).max()
        rsv = (close - lowest_low) / (highest_high - lowest_low + 1e-8)
        k = rsv.ewm(alpha=1/3, adjust=False).mean()
        d = k.ewm(alpha=1/3, adjust=False).mean()

    j = 3 * k - 2 * d
    factors["kdj_k"] = k
    factors["kdj_d"] = d
    factors["kdj_j"] = j.clip(0, 100) / 100.0

    return factors


def compute_all_technical(df: pd.DataFrame) -> pd.DataFrame:
    """Compute all technical factors."""
    factors = {}
    factors.update(compute_moving_averages(df))
    factors.update(compute_macd(df))
    factors.update(compute_rsi(df))
    factors.update(compute_bollinger(df))
    factors.update(compute_kdj(df))

    if _is_grouped(df):
        return pd.DataFrame(factors, index=df.index)

    result = pd.DataFrame({"date": df["date"]})
    for name, series in factors.items():
        result[name] = series.values
    return result
