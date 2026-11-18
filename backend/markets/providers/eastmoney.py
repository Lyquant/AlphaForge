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

import json
import logging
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
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
TIMEOUT = 20
RETRIES = 3

VENUES = {
    "NASDAQ": 105,
    "NYSE": 106,
    "AMEX": 107,
    "FX": 119,
    "COMEX": 101,
    "NYMEX": 102,
    "CBOT": 103,
}
LIST_FILTERS = {
    "us": "m:105,m:106,m:107",
    "forex": "m:119",
    "futures": "m:101,m:102,m:103",
}


class ProviderError(RuntimeError):
    """The upstream endpoint failed or returned an unusable payload."""


def _get(url: str, params: dict) -> dict:
    query = urllib.parse.urlencode(params)
    request = urllib.request.Request(f"{url}?{query}", headers={"User-Agent": USER_AGENT})
    last: Exception | None = None
    for attempt in range(RETRIES):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                payload = json.loads(response.read().decode("utf-8"))
                return payload if isinstance(payload, dict) else {}
        except (TimeoutError, urllib.error.URLError, ValueError) as exc:
            last = exc
            time.sleep(0.6 * (attempt + 1))
    raise ProviderError(f"eastmoney request failed: {last}")


def secid_for(market: str, symbol: str, exchange_id: str = "", meta: dict | None = None) -> str:
    """The ``venue.symbol`` key eastmoney uses, preferring a stored one."""
    stored = (meta or {}).get("eastmoney_secid")
    if stored:
        return str(stored)
    key = spec.get_market(market).key
    if key == "forex":
        return f"119.{symbol}"
    if key == "futures":
        venue = VENUES.get(exchange_id or "COMEX", 101)
        return f"{venue}.{symbol}"
    venue = VENUES.get(exchange_id or "NASDAQ", 105)
    return f"{venue}.{symbol}"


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
    return frame.drop(columns=["adj_close"])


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
            symbol = str(item.get("f12") or "").upper()
            venue = int(item.get("f13") or 0)
            if not symbol:
                continue
            rows.append(
                {
                    "market": key,
                    "symbol": symbol,
                    "name": str(item.get("f14") or ""),
                    "exchange_id": _venue_name(venue),
                    "market_type": "spot" if key != "futures" else "future",
                    "currency": _currency(key),
                    "source": "eastmoney",
                    "meta": {"eastmoney_secid": f"{venue}.{symbol}"},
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
    return {"us": "USD", "forex": "USD", "futures": "USD"}.get(market, "")


__all__ = ["ProviderError", "fetch_daily", "list_instruments", "secid_for"]
