"""BaoStock provider — per-stock history, the default source.

Ported from the Qlib project's `scripts/baostock_source.py`. BaoStock's API is
per stock, so a full history is ~11k queries — this is the fallback / rebuild
path, not the fast daily path.

Operational discipline learned the hard way:

- **At most 4 concurrent sessions**: logging in 8 at once only lets 4 through;
  exceeding the limit gets the IP blacklisted (`10001011`), packets are dropped
  silently and the ban lifts after ~45 minutes.
- **Never retry a blacklist**: exit instead, backoff only deepens the ban.
- **Sockets need an explicit timeout**: BaoStock has no default.
- **Processes, not threads**: the session state is a module-level global, so
  threads corrupt each other (observed as `list index out of range`).
"""

from __future__ import annotations

import contextlib
import logging
import socket
from concurrent.futures import ProcessPoolExecutor

import pandas as pd

from backend.datafeed.providers.base import ProviderStatus

logger = logging.getLogger(__name__)

# Fetch start pinned so the absolute scale of the factor stays comparable.
BAOSTOCK_START = "2016-09-19"
MAX_WORKERS = 4
FIELDS = "date,code,open,high,low,close,preclose,volume,amount,adjustflag,turn,tradestatus,pctChg,isST"

CAPABILITIES = ["daily", "stock_basic", "index_daily", "trade_cal"]


class Blacklisted(RuntimeError):
    """BaoStock blacklisted us (IP ban) — exit, do not retry."""


def _to_bs_code(ts_code: str) -> str:
    """000001.SZ → sz.000001; 600000.SH → sh.600000."""
    code, market = ts_code.split(".")
    return f"{market.lower()}.{code}"


def _login():
    import baostock as bs

    lg = bs.login()
    if lg.error_code != "0":
        raise Blacklisted(f"baostock login failed: {lg.error_code} {lg.error_msg}")
    return bs


def _logout(bs) -> None:
    with contextlib.suppress(Exception):
        bs.logout()


def _query(bs, bs_code: str, adjustflag: str, start: str, end: str) -> pd.DataFrame:
    rs = bs.query_history_k_data_plus(
        bs_code, FIELDS, start_date=start, end_date=end, frequency="d", adjustflag=adjustflag
    )
    if rs.error_code != "0":
        msg = str(rs.error_msg)
        if "黑名单" in msg or "10001011" in msg:
            raise Blacklisted(msg)
        raise RuntimeError(f"{bs_code} adjustflag={adjustflag}: {rs.error_code} {msg}")
    rows = []
    while rs.next():
        rows.append(rs.get_row_data())
    return pd.DataFrame(rows, columns=FIELDS.split(","))


def fetch_stock(bs, ts_code: str, start: str = BAOSTOCK_START, end: str | None = None):
    """Unadjusted daily bars for one stock, in TuShare `daily` shape.

    Only the unadjusted series is fetched: the adjustment factor is derived by
    the chain in `datafeed.fields`, so both providers end up with identical
    semantics.
    """
    end = end or "2099-12-31"
    bs_code = _to_bs_code(ts_code)
    raw = _query(bs, bs_code, "3", start, end)
    if raw.empty:
        return None
    df = raw.rename(
        columns={
            "preclose": "pre_close",
            "volume": "volume",
            "amount": "amount",
            "turn": "turn",
            "tradestatus": "tradestatus",
            "isST": "isST",
            "pctChg": "pctChg",
        }
    )
    df["ts_code"] = ts_code
    df["trade_date"] = df["date"]
    df["vol"] = pd.to_numeric(df["volume"], errors="coerce") / 100.0  # shares → lots
    df["amount"] = pd.to_numeric(df["amount"], errors="coerce") / 1000.0  # yuan → kyuan
    df["pct_chg"] = pd.to_numeric(df["pctChg"], errors="coerce")
    df["is_st"] = (df["isST"].astype(str) == "1").astype(float)
    df["is_suspended"] = (df["tradestatus"].astype(str) != "1").astype(float)
    # Suspended days are dropped: tushare's `daily` omits them too, so both
    # providers keep the same rows.
    df = df[df["is_suspended"] == 0].reset_index(drop=True)
    if df.empty:
        return None
    return df


def _fetch_chunk(args) -> dict:
    """One worker process: log in, fetch a chunk of stocks, log out."""
    codes, start, end, starts = args
    socket.setdefaulttimeout(30)
    bs = _login()
    out: dict[str, pd.DataFrame] = {}
    try:
        for code in codes:
            s = (starts or {}).get(code, start)
            try:
                df = fetch_stock(bs, code, s, end)
            except Blacklisted:
                raise
            except Exception:
                continue
            if df is not None and not df.empty:
                out[code] = df
    finally:
        _logout(bs)
    return out


def fetch_many(
    ts_codes: list[str],
    start: str = BAOSTOCK_START,
    end: str | None = None,
    starts: dict | None = None,
    log=logger.info,
) -> dict:
    """Fetch a batch of stocks across at most 4 worker processes."""
    if not ts_codes:
        return {}
    n = min(MAX_WORKERS, len(ts_codes))
    chunks = [ts_codes[i::n] for i in range(n)]  # interleaved, balances the workers
    out: dict[str, pd.DataFrame] = {}
    with ProcessPoolExecutor(max_workers=n) as ex:
        futures = [ex.submit(_fetch_chunk, (c, start, end, starts)) for c in chunks]
        for fu in futures:
            got = fu.result()
            out.update(got)
            log("%d/%d stocks fetched", len(out), len(ts_codes))
    return out


class BaostockProvider:
    """BaoStock adapter exposed through the provider protocol."""

    name = "baostock"
    label = "BaoStock"

    def __init__(self) -> None:
        self._last_error = ""

    def _import(self):
        try:
            import baostock  # noqa: F401
        except ImportError as exc:
            raise RuntimeError("baostock is not installed (pip install baostock)") from exc
        return __import__("baostock")

    def capabilities(self) -> list[str]:
        return list(CAPABILITIES)

    def status(self) -> ProviderStatus:
        try:
            import baostock  # noqa: F401

            installed = True
        except ImportError:
            installed = False
        return ProviderStatus(
            name=self.name,
            label=self.label,
            installed=installed,
            configured=installed,
            detail=(
                "default source; max 4 concurrent sessions"
                if installed
                else "not installed — pip install baostock"
            ),
            last_error=self._last_error,
            capabilities=self.capabilities(),
        )

    def fetch_daily(self, start: str, end: str, symbols: list[str] | None = None) -> pd.DataFrame:
        bs = self._import()
        try:
            _login()
            try:
                if symbols:
                    frames = {}
                    for code in symbols:
                        df = fetch_stock(bs, code, start, end)
                        if df is not None:
                            frames[code] = df
                else:
                    frames = fetch_many(symbols or [], start, end, log=logger.info)
            finally:
                _logout(bs)
        except Blacklisted as exc:
            self._last_error = str(exc)
            raise
        except Exception as exc:
            self._last_error = str(exc)
            raise
        if not frames:
            return pd.DataFrame()
        return pd.concat(frames.values(), ignore_index=True)

    def fetch_stock_basic(self) -> pd.DataFrame:
        bs = self._import()
        _login()
        try:
            rs = bs.query_stock_basic()
            rows = []
            while rs.next():
                rows.append(rs.get_row_data())
        finally:
            _logout(bs)
        df = pd.DataFrame(rows, columns=rs.fields)
        out = pd.DataFrame()
        out["ts_code"] = df.get("code")
        out["symbol"] = df.get("code")
        out["name"] = df.get("code_name")
        out["list_date"] = df.get("ipoDate")
        out["delist_date"] = df.get("outDate")
        out["status"] = df.get("type")
        return out

    def fetch_namechange(self) -> pd.DataFrame:
        raise NotImplementedError("baostock has no name-change interface; use tushare")

    def fetch_index_daily(self, start: str, end: str, code: str = "000300.SH") -> pd.DataFrame:
        bs = self._import()
        _login()
        try:
            raw = _query(bs, _to_bs_code(code), "3", start, end)
        finally:
            _logout(bs)
        if raw.empty:
            return pd.DataFrame()
        df = raw.copy()
        df["ts_code"] = code
        df["trade_date"] = df["date"]
        df["vol"] = pd.to_numeric(df["volume"], errors="coerce") / 100.0
        df["amount"] = pd.to_numeric(df["amount"], errors="coerce") / 1000.0
        df["pct_chg"] = pd.to_numeric(df["pctChg"], errors="coerce")
        return df

    def fetch_trade_cal(self, start: str, end: str) -> pd.DataFrame:
        bs = self._import()
        _login()
        try:
            rs = bs.query_trade_dates(start_date=start, end_date=end)
            rows = []
            while rs.next():
                rows.append(rs.get_row_data())
        finally:
            _logout(bs)
        df = pd.DataFrame(rows, columns=rs.fields)
        if df.empty:
            return pd.DataFrame(columns=["cal_date", "is_open", "pretrade_date"])
        return df.rename(columns={"calendar_date": "cal_date", "is_trading_day": "is_open"})


__all__ = ["BaostockProvider", "Blacklisted", "BAOSTOCK_START", "fetch_many", "fetch_stock"]
