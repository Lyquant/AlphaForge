"""Research data-health report for one market/universe window.

The ingestion modules answer "did the sync run?". This answers the researcher's
question: is the panel I am about to study complete enough to trust?
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from backend.markets import bars, spec, universes


def report(
    market: str,
    universe: str = "all",
    interval: str = "1d",
    days: int = 60,
) -> dict:
    key = spec.get_market(market).key
    interval = spec.check_interval(key, interval)
    latest = bars.latest_bar_date(key, interval)
    if latest is None:
        return {
            "market": key,
            "universe": universe,
            "interval": interval,
            "start": None,
            "end": None,
            "symbols": 0,
            "trading_days": 0,
            "rows": [],
            "summary": {},
        }
    end = latest if isinstance(latest, date) else date.fromisoformat(str(latest))
    start = end - timedelta(days=max(10, int(days)))
    symbols = universes.resolve(key, universe, interval, start, end)
    if not symbols:
        return {
            "market": key,
            "universe": universe,
            "interval": interval,
            "start": str(start),
            "end": str(end),
            "symbols": 0,
            "trading_days": 0,
            "rows": [],
            "summary": {},
        }

    available = set(spec.available_fields(key))
    wanted = [field for field in ("close", "volume", "amount", "factor") if field in available]
    index, panels = bars.wide_panel(key, symbols, interval, start, end, tuple(wanted))
    # wide_panel keeps the requested universe columns even when a symbol has no rows.
    close = panels.get("close")
    if close is None:
        raise RuntimeError("close panel missing")
    close = close.reindex(index=index, columns=symbols)
    volume = panels.get("volume")
    volume = volume.reindex(index=index, columns=symbols) if volume is not None else None
    factor = panels.get("factor")
    factor = factor.reindex(index=index, columns=symbols) if factor is not None else None

    trading_days = len(index)
    present_by_day = close.notna().sum(axis=1)
    median_present = float(present_by_day.median()) if trading_days else 0.0
    underfilled = [
        {
            "date": str(stamp.date()),
            "symbols": int(present_by_day.loc[stamp]),
            "median": median_present,
            "missing": max(0, int(round(median_present - float(present_by_day.loc[stamp])))),
        }
        for stamp in index
        if median_present and float(present_by_day.loc[stamp]) < median_present * 0.98
    ]
    rows: list[dict[str, Any]] = []
    for symbol in symbols:
        series = close[symbol]
        present = int(series.notna().sum())
        last = series.last_valid_index()
        missing = max(0, trading_days - present)
        zero_volume = 0
        if volume is not None:
            values = volume[symbol]
            zero_volume = int((values.notna() & (values == 0)).sum())
        bad_factor = 0
        if factor is not None:
            values = factor[symbol].dropna()
            bad_factor = int((values <= 0).sum())
        rows.append(
            {
                "symbol": symbol,
                "bars": present,
                "missing": missing,
                "last_date": str(last.date()) if last is not None else None,
                "zero_volume_days": zero_volume,
                "bad_factor_days": bad_factor,
                "coverage": present / trading_days if trading_days else 0.0,
            }
        )

    stale = [row for row in rows if row["last_date"] != str(end)]
    covered = [row for row in rows if row["coverage"] >= 0.8]
    zero_volume = sum(row["zero_volume_days"] for row in rows)
    bad_factor = sum(row["bad_factor_days"] for row in rows)
    rows.sort(key=lambda row: (row["coverage"], row["missing"]))
    return {
        "market": key,
        "universe": universe,
        "interval": interval,
        "start": str(index[0].date()) if trading_days else str(start),
        "end": str(index[-1].date()) if trading_days else str(end),
        "symbols": len(symbols),
        "trading_days": trading_days,
        "rows": rows[:50],
        "summary": {
            "covered_symbols": len(covered),
            "coverage_ratio": len(covered) / len(symbols) if symbols else 0.0,
            "stale_symbols": len(stale),
            "zero_volume_days": zero_volume,
            "bad_factor_days": bad_factor,
            "underfilled_days": underfilled,
            "first_date": str(index[0].date()) if trading_days else None,
            "last_date": str(index[-1].date()) if trading_days else None,
        },
    }
