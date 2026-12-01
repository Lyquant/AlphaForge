"""Per-day completeness checks for the A-share daily store.

A missing symbol on one trading day is invisible to a date-range check and to
the factor engine (it just sees NaN), but it biases the cross-section. This
module compares each day's symbol count with the trailing median and reports
the days that are materially under-filled.
"""

from __future__ import annotations

import logging

from backend.core.market_db import market_query

logger = logging.getLogger(__name__)

DEFAULT_DAYS = 60
DEFAULT_THRESHOLD = 0.98


def adjusted_gaps(
    days: int = DEFAULT_DAYS, threshold: float = DEFAULT_THRESHOLD
) -> dict:
    """Under-filled days in ``public.daily_bar`` (the research store)."""
    try:
        rows = market_query(
            """
            WITH d AS (
                SELECT trade_date, count(*) AS n
                  FROM public.daily_bar
                 WHERE trade_date >= current_date - %s
                 GROUP BY trade_date
            ), med AS (
                SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY n) AS median FROM d
            )
            SELECT d.trade_date, d.n, med.median,
                   d.n::double precision / NULLIF(med.median, 0) AS ratio
              FROM d, med
             WHERE d.n < med.median * %s
             ORDER BY d.trade_date DESC
            """,
            (int(days), float(threshold)),
        )
    except Exception as exc:  # noqa: BLE001 - market DB is optional
        logger.debug("daily completeness unavailable: %s", exc)
        return {"available": False, "days": int(days), "threshold": threshold, "gaps": []}
    gaps = [
        {
            "trade_date": str(row["trade_date"]),
            "symbols": int(row["n"]),
            "median": float(row["median"] or 0),
            "missing": max(0, int(round(float(row["median"] or 0) - int(row["n"])))),
            "ratio": round(float(row["ratio"] or 0), 4),
        }
        for row in rows
    ]
    return {
        "available": True,
        "days": int(days),
        "threshold": threshold,
        "gaps": gaps,
        "gap_count": len(gaps),
    }


def report(days: int = DEFAULT_DAYS) -> dict:
    return {"daily": adjusted_gaps(days=days)}


__all__ = ["DEFAULT_DAYS", "DEFAULT_THRESHOLD", "adjusted_gaps", "report"]
