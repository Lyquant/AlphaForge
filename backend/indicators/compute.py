"""Compute technical indicators over one instrument's daily bars."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from datetime import date, timedelta

import numpy as np
import pandas as pd

from backend.core.market_db import market_query
from backend.indicators import catalog
from backend.markets import bars as market_bars
from backend.markets import instruments
from backend.markets import spec as market_spec
from backend.markets.errors import MarketDataError

logger = logging.getLogger(__name__)

_DEFAULT_LOOKBACK_DAYS = 400
# A 1m panel over 400 days is ~140k rows for a chart that shows thousands.
_INTRADAY_LOOKBACK_DAYS = {"1m": 1, "5m": 7, "15m": 14, "30m": 30, "1H": 90, "4H": 365}
_INTERVAL_MINUTES = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1H": 60, "4H": 240}
# Chronological history for the deepest chart range; a bar cap that hid the
# 1990s for a daily chart would silently truncate a long-horizon study.
_MAX_BARS_DEFAULT = 12000
_WARMUP_BARS = 600


def _lookback_days(interval: str) -> int:
    return _INTRADAY_LOOKBACK_DAYS.get(interval, _DEFAULT_LOOKBACK_DAYS)


def warmup_days(interval: str) -> int:
    """Calendar days that hold enough bars to warm up a 250-bar indicator."""
    minutes = _INTERVAL_MINUTES.get(interval)
    per_bar = (7.0 if interval == "1w" else 1.0) if minutes is None else minutes / 1440.0
    return int(_WARMUP_BARS * per_bar * 1.6) + 30


class IndicatorError(ValueError):
    """Raised for unknown indicators or out-of-range parameters."""


# ── helpers ────────────────────────────────────────────────────────────


def _tdx_sma(series: pd.Series, n: int, m: int = 1) -> pd.Series:
    """TDX ``SMA(X, N, M)``: recursive average with alpha = M/N."""
    alpha = m / n if n else 1.0
    return series.ewm(alpha=alpha, adjust=False).mean()


def _wilder(series: pd.Series, n: int) -> pd.Series:
    """Wilder smoothing (alpha = 1/N)."""
    return series.ewm(alpha=1.0 / n, adjust=False).mean()


def _true_range(frame: pd.DataFrame) -> pd.Series:
    prev_close = frame["close"].shift(1)
    ranges = pd.concat(
        [
            frame["high"] - frame["low"],
            (frame["high"] - prev_close).abs(),
            (frame["low"] - prev_close).abs(),
        ],
        axis=1,
    )
    return ranges.max(axis=1)


def _typical_price(frame: pd.DataFrame) -> pd.Series:
    return (frame["high"] + frame["low"] + frame["close"]) / 3.0


# ── indicator implementations ──────────────────────────────────────────
# Each returns an ordered mapping of output name -> series.


def _ma(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    return {"ma": frame["close"].rolling(n, min_periods=n).mean()}


def _ema(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    return {"ema": frame["close"].ewm(span=n, adjust=False).mean()}


def _wma(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    weights = np.arange(1, n + 1, dtype=float)
    weights /= weights.sum()
    return {
        "wma": frame["close"]
        .rolling(n, min_periods=n)
        .apply(lambda x: float(np.dot(x, weights)), raw=True)
    }


def _boll(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    k = float(p["k"])
    middle = frame["close"].rolling(n, min_periods=n).mean()
    std = frame["close"].rolling(n, min_periods=n).std(ddof=0)
    return {
        "upper": middle + k * std,
        "middle": middle,
        "lower": middle - k * std,
    }


def _macd(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    fast = int(p["fast"])
    slow = int(p["slow"])
    signal = int(p["signal"])
    close = frame["close"]
    dif = close.ewm(span=fast, adjust=False).mean() - close.ewm(span=slow, adjust=False).mean()
    dea = dif.ewm(span=signal, adjust=False).mean()
    return {"dif": dif, "dea": dea, "macd": 2.0 * (dif - dea)}


def _rsi(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    delta = frame["close"].diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = _wilder(gain, n)
    avg_loss = _wilder(loss, n)
    rs = avg_gain / avg_loss
    rsi = 100.0 - 100.0 / (1.0 + rs)
    rsi = rsi.where(avg_loss.ne(0.0) | avg_gain.ne(0.0), 100.0)
    rsi.iloc[:1] = np.nan
    return {"rsi": rsi}


def _kdj(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["n"])
    k_period = int(p["k_period"])
    d_period = int(p["d_period"])
    highest = frame["high"].rolling(n, min_periods=n).max()
    lowest = frame["low"].rolling(n, min_periods=n).min()
    span = highest - lowest
    rsv = (frame["close"] - lowest) / span.where(span != 0.0) * 100.0
    rsv = rsv.where(span != 0.0, 50.0)
    k = _tdx_sma(rsv, k_period)
    d = _tdx_sma(k, d_period)
    return {"k": k, "d": d, "j": 3.0 * k - 2.0 * d}


def _wr(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    highest = frame["high"].rolling(n, min_periods=n).max()
    lowest = frame["low"].rolling(n, min_periods=n).min()
    span = (highest - lowest).replace(0.0, np.nan)
    return {"wr": -100.0 * (highest - frame["close"]) / span}


def _cci(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    tp = _typical_price(frame)
    ma = tp.rolling(n, min_periods=n).mean()
    md = tp.rolling(n, min_periods=n).apply(
        lambda x: float(np.mean(np.abs(x - x.mean()))), raw=True
    )
    return {"cci": (tp - ma) / (0.015 * md.replace(0.0, np.nan))}


def _roc(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    past = frame["close"].shift(n)
    return {"roc": (frame["close"] / past.replace(0.0, np.nan) - 1.0) * 100.0}


def _psy(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    up = (frame["close"].diff() > 0).astype(float)
    return {"psy": up.rolling(n, min_periods=n).sum() / n * 100.0}


def _mfi(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    tp = _typical_price(frame)
    flow = tp * frame["volume"]
    direction = tp.diff()
    positive = flow.where(direction > 0, 0.0).rolling(n, min_periods=n).sum()
    negative = flow.where(direction < 0, 0.0).rolling(n, min_periods=n).sum()
    ratio = positive / negative
    mfi = 100.0 - 100.0 / (1.0 + ratio)
    mfi = mfi.where(positive.ne(0.0) | negative.ne(0.0), 100.0)
    return {"mfi": mfi}


def _bias(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    ma = frame["close"].rolling(n, min_periods=n).mean()
    return {"bias": (frame["close"] - ma) / ma.replace(0.0, np.nan) * 100.0}


def _atr(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    tr = _true_range(frame)
    atr = pd.Series(np.nan, index=tr.index, dtype=float)
    if len(tr) >= n:
        atr.iloc[n - 1] = float(tr.iloc[:n].mean())
        for i in range(n, len(tr)):
            atr.iloc[i] = (atr.iloc[i - 1] * (n - 1) + float(tr.iloc[i])) / n
    return {"atr": atr}


def _std(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    return {"std": frame["close"].rolling(n, min_periods=n).std(ddof=0)}


def _obv(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    direction = np.sign(frame["close"].diff().fillna(0.0))
    return {"obv": (direction * frame["volume"].fillna(0.0)).cumsum()}


def _vol_ma(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    return {"vol_ma": frame["volume"].rolling(n, min_periods=n).mean()}


# ── shared building blocks ─────────────────────────────────────────────


def _wma_series(series: pd.Series, n: int, *, min_periods: int | None = None) -> pd.Series:
    n = max(1, int(n))
    weights = np.arange(1, n + 1, dtype=float)
    weights /= weights.sum()
    return series.rolling(n, min_periods=min_periods or n).apply(
        lambda x: float(np.dot(x, weights)), raw=True
    )


def _atr_series(frame: pd.DataFrame, n: int) -> pd.Series:
    """Wilder ATR with the classic SMA seed, matching the published ``atr``.

    Using the same seed everywhere means ``natr`` is exactly ``atr / close`` and
    the ATR-consuming indicators warm up on the same bar as the standalone one.
    """
    n = max(1, int(n))
    tr = _true_range(frame)
    out = pd.Series(np.nan, index=tr.index, dtype=float)
    if len(tr) >= n:
        out.iloc[n - 1] = float(tr.iloc[:n].mean())
        for i in range(n, len(tr)):
            out.iloc[i] = (out.iloc[i - 1] * (n - 1) + float(tr.iloc[i])) / n
    return out


def _clv(frame: pd.DataFrame) -> pd.Series:
    rng = (frame["high"] - frame["low"]).replace(0.0, np.nan)
    return ((frame["close"] - frame["low"]) - (frame["high"] - frame["close"])) / rng


def _linreg_last(values: np.ndarray) -> float:
    if np.isnan(values).any():
        return np.nan
    x = np.arange(len(values), dtype=float)
    slope, intercept = np.polyfit(x, values, 1)
    return float(slope * (len(values) - 1) + intercept)


# ── trend ──────────────────────────────────────────────────────────────


def _supertrend(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    mult = float(p["multiplier"])
    hl2 = (frame["high"] + frame["low"]) / 2.0
    atr = _atr_series(frame, n)
    close = frame["close"].to_numpy(dtype=float)
    upper = (hl2 + mult * atr).to_numpy(dtype=float)
    lower = (hl2 - mult * atr).to_numpy(dtype=float)
    size = len(frame)
    final_upper = upper.copy()
    final_lower = lower.copy()
    trend = np.ones(size, dtype=float)
    line = np.full(size, np.nan)
    for i in range(1, size):
        if close[i - 1] <= final_upper[i - 1]:
            final_upper[i] = min(upper[i], final_upper[i - 1])
        if close[i - 1] >= final_lower[i - 1]:
            final_lower[i] = max(lower[i], final_lower[i - 1])
        if close[i] > final_upper[i]:
            trend[i] = 1.0
        elif close[i] < final_lower[i]:
            trend[i] = -1.0
        else:
            trend[i] = trend[i - 1]
            if trend[i] > 0:
                final_lower[i] = max(final_lower[i], final_lower[i - 1])
            else:
                final_upper[i] = min(final_upper[i], final_upper[i - 1])
        line[i] = final_lower[i] if trend[i] > 0 else final_upper[i]
    return {
        "supertrend": pd.Series(line, index=frame.index),
        "direction": pd.Series(trend, index=frame.index),
    }


def _psar(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    step = float(p["step"])
    max_step = float(p["max_step"])
    high = frame["high"].to_numpy(dtype=float)
    low = frame["low"].to_numpy(dtype=float)
    size = len(frame)
    out = np.full(size, np.nan)
    if size < 2:
        return {"psar": pd.Series(out, index=frame.index)}
    bull = high[1] >= high[0]
    af = step
    extreme = high[1] if bull else low[1]
    sar = low[0] if bull else high[0]
    out[1] = sar
    for i in range(2, size):
        sar = sar + af * (extreme - sar)
        if bull:
            sar = min(sar, low[i - 1], low[i - 2])
            if high[i] > extreme:
                extreme = high[i]
                af = min(af + step, max_step)
            if low[i] < sar:
                bull = False
                sar = extreme
                extreme = low[i]
                af = step
        else:
            sar = max(sar, high[i - 1], high[i - 2])
            if low[i] < extreme:
                extreme = low[i]
                af = min(af + step, max_step)
            if high[i] > sar:
                bull = True
                sar = extreme
                extreme = high[i]
                af = step
        out[i] = sar
    return {"psar": pd.Series(out, index=frame.index)}


def _ichimoku(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    high = frame["high"]
    low = frame["low"]

    def midline(n: int) -> pd.Series:
        return (high.rolling(n, min_periods=n).max() + low.rolling(n, min_periods=n).min()) / 2.0

    tenkan = midline(int(p["tenkan"]))
    kijun = midline(int(p["kijun"]))
    shift = int(p["kijun"])
    return {
        "tenkan": tenkan,
        "kijun": kijun,
        "senkou_a": ((tenkan + kijun) / 2.0).shift(shift),
        "senkou_b": midline(int(p["senkou"])).shift(shift),
        "chikou": frame["close"].shift(-shift),
    }


def _donchian(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    upper = frame["high"].rolling(n, min_periods=n).max()
    lower = frame["low"].rolling(n, min_periods=n).min()
    return {"upper": upper, "middle": (upper + lower) / 2.0, "lower": lower}


def _keltner(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    atr_n = int(p["atr_window"])
    mult = float(p["multiplier"])
    middle = frame["close"].ewm(span=n, adjust=False).mean()
    atr = _atr_series(frame, atr_n)
    return {"upper": middle + mult * atr, "middle": middle, "lower": middle - mult * atr}


def _vwap(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    typical = _typical_price(frame)
    volume = frame["volume"].fillna(0.0)
    pv = (typical * volume).rolling(n, min_periods=n).sum()
    vol = volume.rolling(n, min_periods=n).sum().replace(0.0, np.nan)
    return {"vwap": pv / vol}


def _dema(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    first = frame["close"].ewm(span=n, adjust=False).mean()
    second = first.ewm(span=n, adjust=False).mean()
    return {"dema": 2.0 * first - second}


def _tema(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    first = frame["close"].ewm(span=n, adjust=False).mean()
    second = first.ewm(span=n, adjust=False).mean()
    third = second.ewm(span=n, adjust=False).mean()
    return {"tema": 3.0 * first - 3.0 * second + third}


def _hma(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    half = max(1, n // 2)
    root = max(1, int(round(np.sqrt(n))))
    raw = 2.0 * _wma_series(frame["close"], half) - _wma_series(frame["close"], n)
    return {"hma": _wma_series(raw, root)}


def _vwma(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    volume = frame["volume"].fillna(0.0)
    pv = (frame["close"] * volume).rolling(n, min_periods=n).sum()
    vol = volume.rolling(n, min_periods=n).sum().replace(0.0, np.nan)
    return {"vwma": pv / vol}


# ── momentum ───────────────────────────────────────────────────────────


def _adx(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    up = frame["high"].diff()
    down = -frame["low"].diff()
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=frame.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=frame.index)
    atr = _atr_series(frame, n).replace(0.0, np.nan)
    plus_di = 100.0 * _wilder(plus_dm, n) / atr
    minus_di = 100.0 * _wilder(minus_dm, n) / atr
    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan)
    return {"adx": _wilder(dx, n), "plus_di": plus_di, "minus_di": minus_di}


def _stoch(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    k_period = int(p["k_period"])
    d_period = int(p["d_period"])
    highest = frame["high"].rolling(n, min_periods=n).max()
    lowest = frame["low"].rolling(n, min_periods=n).min()
    raw = (frame["close"] - lowest) / (highest - lowest).replace(0.0, np.nan) * 100.0
    k = raw.rolling(k_period, min_periods=k_period).mean()
    d = k.rolling(d_period, min_periods=d_period).mean()
    return {"k": k, "d": d}


def _cmo(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    delta = frame["close"].diff()
    gain = delta.clip(lower=0.0).rolling(n, min_periods=n).sum()
    loss = (-delta).clip(lower=0.0).rolling(n, min_periods=n).sum()
    return {"cmo": 100.0 * (gain - loss) / (gain + loss).replace(0.0, np.nan)}


def _tsi(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    long_n = int(p["long"])
    short_n = int(p["short"])
    momentum = frame["close"].diff()
    smoothed = momentum.ewm(span=long_n, adjust=False).mean()
    smoothed = smoothed.ewm(span=short_n, adjust=False).mean()
    absolute = momentum.abs().ewm(span=long_n, adjust=False).mean()
    absolute = absolute.ewm(span=short_n, adjust=False).mean()
    return {"tsi": 100.0 * smoothed / absolute.replace(0.0, np.nan)}


def _uo(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    w1, w2, w3 = int(p["window1"]), int(p["window2"]), int(p["window3"])
    true_low = pd.concat([frame["low"], frame["close"].shift(1)], axis=1).min(axis=1)
    buying_pressure = frame["close"] - true_low
    true_range = _true_range(frame)

    def average(n: int) -> pd.Series:
        denominator = true_range.rolling(n, min_periods=n).sum().replace(0.0, np.nan)
        return buying_pressure.rolling(n, min_periods=n).sum() / denominator

    return {"uo": 100.0 * (4.0 * average(w1) + 2.0 * average(w2) + average(w3)) / 7.0}


def _ao(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    fast, slow = int(p["fast"]), int(p["slow"])
    median = (frame["high"] + frame["low"]) / 2.0
    return {
        "ao": median.rolling(fast, min_periods=fast).mean()
        - median.rolling(slow, min_periods=slow).mean()
    }


def _dpo(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    average = frame["close"].rolling(n, min_periods=n).mean()
    return {"dpo": frame["close"].shift(n // 2 + 1) - average}


def _coppock(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    close = frame["close"]
    legs = close.pct_change(int(p["roc1"])) + close.pct_change(int(p["roc2"]))
    return {"coppock": _wma_series(legs * 100.0, int(p["window"]))}


def _trix(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    first = frame["close"].ewm(span=n, adjust=False).mean()
    second = first.ewm(span=n, adjust=False).mean()
    third = second.ewm(span=n, adjust=False).mean()
    return {"trix": 100.0 * third.pct_change(fill_method=None)}


def _ppo(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    fast, slow, signal_n = int(p["fast"]), int(p["slow"]), int(p["signal"])
    fast_ema = frame["close"].ewm(span=fast, adjust=False).mean()
    slow_ema = frame["close"].ewm(span=slow, adjust=False).mean()
    ppo = 100.0 * (fast_ema - slow_ema) / slow_ema.replace(0.0, np.nan)
    return {"ppo": ppo, "signal": ppo.ewm(span=signal_n, adjust=False).mean()}


def _aroon(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    window = n + 1
    up = (
        frame["high"]
        .rolling(window, min_periods=window)
        .apply(lambda x: 100.0 * float(np.argmax(x)) / n, raw=True)
    )
    down = (
        frame["low"]
        .rolling(window, min_periods=window)
        .apply(lambda x: 100.0 * float(np.argmin(x)) / n, raw=True)
    )
    return {"aroon_up": up, "aroon_down": down, "aroon_osc": up - down}


def _wavetrend(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    channel = int(p["channel"])
    average = int(p["average"])
    typical = _typical_price(frame)
    esa = typical.ewm(span=channel, adjust=False).mean()
    deviation = (typical - esa).abs().ewm(span=channel, adjust=False).mean()
    ci = (typical - esa) / (0.015 * deviation.replace(0.0, np.nan))
    wt1 = ci.ewm(span=average, adjust=False).mean()
    wt2 = wt1.rolling(4, min_periods=4).mean()
    return {"wt1": wt1, "wt2": wt2}


def _squeeze_momentum(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    bb_mult = float(p["bb_mult"])
    kc_mult = float(p["kc_mult"])
    close = frame["close"]
    basis = close.rolling(n, min_periods=n).mean()
    deviation = close.rolling(n, min_periods=n).std(ddof=0)
    atr = _atr_series(frame, n)
    squeeze = ((basis - bb_mult * deviation) > (basis - kc_mult * atr)) & (
        (basis + bb_mult * deviation) < (basis + kc_mult * atr)
    )
    donchian_mid = (
        frame["high"].rolling(n, min_periods=n).max() + frame["low"].rolling(n, min_periods=n).min()
    ) / 2.0
    delta = close - (donchian_mid + basis) / 2.0
    momentum = delta.rolling(n, min_periods=n).apply(_linreg_last, raw=True)
    return {"momentum": momentum, "squeeze": squeeze.astype(float)}


# ── volatility ─────────────────────────────────────────────────────────


def _boll_bands(frame: pd.DataFrame, n: int, k: float) -> tuple[pd.Series, pd.Series, pd.Series]:
    middle = frame["close"].rolling(n, min_periods=n).mean()
    deviation = frame["close"].rolling(n, min_periods=n).std(ddof=0)
    return middle + k * deviation, middle, middle - k * deviation


def _bbwidth(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    upper, middle, lower = _boll_bands(frame, int(p["window"]), float(p["k"]))
    return {"bbwidth": (upper - lower) / middle.replace(0.0, np.nan) * 100.0}


def _bbpct(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    upper, _, lower = _boll_bands(frame, int(p["window"]), float(p["k"]))
    return {"bbpct": (frame["close"] - lower) / (upper - lower).replace(0.0, np.nan) * 100.0}


def _choppiness(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    true_range = _true_range(frame).rolling(n, min_periods=n).sum()
    highest = frame["high"].rolling(n, min_periods=n).max()
    lowest = frame["low"].rolling(n, min_periods=n).min()
    span = (highest - lowest).replace(0.0, np.nan)
    return {"chop": 100.0 * np.log10(true_range / span) / np.log10(n)}


def _natr(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    return {"natr": _atr_series(frame, n) / frame["close"].replace(0.0, np.nan) * 100.0}


def _vixfix(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    highest = frame["close"].rolling(n, min_periods=n).max()
    return {"vixfix": (highest - frame["low"]) / highest.replace(0.0, np.nan) * 100.0}


# ── volume ─────────────────────────────────────────────────────────────


def _ad(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    flow = _clv(frame).fillna(0.0) * frame["volume"].fillna(0.0)
    return {"ad": flow.cumsum()}


def _cmf(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    flow = _clv(frame).fillna(0.0) * frame["volume"].fillna(0.0)
    volume = frame["volume"].fillna(0.0).rolling(n, min_periods=n).sum().replace(0.0, np.nan)
    return {"cmf": flow.rolling(n, min_periods=n).sum() / volume}


def _emv(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    midpoint = (frame["high"] + frame["low"]) / 2.0
    distance = midpoint - midpoint.shift(1)
    span = (frame["high"] - frame["low"]).replace(0.0, np.nan)
    box = (frame["volume"].fillna(0.0) / 10_000.0) / span
    return {"emv": (distance / box.replace(0.0, np.nan)).rolling(n, min_periods=n).mean()}


def _force(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    raw = (frame["close"] - frame["close"].shift(1)) * frame["volume"].fillna(0.0)
    return {"force": raw.ewm(span=n, adjust=False).mean()}


def _utbot(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    mult = float(p["multiplier"])
    close = frame["close"].to_numpy(dtype=float)
    atr = _atr_series(frame, n).to_numpy(dtype=float)
    size = len(frame)
    stop = np.full(size, np.nan)
    buy = np.zeros(size)
    sell = np.zeros(size)
    if size == 0:
        empty = pd.Series(dtype=float, index=frame.index)
        return {"trailing_stop": empty, "buy": empty, "sell": empty}
    stop[0] = close[0]
    for i in range(1, size):
        previous = stop[i - 1]
        loss = mult * (0.0 if np.isnan(atr[i]) else atr[i])
        if close[i] > previous and close[i - 1] > previous:
            stop[i] = max(previous, close[i] - loss)
        elif close[i] < previous and close[i - 1] < previous:
            stop[i] = min(previous, close[i] + loss)
        elif close[i] > previous:
            stop[i] = close[i] - loss
        else:
            stop[i] = close[i] + loss
        if close[i] > stop[i] and close[i - 1] <= previous:
            buy[i] = 1.0
        if close[i] < stop[i] and close[i - 1] >= previous:
            sell[i] = 1.0
    return {
        "trailing_stop": pd.Series(stop, index=frame.index),
        "buy": pd.Series(buy, index=frame.index),
        "sell": pd.Series(sell, index=frame.index),
    }


# ── ports of TradingView community scripts ─────────────────────────────


def _chandelier_exit(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    mult = float(p["multiplier"])
    close = frame["close"]
    atr = _atr_series(frame, n)
    long_raw = close.rolling(n, min_periods=n).max() - mult * atr
    short_raw = close.rolling(n, min_periods=n).min() + mult * atr
    long_stop = long_raw.to_numpy(dtype=float).copy()
    short_stop = short_raw.to_numpy(dtype=float).copy()
    values = close.to_numpy(dtype=float)
    direction = np.ones(len(frame), dtype=float)
    for i in range(1, len(frame)):
        if values[i - 1] > long_stop[i - 1]:
            candidate = long_raw.iloc[i]
            long_stop[i] = (
                max(candidate, long_stop[i - 1]) if not np.isnan(candidate) else long_stop[i - 1]
            )
        if values[i - 1] < short_stop[i - 1]:
            candidate = short_raw.iloc[i]
            short_stop[i] = (
                min(candidate, short_stop[i - 1]) if not np.isnan(candidate) else short_stop[i - 1]
            )
        if values[i] > short_stop[i - 1]:
            direction[i] = 1.0
        elif values[i] < long_stop[i - 1]:
            direction[i] = -1.0
        else:
            direction[i] = direction[i - 1]
    return {
        "long_stop": pd.Series(long_stop, index=frame.index),
        "short_stop": pd.Series(short_stop, index=frame.index),
        "direction": pd.Series(direction, index=frame.index),
    }


def _tma(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    first = int(np.ceil(n / 2.0))
    second = int(np.floor(n / 2.0)) + 1
    smooth = frame["close"].rolling(first, min_periods=first).mean()
    return {"tma": smooth.rolling(second, min_periods=second).mean()}


def _fib_bollinger(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    first = float(p["mult1"])
    second = float(p["mult2"])
    close = frame["close"]
    basis = close.rolling(n, min_periods=n).mean()
    deviation = close.rolling(n, min_periods=n).std(ddof=0)
    return {
        "upper2": basis + second * deviation,
        "upper1": basis + first * deviation,
        "basis": basis,
        "lower1": basis - first * deviation,
        "lower2": basis - second * deviation,
    }


def _nadaraya_watson(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    bandwidth = float(p["bandwidth"])
    mult = float(p["multiplier"])
    values = frame["close"].to_numpy(dtype=float)
    estimate = np.full(len(values), np.nan)
    band = np.full(len(values), np.nan)
    distance = np.arange(n - 1, -1, -1, dtype=float)
    weights = np.exp(-0.5 * (distance / bandwidth) ** 2)
    weight_sum = weights.sum()
    for i in range(n - 1, len(values)):
        window = values[i - n + 1 : i + 1]
        if np.isnan(window).any():
            continue
        centre = float(np.dot(weights, window) / weight_sum)
        variance = float(np.dot(weights, (window - centre) ** 2) / weight_sum)
        estimate[i] = centre
        band[i] = mult * np.sqrt(max(variance, 0.0))
    index = frame.index
    return {
        "estimate": pd.Series(estimate, index=index),
        "upper": pd.Series(estimate + band, index=index),
        "lower": pd.Series(estimate - band, index=index),
    }


def _divergence(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    lookback = int(p["lookback"])
    rsi = _rsi(frame, {"window": n})["rsi"]
    low = frame["low"]
    high = frame["high"]
    size = len(frame)
    bullish = np.zeros(size)
    bearish = np.zeros(size)
    last_low = None
    last_high = None
    for j in range(lookback, size - lookback):
        if np.isnan(rsi.iloc[j]):
            continue
        low_window = low.iloc[j - lookback : j + lookback + 1]
        if low.iloc[j] <= low_window.min():
            if last_low is not None and low.iloc[j] < last_low[0] and rsi.iloc[j] > last_low[1]:
                bullish[j + lookback] = 1.0
            last_low = (low.iloc[j], rsi.iloc[j])
        high_window = high.iloc[j - lookback : j + lookback + 1]
        if high.iloc[j] >= high_window.max():
            if last_high is not None and high.iloc[j] > last_high[0] and rsi.iloc[j] < last_high[1]:
                bearish[j + lookback] = 1.0
            last_high = (high.iloc[j], rsi.iloc[j])
    return {
        "bullish": pd.Series(bullish, index=frame.index),
        "bearish": pd.Series(bearish, index=frame.index),
    }


def _alphatrend(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    mult = float(p["multiplier"])
    coeff = float(p["coeff"])
    atr = _atr_series(frame, n)
    upper = frame["low"] - mult * atr
    lower = frame["high"] + mult * atr
    mfi = _mfi(frame, {"window": n})["mfi"]
    size = len(frame)
    line = np.full(size, np.nan)
    direction = np.zeros(size)
    previous = np.nan
    for i in range(size):
        if np.isnan(upper.iloc[i]) or np.isnan(mfi.iloc[i]):
            continue
        if np.isnan(previous):
            previous = float(upper.iloc[i] if mfi.iloc[i] >= coeff else lower.iloc[i])
        elif mfi.iloc[i] >= coeff:
            previous = max(float(upper.iloc[i]), previous)
            if previous < lower.iloc[i]:
                previous = float(lower.iloc[i])
        else:
            previous = min(float(lower.iloc[i]), previous)
            if previous > upper.iloc[i]:
                previous = float(upper.iloc[i])
        line[i] = previous
        direction[i] = 1.0 if mfi.iloc[i] >= coeff else -1.0
    return {
        "alphatrend": pd.Series(line, index=frame.index),
        "direction": pd.Series(direction, index=frame.index),
    }


def _linreg_channel(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    mult = float(p["mult"])
    close = frame["close"]
    values = close.to_numpy(dtype=float)
    index = close.index
    mid = pd.Series(np.nan, index=index, dtype=float)
    upper = pd.Series(np.nan, index=index, dtype=float)
    lower = pd.Series(np.nan, index=index, dtype=float)
    slope_series = pd.Series(np.nan, index=index, dtype=float)
    x = np.arange(n, dtype=float)
    x = x - x.mean()
    sxx = float((x * x).sum())
    for i in range(n - 1, len(values)):
        window = values[i - n + 1 : i + 1]
        if np.isnan(window).any() or sxx == 0:
            continue
        slope = float((x * (window - window.mean())).sum() / sxx)
        intercept = float(window.mean())
        residual = window - (intercept + slope * x)
        sigma = float(np.sqrt((residual * residual).mean()))
        fitted = intercept + slope * x[-1]
        mid.iloc[i] = fitted
        upper.iloc[i] = fitted + mult * sigma
        lower.iloc[i] = fitted - mult * sigma
        slope_series.iloc[i] = slope
    return {"mid": mid, "upper": upper, "lower": lower, "slope": slope_series}


def _hist_vol(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    log_return = np.log(frame["close"]).diff()
    return {"hv": log_return.rolling(n, min_periods=n).std(ddof=0) * np.sqrt(252.0) * 100.0}


def _momentum(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    return {"momentum": frame["close"] - frame["close"].shift(n)}


def _stoch_rsi(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    k_period = int(p["k_period"])
    d_period = int(p["d_period"])
    rsi = _rsi(frame, {"window": n})["rsi"]
    low = rsi.rolling(n, min_periods=n).min()
    high = rsi.rolling(n, min_periods=n).max()
    spread = (high - low).replace(0.0, np.nan)
    stoch = (rsi - low) / spread * 100.0
    k_line = stoch.rolling(k_period, min_periods=1).mean()
    d_line = k_line.rolling(d_period, min_periods=1).mean()
    return {"k": k_line, "d": d_line}


def _vortex(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    prev_close = frame["close"].shift(1)
    tr = _true_range(frame)
    vm_plus = (frame["high"] - prev_close).abs()
    vm_minus = (frame["low"] - prev_close).abs()
    tr_sum = tr.rolling(n, min_periods=n).sum().replace(0.0, np.nan)
    return {
        "vi_plus": vm_plus.rolling(n, min_periods=n).sum() / tr_sum,
        "vi_minus": vm_minus.rolling(n, min_periods=n).sum() / tr_sum,
    }


def _kst(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    close = frame["close"]
    rocs = [close.pct_change(int(p[f"roc{index}"])).fillna(0.0) * 100.0 for index in range(1, 5)]
    smoothed = [
        rocs[0].rolling(int(p["sma1"]), min_periods=1).mean(),
        rocs[1].rolling(int(p["sma2"]), min_periods=1).mean(),
        rocs[2].rolling(int(p["sma3"]), min_periods=1).mean(),
        rocs[3].rolling(int(p["sma4"]), min_periods=1).mean(),
    ]
    kst = smoothed[0] + 2 * smoothed[1] + 3 * smoothed[2] + 4 * smoothed[3]
    return {"kst": kst, "signal": kst.rolling(int(p["signal"]), min_periods=1).mean()}


def _ulcer(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    drawdown = frame["close"] / frame["close"].rolling(n, min_periods=1).max() - 1.0
    return {"ulcer": np.sqrt((drawdown**2).rolling(n, min_periods=n).mean()) * 100.0}


def _mass_index(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    span = int(p["ema"])
    window = int(p["window"])
    spread = frame["high"] - frame["low"]
    first = spread.ewm(span=span, adjust=False).mean()
    second = first.ewm(span=span, adjust=False).mean()
    ratio = (first / second.replace(0.0, np.nan)).replace([np.inf, -np.inf], np.nan)
    return {"mass": ratio.rolling(window, min_periods=window).sum()}


def _pivot_points(frame: pd.DataFrame, _p: dict) -> dict[str, pd.Series]:
    high = frame["high"].shift(1)
    low = frame["low"].shift(1)
    close = frame["close"].shift(1)
    pivot = (high + low + close) / 3.0
    return {
        "p": pivot,
        "r1": 2 * pivot - low,
        "s1": 2 * pivot - high,
        "r2": pivot + (high - low),
        "s2": pivot - (high - low),
        "r3": high + 2 * (pivot - low),
        "s3": low - 2 * (high - pivot),
    }


_COMPUTERS: dict[str, Callable[[pd.DataFrame, dict], dict[str, pd.Series]]] = {
    "ma": _ma,
    "ema": _ema,
    "wma": _wma,
    "boll": _boll,
    "macd": _macd,
    "rsi": _rsi,
    "kdj": _kdj,
    "wr": _wr,
    "cci": _cci,
    "roc": _roc,
    "psy": _psy,
    "mfi": _mfi,
    "bias": _bias,
    "atr": _atr,
    "std": _std,
    "obv": _obv,
    "vol_ma": _vol_ma,
    "supertrend": _supertrend,
    "psar": _psar,
    "ichimoku": _ichimoku,
    "donchian": _donchian,
    "keltner": _keltner,
    "vwap": _vwap,
    "dema": _dema,
    "tema": _tema,
    "hma": _hma,
    "vwma": _vwma,
    "adx": _adx,
    "stoch": _stoch,
    "cmo": _cmo,
    "tsi": _tsi,
    "uo": _uo,
    "ao": _ao,
    "dpo": _dpo,
    "coppock": _coppock,
    "trix": _trix,
    "ppo": _ppo,
    "aroon": _aroon,
    "wavetrend": _wavetrend,
    "squeeze_momentum": _squeeze_momentum,
    "bbwidth": _bbwidth,
    "bbpct": _bbpct,
    "choppiness": _choppiness,
    "natr": _natr,
    "vixfix": _vixfix,
    "ad": _ad,
    "cmf": _cmf,
    "emv": _emv,
    "force": _force,
    "utbot": _utbot,
    "chandelier_exit": _chandelier_exit,
    "tma": _tma,
    "fib_bollinger": _fib_bollinger,
    "nadaraya_watson": _nadaraya_watson,
    "divergence": _divergence,
    "alphatrend": _alphatrend,
    "linreg_channel": _linreg_channel,
    "hist_vol": _hist_vol,
    "momentum": _momentum,
    "stoch_rsi": _stoch_rsi,
    "vortex": _vortex,
    "kst": _kst,
    "ulcer": _ulcer,
    "mass_index": _mass_index,
    "pivot_points": _pivot_points,
}


# ── public API ─────────────────────────────────────────────────────────


def resolve_params(indicator: catalog.Indicator, raw: dict | None) -> dict[str, int | float]:
    """Merge user parameters with the defaults, clamped to the declared range."""
    raw = raw or {}
    resolved: dict[str, int | float] = {}
    for param in indicator.params:
        value = raw.get(param.name, param.default)
        try:
            value = float(value)
        except (TypeError, ValueError):
            raise IndicatorError(f"parameter '{param.name}' must be a number") from None
        value = max(float(param.minimum), min(float(param.maximum), value))
        resolved[param.name] = int(value) if float(value).is_integer() else value
    return resolved


def compute(key: str, frame: pd.DataFrame, params: dict | None = None) -> dict[str, pd.Series]:
    """Compute one indicator over a bar frame (index = trade dates)."""
    indicator = catalog.get(key)
    if indicator is None:
        raise IndicatorError(f"unknown indicator '{key}'")
    computer = _COMPUTERS.get(key)
    if computer is None:
        raise IndicatorError(f"indicator '{key}' has no implementation")
    resolved = resolve_params(indicator, params)
    if frame.empty:
        return {name: pd.Series(dtype=float) for name in indicator.outputs}
    return computer(frame, resolved)


def load_bars(
    symbol: str,
    start: date | None = None,
    end: date | None = None,
    *,
    market: str = market_spec.DEFAULT_MARKET,
    interval: str = "1d",
    lookback_days: int | None = None,
    warmup_days: int = 0,
) -> pd.DataFrame:
    """Load one instrument's adjusted bars, whatever market it belongs to.

    ``lookback_days=0`` means "everything stored"; ``warmup_days`` prepends
    history so an indicator whose window starts at ``start`` is not NaN, and
    the caller trims the warm-up rows out of the response.
    """
    key = market_spec.get_market(market).key
    symbol = market_spec.normalize_symbol(key, symbol)
    if end is None:
        try:
            end = market_bars.latest_bar_date(key, interval)
        except MarketDataError:
            end = date.today()
    if start is None:
        if lookback_days == 0:
            start = date(1990, 1, 1)
        else:
            start = end - timedelta(
                days=_lookback_days(interval) if lookback_days is None else lookback_days
            )
    if warmup_days > 0:
        start = start - timedelta(days=int(warmup_days))
    if start > end:
        raise IndicatorError("start_date is after end_date")

    wanted: list[str] = [
        f
        for f in ("open", "high", "low", "close", "volume", "amount", "factor")
        if f in market_spec.available_fields(key, interval)
    ]
    frame = market_bars.load_frame(key, [symbol], interval, start, end, wanted)
    if frame.empty:
        return pd.DataFrame(columns=wanted)
    frame = frame.rename(columns={"trade_date": "ts"}).set_index("ts").sort_index()
    frame = frame.drop(columns=["symbol"])
    frame = frame.astype(float)
    max_bars = int(os.getenv("INDICATOR_MAX_BARS", str(_MAX_BARS_DEFAULT)))
    if len(frame) > max_bars:
        frame = frame.tail(max_bars)
    return frame


def symbol_search(
    query: str = "", limit: int = 50, *, market: str = market_spec.DEFAULT_MARKET
) -> list[dict]:
    """Search one market's instruments for the picker."""
    key = market_spec.get_market(market).key
    if key == "cn_a":
        like = f"%{query.strip()}%"
        rows = market_query(
            "SELECT ts_code AS symbol, name, industry FROM public.stock_basic "
            "WHERE (%s = '%%' OR ts_code ILIKE %s OR name ILIKE %s) "
            "ORDER BY ts_code LIMIT %s",
            (query.strip(), like, like, limit),
        )
        return [
            {
                "market": key,
                "symbol": r["symbol"],
                "name": r["name"] or "",
                "industry": r["industry"] or "",
            }
            for r in rows
        ]
    rows = instruments.search(key, query, limit)
    return [
        {
            "market": key,
            "symbol": r["symbol"],
            "name": r["name"] or "",
            "industry": r.get("exchange_id") or "",
        }
        for r in rows
    ]


def symbol_info(symbol: str, *, market: str = market_spec.DEFAULT_MARKET) -> dict:
    key = market_spec.get_market(market).key
    if key == "cn_a":
        rows = market_query(
            "SELECT ts_code AS symbol, name, industry, list_date FROM public.stock_basic "
            "WHERE ts_code = %s",
            (symbol,),
        )
        if rows:
            row = rows[0]
            return {
                "market": key,
                "symbol": row["symbol"],
                "name": row["name"] or "",
                "industry": row["industry"] or "",
                "list_date": str(row["list_date"]) if row["list_date"] else None,
            }
    else:
        found = instruments.get_instrument(key, symbol)
        if found:
            row = found
            return {
                "market": key,
                "symbol": row["symbol"],
                "name": row["name"] or "",
                "industry": row["exchange_id"] or "",
                "list_date": None,
            }
    return {"market": key, "symbol": symbol, "name": "", "industry": "", "list_date": None}


__all__ = [
    "IndicatorError",
    "compute",
    "load_bars",
    "resolve_params",
    "symbol_info",
    "symbol_search",
]
