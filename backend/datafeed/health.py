"""Data health — coverage of the mirror and adjusted layers plus source status."""

from __future__ import annotations

import logging

from backend.datafeed import catalog, completeness, store
from backend.datafeed.providers.registry import provider_status
from backend.datafeed.sync import dataset_state

logger = logging.getLogger(__name__)


def dataset_report() -> list[dict]:
    """Catalog entries with coverage, sync state and status."""
    reports: list[dict] = []
    coverages = store.mirror_coverage_all([d.table for d in catalog.CATALOG])
    for dataset in catalog.CATALOG:
        coverage = coverages.get(dataset.table)
        state = dataset_state(dataset.name)
        reports.append(
            {
                **dataset.as_dict(),
                "rows": coverage["rows"] if coverage else 0,
                "symbols": (coverage.get("symbols") or 0) if coverage else 0,
                "min_date": coverage["min_date"] if coverage else None,
                "max_date": coverage["max_date"] if coverage else None,
                "state": state,
            }
        )
    return reports


def db_health_check() -> list[dict]:
    """The market database's own SQL assertions, when they are installed."""
    try:
        with store.adjusted_pool().connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT job, ok, detail FROM db_health_check()")
            return [{"job": r[0], "ok": bool(r[1]), "detail": r[2]} for r in cur.fetchall()]
    except Exception as exc:
        logger.debug("db_health_check unavailable: %s", exc)
        return []


def health_report() -> dict:
    """Everything the Data page shows about the state of the data layer."""
    adjusted = store.adjusted_coverage()
    reports = dataset_report()
    ready = [r for r in reports if r["status"] == catalog.READY]
    covered = [r for r in ready if r["rows"] > 0]
    return {
        "adjusted": adjusted,
        "datasets": reports,
        "sources": provider_status(),
        "daily_completeness": completeness.report(),
        "summary": {
            "datasets_total": len(reports),
            "datasets_ready": len(ready),
            "datasets_with_rows": len(covered),
            "adjusted_rows": adjusted["rows"] if adjusted else 0,
            "adjusted_max_date": adjusted["max_date"] if adjusted else None,
        },
    }


__all__ = ["dataset_report", "db_health_check", "health_report"]
