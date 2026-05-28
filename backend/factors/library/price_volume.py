"""Price-volume factor computation

Factors derived from price and volume data:
- Momentum: ROC(5/10/20/30/60)
- Reversal: short-term mean reversion
- Volatility: realized vol, ATR
- Turnover: volume/float_shares proxy
- Volume-price correlation
"""

import numpy as np
import pandas as pd
from typing import Dict


def compute_momentum(df: pd.DataFrame) -> Dict[str, pd.Series]:
    """Momentum factors - rate of change over various windows"""
    close = df["close"]
    factors = {}

    for window in [5, 10, 20, 30, 60]:
        factors[f"roc_{window}"] = close.pct_change(window)

    return factors


def compute_reversal(df: pd.DataFrame) -> Dict[str, pd.Series]:
    """Short-term reversal factors"""
    close = df["close"]
    high = df["high"]
    low = df["low"]
    factors = {}

    # 5-day reversal (mean reversion signal)
    factors["reversal_5"] = -close.pct_change(5)

    # Upper/lower shadow ratio
    body = (close - df["open"]).abs()
    upper_shadow = high - df[["open", "close"]].max(axis=1)
    lower_shadow = df[["open", "close"]].min(axis=1) - low
    factors["upper_shadow_ratio"] = upper_shadow / (body + 1e-8)
    factors["lower_shadow_ratio"] = lower_shadow / (body + 1e-8)

    return factors


def compute_volatility(df: pd.DataFrame) -> Dict[str, pd.Series]:
    """Volatility factors"""
    close = df["close"]
    high = df["high"]
    low = df["low"]
    factors = {}

    # Realized volatility
    returns = close.pct_change()
    for window in [5, 10, 20, 60]:
        factors[f"volatility_{window}"] = returns.rolling(window).std()

    # ATR (Average True Range)
    prev_close = close.shift(1)
    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1).max(axis=1)
    for window in [5, 10, 20]:
        factors[f"atr_{window}"] = tr.rolling(window).mean() / close

    return factors


def compute_turnover(df: pd.DataFrame) -> Dict[str, pd.Series]:
    """Turnover and volume-related factors"""
    volume = df["volume"]
    close = df["close"]
    factors = {}

    # Volume MA ratio
    for window in [5, 10, 20]:
        vol_ma = volume.rolling(window).mean()
        factors[f"vol_ma_ratio_{window}"] = volume / (vol_ma + 1e-8)

    # Volume trend
    factors["vol_trend_20"] = volume.rolling(20).mean() / (volume.rolling(60).mean() + 1e-8)

    # Amount/Volume (average price proxy)
    if "amount" in df.columns:
        factors["avg_price_ratio"] = (df["amount"] / (volume + 1e-8)) / close

    return factors


def compute_volume_price(df: pd.DataFrame) -> Dict[str, pd.Series]:
    """Volume-price correlation factors"""
    close = df["close"]
    volume = df["volume"]
    factors = {}

    # Volume-price correlation
    returns = close.pct_change()
    for window in [10, 20, 60]:
        factors[f"vol_ret_corr_{window}"] = returns.rolling(window).corr(
            volume.pct_change().rolling(1).mean()
        )

    # OBV (On-Balance Volume)
    direction = np.sign(close - close.shift(1))
    obv = (volume * direction).cumsum()
    factors["obv_slope_20"] = obv.diff(20) / (obv.rolling(20).std() + 1e-8)

    # VWAP deviation
    if "amount" in df.columns:
        vwap = df["amount"] / (volume + 1e-8)
        factors["vwap_deviation"] = (close - vwap) / (vwap + 1e-8)

    return factors


def compute_all_price_volume(df: pd.DataFrame) -> pd.DataFrame:
    """Compute all price-volume factors for a single stock.

    Args:
        df: DataFrame with columns: date, open, high, low, close, volume, [amount]

    Returns:
        DataFrame with date and all computed factor columns
    """
    factors = {}
    factors.update(compute_momentum(df))
    factors.update(compute_reversal(df))
    factors.update(compute_volatility(df))
    factors.update(compute_turnover(df))
    factors.update(compute_volume_price(df))

    result = pd.DataFrame({"date": df["date"]})
    for name, series in factors.items():
        result[name] = series.values

    return result
