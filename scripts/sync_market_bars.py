"""Sync bars for a non-A-share market into `market_bars`.

Usage:
    PYTHONPATH=. .venv/bin/python scripts/sync_market_bars.py \
        --market us --symbols AAPL,MSFT,NVDA --start 2024-01-01
    PYTHONPATH=. .venv/bin/python scripts/sync_market_bars.py \
        --market us --symbols AAPL --interval 1H --start 2026-01-01
    PYTHONPATH=. .venv/bin/python scripts/sync_market_bars.py \
        --market us --list --limit 500          # seed the instrument list only
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timedelta

from backend.core.db import init_pool, init_schema
from backend.markets import history as market_history
from backend.markets import instruments, spec, store, universes
from backend.markets.providers import binance, eastmoney, exness


def _parse_date(value: str | None, fallback: date) -> date:
    return date.fromisoformat(value) if value else fallback


def _pick_provider(market_key: str, requested: str) -> str:
    if requested:
        return requested
    if market_key == "crypto":
        return "binance"
    if market_key == "forex" and exness.available():
        return "exness"
    return "eastmoney"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market", required=True, help="us | forex | futures | crypto")
    parser.add_argument("--symbols", default="", help="comma-separated symbols")
    parser.add_argument("--universe", default="", help="sync a named universe instead")
    parser.add_argument("--interval", default="1d")
    parser.add_argument("--start", default="")
    parser.add_argument("--end", default="")
    parser.add_argument("--list", action="store_true", help="seed instruments only")
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--provider", default="", help="exness | eastmoney | binance")
    args = parser.parse_args()

    market = spec.get_market(args.market)
    if market.key == "cn_a" and args.interval == "1d":
        print("cn_a daily bars sync through the Data module, not this script", file=sys.stderr)
        return 2
    provider = _pick_provider(market.key, args.provider)
    if market.key == "cn_a":
        # A-share intraday comes from Eastmoney klines; daily has no feed here.
        provider = "eastmoney"
    elif provider not in market.providers:
        print(
            f"provider '{provider}' is not registered for {market.key} "
            f"(options: {list(market.providers)})",
            file=sys.stderr,
        )
        return 2

    if args.list and market.key == "cn_a":
        print("cn_a instruments come from the Data module; pass --symbols", file=sys.stderr)
        return 2

    init_pool()
    init_schema()

    if args.list:
        if provider == "binance":
            rows = binance.list_instruments(limit=args.limit)
        elif provider == "exness":
            rows = exness.list_instruments(limit=args.limit)
        else:
            rows = eastmoney.list_instruments(market.key, limit=args.limit)
        written = instruments.upsert_instruments(rows)
        print(f"seeded {written} {market.label} instruments")
        return 0

    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    if args.universe:
        end = date.today()
        start = end - timedelta(days=365)
        symbols = universes.resolve(market.key, args.universe, args.interval, start, end)
    if not symbols:
        print("no symbols: pass --symbols or --universe (or --list first)", file=sys.stderr)
        return 2

    end = _parse_date(args.end or None, date.today())
    fallback_days = (
        3 * 365 if args.interval == "1d" else market_history._default_lookback_days(args.interval)
    )
    start = _parse_date(args.start or None, end - timedelta(days=fallback_days))

    written = 0
    failed = 0
    for symbol in symbols:
        record = instruments.get_instrument(market.key, symbol)
        meta = (record or {}).get("meta") or {}
        exchange_id = (record or {}).get("exchange_id") or ""
        secid = ""
        try:
            if provider == "binance":
                pair = binance.exchange_symbol(symbol)
                secid = pair
                frame = binance.fetch_daily(pair, start, end, interval=args.interval)
            elif provider == "exness":
                secid = symbol
                frame = exness.fetch_daily(symbol, start, end, interval=args.interval)
            else:
                secid = eastmoney.secid_for(market.key, symbol, exchange_id, meta)
                if args.interval == "1d":
                    frame = eastmoney.fetch_daily(secid, start, end)
                else:
                    frame = market_history._fetch_eastmoney_intraday(
                        market.key, symbol, secid, args.interval, start, end
                    )
        except (eastmoney.ProviderError, binance.BinanceError, exness.ExnessError) as exc:
            failed += 1
            print(f"  {symbol}: {exc}", file=sys.stderr)
            continue
        rows = []
        for stamp, bar in frame.iterrows():
            rows.append(
                {
                    "market": market.key,
                    "symbol": symbol,
                    "interval": args.interval,
                    "ts": stamp.to_pydatetime(),
                    "open": bar["adj_open"],
                    "high": bar["adj_high"],
                    "low": bar["adj_low"],
                    "close": bar["adjusted_close"],
                    "pre_close": bar["pre_close"],
                    "volume": bar["volume"],
                    "amount": bar["amount"],
                    "pct_chg": bar["pct_chg"],
                    "raw_open": bar["open"],
                    "raw_close": bar["close"],
                    "factor": bar["factor"],
                }
            )
        if not record:
            instruments.upsert_instruments(
                [
                    {
                        "market": market.key,
                        "symbol": symbol,
                        "exchange_id": exchange_id,
                        "currency": market.currency,
                        "source": provider,
                        "meta": (
                            {"binance_symbol": secid}
                            if provider == "binance"
                            else {"exness_instrument": secid}
                            if provider == "exness"
                            else {"eastmoney_secid": secid}
                        ),
                    }
                ]
            )
        written += store.upsert_bars(rows, source=provider)
        print(f"  {symbol}: {len(rows)} bars")

    print(
        f"{datetime.now():%H:%M:%S} {market.label}: {written} rows written, {failed} symbols failed"
    )
    return 0 if written else 1


if __name__ == "__main__":
    raise SystemExit(main())
