"""Realtime quote feeds — configuration, caching and per-market snapshots.

Quote resolution now includes broker connections: a real broker with quote
capability is preferred for its market, then an explicitly enabled quote feed,
then the shared Eastmoney data connection. Credentials are never stored — a
feed records environment variable names.

Eastmoney is an undocumented public endpoint; every failure is isolated per
symbol and reported instead of producing a partial price.
"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from typing import cast

from backend.core.db import execute, execute_one, query
from backend.markets import instruments, spec
from backend.markets.providers import binance, eastmoney, exness, gate, registry, sina, tencent

logger = logging.getLogger(__name__)

PROVIDERS = tuple(key for key, item in registry.PROVIDERS.items() if item.quote_markets)
INTERVALS = ("snapshot",)

# A provider only understands the markets the registry declares it for;
# validation enforces this so a feed cannot silently shadow a working one
# with an incompatible provider.
MARKET_PROVIDERS = registry.quote_markets()
CACHE_TTL = 3.0
FEED_CACHE_TTL = 5.0
STATUS_WRITE_INTERVAL = 15.0
ERROR_STATUS_INTERVAL = 5.0
MAX_ERROR_LENGTH = 500
QUOTE_FETCH_CONCURRENCY = int(os.getenv("QUOTE_FETCH_CONCURRENCY", "8"))
QUOTE_MAX_SYMBOLS = int(os.getenv("QUOTE_MAX_SYMBOLS", "500"))

DEFAULT_FEEDS = {
    "cn_a": ("eastmoney", "Eastmoney A-share snapshot"),
    "us": ("eastmoney", "Eastmoney US snapshot"),
    "hk": ("eastmoney", "Eastmoney HK snapshot"),
    "forex": ("eastmoney", "Eastmoney FX snapshot"),
    "futures": ("eastmoney", "Eastmoney futures snapshot"),
    "crypto": ("binance", "Binance crypto snapshot"),
}

_PROBE_SYMBOLS = {
    "cn_a": "600000.SH",
    "us": "AAPL",
    "hk": "00700.HK",
    "forex": "EURUSD",
    "crypto": "BTC/USDT",
}

_quote_cache: dict[tuple[str, str], tuple[float, dict]] = {}
_quote_lock = threading.Lock()
_feed_cache: dict[str, tuple[float, dict | None]] = {}
_feed_lock = threading.Lock()
_status_written: dict[str, float] = {}
_inflight: dict[tuple[str, str], Future] = {}
_inflight_lock = threading.Lock()
_fetch_pool = ThreadPoolExecutor(
    max_workers=max(1, QUOTE_FETCH_CONCURRENCY), thread_name_prefix="quotes"
)


class QuoteError(ValueError):
    """Invalid quote-feed configuration or an unusable quote response."""


def _row(row: dict | None) -> dict | None:
    if not row:
        return None
    result = dict(row)
    for key in ("created_at", "updated_at", "last_quote_at"):
        if result.get(key) is not None:
            result[key] = str(result[key])
    result["enabled"] = bool(result.get("enabled"))
    return result


def list_feeds(market: str = "") -> list[dict]:
    if market:
        rows = query("SELECT * FROM quote_feeds WHERE market=%s ORDER BY created_at", (market,))
    else:
        rows = query("SELECT * FROM quote_feeds ORDER BY market, created_at")
    return [cast(dict, _row(row)) for row in rows]


def get_feed(feed_id: str) -> dict | None:
    return _row(execute_one("SELECT * FROM quote_feeds WHERE feed_id=%s", (feed_id,)))


def _validate(market: str, provider: str, interval: str, endpoint: str, feed_id: str = "") -> None:
    try:
        market_spec = spec.get_market(market)
    except Exception as exc:
        raise QuoteError(str(exc)) from exc
    if interval not in INTERVALS:
        raise QuoteError(f"interval must be one of {list(INTERVALS)}")
    allowed = MARKET_PROVIDERS.get(market_spec.key, ())
    if provider not in allowed:
        raise QuoteError(f"provider for {market_spec.key} must be one of {list(allowed)}")
    if endpoint and not endpoint.startswith(("http://", "https://")):
        raise QuoteError("endpoint must start with http:// or https://")
    if feed_id:
        return


def providers_for(market: str) -> tuple[str, ...]:
    """Providers that can serve a market's quote feed."""
    return MARKET_PROVIDERS.get(spec.get_market(market).key, ())


def _disable_other_feeds(market: str, keep_feed_id: str) -> None:
    """Keep one active quote feed per market so none shadows another silently."""
    execute(
        "UPDATE quote_feeds SET enabled=FALSE, updated_at=NOW() "
        "WHERE market=%s AND feed_id<>%s AND enabled",
        (market, keep_feed_id),
    )


def create_feed(
    name: str,
    market: str,
    *,
    provider: str = "eastmoney",
    interval: str = "snapshot",
    endpoint: str = "",
    credential_env: str = "",
    enabled: bool = True,
) -> dict:
    name = (name or "").strip()
    if not name:
        raise QuoteError("a feed needs a name")
    _validate(market, provider, interval, endpoint)
    feed_id = f"qf-{uuid.uuid4().hex[:10]}"
    execute(
        "INSERT INTO quote_feeds "
        "(feed_id, name, market, provider, interval, endpoint, credential_env, enabled) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (
            feed_id,
            name,
            spec.get_market(market).key,
            provider,
            interval,
            endpoint.strip(),
            credential_env.strip(),
            bool(enabled),
        ),
    )
    if enabled:
        _disable_other_feeds(spec.get_market(market).key, feed_id)
    _clear_feed_cache()
    return get_feed(feed_id) or {}


def update_feed(feed_id: str, **fields) -> dict:
    current = get_feed(feed_id)
    if not current:
        raise QuoteError(f"unknown feed '{feed_id}'")
    allowed = {"name", "market", "provider", "interval", "endpoint", "credential_env", "enabled"}
    updates = {key: value for key, value in fields.items() if key in allowed}
    if not updates:
        return current
    merged = {**current, **updates}
    _validate(
        str(merged["market"]),
        str(merged["provider"]),
        str(merged["interval"]),
        str(merged.get("endpoint") or ""),
        feed_id,
    )
    assignments = ", ".join(f"{key}=%s" for key in updates)
    execute(
        f"UPDATE quote_feeds SET {assignments}, updated_at=NOW() WHERE feed_id=%s",
        (*updates.values(), feed_id),
    )
    if bool(merged.get("enabled")):
        _disable_other_feeds(str(merged["market"]), feed_id)
    _clear_feed_cache()
    return get_feed(feed_id) or {}


def delete_feed(feed_id: str) -> bool:
    changed = execute("DELETE FROM quote_feeds WHERE feed_id=%s", (feed_id,))
    _clear_feed_cache()
    return bool(changed)


def _clear_feed_cache() -> None:
    with _feed_lock:
        _feed_cache.clear()


def seed_defaults() -> int:
    """Create one enabled feed per asset class when that market has none.

    Fresh installations get a working quote source for every market. Existing
    installations keep whatever the operator configured; tests disable this via
    ``SEED_DEFAULT_QUOTE_FEEDS=false``.
    """
    if os.getenv("SEED_DEFAULT_QUOTE_FEEDS", "true").strip().lower() in ("0", "false", "no"):
        return 0
    created = 0
    for market, (provider, name) in DEFAULT_FEEDS.items():
        if execute_one("SELECT feed_id FROM quote_feeds WHERE market=%s LIMIT 1", (market,)):
            continue
        try:
            create_feed(name, market, provider=provider, enabled=True)
            created += 1
        except QuoteError as exc:
            logger.warning("quote feed seed skipped for %s: %s", market, exc)
    return created


def clear_cache() -> None:
    """Drop quote and feed caches (tests, or after changing feeds out of band)."""
    with _feed_lock:
        _feed_cache.clear()
    with _quote_lock:
        _quote_cache.clear()
    _status_written.clear()


def enabled_feed(market: str) -> dict | None:
    key = spec.get_market(market).key
    try:
        from backend.trading import broker_data
    except Exception:  # noqa: BLE001 - broker tables may not exist yet
        broker_data = None  # type: ignore[assignment]

    # A real configured broker wins over a vendor feed. The shared Eastmoney
    # default only fills the gap when no vendor feed is configured.
    if broker_data is not None:
        broker_feed = broker_data.quote_source(key, include_default=False)
        if broker_feed:
            return broker_feed

    now = time.time()
    with _feed_lock:
        hit = _feed_cache.get(key)
        if hit and now - hit[0] < FEED_CACHE_TTL:
            return hit[1]
    row = execute_one(
        "SELECT * FROM quote_feeds WHERE market=%s AND enabled AND status <> 'disabled' "
        "ORDER BY created_at DESC LIMIT 1",
        (key,),
    )
    feed = _row(row)
    with _feed_lock:
        _feed_cache[key] = (now, feed)
    if feed:
        return feed
    if broker_data is not None:
        return broker_data.quote_source(key)
    return None


def _secid(market: str, symbol: str) -> str:
    key = spec.get_market(market).key
    instrument = instruments.get_instrument(key, symbol) if key != "cn_a" else None
    return eastmoney.secid_for(
        key,
        symbol,
        exchange_id=str((instrument or {}).get("exchange_id") or ""),
        meta=(instrument or {}).get("meta") or {},
    )


def _fetch_one(feed: dict, symbol: str) -> dict:
    provider = str(feed["provider"])
    if provider == "broker":
        from backend.trading import broker_data

        return broker_data.fetch_quote(feed, symbol)
    if provider == "binance":
        quote = binance.fetch_quote(symbol, str(feed.get("endpoint") or binance.BASE_URL))
    elif provider == "gate":
        quote = gate.fetch_quote(symbol)
    elif provider == "exness":
        quote = exness.fetch_quote(symbol)
    elif provider == "sina":
        if str(feed["market"]) == "forex":
            quote = sina.fetch_fx_quote(symbol)
        elif str(feed["market"]) == "us":
            quote = sina.fetch_us_quote(symbol)
        else:
            quote = sina.fetch_quote(symbol)
    elif provider == "tencent":
        quote = (
            tencent.fetch_us_quote(symbol)
            if str(feed["market"]) == "us"
            else tencent.fetch_quote(symbol)
        )
    else:
        secid = _secid(str(feed["market"]), symbol)
        quote = eastmoney.fetch_quote(secid, str(feed.get("endpoint") or eastmoney.QUOTE_URL))
    quote["symbol"] = symbol
    quote["source"] = provider
    quote["feed_id"] = str(feed["feed_id"])
    return quote


_FALLBACKS = {
    "cn_a": ("eastmoney", "sina", "tencent"),
    "forex": ("eastmoney", "exness", "sina"),
    "us": ("eastmoney", "sina", "tencent"),
    "crypto": ("binance", "gate"),
}


def _fetch_with_fallback(feed: dict, symbol: str) -> dict:
    """Try the configured provider, then the market's alternatives on failure."""
    provider = str(feed["provider"])
    chain = [provider]
    for name in _FALLBACKS.get(str(feed["market"]), ()):
        if name not in chain:
            chain.append(name)
    last: Exception | None = None
    for name in chain:
        try:
            return _fetch_one({**feed, "provider": name}, symbol)
        except Exception as exc:  # noqa: BLE001 - try the next provider
            last = exc
    raise last or QuoteError(f"no quote provider returned {symbol}")


def _write_status(feed: dict, error: str, quote_at: datetime | None = None) -> None:
    feed_id = str(feed["feed_id"])
    if feed_id.startswith("broker:"):
        broker_id = feed_id.split(":", 1)[1]
        execute(
            "UPDATE broker_accounts SET last_success_at=CASE WHEN %s THEN NOW() "
            "ELSE last_success_at END, last_error=%s, "
            "consecutive_failures=CASE WHEN %s THEN 0 ELSE consecutive_failures + 1 END, "
            "updated_at=NOW() WHERE broker_id=%s",
            (not error, error[:MAX_ERROR_LENGTH], not error, broker_id),
        )
        return
    now = time.time()
    interval = STATUS_WRITE_INTERVAL if not error else ERROR_STATUS_INTERVAL
    with _quote_lock:
        last = _status_written.get(feed_id, 0.0)
        if now - last < interval:
            return
        _status_written[feed_id] = now
    status = "error" if error else "active"
    execute(
        "UPDATE quote_feeds SET status=%s, last_error=%s, "
        "last_quote_at=COALESCE(%s, last_quote_at), updated_at=NOW() WHERE feed_id=%s",
        (status, error[:MAX_ERROR_LENGTH], quote_at, feed_id),
    )


def snapshot(market: str, symbols: list[str], *, max_age: float = CACHE_TTL) -> dict[str, dict]:
    """Fresh quotes for ``symbols`` from the market's enabled feed.

    Returns ``{}`` when no feed is configured or every upstream request fails;
    callers then fall back to the latest stored bar.
    """
    return snapshot_for(enabled_feed(market), symbols, max_age=max_age)


def snapshot_for(
    feed: dict | None, symbols: list[str], *, max_age: float = CACHE_TTL
) -> dict[str, dict]:
    """Fresh quotes for ``symbols`` from one explicit feed row.

    Accounts price themselves with their bound feed via ``resolve_feed``; this
    works even when another feed of the same market currently holds the global
    enabled flag.
    """
    codes = [str(symbol) for symbol in dict.fromkeys(symbols) if symbol][:QUOTE_MAX_SYMBOLS]
    if not codes or not feed:
        return {}

    feed_id = str(feed["feed_id"])
    now = time.time()
    quotes: dict[str, dict] = {}
    pending: list[str] = []
    with _quote_lock:
        for symbol in codes:
            hit = _quote_cache.get((feed_id, symbol))
            if hit and now - hit[0] <= max_age:
                quotes[symbol] = hit[1]
            else:
                pending.append(symbol)

    error = ""
    if pending:
        fetched: list[dict] = []
        futures: dict[str, Future] = {}
        with _inflight_lock:
            for symbol in pending:
                key = (feed_id, symbol)
                future = _inflight.get(key)
                if future is None or future.done():
                    future = _fetch_pool.submit(_fetch_with_fallback, feed, symbol)
                    _inflight[key] = future
                futures[symbol] = future
        for symbol, future in futures.items():
            try:
                fetched.append(future.result())
            except Exception as exc:  # noqa: BLE001 - per-symbol isolation
                error = f"{symbol}: {exc}"
                logger.warning("quote failed for %s/%s: %s", feed.get("market"), symbol, exc)
            finally:
                with _inflight_lock:
                    if _inflight.get((feed_id, symbol)) is future:
                        _inflight.pop((feed_id, symbol), None)
        with _quote_lock:
            for quote in fetched:
                quotes[str(quote["symbol"])] = quote
                _quote_cache[(feed_id, str(quote["symbol"]))] = (now, quote)

    stamp = None
    for quote in quotes.values():
        seconds = quote.get("as_of")
        if seconds:
            try:
                stamp = datetime.fromtimestamp(float(seconds), UTC)
            except (TypeError, ValueError, OSError):
                stamp = None
            if stamp:
                break
    _write_status(feed, "" if quotes else (error or "no quotes returned"), stamp)
    return quotes


def resolve_feed(market: str, feed_id: str, broker_id: str = "") -> dict | None:
    """Resolve the quote source for an account.

    Priority: an explicit quote-feed binding, then the account's own broker if
    it has quote capability, then the market's preferred source (a configured
    broker, else the enabled vendor feed).
    """
    key = spec.get_market(market).key
    if feed_id:
        feed = get_feed(str(feed_id))
        if feed and str(feed["market"]) == key:
            return feed
    if broker_id:
        try:
            from backend.trading import broker_data

            broker_feed = broker_data.quote_source(key, broker_id=broker_id)
        except Exception:  # noqa: BLE001
            broker_feed = None
        if broker_feed:
            return broker_feed
    return enabled_feed(key)


def check_feed(feed_id: str) -> dict:
    feed = get_feed(feed_id)
    if not feed:
        raise QuoteError(f"unknown feed '{feed_id}'")
    market = str(feed["market"])
    symbol = _PROBE_SYMBOLS.get(market)
    if not symbol:
        rows = query(
            "SELECT symbol FROM market_instruments WHERE market=%s ORDER BY symbol LIMIT 1",
            (market,),
        )
        symbol = str(rows[0]["symbol"]) if rows else ""
    if not symbol:
        raise QuoteError(f"no instrument to probe for market '{market}'")
    try:
        quote = _fetch_one(feed, symbol)
    except Exception as exc:  # noqa: BLE001 - reported on the feed
        _write_status(feed, str(exc))
        return {"ok": False, "detail": str(exc), "symbol": symbol}
    stamp = None
    try:
        stamp = datetime.fromtimestamp(float(quote.get("as_of") or 0), UTC)
    except (TypeError, ValueError, OSError):
        stamp = None
    _write_status(feed, "", stamp)
    return {"ok": True, "detail": "quote received", "symbol": symbol, "quote": quote}


__all__ = [
    "INTERVALS",
    "MARKET_PROVIDERS",
    "PROVIDERS",
    "QuoteError",
    "check_feed",
    "clear_cache",
    "create_feed",
    "delete_feed",
    "enabled_feed",
    "DEFAULT_FEEDS",
    "get_feed",
    "list_feeds",
    "providers_for",
    "resolve_feed",
    "seed_defaults",
    "snapshot",
    "snapshot_for",
    "update_feed",
]
