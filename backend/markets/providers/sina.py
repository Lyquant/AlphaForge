"""Sina Finance free realtime A-share quotes.

``hq.sinajs.cn`` returns GBK text and requires a Referer header. Unofficial and
rate-limited, so failures are isolated per symbol like the other providers.
"""

from __future__ import annotations

import re
import urllib.error
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")
URL = "https://hq.sinajs.cn/list="
REFERER = "https://finance.sina.com.cn"
TIMEOUT = 6
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
_PATTERN = re.compile(r'hq_str_([a-z]{2}\d{6})="([^"]*)"')
_FX_PATTERN = re.compile(r'hq_str_(fx_[a-z0-9]+)="([^"]*)"')
_US_PATTERN = re.compile(r'hq_str_(gb_[a-z0-9.]+)="([^"]*)"')


class SinaError(RuntimeError):
    """The Sina endpoint failed or returned an unusable payload."""


def exchange_symbol(symbol: str) -> str:
    code, _, suffix = symbol.upper().partition(".")
    prefix = {"SH": "sh", "SZ": "sz", "BJ": "bj"}.get(suffix)
    if not prefix or not code:
        raise SinaError(f"not an A-share symbol: {symbol}")
    return f"{prefix}{code}"


def _get_text(exchange: str) -> str:
    request = urllib.request.Request(
        URL + exchange,
        headers={"User-Agent": USER_AGENT, "Referer": REFERER},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return str(response.read().decode("gbk", errors="replace"))
    except (TimeoutError, urllib.error.URLError) as exc:
        raise SinaError(f"sina request failed: {exc}") from exc


def fx_symbol(symbol: str) -> str:
    code = re.sub(r"[^A-Za-z]", "", symbol).lower()
    if len(code) != 6:
        raise SinaError(f"not a forex pair: {symbol}")
    return f"fx_s{code}"


def fetch_fx_quote(symbol: str) -> dict:
    """Sina's lower-case FX feed (``fx_seurusd``)."""
    text = _get_text(fx_symbol(symbol))
    match = _FX_PATTERN.search(text)
    if not match or not match.group(2):
        raise SinaError(f"sina returned no FX quote for {symbol}")
    parts = match.group(2).split(",")
    if len(parts) < 12:
        raise SinaError(f"sina returned a malformed FX quote for {symbol}")
    price = _number(parts[8])
    prev = _number(parts[3])
    as_of: float | None = None
    try:
        moment = datetime.strptime(f"{parts[17]} {parts[0]}", "%Y-%m-%d %H:%M:%S")
        as_of = moment.replace(tzinfo=TZ).timestamp()
    except (ValueError, IndexError):
        as_of = None
    return {
        "symbol": symbol.upper(),
        "name": parts[9] if len(parts) > 9 else symbol.upper(),
        "price": price,
        "open": _number(parts[5]),
        "high": _number(parts[6]),
        "low": _number(parts[7]),
        "prev_close": prev,
        "change": _number(parts[11]),
        "change_pct": _number(parts[10]),
        "volume": _number(parts[4]),
        "amount": None,
        "as_of": as_of,
        "secid": fx_symbol(symbol),
    }


def us_symbol(symbol: str) -> str:
    code = re.sub(r"[^A-Za-z0-9.]", "", symbol).lower()
    if not code:
        raise SinaError(f"not a US symbol: {symbol}")
    return f"gb_{code}"


def fetch_us_quote(symbol: str) -> dict:
    """Sina's US feed (``gb_aapl``), fields verified against the live payload."""
    text = _get_text(us_symbol(symbol))
    match = _US_PATTERN.search(text)
    if not match or not match.group(2):
        raise SinaError(f"sina returned no US quote for {symbol}")
    parts = match.group(2).split(",")
    if len(parts) < 27:
        raise SinaError(f"sina returned a malformed US quote for {symbol}")
    price = _number(parts[1])
    prev = _number(parts[26])
    as_of: float | None = None
    try:
        moment = datetime.strptime(parts[3], "%Y-%m-%d %H:%M:%S")
        as_of = moment.replace(tzinfo=TZ).timestamp()
    except (ValueError, IndexError):
        as_of = None
    return {
        "symbol": symbol.upper(),
        "name": parts[0],
        "price": price,
        "open": _number(parts[5]),
        "high": _number(parts[6]),
        "low": _number(parts[7]),
        "prev_close": prev,
        "change": _number(parts[4]),
        "change_pct": _number(parts[2]),
        "volume": _number(parts[10]),
        "amount": None,
        "as_of": as_of,
        "secid": us_symbol(symbol),
    }


def _number(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def fetch_quote(symbol: str) -> dict:
    exchange = exchange_symbol(symbol)
    text = _get_text(exchange)
    match = _PATTERN.search(text)
    if not match or not match.group(2):
        raise SinaError(f"sina returned no quote for {symbol}")
    parts = match.group(2).split(",")
    if len(parts) < 32:
        raise SinaError(f"sina returned a malformed quote for {symbol}")

    price = _number(parts[3])
    prev = _number(parts[2])
    as_of: float | None = None
    try:
        moment = datetime.strptime(f"{parts[30]} {parts[31]}", "%Y-%m-%d %H:%M:%S")
        as_of = moment.replace(tzinfo=TZ).timestamp()
    except (ValueError, IndexError):
        as_of = None
    return {
        "symbol": symbol.upper(),
        "name": parts[0],
        "price": price,
        "open": _number(parts[1]),
        "high": _number(parts[4]),
        "low": _number(parts[5]),
        "prev_close": prev,
        "change": (price - prev) if price is not None and prev is not None else None,
        "change_pct": (
            (price / prev - 1.0) * 100.0
            if price is not None and prev not in (None, 0.0)
            else None
        ),
        "volume": _number(parts[8]),
        "amount": _number(parts[9]),
        "as_of": as_of,
        "secid": exchange,
    }


__all__ = ["SinaError", "exchange_symbol", "fetch_fx_quote", "fetch_quote", "fetch_us_quote", "fx_symbol", "us_symbol"]
