"""BaoStock data source — primary daily-bar provider for A-share market data.

Implements the same contract as akshare_source.py so the sync path can swap
providers by name. Never raises: every public function degrades to an empty
container and logs.

BaoStock coverage notes:
- Returns every field as a string; missing values are empty strings.
- Has no realtime ST flag, so is_st is derived from the security name.
- Financial statements are not implemented here — the financial sync still
  runs on the AkShare adapter.
"""

import logging
import threading
from contextlib import contextmanager
from datetime import date

logger = logging.getLogger(__name__)

try:
    import baostock as bs
    HAS_BAOSTOCK = True
except ImportError:
    HAS_BAOSTOCK = False
    logger.warning("baostock not installed — BaoStock source unavailable")

# BaoStock keeps its socket session in module globals and is not thread-safe,
# so every call is serialized through one lock and the session is opened once.
_session_lock = threading.Lock()
_logged_in = False

k_df = "date,open,high,low,close,volume,amount"

_ADJUST_FLAGS = {"qfq": "2", "hfq": "1", "": "3"}


def _to_bs_date(value: str) -> str:
    """YYYYMMDD or YYYY-MM-DD -> YYYY-MM-DD."""
    s = (value or "").strip()
    if not s:
        return ""
    compact = s.replace("-", "")
    if len(compact) == 8 and compact.isdigit():
        return f"{compact[:4]}-{compact[4:6]}-{compact[6:8]}"
    return s


def _bs_code(symbol: str) -> str:
    """000001.SZ -> sz.000001."""
    s = (symbol or "").strip()
    if "." not in s:
        return s
    code, _, market = s.partition(".")
    return f"{market.lower()}.{code}"


def _internal_code(bs_code: str) -> tuple[str, str] | None:
    """sz.000001 -> ('000001.SZ', 'SZ'). None when the market prefix is unknown."""
    if "." not in (bs_code or ""):
        return None
    market, _, code = bs_code.partition(".")
    market = market.upper()
    if market not in ("SH", "SZ", "BJ") or not code:
        return None
    return f"{code}.{market}", market


def _f(value) -> float:
    s = str(value).strip()
    if not s or s.lower() in ("nan", "none", "null"):
        return 0.0
    try:
        out = float(s)
    except (TypeError, ValueError):
        return 0.0
    if out != out or out in (float("inf"), float("-inf")):
        return 0.0
    return out


def _rows(result) -> list[list[str]]:
    out = []
    while result is not None and result.next():
        out.append(result.get_row_data())
    return out


def _dicts(result) -> list[dict]:
    """Rows keyed by the result's own field names.

    BaoStock field order differs per query and has changed between releases,
    so positional unpacking is not safe.
    """
    fields = list(getattr(result, "fields", []) or [])
    return [dict(zip(fields, row, strict=False)) for row in _rows(result)]


def _login_locked() -> bool:
    global _logged_in
    if _logged_in:
        return True
    result = bs.login()
    if getattr(result, "error_code", "1") != "0":
        logger.error("BaoStock login failed: %s", getattr(result, "error_msg", "unknown"))
        return False
    _logged_in = True
    return True


@contextmanager
def session():
    """Hold the BaoStock session open for a batch of calls.

    Without this, each call logs in and out — a network handshake per symbol.
    """
    if not HAS_BAOSTOCK:
        yield False
        return
    with _session_lock:
        yield _login_locked()


def close_session() -> None:
    """Release the BaoStock session. Safe to call when never logged in."""
    global _logged_in
    if not HAS_BAOSTOCK:
        return
    with _session_lock:
        if _logged_in:
            try:
                bs.logout()
            except Exception as e:
                logger.debug("BaoStock logout failed: %s", e)
            _logged_in = False


def get_stock_list() -> list[dict]:
    """获取沪深A股股票列表。

    Returns:
        list of dict with keys: code, name, market, list_date
    """
    if not HAS_BAOSTOCK:
        logger.error("baostock not available")
        return []

    stocks = []
    with session() as ok:
        if not ok:
            return []
        try:
            for row in _dicts(bs.query_stock_basic()):
                if row.get("type") != "1" or row.get("status") != "1":
                    continue
                mapped = _internal_code(row.get("code", ""))
                if mapped is None:
                    continue
                full_code, market = mapped
                stocks.append({
                    "code": full_code,
                    "name": row.get("code_name", ""),
                    "market": market,
                    "list_date": _to_bs_date(row.get("ipoDate", "")) or None,
                })
        except Exception as e:
            logger.error(f"BaoStock get_stock_list failed: {e}")
            return []

    logger.info(f"BaoStock: got {len(stocks)} stocks")
    return stocks


def get_daily_bars(
    symbol: str,
    start_date: str,
    end_date: str,
    adjust: str = "qfq",
) -> list[dict]:
    """获取日线 OHLCV 数据。

    Args:
        symbol: 股票代码，如 '000001.SZ'
        start_date: 开始日期，格式 YYYYMMDD
        end_date: 结束日期，格式 YYYYMMDD
        adjust: 复权类型，'qfq'=前复权, 'hfq'=后复权, ''=不复权

    Returns:
        list of dict with keys: symbol, datetime, open, high, low, close, volume, amount
    """
    if not HAS_BAOSTOCK:
        return []

    bars = []
    with session() as ok:
        if not ok:
            return []
        try:
            result = bs.query_history_k_data_plus(
                _bs_code(symbol),
                k_df,
                start_date=_to_bs_date(start_date),
                end_date=_to_bs_date(end_date),
                frequency="d",
                adjustflag=_ADJUST_FLAGS.get(adjust, "2"),
            )
            if getattr(result, "error_code", "1") != "0":
                logger.error(
                    f"BaoStock get_daily_bars({symbol}) failed: "
                    f"{getattr(result, 'error_msg', 'unknown')}"
                )
                return []

            for row in _dicts(result):
                bar = {
                    "symbol": symbol,
                    "datetime": _to_bs_date(row.get("date", "")),
                    "open": _f(row.get("open")),
                    "high": _f(row.get("high")),
                    "low": _f(row.get("low")),
                    "close": _f(row.get("close")),
                    "volume": _f(row.get("volume")),
                    "amount": _f(row.get("amount")),
                }
                if bar["close"] > 0:
                    bars.append(bar)
        except Exception as e:
            logger.error(f"BaoStock get_daily_bars({symbol}) failed: {e}")
            return []

    logger.info(f"BaoStock: got {len(bars)} bars for {symbol}")
    return bars


def get_stock_status(as_of: str = "") -> list[dict]:
    """获取股票状态（用于 stock_status 表）。

    Args:
        as_of: 交易日 YYYYMMDD，用于判定停牌；留空则用今天。

    Returns:
        list of dict with keys: code, name, market, industry, list_date,
        delist_date, is_trading, is_st, is_suspended
    """
    if not HAS_BAOSTOCK:
        return []

    as_of = as_of or date.today().strftime("%Y%m%d")

    with session() as ok:
        if not ok:
            return []
        try:
            industry_by_code: dict[str, str] = {}
            try:
                for row in _dicts(bs.query_stock_industry()):
                    bs_code = row.get("code", "")
                    if bs_code:
                        industry_by_code[bs_code] = row.get("industry") or None
            except Exception as e:
                logger.debug(f"BaoStock industry lookup failed: {e}")

            suspended: set[str] = set()
            try:
                for row in _dicts(bs.query_all_stock(day=_to_bs_date(as_of))):
                    if row.get("tradeStatus") == "0":
                        suspended.add(row.get("code", ""))
            except Exception as e:
                logger.debug(f"BaoStock trade-status lookup failed: {e}")

            stocks = []
            for row in _dicts(bs.query_stock_basic()):
                bs_code = row.get("code", "")
                name = row.get("code_name", "")
                if row.get("type") != "1":
                    continue
                mapped = _internal_code(bs_code)
                if mapped is None:
                    continue
                full_code, market = mapped
                listed = row.get("status") == "1"
                stocks.append({
                    "code": full_code,
                    "name": name,
                    "market": market,
                    "industry": industry_by_code.get(bs_code),
                    "list_date": _to_bs_date(row.get("ipoDate", "")) or None,
                    "delist_date": _to_bs_date(row.get("outDate", "")) or None,
                    "is_trading": listed and bs_code not in suspended,
                    "is_st": "ST" in name.upper(),
                    "is_suspended": bs_code in suspended or not listed,
                })
        except Exception as e:
            logger.error(f"BaoStock get_stock_status failed: {e}")
            return []

    logger.info(f"BaoStock: got status for {len(stocks)} stocks")
    return stocks
