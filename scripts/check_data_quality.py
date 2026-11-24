"""Cross-asset bar quality audit.

Checks the invariants every writer and the backtest rely on:

- positive OHLC and high/low bounds
- non-negative volume/amount, positive factor
- daily bars stamped at 00:00 UTC
- adjusted close = raw close × factor
- pre_close = previous raw close × current factor
- amount/volume equals the stored VWAP when VWAP exists
- A-share no-trade placeholder rows (all prices NULL)

Exit code 1 when any market has a violation.
"""

from __future__ import annotations

import sys

from backend.core.db import init_pool, is_available, query
from backend.core.market_db import market_query


def _report(name: str, row: dict) -> list[str]:
    issues = [f"{name}.{key}={value}" for key, value in row.items() if key not in ("rows", "market") and value]
    print(f"{name:<9} rows={row.get('rows', 0):>9}  " + ("OK" if not issues else ", ".join(issues)))
    return issues


def audit_market_bars() -> list[str]:
    rows = query(
        """
        WITH x AS (
            SELECT i.market, b.interval, b.ts, b.open, b.high, b.low, b.close,
                   b.raw_close, b.pre_close, b.factor, b.volume, b.amount, b.vwap,
                   lag(b.raw_close) OVER (
                     PARTITION BY b.instrument_id, b.interval ORDER BY b.ts
                   ) AS prev_raw
            FROM market_bars b JOIN market_instruments i USING (instrument_id)
            WHERE b.interval = '1d'
        )
        SELECT market,
               count(*) AS rows,
               count(*) FILTER (WHERE close IS NULL OR close <= 0) AS bad_close,
               count(*) FILTER (WHERE high < low) AS bad_high_low,
               count(*) FILTER (WHERE high < GREATEST(open, close) - 1e-6
                                  OR low > LEAST(open, close) + 1e-6) AS bad_ohlc,
               count(*) FILTER (WHERE volume < 0 OR amount < 0) AS bad_volume,
               count(*) FILTER (WHERE factor IS NULL OR factor <= 0) AS bad_factor,
               count(*) FILTER (WHERE (ts AT TIME ZONE 'UTC')::time <> '00:00:00') AS non_midnight,
               count(*) FILTER (WHERE raw_close IS NOT NULL
                                  AND abs(close / raw_close - factor) > 0.001) AS bad_adjustment,
               count(*) FILTER (WHERE prev_raw IS NOT NULL AND pre_close IS NOT NULL
                                  AND abs(pre_close - prev_raw * factor)
                                      > 0.0001 * abs(prev_raw * factor)) AS bad_pre_close,
               count(*) FILTER (WHERE volume > 0 AND amount > 0 AND vwap IS NOT NULL
                                  AND abs(amount / (volume * vwap) - 1) > 0.05) AS bad_vwap
        FROM x GROUP BY market ORDER BY market
        """
    )
    return [issue for row in rows for issue in _report(row["market"], row)]


def audit_daily_bar() -> list[str]:
    rows = market_query(
        """
        WITH x AS (
            SELECT ts_code, trade_date, open, high, low, close, pre_close, volume, amount, factor, raw_pre_close
            FROM public.daily_bar
        )
        SELECT 'cn_a' AS market,
               count(*) AS rows,
               count(*) FILTER (WHERE close IS NULL) AS empty_rows,
               count(*) FILTER (WHERE close IS NOT NULL AND close <= 0) AS bad_close,
               count(*) FILTER (WHERE high < low) AS bad_high_low,
               count(*) FILTER (WHERE high < GREATEST(open, close) - 1e-6
                                  OR low > LEAST(open, close) + 1e-6) AS bad_ohlc,
               count(*) FILTER (WHERE volume < 0 OR amount < 0) AS bad_volume,
               count(*) FILTER (WHERE factor IS NULL OR factor <= 0) AS bad_factor,
               count(*) FILTER (WHERE raw_pre_close IS NOT NULL AND pre_close IS NOT NULL
                                  AND abs(pre_close - raw_pre_close * factor)
                                      > 0.0001 * abs(raw_pre_close * factor)) AS bad_pre_close
        FROM x
        """
    )
    issues: list[str] = []
    for row in rows:
        # Empty placeholders are historical suspended rows; at read time they
        # are dropped, but keep them visible in the report.
        issues.extend(_report("cn_a", row))
    return issues


def main() -> int:
    init_pool()
    if not is_available():
        print("database unavailable", file=sys.stderr)
        return 2
    issues = []
    issues.extend(audit_market_bars())
    try:
        issues.extend(audit_daily_bar())
    except Exception as exc:  # noqa: BLE001 - market DB is optional
        print(f"cn_a      skipped ({exc})")
    print("\nRESULT:", "OK" if not issues else f"{len(issues)} issue(s)")
    return 0 if not issues else 1


if __name__ == "__main__":
    sys.exit(main())
