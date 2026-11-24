"""Cross-module job API used by the Task Center."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query

from backend.auth_tokens import SCOPE_READ, SCOPE_REGISTER, require_scope
from backend.core import jobs

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


def _iso(value) -> str | None:
    return str(value) if value is not None else None


def _payload(row: dict, *, detail: bool = False) -> dict:
    params = row.get("params") or {}
    payload = {
        "id": row["id"],
        "job_type": row.get("job_type") or "",
        "status": row.get("status") or "",
        "progress": int(row.get("progress") or 0),
        "total": int(row.get("total") or 0),
        "computed": int(row.get("computed") or 0),
        "skipped": int(row.get("skipped") or 0),
        "current": row.get("current_factor") or "",
        "market": row.get("market") or "",
        "target": row.get("factor_name") or "",
        "name": str(params.get("name") or ""),
        "run_id": str(params.get("run_id") or ""),
        "project": row.get("project") or "",
        "parent_id": row.get("parent_id") or "",
        "priority": int(row.get("priority") or 100),
        "attempts": int(row.get("attempts") or 0),
        "max_attempts": int(row.get("max_attempts") or 1),
        "worker_id": row.get("worker_id") or "",
        "error": row.get("error"),
        "created_at": _iso(row.get("created_at")),
        "started_at": _iso(row.get("started_at")),
        "completed_at": _iso(row.get("completed_at")),
        "duration_seconds": row.get("duration_seconds"),
        "params": params,
    }
    if detail:
        payload["result"] = row.get("result") or {}
        payload["logs"] = jobs.job_logs(str(row["id"]), limit=50)
    return payload


@router.get("/summary", dependencies=[Depends(require_scope(SCOPE_READ))])
def summary():
    return jobs.job_summary()


@router.get("/batches", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_batches(
    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)
):
    return {
        "batches": [_batch_payload(row) for row in jobs.list_batches(limit, offset)],
        "total": jobs.batch_count(),
    }


@router.get("/batches/{batch_id}", dependencies=[Depends(require_scope(SCOPE_READ))])
def get_batch(batch_id: str):
    batch = jobs.get_batch(batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail=f"unknown batch '{batch_id}'")
    return _batch_payload(batch)


@router.post(
    "/batches/{batch_id}/cancel", dependencies=[Depends(require_scope(SCOPE_REGISTER))]
)
def cancel_batch(batch_id: str):
    changed = jobs.cancel_batch(batch_id)
    return {"batch_id": batch_id, "cancel_requested": changed}


def _batch_payload(row: dict) -> dict:
    return {
        "batch_id": row["batch_id"],
        "job_type": row.get("job_type") or "",
        "label": row.get("label") or "",
        "project": row.get("project") or "",
        "total": int(row.get("total") or 0),
        "status_counts": row.get("status_counts") or {},
        "completed": int(row.get("completed") or 0),
        "failed": int(row.get("failed") or 0),
        "cancelled": int(row.get("cancelled") or 0),
        "running": int(row.get("running") or 0),
        "queued": int(row.get("queued") or 0),
        "done": int(row.get("done") or 0),
        "params": row.get("params") or {},
        "created_at": _iso(row.get("created_at")),
    }


@router.get("/", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_jobs(
    status: str = "",
    job_type: str = "",
    types: str = "",
    project: str = "",
    parent_id: str = "",
    target: str = "",
    q: str = "",
    from_date: str = "",
    to_date: str = "",
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    selected = [item.strip() for item in types.split(",") if item.strip()]
    try:
        start = date.fromisoformat(from_date) if from_date else None
        end = date.fromisoformat(to_date) if to_date else None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    rows = jobs.job_rows(
        limit=limit,
        status=status,
        job_type=job_type,
        types=selected,
        project=project,
        parent_id=parent_id,
        target=target,
        q=q,
        date_from=start,
        date_to=end,
        offset=offset,
    )
    total = jobs.job_count(
        status=status,
        job_type=job_type,
        types=selected,
        project=project,
        parent_id=parent_id,
        target=target,
        q=q,
        date_from=start,
        date_to=end,
    )
    return {
        "jobs": [_payload(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/{job_id}", dependencies=[Depends(require_scope(SCOPE_READ))])
def get_job(job_id: str):
    row = jobs.job_row(job_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown job '{job_id}'")
    return _payload(row, detail=True)


@router.get("/{job_id}/logs", dependencies=[Depends(require_scope(SCOPE_READ))])
def get_logs(
    job_id: str,
    after_id: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=500),
):
    return {"logs": jobs.job_logs(job_id, limit=limit, after_id=after_id)}


@router.post("/{job_id}/cancel", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def cancel(job_id: str):
    row = jobs.cancel_job(job_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown job '{job_id}'")
    return _payload(row)


@router.post("/{job_id}/retry", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def retry(job_id: str):
    row = jobs.retry_job(job_id)
    if not row:
        raise HTTPException(
            status_code=409, detail="only failed or cancelled jobs can be retried"
        )
    return _payload(row)


__all__ = ["router"]
