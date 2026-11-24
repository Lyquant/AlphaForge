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


def _lookback_days(interval: str) -> int:
    return _INTRADAY_LOOKBACK_DAYS.get(interval, _DEFAULT_LOOKBACK_DAYS)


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


def load_bars(
    symbol: str,
    start: date | None = None,
    end: date | None = None,
    *,
    market: str = market_spec.DEFAULT_MARKET,
    interval: str = "1d",
) -> pd.DataFrame:
    """Load one instrument's adjusted bars, whatever market it belongs to."""
    key = market_spec.get_market(market).key
    symbol = market_spec.normalize_symbol(key, symbol)
    if end is None:
        try:
            end = market_bars.latest_bar_date(key, interval)
        except MarketDataError:
            end = date.today()
    if start is None:
        start = end - timedelta(days=_lookback_days(interval))
    if start > end:
        raise IndicatorError("start_date is after end_date")

    wanted: list[str] = [
        f
        for f in ("open", "high", "low", "close", "volume", "amount", "factor")
        if f in market_spec.available_fields(key)
    ]
    frame = market_bars.load_frame(key, [symbol], interval, start, end, wanted)
    if frame.empty:
        return pd.DataFrame(columns=wanted)
    frame = frame.rename(columns={"trade_date": "ts"}).set_index("ts").sort_index()
    frame = frame.drop(columns=["symbol"])
    frame = frame.astype(float)
    max_bars = int(os.getenv("INDICATOR_MAX_BARS", "4000"))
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
