"""Exness Trader API market data — signed Ed25519 REST client.

Credentials never touch the database; they are read from three environment
variables on every call:

- ``EXNESS_API_KEY`` — the public key identifier (``exnsk-…``).
- ``EXNESS_PRIVATE_KEY`` — the private signing key: unencrypted PKCS#8 PEM or
  the 128-hex-character form Exness shows in Key Management (32-byte seed +
  32-byte public half).
- ``EXNESS_ACCOUNT_ID`` — the trading account the key is bound to.

``EXNESS_DISCOVERY_BASE_URL`` overrides the Gateway host used for access-point
discovery; the default (``https://api.exness-api.com``) is the host the Key
Management DNS widget shows for this deployment. ``api.exness.com`` is only a
documentation example and is unreachable from most networks.

Although the API authenticates through a trading account, the data itself is
account-independent: candles and quotes are stored per instrument in
``market_bars`` like every other provider, so one Exness account feeds the
whole registry.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, cast

import pandas as pd

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

logger = logging.getLogger(__name__)

DISCOVERY_BASE_URL = "https://api.exness-api.com"
USER_AGENT = "AlphaForge/1.0 (market-data)"
TIMEOUT = 15
RETRIES = 3
AP_TTL_SECONDS = 3600.0
DEFAULT_MAX_CANDLES = 800
QUOTE_LOOKBACK_SECONDS = 180

TIMEFRAMES = {
    "1m": "M1",
    "5m": "M5",
    "15m": "M15",
    "30m": "M30",
    "1H": "H1",
    "4H": "H4",
    "1d": "D1",
    "1w": "W1",
}
TF_SECONDS = {
    "M1": 60,
    "M5": 300,
    "M15": 900,
    "M30": 1800,
    "H1": 3600,
    "H4": 14400,
    "D1": 86400,
    "W1": 604800,
}

# Cent accounts also list cent-denominated duplicates (USDCAC, USDJPC, GBPGBC,
# …) and crypto/indices CFDs. AlphaForge's forex market is spot FX and metals
# only, so the catalogue is filtered to standard currency-pair and metal names.
CURRENCIES = {
    "USD",
    "EUR",
    "GBP",
    "JPY",
    "CHF",
    "CAD",
    "AUD",
    "NZD",
    "CNH",
    "CNY",
    "HKD",
    "SGD",
    "THB",
    "NOK",
    "SEK",
    "DKK",
    "MXN",
    "ZAR",
    "TRY",
    "PLN",
    "HUF",
    "CZK",
    "RUB",
    "INR",
    "KRW",
    "BRL",
    "ILS",
    "RON",
    "NGN",
}
METALS = {"XAUUSD", "XAGUSD"}
FX_SYMBOL = re.compile(r"^[A-Z]{6}$")


class ExnessError(RuntimeError):
    """The Exness API failed or returned an unusable payload."""


class ExnessAuthError(ExnessError):
    """Credentials are missing from the environment or the key is malformed."""


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def load_signing_key(text: str):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    s = (text or "").strip().strip('"').strip("'")
    if s.startswith("-----BEGIN"):
        key = load_pem_private_key(s.encode(), password=None)
        if not isinstance(key, Ed25519PrivateKey):
            raise ExnessAuthError("EXNESS_PRIVATE_KEY must be an Ed25519 key")
        return key
    try:
        raw = bytes.fromhex(s) if re.fullmatch(r"[0-9a-fA-F]+", s) else None
        if raw is None or len(raw) not in (32, 64):
            raise ValueError
    except ValueError as exc:
        raise ExnessAuthError(
            "EXNESS_PRIVATE_KEY must be a PKCS#8 PEM or a 32/64-byte hex key"
        ) from exc
    key = Ed25519PrivateKey.from_private_bytes(raw[:32])
    if len(raw) == 64:
        public = key.public_key().public_bytes_raw()
        if public != raw[32:]:
            raise ExnessAuthError("EXNESS_PRIVATE_KEY public half does not match its seed")
    return key


def credentials() -> tuple[str, Ed25519PrivateKey, str]:
    api_key = os.environ.get("EXNESS_API_KEY", "").strip()
    private_key = os.environ.get("EXNESS_PRIVATE_KEY", "").strip()
    account_id = os.environ.get("EXNESS_ACCOUNT_ID", "").strip().lstrip("#")
    if not (api_key and private_key and account_id):
        raise ExnessAuthError(
            "Exness credentials missing: set EXNESS_API_KEY, EXNESS_PRIVATE_KEY "
            "and EXNESS_ACCOUNT_ID"
        )
    return api_key, load_signing_key(private_key), account_id


EMPTY_BODY_HASH = _b64url(hashlib.sha256(b"").digest())

_creds_lock = threading.Lock()
_creds_cache: tuple[float, tuple[str, Ed25519PrivateKey, str]] | None = None
_ap_lock = threading.Lock()
_ap_cache: dict[str, tuple[str, float]] = {}
_limits_cache: dict[str, tuple[int, float]] = {}


def _get_credentials() -> tuple[str, Ed25519PrivateKey, str]:
    global _creds_cache
    now = time.time()
    with _creds_lock:
        if _creds_cache and now - _creds_cache[0] < 5.0:
            return _creds_cache[1]
    value = credentials()
    with _creds_lock:
        _creds_cache = (now, value)
    return value


def _signed_get(base: str, path_with_query: str) -> dict:
    api_key, key, _ = _get_credentials()
    timestamp = int(time.time() * 1000)
    payload = json.dumps(
        {
            "api_key": api_key,
            "idempotency_key": "",
            "timestamp": timestamp,
            "sign_version": 1,
            "method": "GET",
            "path": path_with_query,
            "body_hash": EMPTY_BODY_HASH,
        },
        separators=(",", ":"),
    ).encode()
    request = urllib.request.Request(base + path_with_query, method="GET")
    request.add_header("EXN-API-KEY", api_key)
    request.add_header("EXN-IDEMPOTENCY-KEY", "")
    request.add_header("EXN-TIMESTAMP", str(timestamp))
    request.add_header("EXN-SIGN-VERSION", "1")
    request.add_header("EXN-DATA", _b64url(payload))
    request.add_header("EXN-SIGN", _b64url(key.sign(payload)))
    request.add_header("User-Agent", USER_AGENT)
    last: Exception | None = None
    for attempt in range(RETRIES):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                return cast("dict", json.loads(response.read().decode("utf-8")))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:300]
            if exc.code in (401, 403, 400, 404, 429):
                raise ExnessError(f"exness {exc.code} on {path_with_query}: {detail}") from exc
            last = exc
        except (TimeoutError, urllib.error.URLError, ValueError, OSError) as exc:
            last = exc
        if attempt + 1 < RETRIES:
            time.sleep(0.5 * (attempt + 1))
    raise ExnessError(f"exness request failed: {last}")


def _iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def access_point() -> str:
    _, _, account_id = _get_credentials()
    base = os.environ.get("EXNESS_DISCOVERY_BASE_URL", "").strip().rstrip("/")
    discovery = base or DISCOVERY_BASE_URL
    now = time.time()
    with _ap_lock:
        hit = _ap_cache.get(account_id)
        if hit and now - hit[1] < AP_TTL_SECONDS:
            return hit[0]
    payload = _signed_get(discovery, f"/v1/trading/access-point?account_id={account_id}")
    point = str(payload.get("access_point") or "").rstrip("/")
    if not point:
        raise ExnessError("exness discovery returned no access_point")
    with _ap_lock:
        _ap_cache[account_id] = (point, now)
    return point


def _api_base() -> str:
    return access_point()


def max_candles_per_request() -> int:
    _, _, account_id = _get_credentials()
    now = time.time()
    with _ap_lock:
        hit = _limits_cache.get(account_id)
        if hit and now - hit[1] < AP_TTL_SECONDS:
            return hit[0]
    limit = DEFAULT_MAX_CANDLES
    try:
        payload = _signed_get(_api_base(), f"/v1/configuration/accounts/{account_id}/limits")
        methods = ((payload.get("limits") or {}).get("rest") or {}).get("methods") or []
        for method in methods:
            if method.get("api_operation_id") == "getCandleHistory":
                inner = method.get("limits") or {}
                limit = int(inner.get("max_candles_per_request") or DEFAULT_MAX_CANDLES)
                break
    except ExnessError:
        pass
    limit = max(1, min(limit, 5000))
    with _ap_lock:
        _limits_cache[account_id] = (limit, now)
    return limit


def available() -> bool:
    """True when the three credential variables are all set."""
    return bool(
        os.environ.get("EXNESS_API_KEY")
        and os.environ.get("EXNESS_PRIVATE_KEY")
        and os.environ.get("EXNESS_ACCOUNT_ID")
    )


def fetch_daily(symbol: str, start: date, end: date, interval: str = "1d") -> pd.DataFrame:
    """Bid candles for ``symbol``; daily rows are stamped at 00:00 UTC."""
    timeframe = TIMEFRAMES.get(interval)
    if not timeframe:
        raise ExnessError(f"unsupported interval '{interval}'")
    step = TF_SECONDS[timeframe]
    _, _, account_id = _get_credentials()
    base = _api_base()
    chunk = max_candles_per_request()
    start_ts = int(datetime.combine(start, datetime.min.time(), tzinfo=UTC).timestamp())
    end_ts = int(datetime.combine(end, datetime.max.time(), tzinfo=UTC).timestamp())
    raw: list[dict] = []
    cursor = start_ts
    while cursor < end_ts:
        window = min(chunk * step, end_ts - cursor)
        query = (
            f"/v1/market-data/accounts/{account_id}/candles?instrument={symbol}"
            f"&timeframe={timeframe}&from={_iso(cursor)}&to={_iso(cursor + window)}"
            f"&price_type=bid"
        )
        payload = _signed_get(base, query)
        candles = payload.get("candles") if isinstance(payload, dict) else None
        if not isinstance(candles, list):
            raise ExnessError(f"exness returned no candles for {symbol}")
        raw.extend(candles)
        if candles:
            last_open = _parse_time(candles[-1]["time"])
            next_cursor = last_open + step
            cursor = next_cursor if next_cursor > cursor else cursor + window
        else:
            cursor += window
    if not raw:
        raise ExnessError(f"exness returned no {timeframe} candles for {symbol}")

    frame = (
        pd.DataFrame(
            [
                {
                    "ts": pd.to_datetime(row["time"]).tz_localize(None),
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                    "close": float(row["close"]),
                    "volume": float(row.get("volume") or 0.0),
                }
                for row in raw
            ]
        )
        .set_index("ts")
        .sort_index()
    )
    frame = frame[~frame.index.duplicated(keep="last")]
    if interval == "1d":
        frame.index = frame.index.normalize()
    frame["amount"] = frame["close"] * frame["volume"]
    frame["pre_close"] = frame["close"].shift(1)
    frame["pct_chg"] = (frame["close"] / frame["pre_close"] - 1.0) * 100.0
    frame["factor"] = 1.0
    frame["adj_open"] = frame["open"]
    frame["adj_high"] = frame["high"]
    frame["adj_low"] = frame["low"]
    frame["adjusted_close"] = frame["close"]
    return frame


def _parse_time(stamp: str) -> int:
    moment = pd.to_datetime(stamp)
    if moment.tzinfo is not None:
        return int(moment.timestamp())
    return int(moment.tz_localize(UTC).timestamp())


def fetch_quote(symbol: str) -> dict:
    """Snapshot price from the most recent S1 bid/ask candles.

    FX venues stream no separate snapshot endpoint for this integration, so the
    last one-minute candle stands in for the tick; when the market is closed
    the call fails and callers fall back to the stored daily bar.
    """
    _, _, account_id = _get_credentials()
    base = _api_base()
    now = time.time()
    query = (
        f"/v1/market-data/accounts/{account_id}/candles?instrument={symbol}"
        f"&timeframe=M1&from={_iso(now - QUOTE_LOOKBACK_SECONDS)}&to={_iso(now)}"
        f"&price_type=both"
    )
    payload = _signed_get(base, query)
    candles = payload.get("candles") if isinstance(payload, dict) else None
    if not candles:
        raise ExnessError(f"exness returned no recent candles for {symbol} (market closed?)")
    last = candles[-1]
    bid = last.get("bid") or last
    ask = last.get("ask") or {}
    close = float(bid["close"])
    volume = float(last.get("volume") or 0.0)
    stamp = _parse_time(last["time"])
    return {
        "symbol": symbol.upper(),
        "name": symbol[:3].upper(),
        "price": close,
        "bid": float(bid["close"]),
        "ask": float(ask["close"]) if ask.get("close") is not None else None,
        "open": float(bid["open"]),
        "high": float(bid["high"]),
        "low": float(bid["low"]),
        "prev_close": float(bid["open"]),
        "change": close - float(bid["open"]),
        "change_pct": (close / float(bid["open"]) - 1.0) * 100.0 if float(bid["open"]) else None,
        "volume": volume,
        "amount": close * volume,
        "as_of": stamp,
        "secid": symbol.upper(),
    }


def filter_symbols(names: list[str]) -> list[str]:
    out: list[str] = []
    for name in names:
        symbol = str(name).strip().upper()
        if symbol in METALS:
            out.append(symbol)
            continue
        if not FX_SYMBOL.match(symbol):
            continue
        base, quote = symbol[:3], symbol[3:]
        if base in CURRENCIES and quote in CURRENCIES and base != quote:
            out.append(symbol)
    return sorted(set(out))


def list_instruments(limit: int = 200, market: str = "forex") -> list[dict]:
    _, _, account_id = _get_credentials()
    payload = _signed_get(_api_base(), f"/v1/configuration/accounts/{account_id}/instruments")
    names = payload.get("instruments") if isinstance(payload, dict) else None
    if not isinstance(names, list):
        raise ExnessError("exness returned no instruments")
    rows: list[dict] = []
    for symbol in filter_symbols([str(name) for name in names]):
        rows.append(
            {
                "market": market,
                "symbol": symbol,
                "name": symbol,
                "exchange_id": "EXNESS",
                "currency": "USD",
                "market_type": "spot",
                "tradable": True,
                "source": "exness",
                "meta": {"exness_instrument": symbol},
            }
        )
        if len(rows) >= limit:
            break
    return rows


def clear_cache() -> None:
    """Drop the cached access point / limits (tests, or after a feed change)."""
    with _ap_lock:
        _ap_cache.clear()
        _limits_cache.clear()


__all__ = [
    "DISCOVERY_BASE_URL",
    "ExnessAuthError",
    "ExnessError",
    "TIMEFRAMES",
    "access_point",
    "available",
    "clear_cache",
    "credentials",
    "fetch_daily",
    "fetch_quote",
    "filter_symbols",
    "list_instruments",
    "load_signing_key",
]
