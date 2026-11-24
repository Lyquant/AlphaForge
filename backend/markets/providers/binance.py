"""Binance public market data (no API key).

The main ``api.binance.com`` host is unreachable from this network, but the
market-data-only host ``data-api.binance.vision`` is reachable and exposes the
same spot klines/ticker endpoints. Used for the crypto market only; execution
would need a separate private-API adapter and is not implemented.
"""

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

BASE_URL = "https://data-api.binance.vision"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
TIMEOUT = 10
RETRIES = 3

# AlphaForge interval -> Binance kline interval
INTERVALS = {
    "1m": "1m",
    "5m": "5m",
    "15m": "15m",
    "30m": "30m",
    "1H": "1h",
    "4H": "4h",
    "1d": "1d",
    "1w": "1w",
}
_MS = {
    "1m": 60_000,
    "5m": 300_000,
    "15m": 900_000,
    "30m": 1_800_000,
    "1H": 3_600_000,
    "4H": 14_400_000,
    "1d": 86_400_000,
    "1w": 604_800_000,
}


class BinanceError(RuntimeError):
    """The public endpoint failed or returned an unusable payload."""


def _get(path: str, params: dict | None = None, base: str = BASE_URL) -> object:
    query = urllib.parse.urlencode(params or {})
    url = f"{base}{path}" + (f"?{query}" if query else "")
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
    raise BinanceError(f"binance request failed: {last}")


def exchange_symbol(symbol: str) -> str:
    return symbol.replace("/", "").upper()


def display_symbol(base_asset: str, quote_asset: str) -> str:
    return f"{base_asset.upper()}/{quote_asset.upper()}"


def list_instruments(limit: int = 200, quote_asset: str = "USDT") -> list[dict]:
    """Spot pairs quoted in ``quote_asset``, in AlphaForge's ``BASE/QUOTE`` form."""
    payload = _get("/api/v3/exchangeInfo", {"permissions": "SPOT"})
    symbols = payload.get("symbols") if isinstance(payload, dict) else None
    if not isinstance(symbols, list):
        raise BinanceError("binance exchangeInfo returned no symbols")
    rows: list[dict] = []
    for item in symbols:
        if not isinstance(item, dict) or item.get("status") != "TRADING":
            continue
        if item.get("quoteAsset") != quote_asset:
            continue
        base = str(item.get("baseAsset") or "")
        quote = str(item.get("quoteAsset") or "")
        if not base or not quote:
            continue
        rows.append(
            {
                "market": "crypto",
                "symbol": display_symbol(base, quote),
                "name": base,
                "exchange_id": "BINANCE",
                "currency": quote,
                "market_type": "spot",
                "tradable": True,
                "source": "binance",
                "meta": {"binance_symbol": item.get("symbol")},
            }
        )
        if len(rows) >= limit:
            break
    return rows


def fetch_daily(
    symbol: str, start: date, end: date, interval: str = "1d", base: str = BASE_URL
) -> pd.DataFrame:
    """Klines for ``symbol``. Daily rows are stamped at 00:00 UTC."""
    if interval not in INTERVALS:
        raise BinanceError(f"unsupported interval '{interval}'")
    pair = exchange_symbol(symbol)
    step = _MS[interval]
    cursor = int(datetime.combine(start, dt_time.min, tzinfo=UTC).timestamp() * 1000)
    end_ms = int(datetime.combine(end + timedelta(days=1), dt_time.min, tzinfo=UTC).timestamp() * 1000)
    raw: list[list] = []
    while cursor < end_ms:
        payload = _get(
            "/api/v3/klines",
            {
                "symbol": pair,
                "interval": INTERVALS[interval],
                "startTime": cursor,
                "endTime": end_ms - 1,
                "limit": 1000,
            },
            base=base,
        )
        if not isinstance(payload, list) or not payload:
            break
        raw.extend(payload)
        last_open = int(payload[-1][0])
        next_cursor = last_open + step
        if next_cursor <= cursor:
            break
        cursor = next_cursor
        if len(payload) < 1000:
            break

    if not raw:
        raise BinanceError(f"binance returned no klines for {pair}")

    frame = pd.DataFrame(
        [
            {
                "ts": pd.to_datetime(int(row[0]), unit="ms", utc=True).tz_localize(None),
                "open": float(row[1]),
                "high": float(row[2]),
                "low": float(row[3]),
                "close": float(row[4]),
                "volume": float(row[5]),
                "amount": float(row[7]),
            }
            for row in raw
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
    """24-hour ticker snapshot for one pair."""
    pair = exchange_symbol(symbol)
    payload = _get("/api/v3/ticker/24hr", {"symbol": pair}, base=base)
    data = payload if isinstance(payload, dict) else {}
    if not data or "lastPrice" not in data:
        raise BinanceError(f"binance returned no quote for {pair}")

    def number(key: str) -> float | None:
        value = data.get(key)
        if value in (None, ""):
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    stamp = number("closeTime")
    return {
        "symbol": symbol.upper(),
        "name": symbol.split("/")[0].upper(),
        "price": number("lastPrice"),
        "open": number("openPrice"),
        "high": number("highPrice"),
        "low": number("lowPrice"),
        "prev_close": number("prevClosePrice"),
        "change": number("priceChange"),
        "change_pct": number("priceChangePercent"),
        "volume": number("volume"),
        "amount": number("quoteVolume"),
        "as_of": (stamp / 1000.0) if stamp is not None else None,
        "secid": pair,
    }


__all__ = [
    "BASE_URL",
    "BinanceError",
    "INTERVALS",
    "display_symbol",
    "exchange_symbol",
    "fetch_daily",
    "fetch_quote",
    "list_instruments",
]
