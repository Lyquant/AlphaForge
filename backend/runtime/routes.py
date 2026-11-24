"""API for user-authored Python indicators."""

from __future__ import annotations

import logging
import time
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.auth_tokens import SCOPE_READ, SCOPE_REGISTER, require_scope
from backend.indicators import compute
from backend.markets import spec as market_spec
from backend.runtime import registry, sandbox, service
from backend.runtime.validator import ValidationError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/indicator/scripts", tags=["indicator-scripts"])


class CreateRequest(BaseModel):
    key: str
    source: str
    name: str = ""
    kind: str = "indicator"
    author: str = ""
    note: str = ""


class UpdateRequest(BaseModel):
    source: str
    note: str = ""
    author: str = ""


class RunRequest(BaseModel):
    symbol: str
    market: str = market_spec.DEFAULT_MARKET
    start: str | None = None
    end: str | None = None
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
    if script is None:
        raise HTTPException(status_code=404, detail=f"unknown script '{key}'")
    return script


@router.get("", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_scripts(kind: str | None = Query(None)):
    """Stored scripts without their source."""
    return {"scripts": registry.list_scripts(kind)}


@router.post("", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def create_script(body: CreateRequest):
    """Store a new script as a draft after static validation."""
    try:
        script = registry.create_script(
            body.key,
            body.name,
            body.source,
            kind=body.kind,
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
    """One script including its source, for the editor."""
    return _require(key)


@router.put("/{key}", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def update_script(key: str, body: UpdateRequest):
    """Save a new version; the script returns to draft until re-validated."""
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
        raise HTTPException(status_code=404, detail=f"unknown script '{key}'")
    return {"deleted": key}


@router.get("/{key}/versions", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_versions(key: str):
    _require(key)
    return {"versions": registry.list_versions(key)}


@router.get("/{key}/alerts", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_alerts(key: str, limit: int = Query(100, ge=1, le=1000)):
    _require(key)
    return {"alerts": registry.list_alerts(key, limit)}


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
    """Compile and instantiate the script in the sandbox, then store its schema."""
    script = _require(key)
    if script["kind"] != "indicator":
        raise HTTPException(status_code=400, detail="only indicators are validated in M1")
    try:
        meta = sandbox.describe_source(script["source"])
    except ValidationError as exc:
        registry.save_validation_error(key, "; ".join(exc.errors))
        raise HTTPException(status_code=400, detail=exc.errors) from None
    except sandbox.SandboxError as exc:
        registry.save_validation_error(key, str(exc))
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if str(meta.get("key") or "") != key:
        message = f"the @indicator key must be '{key}'"
        registry.save_validation_error(key, message)
        raise HTTPException(status_code=400, detail=message)
    return registry.save_validation(
        key,
        meta={
            "overlay": bool(meta.get("overlay")),
            "category": meta.get("category") or "custom",
            "description": meta.get("description") or "",
            "bars_back": int(meta.get("bars_back") or 250),
        },
        inputs=meta.get("inputs") or [],
        outputs=meta.get("outputs") or [],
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


@router.post("/{key}/run", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def run_script(key: str, body: RunRequest):
    """Run one stored script over a symbol and return bars plus outputs."""
    script = _require(key)
    if script["status"] == "disabled":
        raise HTTPException(status_code=400, detail="the script is disabled")
    start_date = _date(body.start)
    end_date = _date(body.end)
    try:
        market_spec.check_interval(market_spec.get_market(body.market).key, "1d")
        frame = compute.load_bars(
            body.symbol, start_date, end_date, market=body.market, interval="1d"
        )
    except compute.IndicatorError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning("script bars failed (%s/%s): %s", key, body.symbol, exc)
        raise HTTPException(status_code=503, detail="market data unavailable") from exc
    if frame.empty:
        raise HTTPException(status_code=404, detail=f"no bars for '{body.symbol}' in that window")

    started = time.perf_counter()
    try:
        result = service.run_indicator(
            script,
            frame,
            symbol=body.symbol,
            market=body.market,
            interval="1d",
            input_values=body.params,
        )
    except sandbox.SandboxError as exc:
        registry.record_run(
            key,
            int(script["version"]),
            market=body.market,
            symbol=body.symbol,
            status="failed",
            duration_ms=int((time.perf_counter() - started) * 1000),
            error=str(exc),
        )
        code = 429 if isinstance(exc, sandbox.SandboxBusy) else 400
        raise HTTPException(status_code=code, detail=str(exc)) from None
    registry.record_run(
        key,
        int(script["version"]),
        market=body.market,
        symbol=body.symbol,
        status="ok",
        duration_ms=int((time.perf_counter() - started) * 1000),
        stats={
            "series": len(result.get("series") or {}),
            "alerts": len(result.get("alerts") or []),
            "drawings": len(result.get("drawings") or []),
        },
    )
    payload = service.payload(
        script,
        frame,
        result,
        market=body.market,
        symbol=body.symbol,
        interval="1d",
    )
    try:
        registry.record_alerts(key, int(script["version"]), payload["alerts"])
    except Exception as exc:
        logger.warning("alert persistence failed (%s): %s", key, exc)
    return payload
