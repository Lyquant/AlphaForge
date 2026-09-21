"""TuShare data source — used as a validator, not a fetcher.

Cross-checks bars fetched from BaoStock. Requires a TUSHARE_TOKEN; when the
token or the library is missing every function returns an empty container so
the sync path can degrade to unvalidated.

Unit and shape notes, because TuShare disagrees with BaoStock here:
- TuShare `vol` is 手 (lots); BaoStock `volume` is 股 (shares) -> multiplied by 100.
- TuShare `amount` is 千元; BaoStock `amount` is 元 -> multiplied by 1000.
- TuShare `trade_date` is YYYYMMDD; our internal date form is YYYY-MM-DD.
Normalizing here keeps the comparator free of unit handling.
"""

import logging
import os
import threading
import time

import pandas as pd

from backend.core.config import TUSHARE_TOKEN_ENV

logger = logging.getLogger(__name__)

try:
    import tushare as ts
    HAS_TUSHARE = True
except ImportError:
    HAS_TUSHARE = False
    logger.warning("tushare not installed — TuShare validation unavailable")

_pro_api = None
_init_lock = threading.Lock()

# TuShare rate-limits by account points; calls closer than this are rejected.
_MIN_INTERVAL_SECONDS = 0.4
_call_lock = threading.Lock()
_last_call_at = 0.0


def _token() -> str:
    return (os.environ.get(TUSHARE_TOKEN_ENV) or "").strip()


def is_available() -> bool:
    """True when TuShare can actually be queried."""
    return HAS_TUSHARE and bool(_token())


def _pro():
    global _pro_api
    if not HAS_TUSHARE:
        return None
    # ts.pro_api() accepts any token and only fails on the first call, so the
    # token is checked here rather than relying on client construction.
    token = _token()
    if not token:
        return None
    if _pro_api is not None:
        return _pro_api
    with _init_lock:
        if _pro_api is None:
            try:
                ts.set_token(token)
                _pro_api = ts.pro_api()
            except Exception as e:
                logger.error(f"TuShare init failed: {e}")
                return None
    return _pro_api


def _throttle() -> None:
    global _last_call_at
    with _call_lock:
        wait = _MIN_INTERVAL_SECONDS - (time.time() - _last_call_at)
        if wait > 0:
            time.sleep(wait)
        _last_call_at = time.time()


def _call(fn, **kwargs) -> pd.DataFrame | None:
    """Invoke a TuShare endpoint with throttling and rate-limit backoff."""
    pro = _pro()
    if pro is None:
        return None
    for attempt in range(3):
        _throttle()
        try:
            return getattr(pro, fn)(**kwargs)
        except Exception as e:
            msg = str(e)
            limited = any(k in msg for k in ("每分钟", "每小时", "超过", "limit", "抱歉"))
            if limited and attempt < 2:
                backoff = _MIN_INTERVAL_SECONDS * (attempt + 2) * 5
                logger.warning(f"TuShare rate limited on {fn}, backing off {backoff:.1f}s")
                time.sleep(backoff)
                continue
            logger.error(f"TuShare {fn} failed: {e}")
            return None
    return None


def _to_date(value: str) -> str:
    """YYYYMMDD -> YYYY-MM-DD."""
    s = str(value or "").strip().replace("-", "")
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return str(value or "").strip()


def _compact(value: str) -> str:
    """YYYYMMDD or YYYY-MM-DD -> YYYYMMDD."""
    return str(value or "").strip().replace("-", "")


def get_daily_bars(symbol: str, start_date: str, end_date: str) -> list[dict]:
    """不复权日线，单位对齐 BaoStock（股 / 元）。

    Returns:
        list of dict with keys: symbol, datetime, open, high, low, close, volume, amount
    """
    if not is_available():
        return []

    df = _call("daily", ts_code=symbol, start_date=_compact(start_date), end_date=_compact(end_date))
    if df is None or df.empty:
        return []

    bars = []
    for _, row in df.iterrows():
        try:
            close = float(row.get("close", 0) or 0)
            if close <= 0:
                continue
            bars.append({
                "symbol": symbol,
                "datetime": _to_date(row.get("trade_date", "")),
                "open": float(row.get("open", 0) or 0),
                "high": float(row.get("high", 0) or 0),
                "low": float(row.get("low", 0) or 0),
                "close": close,
                "volume": float(row.get("vol", 0) or 0) * 100,
                "amount": float(row.get("amount", 0) or 0) * 1000,
            })
        except (TypeError, ValueError) as e:
            logger.debug(f"TuShare bad row for {symbol}: {e}")

    logger.info(f"TuShare: got {len(bars)} bars for {symbol}")
    return bars


def get_adj_factor(symbol: str, start_date: str, end_date: str) -> list[dict]:
    """复权因子，用于排查与 BaoStock 前复权口径的差异来源。

    Returns:
        list of dict with keys: datetime, adj_factor
    """
    if not is_available():
        return []

    df = _call(
        "adj_factor", ts_code=symbol,
        start_date=_compact(start_date), end_date=_compact(end_date),
    )
    if df is None or df.empty:
        return []

    out = []
    for _, row in df.iterrows():
        try:
            out.append({
                "datetime": _to_date(row.get("trade_date", "")),
                "adj_factor": float(row.get("adj_factor", 0) or 0),
            })
        except (TypeError, ValueError):
            continue
    return out


def get_trade_cal(start_date: str, end_date: str) -> list[str]:
    """交易日历，用于覆盖度校验。

    Returns:
        sorted list of trading dates as YYYY-MM-DD
    """
    if not is_available():
        return []

    df = _call(
        "trade_cal", exchange="SSE",
        start_date=_compact(start_date), end_date=_compact(end_date), is_open="1",
    )
    if df is None or df.empty:
        return []

    dates = {_to_date(d) for d in df.get("cal_date", [])}
    return sorted(d for d in dates if d)
