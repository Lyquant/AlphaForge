"""Data module API — catalog, sources, runs and sync triggers."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.auth_tokens import SCOPE_DATA, SCOPE_READ, require_scope
from backend.core import jobs
from backend.datafeed import catalog, health, store
from backend.datafeed.config import get_data_setting
from backend.datafeed.providers.registry import provider_status, resolve_provider_chain
from backend.datafeed.scheduler import SCHEDULER
from backend.markets import history

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/data", tags=["data"])


class SyncRequest(BaseModel):
    datasets: list[str] = Field(default_factory=list)
    source: str = ""
    mode: str = "incremental"
    start_date: str = ""
    end_date: str = ""


class BackfillRequest(BaseModel):
    start_date: str
    end_date: str
    source: str = ""


class HistoryFeedBody(BaseModel):
    name: str
    market: str
    provider: str
    interval: str = "1d"
    symbols: str = ""
    symbol_limit: int = 50
    lookback_days: int = 1095
    enabled: bool = True


class HistoryFeedUpdate(BaseModel):
    name: str | None = None
    market: str | None = None
    provider: str | None = None
    interval: str | None = None
    symbols: str | None = None
    symbol_limit: int | None = None
    lookback_days: int | None = None
    enabled: bool | None = None


class HistorySyncBody(BaseModel):
    start_date: str = ""
    end_date: str = ""


def _history_date(value: str, field: str):
    if not value:
        return None
    from datetime import date

    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"invalid {field} '{value}'") from None


@router.get("/history-feeds", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_history_feeds(market: str = ""):
    return {
        "feeds": history.list_feeds(market),
        "providers": {key: list(value) for key, value in history.MARKET_PROVIDERS.items()},
    }


@router.post("/history-feeds", dependencies=[Depends(require_scope(SCOPE_DATA))])
def create_history_feed(body: HistoryFeedBody):
    try:
        return {"feed": history.create_feed(
            body.name,
            body.market,
            provider=body.provider,
            interval=body.interval,
            symbols=body.symbols,
            symbol_limit=body.symbol_limit,
            lookback_days=body.lookback_days,
            enabled=body.enabled,
        )}
    except history.HistoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.patch("/history-feeds/{feed_id}", dependencies=[Depends(require_scope(SCOPE_DATA))])
def update_history_feed(feed_id: str, body: HistoryFeedUpdate):
    try:
        return {"feed": history.update_feed(feed_id, **body.model_dump(exclude_unset=True))}
    except history.HistoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.delete("/history-feeds/{feed_id}", dependencies=[Depends(require_scope(SCOPE_DATA))])
def delete_history_feed(feed_id: str):
    if not history.delete_feed(feed_id):
        raise HTTPException(status_code=404, detail=f"unknown history feed '{feed_id}'")
    return {"status": "deleted", "feed_id": feed_id}


@router.post("/history-feeds/{feed_id}/sync", dependencies=[Depends(require_scope(SCOPE_DATA))])
def sync_history_feed(feed_id: str, body: HistorySyncBody | None = None):
    start = _history_date(body.start_date if body else "", "start_date")
    end = _history_date(body.end_date if body else "", "end_date")
    try:
        return history.enqueue(feed_id, start=start, end=end)
    except history.HistoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except jobs.JobConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.get("/history-jobs/{job_id}", dependencies=[Depends(require_scope(SCOPE_READ))])
def history_job(job_id: str):
    row = history.job_status(job_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown job '{job_id}'")
    return row


@router.get("/datasets", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_datasets():
    """The catalog with coverage and sync state per dataset."""
    return {"datasets": health.dataset_report(), "total": len(catalog.CATALOG)}


@router.get("/sources", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_sources():
    """Status of every registered upstream source, across both planes."""
    from backend.markets.providers import bar

    return {
        "sources": provider_status(),
        "chain": resolve_provider_chain(),
        "planes": {
            "dataset": provider_status(),
            "bars": bar.provider_status(),
        },
        "market_providers": bar.provider_status(),
    }


@router.get("/runs", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_runs(limit: int = 50, dataset: str = ""):
    """Per-dataset run history."""
    from backend.datafeed.sync import run_history

    return {"runs": run_history(limit=limit, dataset=dataset)}


@router.get("/jobs", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_jobs(limit: int = 50, job_type: str = ""):
    """Data-module jobs: dataset syncs plus delegated market history syncs."""
    kinds = [job_type] if job_type else ["sync", history.JOB_TYPE]
    rows = []
    for kind in kinds:
        rows.extend(jobs.job_rows(limit=limit, job_type=kind))
    rows.sort(
        key=lambda r: r["created_at"].timestamp() if r.get("created_at") else 0.0,
        reverse=True,
    )
    rows = rows[:limit]
    return {
        "jobs": [
            {
                "id": r["id"],
                "job_type": r.get("job_type") or "",
                "status": r["status"],
                "progress": int(r["progress"] or 0),
                "total": int(r["total"] or 0),
                "computed": int(r["computed"] or 0),
                "skipped": int(r["skipped"] or 0),
                "current_factor": r["current_factor"] or "",
                "params": r["params"] or {},
                "error": r["error"],
                "created_at": str(r["created_at"]) if r["created_at"] else None,
                "started_at": str(r["started_at"]) if r["started_at"] else None,
                "completed_at": str(r["completed_at"]) if r["completed_at"] else None,
            }
            for r in rows
        ],
        "scheduler": SCHEDULER.status(),
    }


@router.get("/health", dependencies=[Depends(require_scope(SCOPE_READ))])
def data_health():
    """Coverage, source health and the market database's own assertions."""
    return health.health_report()


@router.get("/db-health", dependencies=[Depends(require_scope(SCOPE_READ))])
def database_health():
    """The market database's own SQL assertions (slow: full scans)."""
    return {"checks": health.db_health_check()}


@router.post("/sync", dependencies=[Depends(require_scope(SCOPE_DATA))])
def trigger_sync(body: SyncRequest):
    """Queue a sync run for the requested datasets."""
    from backend.datafeed.sync import enqueue_sync

    names = body.datasets or list(get_data_setting("sync.datasets", []))
    unknown = [n for n in names if catalog.get(n) is None]
    if unknown:
        raise HTTPException(status_code=400, detail=f"unknown dataset(s): {unknown}")
    blocked = [
        n
        for n in names
        if (dataset := catalog.get(n)) is not None and dataset.status == catalog.BLOCKED
    ]
    if blocked:
        raise HTTPException(
            status_code=409,
            detail=f"dataset(s) without a source with the required semantics: {blocked}",
        )
    chain = [body.source] if body.source else resolve_provider_chain()
    try:
        result = enqueue_sync(
            names,
            chain,
            mode=body.mode,
            start=body.start_date or None,
            end=body.end_date or None,
        )
    except jobs.JobConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return {"status": "started", "job_id": result["id"], "datasets": names, "sources": chain}


@router.post("/datasets/{name}/backfill", dependencies=[Depends(require_scope(SCOPE_DATA))])
def backfill_dataset(name: str, body: BackfillRequest):
    """Queue a backfill for one dataset over an explicit window."""
    from backend.datafeed.sync import enqueue_sync

    dataset = catalog.get(name)
    if dataset is None:
        raise HTTPException(status_code=404, detail=f"unknown dataset '{name}'")
    if dataset.status == catalog.BLOCKED:
        raise HTTPException(
            status_code=409,
            detail=f"dataset '{name}' has no source with the required semantics",
        )
    chain = [body.source] if body.source else resolve_provider_chain()
    try:
        result = enqueue_sync(
            [name], chain, mode="full", start=body.start_date or None, end=body.end_date or None
        )
    except jobs.JobConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return {"status": "started", "job_id": result["id"], "dataset": name, "sources": chain}


@router.post("/scheduler/run", dependencies=[Depends(require_scope(SCOPE_DATA))])
def run_scheduler_now():
    """Trigger the scheduled sync immediately."""
    try:
        result = SCHEDULER.run_once()
    except jobs.JobConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return {"status": "started", "job_id": result["id"]}


@router.post("/schema/bootstrap", dependencies=[Depends(require_scope(SCOPE_DATA))])
def bootstrap_schema():
    """Create the mirror database and its tables."""
    created, detail = store.ensure_mirror_database()
    if not created:
        raise HTTPException(status_code=503, detail=detail)
    tables = store.ensure_mirror_schema()
    return {"status": "ok", "detail": detail, "tables": tables}
