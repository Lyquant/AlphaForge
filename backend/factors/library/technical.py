"""Technical indicator factors

Standard technical indicators as factor features:
- Moving average systems (MA/EMA)
- MACD
- RSI
- Bollinger Bands
- KDJ
"""

import numpy as np
import pandas as pd
from typing import Dict


def compute_moving_averages(df: pd.DataFrame) -> Dict[str, pd.Series]:
    """Moving average-based factors"""
    close = df["close"]
    factors = {}

    # MA ratios
    for window in [5, 10, 20, 30, 60]:
        ma = close.rolling(window).mean()
        factors[f"ma_{window}_ratio"] = close / (ma + 1e-8) - 1.0

    # MA slope (trend strength)
    for window in [5, 20]:
        ma = close.rolling(window).mean()
        factors[f"ma_slope_{window}"] = ma.diff(5) / (ma.shift(5) + 1e-8)

    # MA alignment (bullish/bearish)
    ma5 = close.rolling(5).mean()
    ma10 = close.rolling(10).mean()
    ma20 = close.rolling(20).mean()
    factors["ma_bullish"] = ((ma5 > ma10) & (ma10 > ma20)).astype(float)
    factors["ma_bearish"] = ((ma5 < ma10) & (ma10 < ma20)).astype(float)

    return factors


def compute_macd(df: pd.DataFrame, fast: int = 12, slow: int = 26, signal: int = 9) -> Dict[str, pd.Series]:
    """MACD factor"""
    close = df["close"]
    factors = {}

    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()
    dif = ema_fast - ema_slow
    dea = dif.ewm(span=signal, adjust=False).mean()
    macd = 2 * (dif - dea)

    factors["macd_dif"] = dif / (close + 1e-8)
    factors["macd_dea"] = dea / (close + 1e-8)
    factors["macd_hist"] = macd / (close + 1e-8)

    # MACD zero-cross signal
    factors["macd_cross"] = np.sign(macd - macd.shift(1))

    return factors


def compute_rsi(df: pd.DataFrame, periods: list[int] = [6, 12, 24]) -> Dict[str, pd.Series]:
    """RSI (Relative Strength Index) factors"""
    close = df["close"]
    delta = close.diff()
    factors = {}

    for period in periods:
        gain = delta.clip(lower=0)
        loss = (-delta).clip(lower=0)
        avg_gain = gain.ewm(alpha=1/period, min_periods=period, adjust=False).mean()
        avg_loss = loss.ewm(alpha=1/period, min_periods=period, adjust=False).mean()
        rs = avg_gain / (avg_loss + 1e-8)
        rsi = 100 - (100 / (1 + rs))

        factors[f"rsi_{period}"] = rsi / 100.0  # Normalize to [0, 1]

    return factors


def compute_bollinger(df: pd.DataFrame, window: int = 20, num_std: float = 2.0) -> Dict[str, pd.Series]:
    """Bollinger Bands factors"""
    close = df["close"]
    factors = {}

    ma = close.rolling(window).mean()
    std = close.rolling(window).std()
    upper = ma + num_std * std
    lower = ma - num_std * std
    width = upper - lower

    # %B - position within bands
    factors["bb_pct_b"] = (close - lower) / (width + 1e-8)

    # Bandwidth
    factors["bb_width"] = width / (ma + 1e-8)

    # Squeeze detection (narrow bands)
    factors["bb_squeeze"] = (width / (width.rolling(20).mean() + 1e-8)) < 0.8

    return factors


def compute_kdj(df: pd.DataFrame, window: int = 9) -> Dict[str, pd.Series]:
    """KDJ indicator factors"""
    high = df["high"]
    low = df["low"]
    close = df["close"]
    factors = {}

    lowest_low = low.rolling(window).min()
    highest_high = high.rolling(window).max()
    rsv = (close - lowest_low) / (highest_high - lowest_low + 1e-8)

    k = rsv.ewm(alpha=1/3, adjust=False).mean()
    d = k.ewm(alpha=1/3, adjust=False).mean()
    j = 3 * k - 2 * d

    factors["kdj_k"] = k
    factors["kdj_d"] = d
    factors["kdj_j"] = j.clip(0, 100) / 100.0  # Normalize

    return factors


def compute_all_technical(df: pd.DataFrame) -> pd.DataFrame:
    """Compute all technical factors for a single stock.

    Args:
        df: DataFrame with columns: date, open, high, low, close, volume

    Returns:
        DataFrame with date and all computed factor columns
    """
    factors = {}
    factors.update(compute_moving_averages(df))
    factors.update(compute_macd(df))
    factors.update(compute_rsi(df))
    factors.update(compute_bollinger(df))
    factors.update(compute_kdj(df))

    result = pd.DataFrame({"date": df["date"]})
    for name, series in factors.items():
        result[name] = series.values

    return result
