"""Agent Gateway v1 — the machine-facing surface.

The same operations the UI uses, with the same scopes and idempotency keys, so
an MCP server or another agent can discover the contract and drive the
research loop without a browser.
"""

from __future__ import annotations

import logging
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from backend.auth_tokens import (
    SCOPE_READ,
    SCOPE_REGISTER,
    request_identity,
    require_scope,
)
from backend.backtest import runner as backtest_runner
from backend.core import idempotency, jobs
from backend.indicators import catalog
from backend.strategies import contracts, service
from backend.strategies.spec import StrategyError, StrategySpec

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/agent/v1", tags=["agent"])


class CompileBody(BaseModel):
    code: str
    market: str = "cn_a"
    interval: str = "1d"
    params: dict = {}


class SourceBody(CompileBody):
    name: str
    description: str = ""
    universe: str = "stocks"


class BacktestBody(BaseModel):
    strategy_id: str
    start_date: str = ""
    end_date: str = ""
    initial_cash: float = 1_000_000.0
    name: str = ""


def _parse_date(value: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"invalid date '{value}'") from None


def _claim(request: Request, scope: str, payload: dict) -> tuple[str, str, dict | None]:
    key = request.headers.get("Idempotency-Key", "").strip()
    if not key:
        return "", "", None
    project = request_identity(request).project_name or "anonymous"
    digest = idempotency.request_hash(payload)
    try:
        claimed, prior = idempotency.claim(project, scope, key, request_hash=digest)
    except idempotency.IdempotencyConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not claimed:
        if prior is not None:
            return project, key, prior
        raise HTTPException(
            status_code=409, detail="a request with this idempotency key is in progress"
        )
    return project, key, None


@router.get("/authoring-contract", dependencies=[Depends(require_scope(SCOPE_READ))])
def authoring_contract():
    return {"strategy": contracts.STRATEGY_CONTRACT, "indicator": contracts.indicator_contract()}


@router.get("/strategies", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_strategies(status: str = ""):
    rows = service.list_strategies(status)
    return {"strategies": rows, "total": len(rows)}


@router.get("/indicators", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_indicators():
    return {"indicators": [item.as_dict() for item in catalog.all_indicators()]}


@router.post("/strategy-sources/compile", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def compile_source(body: CompileBody, request: Request):
    project, key, prior = _claim(request, "agent.compile", body.model_dump())
    if prior is not None:
        return {**prior, "idempotent_replay": True}
    try:
        payload = service.validate_strategy_code(
            body.code, market=body.market, interval=body.interval, params=body.params
        )
    except Exception:
        idempotency.release(project, "agent.compile", key)
        raise
    idempotency.complete(project, "agent.compile", key, payload)
    return payload


@router.post("/strategy-sources", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def save_source(body: SourceBody, request: Request):
    project, key, prior = _claim(request, "agent.source", body.model_dump())
    if prior is not None:
        return {**prior, "idempotent_replay": True}
    spec = StrategySpec.from_dict(
        {
            "name": body.name,
            "description": body.description,
            "engine": "code",
            "code": body.code,
            "market": body.market,
            "universe": body.universe,
            "interval": body.interval,
            "params": body.params,
        }
    )
    try:
        row = service.create_strategy(spec)
    except StrategyError as exc:
        idempotency.release(project, "agent.source", key)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        idempotency.release(project, "agent.source", key)
        raise
    payload = {"strategy": row}
    idempotency.complete(project, "agent.source", key, payload)
    return payload


@router.post("/backtests", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def submit_backtest(body: BacktestBody, request: Request):
    project, key, prior = _claim(request, "agent.backtest", body.model_dump())
    if prior is not None:
        return {**prior, "idempotent_replay": True}
    try:
        result = backtest_runner.enqueue(
            body.strategy_id,
            start_date=_parse_date(body.start_date),
            end_date=_parse_date(body.end_date),
            name=body.name,
            initial_cash=body.initial_cash,
        )
    except StrategyError as exc:
        idempotency.release(project, "agent.backtest", key)
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except jobs.JobConflict as exc:
        idempotency.release(project, "agent.backtest", key)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception:
        idempotency.release(project, "agent.backtest", key)
        raise
    payload = {"status": "started", **result}
    idempotency.complete(project, "agent.backtest", key, payload)
    return payload


@router.get("/jobs/{job_id}", dependencies=[Depends(require_scope(SCOPE_READ))])
def get_job(job_id: str, logs: bool = Query(False)):
    row = jobs.job_row(job_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown job '{job_id}'")
    payload = {
        "id": row["id"],
        "status": row["status"],
        "progress": int(row["progress"] or 0),
        "error": row["error"],
        "params": row.get("params") or {},
        "created_at": str(row["created_at"]) if row.get("created_at") else None,
        "completed_at": str(row["completed_at"]) if row.get("completed_at") else None,
    }
    if logs:
        payload["logs"] = jobs.job_logs(job_id)
    return payload


__all__ = ["router"]
