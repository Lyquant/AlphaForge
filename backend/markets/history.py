"""Configurable historical bar sources used by backtests.

Realtime quotes (``quote_feeds``) and backtest history are deliberately
separate: a vendor can be good at one and unavailable for the other, and a
backtest must stay reproducible when a quote feed is disabled.

Each feed names a market, a provider, an interval and an optional symbol list.
A-share history is delegated to the Data module's dataset sync; US/FX/futures
use Eastmoney and crypto uses Binance. Syncs run as jobs in ``compute_jobs``.
"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from bisect import bisect_right
from datetime import date, timedelta
from typing import cast

import pandas as pd

from backend.core import jobs, worker
from backend.core.db import execute, execute_one, query
from backend.core.market_db import market_query
from backend.markets import bars, instruments, spec, store, universes
from backend.markets.providers import binance, eastmoney, exness, gate, registry

logger = logging.getLogger(__name__)

JOB_TYPE = "market_sync"
MAX_SYMBOLS = 500

MARKET_PROVIDERS = registry.history_markets()

# Intraday history is fetched on demand; a multi-year window would be tens of
# thousands of provider pages for a chart that only shows a few thousand bars.
INTRADAY_LOOKBACK_DAYS = {
    "1m": 1,
    "5m": 7,
    "15m": 14,
    "30m": 30,
    "1H": 90,
    "4H": 365,
}


def _default_lookback_days(interval: str) -> int:
    if interval == "1w":
        return 3 * 365
    return INTRADAY_LOOKBACK_DAYS.get(interval, 365)


DEFAULT_FEEDS = {
    "cn_a": ("baostock", "A-share daily (Data module)"),
    "us": ("eastmoney", "US daily (Eastmoney)"),
    "hk": ("eastmoney", "HK daily (Eastmoney)"),
    "forex": ("eastmoney", "FX daily (Eastmoney)"),
    "futures": ("eastmoney", "Futures daily (Eastmoney)"),
    "crypto": ("binance", "Crypto daily (Binance)"),
}


class HistoryError(ValueError):
    """Invalid history feed configuration or a failed sync request."""


def _row(row: dict | None) -> dict | None:
    if not row:
        return None
    result = dict(row)
    for key in ("created_at", "updated_at", "last_sync_at"):
        if result.get(key) is not None:
            result[key] = str(result[key])
    result["enabled"] = bool(result.get("enabled"))
    return result


def list_feeds(market: str = "") -> list[dict]:
    if market:
        rows = query("SELECT * FROM history_feeds WHERE market=%s ORDER BY created_at", (market,))
    else:
        rows = query("SELECT * FROM history_feeds ORDER BY market, created_at")
    return [cast(dict, _row(row)) for row in rows]


def get_feed(feed_id: str) -> dict | None:
    return _row(execute_one("SELECT * FROM history_feeds WHERE feed_id=%s", (feed_id,)))


def _validate(market: str, provider: str, interval: str, limit: int, lookback: int) -> None:
    try:
        spec.get_market(market)
    except Exception as exc:
        raise HistoryError(str(exc)) from exc
    allowed = MARKET_PROVIDERS.get(spec.get_market(market).key)
    if not allowed:
        raise HistoryError(f"no historical provider for market '{market}'")
    if provider not in allowed:
        raise HistoryError(f"provider for {market} must be one of {list(allowed)}")
    try:
        spec.check_interval(spec.get_market(market).key, interval)
    except spec.MarketError as exc:
        raise HistoryError(str(exc)) from exc
    if interval != "1d" and spec.get_market(market).key == "cn_a":
        raise HistoryError(
            "A-share daily bars come from the Data module; intraday bars are fetched "
            "on demand per symbol, not by a scheduled feed"
        )
    if not 1 <= int(limit) <= MAX_SYMBOLS:
        raise HistoryError(f"symbol_limit must be between 1 and {MAX_SYMBOLS}")
    if not 1 <= int(lookback) <= 3650:
        raise HistoryError("lookback_days must be between 1 and 3650")


def create_feed(
    name: str,
    market: str,
    *,
    provider: str,
    interval: str = "1d",
    symbols: str = "",
    symbol_limit: int = 50,
    lookback_days: int = 1095,
    enabled: bool = True,
) -> dict:
    name = (name or "").strip()
    if not name:
        raise HistoryError("a history feed needs a name")
    _validate(market, provider, interval, symbol_limit, lookback_days)
    market_key = spec.get_market(market).key
    symbols = "" if market_key == "cn_a" else symbols.strip()
    feed_id = f"hf-{uuid.uuid4().hex[:10]}"
    execute(
        "INSERT INTO history_feeds "
        "(feed_id, name, market, provider, interval, symbols, symbol_limit, "
        " lookback_days, enabled) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            feed_id,
            name,
            market_key,
            provider,
            interval,
            symbols,
            int(symbol_limit),
            int(lookback_days),
            bool(enabled),
        ),
    )
    return get_feed(feed_id) or {}


def update_feed(feed_id: str, **fields) -> dict:
    current = get_feed(feed_id)
    if not current:
        raise HistoryError(f"unknown history feed '{feed_id}'")
    allowed = {
        "name",
        "market",
        "provider",
        "interval",
        "symbols",
        "symbol_limit",
        "lookback_days",
        "enabled",
    }
    updates = {key: value for key, value in fields.items() if key in allowed}
    if not updates:
        return current
    merged = {**current, **updates}
    _validate(
        str(merged["market"]),
        str(merged["provider"]),
        str(merged["interval"]),
        int(merged["symbol_limit"]),
        int(merged["lookback_days"]),
    )
    if str(merged["market"]) == "cn_a":
        updates["symbols"] = ""
    assignments = ", ".join(f"{key}=%s" for key in updates)
    execute(
        f"UPDATE history_feeds SET {assignments}, updated_at=NOW() WHERE feed_id=%s",
        (*updates.values(), feed_id),
    )
    return get_feed(feed_id) or {}


def delete_feed(feed_id: str) -> bool:
    return bool(execute("DELETE FROM history_feeds WHERE feed_id=%s", (feed_id,)))


def seed_defaults() -> int:
    if os.getenv("SEED_DEFAULT_HISTORY_FEEDS", "true").strip().lower() in ("0", "false", "no"):
        return 0
    created = 0
    for market, (provider, name) in DEFAULT_FEEDS.items():
        if execute_one("SELECT feed_id FROM history_feeds WHERE market=%s LIMIT 1", (market,)):
            continue
        try:
            create_feed(name, market, provider=provider, enabled=True)
            created += 1
        except HistoryError as exc:
            logger.warning("history feed seed skipped for %s: %s", market, exc)
    return created


def _symbols(feed: dict, start: date, end: date) -> list[str]:
    configured = [
        item.strip() for item in str(feed.get("symbols") or "").split(",") if item.strip()
    ]
    limit = int(feed["symbol_limit"])
    if configured:
        return configured[:limit]
    market = str(feed["market"])
    if market == "cn_a":
        return []

    # "all" only returns symbols that already have bars, so a feed with no
    # explicit symbols would never discover a new contract (gold/silver/oil
    # synced, copper/platinum never entered). Merge the provider's catalogue
    # into the resolved list so the feed can bootstrap and grow.
    resolved: list[str] = []
    try:
        resolved = [str(symbol) for symbol in universes.resolve(market, "all", "1d", start, end)]
    except Exception:
        resolved = []
    if len(resolved) >= limit:
        return resolved[:limit]

    provider = str(feed["provider"])
    try:
        if provider == "exness":
            rows = exness.list_instruments(limit=limit)
        elif provider == "binance":
            rows = binance.list_instruments(limit=limit)
        else:
            rows = eastmoney.list_instruments(market, limit=limit)
        instruments.upsert_instruments(rows)
        seen = set(resolved)
        for row in rows:
            symbol = str(row["symbol"])
            if symbol not in seen:
                resolved.append(symbol)
                seen.add(symbol)
    except Exception:
        # The catalogue endpoint can be unavailable; the stored list still works.
        pass
    return resolved[:limit]


def _ensure_instrument(feed: dict, symbol: str) -> dict:
    market = str(feed["market"])
    record = instruments.get_instrument(market, symbol)
    if record:
        return record
    provider = str(feed["provider"])
    market_spec = spec.get_market(market)
    if provider == "exness":
        row = {
            "market": market,
            "symbol": symbol,
            "name": symbol,
            "exchange_id": "EXNESS",
            "currency": market_spec.currency,
            "market_type": "spot",
            "source": "exness",
            "meta": {"exness_instrument": symbol},
        }
    elif provider == "binance":
        row = {
            "market": market,
            "symbol": symbol,
            "name": symbol.split("/")[0],
            "exchange_id": "BINANCE",
            "currency": market_spec.currency,
            "market_type": "spot",
            "source": "binance",
            "meta": {"binance_symbol": binance.exchange_symbol(symbol)},
        }
    else:
        secid = eastmoney.secid_for(market, symbol)
        row = {
            "market": market,
            "symbol": symbol,
            "name": symbol,
            "exchange_id": "",
            "currency": market_spec.currency,
            "source": "eastmoney",
            "meta": {"eastmoney_secid": secid},
        }
    instruments.upsert_instruments([row])
    return instruments.get_instrument(market, symbol) or row


def _daily_factors(market: str, symbol: str, start: date, end: date) -> dict[date, float]:
    """Adjustment factor per trade date from the daily store of the same market."""
    key = spec.get_market(market).key
    if key == "cn_a":
        rows = market_query(
            "SELECT trade_date, factor FROM public.daily_bar "
            "WHERE ts_code=%s AND factor IS NOT NULL AND factor > 0 "
            "AND trade_date BETWEEN %s AND %s ORDER BY trade_date",
            (symbol, start, end),
        )
    else:
        rows = query(
            "SELECT (b.ts AT TIME ZONE 'UTC')::date AS trade_date, b.factor "
            "FROM market_bars b JOIN market_instruments i ON i.instrument_id = b.instrument_id "
            "WHERE i.market=%s AND i.symbol=%s AND b.interval='1d' AND b.factor > 0 "
            "AND b.ts >= %s::date AND b.ts < (%s::date + 1) ORDER BY b.ts",
            (key, symbol, start, end),
        )
    return {
        row["trade_date"]: float(row["factor"])
        for row in rows
        if row.get("trade_date") and row.get("factor")
    }


def _fetch_eastmoney_intraday(
    market: str,
    symbol: str,
    secid: str,
    interval: str,
    start: date,
    end: date,
):
    """Raw intraday bars adjusted with the daily factor chain of that market."""
    raw = eastmoney.fetch_intraday(secid, start, end, interval, market)
    if raw.empty:
        raise eastmoney.ProviderError(f"eastmoney returned no {interval} bars for {symbol}")
    factors = _daily_factors(
        market, symbol, raw["trade_date"].min() - timedelta(days=10), raw["trade_date"].max()
    )
    days = sorted(factors)

    def factor_for(day: date) -> float:
        if not days:
            return 1.0
        position = bisect_right(days, day) - 1
        return factors[days[position if position >= 0 else 0]]

    factor = raw["trade_date"].map(factor_for)
    frame = pd.DataFrame(index=raw.index)
    frame["factor"] = factor
    for column in ("open", "high", "low", "close"):
        frame[column] = raw[column]
        frame[f"adj_{column}"] = raw[column] * factor
    frame["adjusted_close"] = raw["close"] * factor
    frame["volume"] = raw["volume"]
    frame["amount"] = raw["amount"] * factor
    frame["pre_close"] = frame["adjusted_close"].shift(1)
    frame["pct_chg"] = (frame["adjusted_close"] / frame["pre_close"] - 1.0) * 100.0
    return frame


def _fetch_frame(feed: dict, symbol: str, start: date, end: date):
    _ensure_instrument(feed, symbol)
    market = str(feed["market"])
    provider = str(feed["provider"])
    if provider == "exness":
        return exness.fetch_daily(symbol, start, end, interval=str(feed["interval"]))
    if provider == "binance":
        return binance.fetch_daily(symbol, start, end, interval=str(feed["interval"]))
    if provider == "gate":
        return gate.fetch_daily(symbol, start, end, interval=str(feed["interval"]))
    record = instruments.get_instrument(market, symbol) or {}
    secid = eastmoney.secid_for(
        market,
        symbol,
        exchange_id=str(record.get("exchange_id") or ""),
        meta=record.get("meta") or {},
    )
    if str(feed.get("interval") or "1d") != "1d":
        return _fetch_eastmoney_intraday(market, symbol, secid, str(feed["interval"]), start, end)
    return eastmoney.fetch_daily(secid, start, end)


def enqueue(feed_id: str, *, start: date | None = None, end: date | None = None) -> dict:
    feed = get_feed(feed_id)
    if not feed:
        raise HistoryError(f"unknown history feed '{feed_id}'")
    if not feed["enabled"]:
        raise HistoryError("this history feed is disabled")
    market = str(feed["market"])
    provider = str(feed["provider"])
    end = end or date.today()
    start = start or (end - timedelta(days=int(feed["lookback_days"])))

    if market == "cn_a":
        from backend.datafeed import sync as datafeed_sync

        datasets = ["daily", "adj_factor"]
        result = datafeed_sync.enqueue_sync(
            datasets, [provider], mode="incremental", start=start.isoformat(), end=end.isoformat()
        )
        job_id = str(result.get("id") or result.get("job_id") or "")
        if job_id:
            threading.Thread(target=_watch_job, args=(feed_id, job_id), daemon=True).start()
        return {**result, "history_feed_id": feed_id, "market": market}

    symbols = _symbols(feed, start, end)
    if not symbols:
        raise HistoryError("no symbols: set a symbol list or seed the market's instruments")
    job_id = jobs.new_job_id("cj-market")
    jobs.enqueue_job(
        job_id,
        JOB_TYPE,
        factor_name=feed_id,
        market=market,
        total=len(symbols),
        start_date=start,
        end_date=end,
        params={
            "feed_id": feed_id,
            "provider": provider,
            "symbols": symbols,
            "interval": str(feed["interval"]),
        },
        priority=200,
    )
    worker.submit(job_id)
    return {"status": "started", "job_id": job_id, "history_feed_id": feed_id, "market": market}


def enqueue_symbols(
    market: str,
    symbols: list[str],
    start: date | None = None,
    end: date | None = None,
    interval: str = "1d",
) -> dict:
    """Queue a history fetch for specific instruments (on-demand chart data)."""
    market_spec = spec.get_market(market)
    key = market_spec.key
    interval = spec.check_interval(key, interval)
    if key == "cn_a" and interval == "1d":
        raise HistoryError("A-share daily history is maintained by the Data module")
    clean = [spec.normalize_symbol(key, symbol) for symbol in symbols if str(symbol).strip()]
    if not clean:
        raise HistoryError("no symbols")
    end = end or date.today()
    start = start or (end - timedelta(days=_default_lookback_days(interval)))
    feed_rows = query(
        "SELECT * FROM history_feeds WHERE market=%s AND enabled ORDER BY created_at LIMIT 1",
        (key,),
    )
    feed = dict(feed_rows[0]) if feed_rows else {}
    feed_id = str(feed.get("feed_id") or "")
    provider = str(
        feed.get("provider") or (market_spec.providers[0] if market_spec.providers else "")
    )
    if key == "cn_a":
        provider = "eastmoney"
    if not provider:
        raise HistoryError(f"no history provider for market '{key}'")
    job_id = jobs.new_job_id("cj-market-symbol")
    dedupe = f"market_symbol_sync:{key}:{interval}:{','.join(sorted(clean))[:80]}"
    try:
        jobs.enqueue_job(
            job_id,
            JOB_TYPE,
            market=key,
            total=len(clean),
            start_date=start,
            end_date=end,
            params={
                "feed_id": feed_id,
                "market": key,
                "provider": provider,
                "symbols": clean,
                "interval": interval,
            },
            priority=60,
            dedupe_key=dedupe,
        )
    except jobs.JobConflict as exc:
        return {
            "status": "already_running",
            "job_id": exc.job_id,
            "market": key,
            "symbols": clean,
        }
    worker.submit(job_id)
    return {"status": "started", "job_id": job_id, "market": key, "symbols": clean}


def _watch_job(feed_id: str, job_id: str) -> None:
    """Reflect a delegated Data-module sync back onto the history feed."""
    while True:
        job = jobs.job_row(job_id)
        if not job:
            return
        status = str(job.get("status") or "")
        if status in ("completed", "failed", "cancelled"):
            error = "" if status == "completed" else str(job.get("error") or status)
            execute(
                "UPDATE history_feeds SET status=%s, last_error=%s, last_sync_at=NOW(), "
                "updated_at=NOW() WHERE feed_id=%s",
                ("active" if status == "completed" else "error", error, feed_id),
            )
            return
        time.sleep(2.0)


def _run_job(job_id: str, feed_id: str, symbols: list[str], start: date, end: date) -> None:
    """Legacy inline entry point; delegates to the shared worker."""
    worker.execute_job(job_id)


def run_claimed(job: dict, ctx: jobs.JobContext) -> None:
    params = job.get("params") or {}
    feed_id = str(params.get("feed_id") or job.get("factor_name") or "")
    symbols = [str(symbol) for symbol in (params.get("symbols") or [])]
    start = job.get("start_date") or date.today()
    end = job.get("end_date") or date.today()
    feed = get_feed(feed_id) if feed_id else None
    if not feed:
        market = str(params.get("market") or "")
        provider = str(params.get("provider") or "")
        if not market or not provider:
            ctx.finish("failed", "feed deleted")
            return
        feed = {
            "feed_id": "",
            "market": market,
            "provider": provider,
            "interval": str(params.get("interval") or "1d"),
            "symbols": "",
        }
    else:
        requested = params.get("interval")
        if requested and str(requested) != str(feed.get("interval") or "1d"):
            feed = {**feed, "interval": str(requested)}
    written = 0
    failed = 0
    error = ""
    try:
        for index, symbol in enumerate(symbols, start=1):
            if not ctx.alive() or ctx.cancel_requested():
                ctx.finish("cancelled", "cancelled by request")
                return
            ctx.update(
                progress=int(index * 100 / max(len(symbols), 1)),
                computed=index,
                current=symbol,
            )
            try:
                frame = _fetch_frame(feed, symbol, start, end)
                rows = [
                    {
                        "market": str(feed["market"]),
                        "symbol": symbol,
                        "interval": str(feed["interval"]),
                        "ts": stamp.to_pydatetime(),
                        "open": bar["adj_open"],
                        "high": bar["adj_high"],
                        "low": bar["adj_low"],
                        "close": bar["adjusted_close"],
                        "pre_close": bar["pre_close"]
                        if bar["pre_close"] == bar["pre_close"]
                        else None,
                        "volume": bar["volume"],
                        "amount": bar["amount"],
                        "pct_chg": bar["pct_chg"] if bar["pct_chg"] == bar["pct_chg"] else None,
                        "raw_open": bar["open"],
                        "raw_close": bar["close"],
                        "factor": bar["factor"],
                    }
                    for stamp, bar in frame.iterrows()
                ]
                written += store.upsert_bars(rows, source=str(feed["provider"]))
                ctx.log(f"{symbol}: {len(rows)} bars")
            except Exception as exc:  # noqa: BLE001 - one symbol must not stop the run
                failed += 1
                error = f"{symbol}: {exc}"
                ctx.log(error, "error")
        if written:
            bars.clear_cache()
        status = "completed" if written else "failed"
        ctx.finish(status, error if status == "failed" else None)
        if feed_id:
            execute(
                "UPDATE history_feeds SET status=%s, last_error=%s, last_sync_at=NOW(), "
                "updated_at=NOW() WHERE feed_id=%s",
                ("active" if written else "error", error if not written else "", feed_id),
            )
    except Exception as exc:  # noqa: BLE001 - report job failure
        ctx.finish("failed", str(exc))
        if feed_id:
            execute(
                "UPDATE history_feeds SET status='error', last_error=%s, updated_at=NOW() "
                "WHERE feed_id=%s",
                (str(exc), feed_id),
            )


def job_status(job_id: str) -> dict | None:
    job = jobs.job_row(job_id)
    if not job:
        return None
    return {
        **job,
        "logs": jobs.job_logs(job_id, limit=20),
    }


__all__ = [
    "DEFAULT_FEEDS",
    "HistoryError",
    "MARKET_PROVIDERS",
    "create_feed",
    "delete_feed",
    "enqueue",
    "get_feed",
    "job_status",
    "list_feeds",
    "run_claimed",
    "seed_defaults",
    "update_feed",
]
