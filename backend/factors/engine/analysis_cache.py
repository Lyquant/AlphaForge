"""Persistence for computed analysis reports.

Analysis is expensive (panel load + evaluation + six decay horizons), so every
computed report is stored in `factor_analysis_cache` and served from there on
the next request. The cache key is (factor, market, universe, interval, forward
period, window); the stored expression/processor hashes invalidate the row when
the factor definition changes.
"""

from __future__ import annotations

import hashlib
import logging
import os
from datetime import UTC, date, datetime
from typing import cast

from backend.core.db import execute, execute_one
from backend.factors.engine.serialization import sanitize
from backend.factors.services import _infer_category

logger = logging.getLogger(__name__)

DB_CACHE_TTL_SECONDS = int(os.getenv("ANALYSIS_DB_CACHE_TTL", "86400"))


def hash_parts(*parts: str) -> str:
    digest = hashlib.sha256()
    for part in parts:
        digest.update(part.encode("utf-8"))
        digest.update(b"\x00")
    return digest.hexdigest()[:32]


def resolve_window(
    market: str,
    interval: str = "1d",
    start: date | None = None,
    end: date | None = None,
    years: int | None = None,
) -> tuple[date, date]:
    """Resolve a requested window to concrete dates (default: last `years`)."""
    from backend.markets import bars

    if years is None:
        years = int(os.getenv("COMPUTE_LOOKBACK_YEARS", "2"))
    if end is None:
        end = bars.latest_bar_date(market, interval)
    if start is None:
        try:
            start = end.replace(year=end.year - years)
        except ValueError:
            start = end.replace(year=end.year - years, day=28)
    if start > end:
        raise ValueError("start_date must not be after end_date")
    return start, end


def get_report(
    factor_name: str,
    market: str,
    universe: str,
    interval: str,
    forward_period: int,
    start: date,
    end: date,
    expression_hash: str,
    processors_hash: str,
) -> dict | None:
    """Return a cached report, or None when missing/stale/definition changed."""
    row = execute_one(
        "SELECT payload, expression_hash, processors_hash, computed_at "
        "FROM factor_analysis_cache "
        "WHERE factor_name=%s AND market=%s AND universe=%s AND interval=%s "
        "AND forward_period=%s AND window_start=%s AND window_end=%s",
        (factor_name, market, universe, interval, int(forward_period), start, end),
    )
    if not row:
        return None
    if row["expression_hash"] != expression_hash or row["processors_hash"] != processors_hash:
        return None
    computed_at = row["computed_at"]
    if computed_at is not None:
        if computed_at.tzinfo is None:
            computed_at = computed_at.replace(tzinfo=UTC)
        if (datetime.now(UTC) - computed_at).total_seconds() > DB_CACHE_TTL_SECONDS:
            return None
    payload = row["payload"]
    return cast(dict, payload) if isinstance(payload, dict) else None


def store_report(
    factor_name: str,
    market: str,
    universe: str,
    interval: str,
    forward_period: int,
    start: date,
    end: date,
    expression_hash: str,
    processors_hash: str,
    payload: dict,
) -> None:
    try:
        execute(
            "INSERT INTO factor_analysis_cache "
            "(factor_name, market, universe, interval, forward_period, window_start, window_end, "
            " expression_hash, processors_hash, payload, computed_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW()) "
            "ON CONFLICT ("
            "factor_name, market, universe, interval, forward_period, window_start, window_end"
            ") DO UPDATE SET expression_hash=EXCLUDED.expression_hash, "
            "processors_hash=EXCLUDED.processors_hash, payload=EXCLUDED.payload, "
            "computed_at=EXCLUDED.computed_at",
            (
                factor_name,
                market,
                universe,
                interval,
                int(forward_period),
                start,
                end,
                expression_hash,
                processors_hash,
                payload,
            ),
        )
    except Exception:  # pragma: no cover - caching must never break a request
        logger.debug("could not persist analysis cache", exc_info=True)


def invalidate_factor(factor_name: str) -> None:
    try:
        execute("DELETE FROM factor_analysis_cache WHERE factor_name=%s", (factor_name,))
    except Exception:  # pragma: no cover
        logger.debug("could not invalidate analysis cache", exc_info=True)


def build_payload(
    factor_name: str,
    market: str,
    universe: str,
    forward_period: int,
    row: dict,
    expression: str,
    report_payload: dict,
    symbol_count: int,
    interval: str = "1d",
) -> dict:
    """Wrap the raw report with factor metadata for the API/UI."""
    return cast(dict, sanitize(
        {
            **report_payload,
            "id": f"FAC-{factor_name}",
            "factor_name": factor_name,
            "market": market,
            "universe": universe,
            "interval": interval,
            "category": row.get("category") or _infer_category(factor_name),
            "description": row.get("description") or "",
            "formula": expression,
            "factor_type": row.get("factor_type") or "time_series",
            "forward_period": forward_period,
            "symbol_count": symbol_count,
            "date_count": report_payload["stats"]["total_dates"],
            "peer_correlation": [],
            "precision": [],
            "signal_stability": {},
            "computed_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
    ))


__all__ = [
    "DB_CACHE_TTL_SECONDS",
    "build_payload",
    "get_report",
    "hash_parts",
    "invalidate_factor",
    "resolve_window",
    "store_report",
]
