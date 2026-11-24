"""API for user-authored Python strategies."""

from __future__ import annotations

import logging
import time
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.auth_tokens import SCOPE_READ, SCOPE_REGISTER, require_scope
from backend.runtime import registry, sandbox, strategy_service
from backend.runtime.validator import ValidationError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/strategy/scripts", tags=["strategy-scripts"])


class CreateRequest(BaseModel):
    key: str
    source: str
    name: str = ""
    author: str = ""
    note: str = ""


class UpdateRequest(BaseModel):
    source: str
    note: str = ""
    author: str = ""


class BacktestRequest(BaseModel):
    start: str | None = None
    end: str | None = None
    initial_cash: float = 1_000_000.0
    params: dict[str, Any] = Field(default_factory=dict)


def _date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"invalid date '{value}'") from None


def _require(key: str) -> dict[str, Any]:
    script = registry.get_script(key)
    if script is None or script.get("kind") != "strategy":
        raise HTTPException(status_code=404, detail=f"unknown strategy script '{key}'")
    return script


@router.get("", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_scripts():
    return {"scripts": registry.list_scripts("strategy")}


@router.post("", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def create_script(body: CreateRequest):
    try:
        script = registry.create_script(
            body.key,
            body.name,
            body.source,
            kind="strategy",
            author=body.author,
            note=body.note,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=exc.errors) from None
    except registry.ScriptError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return script


@router.get("/{key}", dependencies=[Depends(require_scope(SCOPE_READ))])
def get_script(key: str):
    return _require(key)


@router.put("/{key}", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def update_script(key: str, body: UpdateRequest):
    try:
        script = registry.update_script(key, body.source, note=body.note, author=body.author)
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=exc.errors) from None
    except registry.ScriptError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return script


@router.delete("/{key}", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def delete_script(key: str):
    if not registry.delete_script(key):
        raise HTTPException(status_code=404, detail=f"unknown strategy script '{key}'")
    return {"deleted": key}


@router.get("/{key}/versions", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_versions(key: str):
    _require(key)
    return {"versions": registry.list_versions(key)}


@router.get("/{key}/runs", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_runs(key: str, limit: int = Query(50, ge=1, le=500)):
    _require(key)
    return {"runs": registry.list_runs(key, limit)}


@router.get("/{key}/versions/{version}", dependencies=[Depends(require_scope(SCOPE_READ))])
def get_version(key: str, version: int):
    _require(key)
    record = registry.get_version(key, version)
    if record is None:
        raise HTTPException(status_code=404, detail=f"version {version} does not exist")
    return record


@router.post("/{key}/rollback/{version}", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def rollback_script(key: str, version: int):
    try:
        return registry.rollback(key, version)
    except registry.ScriptError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.post("/{key}/validate", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def validate_script(key: str):
    script = _require(key)
    try:
        meta = sandbox.describe_source(script["source"])
    except ValidationError as exc:
        registry.save_validation_error(key, "; ".join(exc.errors))
        raise HTTPException(status_code=400, detail=exc.errors) from None
    except sandbox.SandboxError as exc:
        registry.save_validation_error(key, str(exc))
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if meta.get("kind") != "strategy":
        message = "the class must be decorated with @strategy"
        registry.save_validation_error(key, message)
        raise HTTPException(status_code=400, detail=message)
    if str(meta.get("key") or "") != key:
        message = f"the @strategy key must be '{key}'"
        registry.save_validation_error(key, message)
        raise HTTPException(status_code=400, detail=message)
    return registry.save_validation(
        key,
        meta={
            "overlay": False,
            "category": "strategy",
            "description": meta.get("description") or "",
            "bars_back": 0,
            "market": meta.get("market") or "cn_a",
            "universe": meta.get("universe") or "stocks",
            "rebalance": meta.get("rebalance") or "weekly",
            "constraints": meta.get("constraints") or {},
        },
        inputs=meta.get("inputs") or [],
        outputs=[],
        requires=meta.get("requires") or [],
    )


@router.post("/{key}/activate", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def activate_script(key: str):
    try:
        return registry.set_status(key, "active")
    except registry.ScriptError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.post("/{key}/disable", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def disable_script(key: str):
    try:
        return registry.set_status(key, "disabled")
    except registry.ScriptError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.post("/{key}/backtest", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def backtest(key: str, body: BacktestRequest):
    script = _require(key)
    if script["status"] == "disabled":
        raise HTTPException(status_code=400, detail="the strategy is disabled")
    started = time.perf_counter()
    try:
        result = strategy_service.run_backtest(
            script,
            start=_date(body.start),
            end=_date(body.end),
            initial_cash=body.initial_cash,
            params=body.params,
        )
    except (strategy_service.StrategyRunError, sandbox.SandboxError) as exc:
        registry.record_run(
            key,
            int(script["version"]),
            market=str((script.get("meta") or {}).get("market") or "cn_a"),
            symbol="",
            status="failed",
            duration_ms=int((time.perf_counter() - started) * 1000),
            error=str(exc),
            stats={"kind": "backtest"},
        )
        code = 429 if isinstance(exc, sandbox.SandboxBusy) else 400
        raise HTTPException(status_code=code, detail=str(exc)) from None
    except Exception as exc:
        logger.exception("python strategy backtest failed")
        registry.record_run(
            key,
            int(script["version"]),
            market="",
            symbol="",
            status="failed",
            duration_ms=int((time.perf_counter() - started) * 1000),
            error=str(exc),
            stats={"kind": "backtest"},
        )
        raise HTTPException(status_code=503, detail="market data unavailable") from None

    registry.record_run(
        key,
        int(script["version"]),
        market=result["market"],
        symbol="",
        status="ok",
        duration_ms=int((time.perf_counter() - started) * 1000),
        stats={
            "kind": "backtest",
            "total_return": result["metrics"].get("total_return"),
            "trade_count": result["metrics"].get("trade_count"),
        },
    )
    return result
