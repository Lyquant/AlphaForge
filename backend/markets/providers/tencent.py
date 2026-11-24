"""Tencent Finance free realtime A-share quotes.

``qt.gtimg.cn`` returns GBK text. Unofficial; isolated per symbol.
"""

from __future__ import annotations

import re
import urllib.error
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")
US_TZ = ZoneInfo("America/New_York")
URL = "https://qt.gtimg.cn/q="
TIMEOUT = 6
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
_PATTERN = re.compile(r'v_([a-z]{2}\d{6})="([^"]*)"')
_US_PATTERN = re.compile(r'v_(us[A-Za-z0-9.]+)="([^"]*)"')


class TencentError(RuntimeError):
    """The Tencent endpoint failed or returned an unusable payload."""


def exchange_symbol(symbol: str) -> str:
    code, _, suffix = symbol.upper().partition(".")
    prefix = {"SH": "sh", "SZ": "sz", "BJ": "bj"}.get(suffix)
    if not prefix or not code:
        raise TencentError(f"not an A-share symbol: {symbol}")
    return f"{prefix}{code}"


def _get_text(exchange: str) -> str:
    request = urllib.request.Request(
        URL + exchange, headers={"User-Agent": USER_AGENT}
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return str(response.read().decode("gbk", errors="replace"))
    except (TimeoutError, urllib.error.URLError) as exc:
        raise TencentError(f"tencent request failed: {exc}") from exc


def us_symbol(symbol: str) -> str:
    code = re.sub(r"[^A-Za-z0-9.]", "", symbol).upper()
    if not code:
        raise TencentError(f"not a US symbol: {symbol}")
    return f"us{code}"


def fetch_us_quote(symbol: str) -> dict:
    """Tencent's US feed (``usAAPL``); volume is already in shares."""
    text = _get_text(us_symbol(symbol))
    match = _US_PATTERN.search(text)
    if not match or not match.group(2):
        raise TencentError(f"tencent returned no US quote for {symbol}")
    parts = match.group(2).split("~")
    if len(parts) < 35:
        raise TencentError(f"tencent returned a malformed US quote for {symbol}")
    price = _number(parts[3])
    prev = _number(parts[4])
    as_of: float | None = None
    try:
        moment = datetime.strptime(parts[30], "%Y-%m-%d %H:%M:%S")
        as_of = moment.replace(tzinfo=US_TZ).timestamp()
    except (ValueError, IndexError):
        as_of = None
    return {
        "symbol": symbol.upper(),
        "name": parts[1],
        "price": price,
        "open": _number(parts[5]),
        "high": _number(parts[33]),
        "low": _number(parts[34]),
        "prev_close": prev,
        "change": _number(parts[31]),
        "change_pct": _number(parts[32]),
        "volume": _number(parts[6]),
        "amount": _number(parts[37]) if len(parts) > 37 else None,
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
        raise TencentError(f"tencent returned no quote for {symbol}")
    parts = match.group(2).split("~")
    if len(parts) < 35:
        raise TencentError(f"tencent returned a malformed quote for {symbol}")

    price = _number(parts[3])
    prev = _number(parts[4])
    as_of: float | None = None
    try:
        as_of = datetime.strptime(parts[30], "%Y%m%d%H%M%S").replace(tzinfo=TZ).timestamp()
    except (ValueError, IndexError):
        as_of = None
    volume = _number(parts[6])
    amount = _number(parts[37]) if len(parts) > 37 else None
    return {
        "symbol": symbol.upper(),
        "name": parts[1],
        "price": price,
        "open": _number(parts[5]),
        "high": _number(parts[33]),
        "low": _number(parts[34]),
        "prev_close": prev,
        "change": _number(parts[31]),
        "change_pct": _number(parts[32]),
        "volume": volume * 100.0 if volume is not None else None,
        "amount": amount * 10_000.0 if amount is not None else None,
        "as_of": as_of,
        "secid": exchange,
    }


__all__ = ["TencentError", "exchange_symbol", "fetch_quote", "fetch_us_quote", "us_symbol"]
