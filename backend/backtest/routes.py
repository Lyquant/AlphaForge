"""Backtest API — queue runs, read results."""

from __future__ import annotations

import logging
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from backend.auth_tokens import (
    SCOPE_BACKTEST_RUN,
    SCOPE_READ,
    SCOPE_STRATEGY_WRITE,
    request_identity,
    require_scope,
)
from backend.backtest import runner
from backend.core import idempotency, jobs
from backend.markets import spec as market_spec
from backend.strategies.spec import StrategyError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/backtest", tags=["backtest"])


class RunRequest(BaseModel):
    strategy_id: str = ""
    instance_id: str = ""
    start_date: str = ""
    end_date: str = ""
    name: str = ""
    initial_cash: float = runner.DEFAULT_INITIAL_CASH


class CancelRequest(BaseModel):
    job_id: str = ""


class DeployRequest(BaseModel):
    name: str = ""
    execution_mode: str = "paper"
    account_id: str = ""
    status: str = "stopped"


class BatchRequest(RunRequest):
    grid: dict = {}
    max_runs: int = runner.BATCH_MAX_RUNS


def _parse_date(value: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"invalid date '{value}'") from None


@router.get("/runs", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_runs(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    strategy_id: str = "",
    batch_id: str = "",
    status: str = "",
    q: str = "",
    from_date: str = "",
    to_date: str = "",
    source_version: int | None = None,
):
    start = _parse_date(from_date)
    end = _parse_date(to_date)
    runs = runner.list_runs(
        limit=limit,
        strategy_id=strategy_id,
        offset=offset,
        batch_id=batch_id,
        status=status,
        q=q,
        date_from=start,
        date_to=end,
        source_version=source_version,
    )
    total = runner.count_runs(
        strategy_id,
        batch_id=batch_id,
        status=status,
        q=q,
        date_from=start,
        date_to=end,
        source_version=source_version,
    )
    return {
        "runs": runs,
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.post("/run", dependencies=[Depends(require_scope(SCOPE_BACKTEST_RUN))])
def start_run(body: RunRequest, request: Request):
    """Queue a backtest; the run itself happens in the background."""
    key = request.headers.get("Idempotency-Key", "").strip()
    project = request_identity(request).project_name or "anonymous"
    stored_key = f"{body.instance_id or body.strategy_id}:{key}" if key else ""
    digest = idempotency.request_hash(body.model_dump())
    try:
        claimed, prior = idempotency.claim(project, "backtest.run", stored_key, request_hash=digest)
    except idempotency.IdempotencyConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not claimed:
        if prior is not None:
            return {**prior, "idempotent_replay": True}
        raise HTTPException(
            status_code=409, detail="a request with this idempotency key is in progress"
        )
    try:
        result = runner.enqueue(
            body.strategy_id,
            instance_id=body.instance_id,
            start_date=_parse_date(body.start_date),
            end_date=_parse_date(body.end_date),
            name=body.name,
            initial_cash=body.initial_cash,
            origin="ui",
            actor="" if project == "anonymous" else project,
        )
    except StrategyError as exc:
        idempotency.release(project, "backtest.run", stored_key)
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except jobs.JobConflict as exc:
        idempotency.release(project, "backtest.run", stored_key)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception:
        idempotency.release(project, "backtest.run", stored_key)
        raise
    payload = {"status": "started", **result}
    idempotency.complete(project, "backtest.run", stored_key, payload)
    return payload


@router.post("/batch", dependencies=[Depends(require_scope(SCOPE_BACKTEST_RUN))])
def start_batch(body: BatchRequest, request: Request):
    """Queue one backtest per parameter-grid combination."""
    actor = request_identity(request).project_name or ""
    try:
        result = runner.enqueue_batch(
            body.strategy_id,
            instance_id=body.instance_id,
            grid=body.grid,
            start_date=_parse_date(body.start_date),
            end_date=_parse_date(body.end_date),
            name=body.name,
            initial_cash=body.initial_cash,
            max_runs=max(1, min(runner.BATCH_MAX_RUNS, int(body.max_runs))),
            origin="ui",
            actor=actor,
        )
    except StrategyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "started", **result}


@router.get("/batches", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_batches(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    batches = jobs.list_batches(limit, offset)
    return {"batches": batches, "total": jobs.batch_count()}


@router.get("/batches/{batch_id}", dependencies=[Depends(require_scope(SCOPE_READ))])
def get_batch(batch_id: str, limit: int = Query(2000, ge=1, le=5000)):
    """Batch detail plus every run, with the grid keys the results table needs."""
    batch = jobs.get_batch(batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail=f"unknown batch '{batch_id}'")
    runs = runner.list_batch_runs(batch_id, limit)
    batch["runs"] = runs
    batch["param_keys"] = sorted({str(key) for run in runs for key in (run.get("params") or {})})
    return batch


@router.post(
    "/batches/{batch_id}/cancel", dependencies=[Depends(require_scope(SCOPE_BACKTEST_RUN))]
)
def cancel_batch(batch_id: str):
    return {"batch_id": batch_id, "cancel_requested": jobs.cancel_batch(batch_id)}


@router.get("/jobs", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_jobs(limit: int = Query(20, ge=1, le=200), strategy_id: str = ""):
    rows = jobs.job_rows(
        limit=limit,
        job_type="backtest",
        params_filter={"strategy_id": strategy_id} if strategy_id else None,
    )
    return {
        "jobs": [
            {
                "id": row["id"],
                "status": row["status"],
                "progress": int(row["progress"] or 0),
                "current_factor": row["current_factor"] or "",
                "error": row["error"],
                "run_id": (row["params"] or {}).get("run_id", ""),
                "parent_id": row.get("parent_id") or "",
                "attempts": int(row.get("attempts") or 0),
                "priority": int(row.get("priority") or 100),
                "created_at": str(row["created_at"]) if row["created_at"] else None,
                "started_at": str(row["started_at"]) if row["started_at"] else None,
                "completed_at": str(row["completed_at"]) if row["completed_at"] else None,
                "params": row["params"] or {},
            }
            for row in rows
        ]
    }


@router.post("/cancel", dependencies=[Depends(require_scope(SCOPE_BACKTEST_RUN))])
def cancel_run(body: CancelRequest | None = None):
    job_id = (body.job_id if body else "").strip()
    job = jobs.cancel_job(job_id) if job_id else jobs.cancel_active_job(job_type="backtest")
    if not job:
        raise HTTPException(
            status_code=404,
            detail=f"unknown job '{job_id}'" if job_id else "no backtest is running",
        )
    return {"status": "cancelling", "job_id": job["id"]}


@router.get("/runs/{run_id}", dependencies=[Depends(require_scope(SCOPE_READ))])
def get_run(
    run_id: str,
    include_equity: bool = True,
    include_trades: bool = True,
    points: int = Query(0, ge=0, le=5000),
    trade_limit: int = Query(5000, ge=1, le=20000),
    trade_offset: int = Query(0, ge=0),
):
    run = runner.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"unknown run '{run_id}'")
    spec = run.get("spec")
    if isinstance(spec, dict):
        spec.pop("code", None)
    payload: dict = {"run": run}
    if include_equity:
        payload["equity"] = runner.run_equity(run_id, points=points)
    if include_trades:
        payload["trades"] = runner.run_trades(run_id, limit=trade_limit, offset=trade_offset)
        payload["trades_total"] = runner.count_trades(run_id)
        payload["trades_counts"] = runner.count_trades_by_status(run_id)
    return payload


@router.post("/runs/{run_id}/deploy", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))])
def deploy_run(run_id: str, body: DeployRequest):
    """Create a paper/live deployment from a completed run.

    The instance pins the run's source version and carries the run's sweep
    overrides in ``config.overrides``; ``instances.resolve_spec`` applies them,
    so the deployment reproduces the backtest without editing the strategy or
    appending a source version.
    """
    run = runner.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"unknown run '{run_id}'")
    if str(run.get("status") or "") != "completed":
        raise HTTPException(status_code=409, detail=f"run '{run_id}' is not completed")
    source_id = str(run.get("strategy_id") or run.get("source_id") or "")
    if not source_id:
        raise HTTPException(status_code=400, detail="the run has no strategy source")
    source_version = int(run.get("source_version") or 0)
    if not source_version:
        raise HTTPException(status_code=400, detail="the run has no pinned source version")

    from backend.core.db import query

    existing = query(
        "SELECT * FROM strategy_instances WHERE source_id=%s "
        "AND config->>'deployed_from_run' = %s ORDER BY created_at DESC LIMIT 1",
        (source_id, run_id),
    )
    if existing:
        return {"instance": existing[0], "run_id": run_id, "existing": True}

    spec = run.get("spec") or {}
    interval = str(spec.get("interval") or run.get("interval") or "1d")
    # Paper auto-trading is still scheduled on daily bars.
    status = body.status if interval == "1d" else "stopped"
    overrides = dict(run.get("params") or {})

    from backend.strategies import instances as instance_service

    try:
        instance = instance_service.create(
            source_id,
            body.name or f"{run.get('name') or run_id} (paper)",
            market=str(spec.get("market") or run.get("market") or "cn_a"),
            universe=str(spec.get("universe") or run.get("universe") or "stocks"),
            interval=interval,
            execution_mode=body.execution_mode,
            account_id=body.account_id,
            config={"deployed_from_run": run_id, "overrides": overrides},
            source_version=source_version,
            status=status,
        )
    except instance_service.InstanceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "instance": instance,
        "run_id": run_id,
        "auto_started": status == "running",
    }


@router.get("/runs/{run_id}/overlay", dependencies=[Depends(require_scope(SCOPE_READ))])
def run_overlay(
    run_id: str,
    symbol: str = Query(..., min_length=1),
    points: int = Query(800, ge=0, le=5000),
):
    """One completed run as a chart overlay: equity plus fills for one symbol."""
    run = runner.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"unknown run '{run_id}'")
    if str(run.get("status") or "") != "completed":
        raise HTTPException(status_code=409, detail=f"run '{run_id}' is not completed")
    try:
        market = str(run.get("market") or "cn_a")
        code = market_spec.normalize_symbol(market, symbol)
    except market_spec.MarketError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    overlay = runner.chart_overlay(run_id, code, points=points)
    if overlay is None:
        raise HTTPException(status_code=404, detail=f"unknown run '{run_id}'")
    return overlay


__all__ = ["router"]
