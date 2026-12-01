"""Factor compute routes — queue, inspect and cancel background jobs."""

from __future__ import annotations

import logging
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query

from backend.auth_tokens import SCOPE_FACTOR_WRITE, SCOPE_READ, require_scope
from backend.core.db import execute, execute_one, query
from backend.core.market_db import init_market_pool, is_available
from backend.factors.engine.compute import (
    ComputeConflict,
    cancel_active,
    enqueue,
    progress_payload,
    reclaim_stale,
)
from backend.markets import spec as market_spec
from backend.markets import universes

logger = logging.getLogger(__name__)
router = APIRouter()


def _parse_date(value: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"invalid date: {value!r}") from None


def _ensure_market(market: str, universe: str, interval: str) -> None:
    try:
        market_spec.check_interval(market_spec.get_market(market).key, interval)
    except market_spec.MarketError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if not universes.is_valid(market, universe):
        raise HTTPException(
            status_code=400,
            detail=f"unknown universe '{universe}' for {market}; "
            f"see GET /api/markets",
        )
    if market_spec.get_market(market).key == "cn_a":
        try:
            init_market_pool()
            if not is_available():
                raise HTTPException(status_code=503, detail="market database is not reachable")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"market database error: {exc}") from None


def _start_job(
    job_type: str,
    market: str,
    universe: str,
    interval: str,
    factor_name: str,
    start: str,
    end: str,
    with_analysis: bool = False,
) -> dict:
    start_date = _parse_date(start)
    end_date = _parse_date(end)
    _ensure_market(market, universe, interval)
    try:
        return enqueue(
            job_type,
            market,
            universe,
            interval,
            factor_name,
            start_date,
            end_date,
            with_analysis,
        )
    except ComputeConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.post("/compute")
def compute_all(
    market: str = market_spec.DEFAULT_MARKET,
    universe: str = "all",
    interval: str = "1d",
    start_date: str = "",
    end_date: str = "",
    with_analysis: bool = False,
    _=Depends(require_scope(SCOPE_FACTOR_WRITE)),
):
    job = _start_job("all", market, universe, interval, "", start_date, end_date, with_analysis)
    return {"status": "started", "job_id": job["id"]}


@router.post("/compute/single")
def compute_single(
    factor_name: str = Query(...),
    market: str = market_spec.DEFAULT_MARKET,
    universe: str = "all",
    interval: str = "1d",
    start_date: str = "",
    end_date: str = "",
    with_analysis: bool = False,
    _=Depends(require_scope(SCOPE_FACTOR_WRITE)),
):
    row = execute_one(
        "SELECT expression FROM factor_registry WHERE factor_name=%s AND deleted_at IS NULL",
        (factor_name,),
    )
    if not row:
        raise HTTPException(status_code=404, detail=f"Factor '{factor_name}' not found")
    if not (row.get("expression") or "").strip():
        raise HTTPException(status_code=400, detail="factor has no expression")
    job = _start_job(
        "single", market, universe, interval, factor_name, start_date, end_date, with_analysis
    )
    return {"status": "started", "job_id": job["id"], "factor_name": factor_name}


@router.post("/compute/missing")
def compute_missing(
    market: str = market_spec.DEFAULT_MARKET,
    universe: str = "all",
    interval: str = "1d",
    _=Depends(require_scope(SCOPE_READ)),
):
    rows = query(
        "SELECT r.factor_name FROM factor_registry r "
        "WHERE r.deleted_at IS NULL AND r.expression <> '' "
        "  AND NOT EXISTS ("
        "    SELECT 1 FROM factor_ic_metrics m "
        "    WHERE m.factor_name=r.factor_name AND m.market=%s AND m.universe=%s "
        "      AND m.interval=%s"
        "  ) ORDER BY r.factor_name",
        (market, universe, interval),
    )
    names = [r["factor_name"] for r in rows]
    return {
        "status": "ok",
        "missing_factors": names,
        "count": len(names),
        "market": market,
        "universe": universe,
        "interval": interval,
    }


@router.post("/compute/cancel")
def cancel_compute(_=Depends(require_scope(SCOPE_FACTOR_WRITE))):
    job = cancel_active()
    if not job:
        raise HTTPException(status_code=400, detail="No running compute")
    return {"status": "cancelling", "job_id": job["id"]}


@router.get("/compute/progress")
def compute_progress(_=Depends(require_scope(SCOPE_READ))):
    return progress_payload()


@router.get("/compute/jobs")
def list_compute_jobs(
    status: str = "", limit: int = 50, _=Depends(require_scope(SCOPE_READ))
):
    limit = max(1, min(int(limit or 50), 500))
    if status:
        rows = query(
            "SELECT * FROM compute_jobs WHERE status=%s ORDER BY created_at DESC LIMIT %s",
            (status, limit),
        )
    else:
        rows = query(
            "SELECT * FROM compute_jobs ORDER BY created_at DESC LIMIT %s", (limit,)
        )
    return {"jobs": [_job_row(r) for r in rows], "total": len(rows)}


@router.get("/compute/jobs/{job_id}")
def get_compute_job(job_id: str, _=Depends(require_scope(SCOPE_READ))):
    row = execute_one("SELECT * FROM compute_jobs WHERE id=%s", (job_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Job not found")
    return _job_row(row)


@router.delete("/compute/jobs/{job_id}")
def delete_compute_job(job_id: str, _=Depends(require_scope(SCOPE_FACTOR_WRITE))):
    reclaim_stale()
    changed = execute(
        "DELETE FROM compute_jobs WHERE id=%s AND status NOT IN ('queued','running')",
        (job_id,),
    )
    if not changed:
        raise HTTPException(status_code=404, detail="Job not found or still active")
    return {"status": "deleted", "job_id": job_id}


def _job_row(row: dict) -> dict:
    return {
        "id": row["id"],
        "job_type": row.get("job_type", "all"),
        "factor_name": row.get("factor_name", ""),
        "market": row.get("market", ""),
        "status": row["status"],
        "progress": int(row.get("progress") or 0),
        "total": int(row.get("total") or 0),
        "computed": int(row.get("computed") or 0),
        "skipped": int(row.get("skipped") or 0),
        "error": row.get("error"),
        "current_factor": row.get("current_factor") or "",
        "created_at": str(row["created_at"]) if row.get("created_at") else None,
        "started_at": str(row["started_at"]) if row.get("started_at") else None,
        "completed_at": str(row["completed_at"]) if row.get("completed_at") else None,
        "duration_seconds": row.get("duration_seconds"),
    }
