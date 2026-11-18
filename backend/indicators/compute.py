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

logger = logging.getLogger(__name__)

_DEFAULT_LOOKBACK_DAYS = 400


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
    return {"wma": frame["close"].rolling(n, min_periods=n).apply(
        lambda x: float(np.dot(x, weights)), raw=True
    )}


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
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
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
    span = (highest - lowest).replace(0.0, np.nan)
    rsv = (frame["close"] - lowest) / span * 100.0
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
    ratio = positive / negative.replace(0.0, np.nan)
    mfi = 100.0 - 100.0 / (1.0 + ratio)
    mfi = mfi.where(positive.ne(0.0) | negative.ne(0.0), 100.0)
    return {"mfi": mfi}


def _bias(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    ma = frame["close"].rolling(n, min_periods=n).mean()
    return {"bias": (frame["close"] - ma) / ma.replace(0.0, np.nan) * 100.0}


def _atr(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    return {"atr": _wilder(_true_range(frame), n)}


def _std(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    return {"std": frame["close"].rolling(n, min_periods=n).std(ddof=0)}


def _obv(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    direction = np.sign(frame["close"].diff().fillna(0.0))
    return {"obv": (direction * frame["volume"].fillna(0.0)).cumsum()}


def _vol_ma(frame: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    n = int(p["window"])
    return {"vol_ma": frame["volume"].rolling(n, min_periods=n).mean()}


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


def load_bars(ts_code: str, start: date | None = None, end: date | None = None) -> pd.DataFrame:
    """Load one instrument's adjusted daily bars."""
    if end is None:
        end = date.today()
    if start is None:
        start = end - timedelta(days=_DEFAULT_LOOKBACK_DAYS)
    if start > end:
        raise IndicatorError("start_date is after end_date")
    rows = market_query(
        "SELECT trade_date, open, high, low, close, volume, amount "
        "FROM public.daily_bar WHERE ts_code = %s AND trade_date BETWEEN %s AND %s "
        "ORDER BY trade_date",
        (ts_code, start, end),
    )
    if not rows:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume", "amount"])
    frame = pd.DataFrame(rows)
    frame["trade_date"] = pd.to_datetime(frame["trade_date"])
    frame = frame.set_index("trade_date").sort_index()
    frame = frame.astype(float)
    max_bars = int(os.getenv("INDICATOR_MAX_BARS", "4000"))
    if len(frame) > max_bars:
        frame = frame.tail(max_bars)
    return frame


def symbol_search(query: str = "", limit: int = 50) -> list[dict]:
    """Search the reference table for tradable instruments."""
    like = f"%{query.strip()}%"
    rows = market_query(
        "SELECT ts_code, name, industry FROM public.stock_basic "
        "WHERE (%s = '%%' OR ts_code ILIKE %s OR name ILIKE %s) "
        "ORDER BY ts_code LIMIT %s",
        (query.strip(), like, like, limit),
    )
    return [
        {"ts_code": r["ts_code"], "name": r["name"] or "", "industry": r["industry"] or ""}
        for r in rows
    ]


def symbol_info(ts_code: str) -> dict:
    rows = market_query(
        "SELECT ts_code, name, industry, list_date FROM public.stock_basic WHERE ts_code = %s",
        (ts_code,),
    )
    if not rows:
        return {"ts_code": ts_code, "name": "", "industry": "", "list_date": None}
    row = rows[0]
    return {
        "ts_code": row["ts_code"],
        "name": row["name"] or "",
        "industry": row["industry"] or "",
        "list_date": str(row["list_date"]) if row["list_date"] else None,
    }


__all__ = [
    "IndicatorError",
    "compute",
    "load_bars",
    "resolve_params",
    "symbol_info",
    "symbol_search",
]
