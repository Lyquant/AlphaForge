"""Gate.io public spot data — free fallback for Binance."""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, date, datetime, timedelta
from datetime import time as dt_time

import pandas as pd

logger = logging.getLogger(__name__)

BASE_URL = "https://api.gateio.ws"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
TIMEOUT = 10
RETRIES = 3
INTERVALS = {
    "1m": "1m",
    "5m": "5m",
    "15m": "15m",
    "30m": "30m",
    "1H": "1h",
    "4H": "4h",
    "1d": "1d",
    "1w": "7d",
}


class GateError(RuntimeError):
    pass


def _get(path: str, params: dict, base: str = BASE_URL) -> object:
    url = f"{base}{path}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    last: Exception | None = None
    for attempt in range(RETRIES):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                return json.loads(response.read().decode("utf-8"))
        except (TimeoutError, urllib.error.URLError, ValueError) as exc:
            last = exc
            if attempt + 1 < RETRIES:
                time.sleep(0.6 * (attempt + 1))
    raise GateError(f"gate request failed: {last}")


def exchange_symbol(symbol: str) -> str:
    return symbol.replace("/", "_").upper()


def fetch_daily(
    symbol: str, start: date, end: date, interval: str = "1d", base: str = BASE_URL
) -> pd.DataFrame:
    if interval not in INTERVALS:
        raise GateError(f"unsupported interval '{interval}'")
    pair = exchange_symbol(symbol)
    cursor = int(datetime.combine(start, dt_time.min, tzinfo=UTC).timestamp())
    end_ts = int(datetime.combine(end + timedelta(days=1), dt_time.min, tzinfo=UTC).timestamp())
    rows: list[list] = []
    while cursor < end_ts:
        payload = _get(
            "/api/v4/spot/candlesticks",
            {
                "currency_pair": pair,
                "interval": INTERVALS[interval],
                "from": cursor,
                "to": end_ts,
            },
            base=base,
        )
        batch = payload if isinstance(payload, list) else []
        if not batch:
            break
        rows.extend(batch)
        last_ts = int(batch[-1][0])
        next_cursor = last_ts + 1
        if next_cursor <= cursor or len(batch) < 1000:
            break
        cursor = next_cursor

    if not rows:
        raise GateError(f"gate returned no klines for {pair}")

    frame = pd.DataFrame(
        [
            {
                "ts": pd.to_datetime(int(row[0]), unit="s", utc=True).tz_localize(None),
                "open": float(row[5]),
                "high": float(row[3]),
                "low": float(row[4]),
                "close": float(row[2]),
                "volume": float(row[6]),
                "amount": float(row[1]),
            }
            for row in rows
        ]
    ).set_index("ts").sort_index()
    frame = frame[~frame.index.duplicated(keep="last")]
    frame["pre_close"] = frame["close"].shift(1)
    frame["pct_chg"] = (frame["close"] / frame["pre_close"] - 1.0) * 100.0
    frame["factor"] = 1.0
    frame["adj_open"] = frame["open"]
    frame["adj_high"] = frame["high"]
    frame["adj_low"] = frame["low"]
    frame["adjusted_close"] = frame["close"]
    return frame


def fetch_quote(symbol: str, base: str = BASE_URL) -> dict:
    pair = exchange_symbol(symbol)
    payload = _get("/api/v4/spot/tickers", {"currency_pair": pair}, base=base)
    item = payload[0] if isinstance(payload, list) and payload else {}
    if not item or "last" not in item:
        raise GateError(f"gate returned no quote for {pair}")

    def number(key: str) -> float | None:
        value = item.get(key)
        try:
            return float(value) if value not in (None, "") else None
        except (TypeError, ValueError):
            return None

    price = number("last")
    pct = number("change_percentage")
    prev = price / (1 + pct / 100.0) if price is not None and pct is not None and pct != -100 else None
    return {
        "symbol": symbol.upper(),
        "name": symbol.split("/")[0].upper(),
        "price": price,
        "open": prev,
        "high": number("high_24h"),
        "low": number("low_24h"),
        "prev_close": prev,
        "change": (price - prev) if price is not None and prev is not None else None,
        "change_pct": pct,
        "volume": number("base_volume"),
        "amount": number("quote_volume"),
        "as_of": time.time(),
        "secid": pair,
    }


__all__ = ["BASE_URL", "GateError", "INTERVALS", "exchange_symbol", "fetch_daily", "fetch_quote"]
