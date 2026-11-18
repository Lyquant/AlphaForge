"""Backtest API — queue runs, read results."""

from __future__ import annotations

import logging
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from backend.auth_tokens import SCOPE_READ, SCOPE_REGISTER, require_scope
from backend.backtest import runner
from backend.core import jobs
from backend.strategies.spec import StrategyError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/backtest", tags=["backtest"])


class RunRequest(BaseModel):
    strategy_id: str
    start_date: str = ""
    end_date: str = ""
    name: str = ""
    initial_cash: float = runner.DEFAULT_INITIAL_CASH


def _parse_date(value: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"invalid date '{value}'") from None


@router.get("/runs", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_runs(limit: int = Query(50, ge=1, le=500), strategy_id: str = ""):
    runs = runner.list_runs(limit=limit, strategy_id=strategy_id)
    return {"runs": runs, "total": len(runs)}


@router.post("/run", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def start_run(body: RunRequest):
    """Queue a backtest; the run itself happens in the background."""
    try:
        result = runner.enqueue(
            body.strategy_id,
            start_date=_parse_date(body.start_date),
            end_date=_parse_date(body.end_date),
            name=body.name,
            initial_cash=body.initial_cash,
        )
    except StrategyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except jobs.JobConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"status": "started", **result}


@router.get("/jobs", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_jobs(limit: int = Query(20, ge=1, le=200)):
    rows = jobs.job_rows(limit=limit, job_type="backtest")
    return {
        "jobs": [
            {
                "id": row["id"],
                "status": row["status"],
                "progress": int(row["progress"] or 0),
                "current_factor": row["current_factor"] or "",
                "error": row["error"],
                "created_at": str(row["created_at"]) if row["created_at"] else None,
                "started_at": str(row["started_at"]) if row["started_at"] else None,
                "completed_at": str(row["completed_at"]) if row["completed_at"] else None,
                "params": row["params"] or {},
            }
            for row in rows
        ]
    }


@router.post("/cancel", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def cancel_run():
    job = jobs.cancel_active_job(slot=2)
    if not job:
        raise HTTPException(status_code=404, detail="no backtest is running")
    return {"status": "cancelling", "job_id": job["id"]}


@router.get("/runs/{run_id}", dependencies=[Depends(require_scope(SCOPE_READ))])
def get_run(run_id: str, include_equity: bool = True, include_trades: bool = True):
    run = runner.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"unknown run '{run_id}'")
    payload: dict = {"run": run}
    if include_equity:
        payload["equity"] = runner.run_equity(run_id)
    if include_trades:
        payload["trades"] = runner.run_trades(run_id, limit=1000)
    return payload


__all__ = ["router"]
