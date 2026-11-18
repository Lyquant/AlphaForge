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


@router.get("/datasets", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_datasets():
    """The catalog with coverage and sync state per dataset."""
    return {"datasets": health.dataset_report(), "total": len(catalog.CATALOG)}


@router.get("/sources", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_sources():
    """Status of every registered upstream source."""
    return {"sources": provider_status(), "chain": resolve_provider_chain()}


@router.get("/runs", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_runs(limit: int = 50, dataset: str = ""):
    """Per-dataset run history."""
    from backend.datafeed.sync import run_history

    return {"runs": run_history(limit=limit, dataset=dataset)}


@router.get("/jobs", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_jobs(limit: int = 50):
    """Sync jobs (the same job table the compute jobs use)."""
    rows = jobs.job_rows(limit=limit, job_type="sync")
    return {
        "jobs": [
            {
                "id": r["id"],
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
