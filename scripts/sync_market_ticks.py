"""Import tick prints for one instrument, month by month.

Usage:
    PYTHONPATH=. .venv/bin/python scripts/sync_market_ticks.py \
        --symbol XAUUSD --start 2026-01 --end 2026-11
    PYTHONPATH=. .venv/bin/python scripts/sync_market_ticks.py --symbol XAUUSD --status

Months already in ``tick_imports`` are skipped unless ``--force`` re-imports
them (the month's rows are replaced, not duplicated).
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date

from backend.core.db import init_pool, init_schema
from backend.markets import spec, ticks


def _months(start: str, end: str) -> list[tuple[int, int]]:
    first = date.fromisoformat(f"{start}-01")
    last = date.fromisoformat(f"{end}-01")
    if first > last:
        raise SystemExit("--start must not be after --end")
    months: list[tuple[int, int]] = []
    year, month = first.year, first.month
    while (year, month) <= (last.year, last.month):
        months.append((year, month))
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return months


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market", default="forex")
    parser.add_argument("--symbol", required=True)
    parser.add_argument("--start", default="", help="first month, YYYY-MM")
    parser.add_argument("--end", default="", help="last month, YYYY-MM")
    parser.add_argument("--force", action="store_true", help="re-import months already stored")
    parser.add_argument("--status", action="store_true", help="print coverage and exit")
    args = parser.parse_args()

    init_pool()
    init_schema()

    market = spec.get_market(args.market)
    symbol = spec.normalize_symbol(market.key, args.symbol)

    if args.status:
        summary = ticks.coverage(market.key, symbol)
        print(f"{symbol}: {summary['rows']} ticks {summary['first_ts']} -> {summary['last_ts']}")
        for month in summary["months"]:
            print(
                f"  {month['period']}: {month['rows']} rows "
                f"{month['first_ts']} -> {month['last_ts']}"
            )
        return 0

    today = date.today()
    start = args.start or f"{today.year}-01"
    end = args.end or f"{today.year}-{today.month:02d}"

    total = 0
    failed: list[tuple[int, int]] = []

    def attempt(months: list[tuple[int, int]]) -> list[tuple[int, int]]:
        nonlocal total
        missed: list[tuple[int, int]] = []
        for year, month in months:
            try:
                result = ticks.import_month(market.key, symbol, year, month, force=args.force)
            except Exception as exc:  # noqa: BLE001 - one month must not stop the rest
                missed.append((year, month))
                print(f"  {year}-{month:02d}: {exc}", file=sys.stderr)
                continue
            if result.get("skipped"):
                print(f"  {year}-{month:02d}: already imported ({result['rows']} rows)")
                continue
            total += int(result["rows"])
            print(
                f"  {year}-{month:02d}: {result['rows']} ticks "
                f"{result['first_ts']} -> {result['last_ts']}"
            )
        return missed

    failed = attempt(_months(start, end))
    if failed:
        # The archive host throttles bursts and occasionally fails DNS; a month
        # that failed once usually succeeds on a second pass.
        print(f"retrying {len(failed)} month(s) after a pause", file=sys.stderr)
        time.sleep(30)
        failed = attempt(failed)

    print(f"{symbol}: {total} ticks written, {len(failed)} months failed")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
