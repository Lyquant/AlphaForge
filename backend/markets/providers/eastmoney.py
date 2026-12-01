"""Eastmoney daily bars for US stocks, FX and futures/metals.

The public push2 endpoints are undocumented and can change shape, so every
parse lives here behind one error type and the sync reports failures instead
of writing partial data. Verified reachable from this machine:

- ``push2his.../kline/get`` with ``secid=<venue>.<symbol>`` and ``klt=101``
  returns daily OHLCV; ``fqt=0`` is raw, ``fqt=2`` is back-adjusted.
- ``push2.../clist/get`` with ``fs=m:105,m:106,m:107`` lists US symbols,
  ``fs=m:119`` lists FX pairs, ``fs=m:101,m:102,m:103`` lists COMEX/NYMEX/CBOT
  contracts.

Venue ids: 105 NASDAQ, 106 NYSE, 107 AMEX, 119 FX, 101 COMEX, 102 NYMEX,
103 CBOT.
"""

from __future__ import annotations

import http.client
import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

import pandas as pd

from backend.markets import spec

logger = logging.getLogger(__name__)

KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
LIST_URL = "https://push2.eastmoney.com/api/qt/clist/get"
QUOTE_URL = "https://push2.eastmoney.com/api/qt/stock/get"
QUOTE_FIELDS = "f43,f44,f45,f46,f47,f48,f57,f58,f59,f60,f86,f169,f170"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
TIMEOUT = 20
QUOTE_TIMEOUT = 6
RETRIES = 3

VENUES = {
    "NASDAQ": 105,
    "NYSE": 106,
    "AMEX": 107,
    "FX": 119,
    "COMEX": 101,
    "NYMEX": 102,
    "CBOT": 103,
    "HKEX": 116,
}
LIST_FILTERS = {
    "us": "m:105,m:106,m:107",
    "forex": "m:119",
    "futures": "m:101,m:102,m:103",
    "hk": "m:116+t:3,m:116+t:4",
}


class ProviderError(RuntimeError):
    """The upstream endpoint failed or returned an unusable payload."""


def _get(url: str, params: dict, timeout: int = TIMEOUT, retries: int = RETRIES) -> dict:
    api_key = os.environ.get("EASTMONEY_API_KEY", "").strip()
    if api_key:
        params = {**params, "apikey": api_key}
    query = urllib.parse.urlencode(params)
    request = urllib.request.Request(f"{url}?{query}", headers={"User-Agent": USER_AGENT})
    last: Exception | None = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
                return payload if isinstance(payload, dict) else {}
        except (
            TimeoutError,
            urllib.error.URLError,
            ConnectionError,
            http.client.HTTPException,
            ValueError,
        ) as exc:
            # The endpoint drops connections under load; RemoteDisconnected is
            # an HTTPException, so a URLError-only catch lets it kill a sync.
            last = exc
            if attempt + 1 < retries:
                time.sleep(0.6 * (attempt + 1))
    raise ProviderError(f"eastmoney request failed: {last}")


def secid_for(market: str, symbol: str, exchange_id: str = "", meta: dict | None = None) -> str:
    """The ``venue.symbol`` key eastmoney uses, preferring a stored one."""
    stored = (meta or {}).get("eastmoney_secid")
    if stored:
        return str(stored)
    key = spec.get_market(market).key
    if key == "cn_a":
        code = symbol.split(".")[0]
        return f"{1 if symbol.endswith('.SH') else 0}.{code}"
    if key == "hk":
        return f"116.{symbol.split('.')[0]}"
    if key == "forex":
        return f"119.{symbol}"
    if key == "futures":
        venue = VENUES.get(exchange_id or "COMEX", 101)
        return f"{venue}.{symbol}"
    venue = VENUES.get(exchange_id or "NASDAQ", 105)
    return f"{venue}.{symbol}"


def fetch_quote(secid: str, endpoint: str = QUOTE_URL) -> dict:
    """One realtime snapshot, scaled by the venue's price precision."""
    payload = _get(
        endpoint or QUOTE_URL,
        {"secid": secid, "fields": QUOTE_FIELDS},
        timeout=QUOTE_TIMEOUT,
        retries=3,
    )
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) or not data:
        raise ProviderError(f"eastmoney returned no quote for {secid}")

    digits = data.get("f59")
    try:
        scale = 10 ** max(0, min(int(float(digits)), 6)) if digits is not None else 100.0
    except (TypeError, ValueError):
        scale = 100.0

    def price(key: str) -> float | None:
        value = data.get(key)
        if value in (None, "-", ""):
            return None
        try:
            return float(value) / scale
        except (TypeError, ValueError):
            return None

    def number(key: str) -> float | None:
        value = data.get(key)
        if value in (None, "-", ""):
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    stamp = number("f86")
    pct = number("f170")
    return {
        "symbol": str(data.get("f57") or secid.split(".", 1)[-1]),
        "name": str(data.get("f58") or ""),
        "price": price("f43"),
        "open": price("f46"),
        "high": price("f44"),
        "low": price("f45"),
        "prev_close": price("f60"),
        "change": price("f169"),
        "change_pct": (pct / 100.0) if pct is not None else None,
        "volume": number("f47"),
        "amount": number("f48"),
        "as_of": stamp,
        "secid": secid,
    }


def fetch_daily(secid: str, start: date, end: date) -> pd.DataFrame:
    """Daily bars for one instrument: raw prices, back-adjusted close, factor."""
    common = {
        "secid": secid,
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57",
        "klt": 101,
        "beg": start.strftime("%Y%m%d"),
        "end": end.strftime("%Y%m%d"),
        "lmt": 10000,
    }
    raw = _get(KLINE_URL, {**common, "fqt": 0})
    adjusted = _get(KLINE_URL, {**common, "fqt": 2})

    raw_rows = _rows(raw, secid)
    adj_rows = _rows(adjusted, secid)
    if not raw_rows:
        raise ProviderError(f"eastmoney returned no bars for {secid}")

    frame = pd.DataFrame(
        [(row[0], *[float(x) for x in row[1:7]]) for row in raw_rows],
        columns=["ts", "open", "close", "high", "low", "volume", "amount"],
    )
    frame["ts"] = pd.to_datetime(frame["ts"])
    frame = frame.set_index("ts").sort_index()

    adj = pd.DataFrame(
        [(row[0], float(row[2])) for row in adj_rows], columns=["ts", "adj_close"]
    )
    adj["ts"] = pd.to_datetime(adj["ts"])
    adj = adj.set_index("ts").sort_index()
    frame["adj_close"] = adj["adj_close"].reindex(frame.index)

    # fqt=2 is back-adjusted to inception, which puts AAPL near 80,000. Rebase
    # it onto the latest raw close so the series reads in today's money
    # (front-adjusted): returns are identical and charts show real quotes.
    overlap = frame.dropna(subset=["adj_close"])
    if not overlap.empty:
        last = overlap.index[-1]
        scale = float(overlap.loc[last, "close"]) / float(overlap.loc[last, "adj_close"])
        if scale > 0:
            frame["adj_close"] = frame["adj_close"] * scale

    frame["factor"] = (frame["adj_close"] / frame["close"]).fillna(1.0)
    frame["adjusted_close"] = frame["adj_close"].fillna(frame["close"])
    for column in ("open", "high", "low"):
        frame[f"adj_{column}"] = frame[column] * frame["factor"]

    frame["pre_close"] = frame["close"].shift(1)
    frame["pct_chg"] = (frame["close"] / frame["pre_close"] - 1.0) * 100.0
    # Match the A-share store convention: amount and pre_close live in the
    # adjusted price space, volume stays in raw traded units. This keeps
    # amount/volume = adjusted price across every market.
    frame["amount"] = frame["amount"] * frame["factor"]
    frame["pre_close"] = frame["pre_close"] * frame["factor"]
    return frame.drop(columns=["adj_close"])


KLT = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1H": 60}


def fetch_intraday(
    secid: str,
    start: date,
    end: date,
    interval: str,
    market: str,
    base: str = KLINE_URL,
) -> pd.DataFrame:
    """Raw intraday bars with UTC stamps and the market-local trade date."""
    klt = KLT.get(interval)
    if klt is None:
        raise ProviderError(f"eastmoney does not serve interval '{interval}'")
    payload = _get(
        base,
        {
            "secid": secid,
            "fields1": "f1,f2,f3,f4,f5,f6",
            "fields2": "f51,f52,f53,f54,f55,f56,f57",
            "klt": klt,
            "fqt": 0,
            "beg": start.strftime("%Y%m%d"),
            "end": end.strftime("%Y%m%d"),
            "lmt": 10000,
        },
    )
    rows = _rows(payload, secid)
    if not rows:
        raise ProviderError(f"eastmoney returned no intraday bars for {secid}")
    frame = pd.DataFrame(
        [(row[0], *[float(x) for x in row[1:7]]) for row in rows],
        columns=["ts", "open", "close", "high", "low", "volume", "amount"],
    )
    local = pd.to_datetime(frame["ts"])
    frame["trade_date"] = (
        local.dt.tz_localize("Asia/Shanghai")
        .dt.tz_convert(spec.get_market(market).timezone)
        .dt.date
    )
    frame["ts"] = (
        local.dt.tz_localize("Asia/Shanghai").dt.tz_convert("UTC").dt.tz_localize(None)
    )
    frame = frame.set_index("ts").sort_index()
    return frame[~frame.index.duplicated(keep="last")]


def _rows(payload: dict, secid: str) -> list[list[str]]:
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ProviderError(f"eastmoney has no data for {secid}")
    klines = data.get("klines") or []
    if not isinstance(klines, list):
        raise ProviderError(f"eastmoney returned a malformed payload for {secid}")
    return [str(line).split(",") for line in klines]


def list_instruments(market: str, limit: int = 5000) -> list[dict]:
    """List tradable instruments for a market (paginated, best-effort)."""
    key = spec.get_market(market).key
    filters = LIST_FILTERS.get(key)
    if not filters:
        raise ProviderError(f"eastmoney does not list {key} instruments")
    rows: list[dict] = []
    page = 1
    while len(rows) < limit:
        payload = _get(
            LIST_URL,
            {
                "pn": page,
                "pz": min(200, limit - len(rows)),
                "po": 1,
                "np": 1,
                "fltt": 2,
                "invt": 2,
                "fid": "f3",
                "fs": filters,
                "fields": "f12,f13,f14",
            },
        )
        data = payload.get("data") or {}
        batch = data.get("diff") or []
        if not batch:
            break
        for item in batch:
            code = str(item.get("f12") or "").upper()
            venue = int(item.get("f13") or 0)
            if not code:
                continue
            symbol = f"{code}.HK" if key == "hk" else code
            rows.append(
                {
                    "market": key,
                    "symbol": symbol,
                    "name": str(item.get("f14") or ""),
                    "exchange_id": _venue_name(venue),
                    "market_type": "spot" if key != "futures" else "future",
                    "currency": _currency(key),
                    "source": "eastmoney",
                    "meta": {"eastmoney_secid": f"{venue}.{code}"},
                }
            )
        page += 1
    return rows[:limit]


def _venue_name(venue: int) -> str:
    for name, code in VENUES.items():
        if code == venue:
            return name
    return ""


def _currency(market: str) -> str:
    return {"us": "USD", "forex": "USD", "futures": "USD", "hk": "HKD"}.get(market, "")


__all__ = ["ProviderError", "fetch_daily", "fetch_intraday", "list_instruments", "secid_for"]
