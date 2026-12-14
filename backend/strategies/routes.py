"""Strategies API — the strategy registry and its signal preview."""

from __future__ import annotations

import logging
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from backend.auth_tokens import (
    SCOPE_READ,
    SCOPE_STRATEGY_WRITE,
    is_required,
    request_identity,
    require_scope,
)
from backend.core import jobs, worker
from backend.factors.engine.errors import ExpressionError
from backend.factors.engine.parser import compile_expression
from backend.strategies import (
    activity,
    contracts,
    instances,
    portfolios,
    service,
    templates,
    versions,
)
from backend.strategies.spec import SPEC_SCHEMA, StrategyError, StrategySpec

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/strategy", tags=["strategy"])


class StrategyBody(BaseModel):
    name: str
    expression: str = ""
    description: str = ""
    market: str = "cn_a"
    universe: str = "stocks"
    interval: str = "1d"
    benchmark: str = ""
    factor_name: str = ""
    direction: str = "higher_is_long"
    rebalance: str = "weekly"
    selection: dict = Field(default_factory=dict)
    weighting: str = "equal"
    constraints: dict = Field(default_factory=dict)
    cost_model: dict = Field(default_factory=dict)
    engine: str = "expression"
    code: str = ""
    params: dict = Field(default_factory=dict)
    factor_pool_id: str = ""
    factor_pool_version: int = 0


class PreviewBody(BaseModel):
    start_date: str = ""
    end_date: str = ""
    top: int = 10


class ValidateBody(BaseModel):
    code: str
    market: str = "cn_a"
    interval: str = "1d"
    params: dict = Field(default_factory=dict)


class InstanceBody(BaseModel):
    name: str
    market: str = "cn_a"
    universe: str = "stocks"
    interval: str = "1d"
    execution_mode: str = "paper"
    account_id: str = ""
    params: dict = Field(default_factory=dict)
    config: dict = Field(default_factory=dict)
    source_version: int | None = None
    status: str = "stopped"


class InstanceUpdate(BaseModel):
    name: str | None = None
    market: str | None = None
    universe: str | None = None
    interval: str | None = None
    execution_mode: str | None = None
    account_id: str | None = None
    params: dict | None = None
    config: dict | None = None
    source_version: int | None = None
    status: str | None = None


def _spec_from_body(body: StrategyBody) -> StrategySpec:
    return StrategySpec.from_dict(body.model_dump())


@router.get("/schema", dependencies=[Depends(require_scope(SCOPE_READ))])
def strategy_schema():
    """The specification vocabulary (directions, rebalances, weightings, defaults)."""
    return SPEC_SCHEMA


class ExpressionValidateBody(BaseModel):
    expression: str


@router.post(
    "/validate-expression",
    dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))],
)
def validate_expression(body: ExpressionValidateBody):
    expression = body.expression.strip()
    if not expression:
        return {"valid": False, "errors": [{"line": 0, "message": "expression must not be empty"}]}
    try:
        compile_expression(expression)
    except ExpressionError as exc:
        return {"valid": False, "errors": [{"line": 0, "message": str(exc)}]}
    return {"valid": True, "errors": []}


@router.post("/validate", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))])
def validate_code(body: ValidateBody):
    """Compile strategy code without persisting it; code errors are a 200 envelope."""
    return service.validate_strategy_code(
        body.code, market=body.market, interval=body.interval, params=body.params
    )


@router.get("/templates", dependencies=[Depends(require_scope(SCOPE_READ))])
def strategy_templates():
    return {"templates": templates.list_templates()}


@router.get("/contract", dependencies=[Depends(require_scope(SCOPE_READ))])
def authoring_contract():
    return contracts.STRATEGY_CONTRACT


@router.get("/agent-activity", dependencies=[Depends(require_scope(SCOPE_READ))])
def agent_activity(strategy_id: str = "", limit: int = Query(50, ge=1, le=200)):
    """What an agent has been doing: in-flight backtests, finished runs, saves."""
    return {
        "activity": service.agent_activity(strategy_id, limit),
        "limit": limit,
    }


@router.get("/notifications", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_notifications(unread_only: bool = False, limit: int = Query(100, ge=1, le=500)):
    return {"notifications": activity.list_notifications(unread_only, limit)}


@router.post("/notifications/read-all", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))])
def mark_all_notifications_read(account_id: str = ""):
    return {"updated": activity.mark_read(account_id=account_id)}


@router.post(
    "/notifications/{notification_id}/read",
    dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))],
)
def mark_notification_read(notification_id: int):
    return {"updated": activity.mark_read(notification_id)}


@router.get("/", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_strategies(
    status: str = "",
    limit: int = Query(200, ge=1, le=500),
    offset: int = Query(0, ge=0),
    q: str = "",
    market: str = "",
    engine: str = "",
    origin: str = "",
    include_blank: bool = False,
):
    return {
        "strategies": service.list_strategies(
            status, limit, offset, q=q, market=market, engine=engine, origin=origin, include_blank=include_blank
        ),
        "total": service.count_strategies(
            status, q=q, market=market, engine=engine, origin=origin, include_blank=include_blank
        ),
        "limit": limit,
        "offset": offset,
    }


@router.post("/", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))])
def create_strategy(body: StrategyBody, request: Request):
    spec = _spec_from_body(body)
    actor = request_identity(request).project_name or ""
    try:
        row = service.create_strategy(spec, origin="ui", actor=actor)
    except StrategyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"strategy": row}


@router.post("/blank", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))])
def create_blank_strategy(request: Request, body: dict | None = None):
    """A new tab needs a strategy id before anything else: create the shell."""
    actor = request_identity(request).project_name or ""
    payload = body or {}
    try:
        row = service.create_blank(
            origin="ui",
            actor=actor,
            name=str(payload.get("name") or ""),
            market=str(payload.get("market") or ""),
            universe=str(payload.get("universe") or ""),
            interval=str(payload.get("interval") or ""),
            benchmark=str(payload.get("benchmark") or ""),
        )
    except StrategyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"strategy": row}


@router.get("/instances", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_instances(
    source_id: str = "",
    status: str = "",
    account_id: str = "",
    q: str = "",
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    return {
        "instances": instances.list_instances(
            source_id, status, limit, offset, account_id, q
        )
    }


@router.get("/instances/{instance_id}", dependencies=[Depends(require_scope(SCOPE_READ))])
def get_instance(instance_id: str):
    row = instances.get(instance_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown instance '{instance_id}'")
    return {"instance": row}


@router.patch("/instances/{instance_id}", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))])
def update_instance(instance_id: str, body: InstanceUpdate):
    try:
        row = instances.update(
            instance_id, **body.model_dump(exclude_none=True)
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown instance '{instance_id}'")
    return {"instance": row}


@router.delete("/instances/{instance_id}", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))])
def delete_instance(instance_id: str):
    if not instances.delete(instance_id):
        raise HTTPException(status_code=404, detail=f"unknown instance '{instance_id}'")
    return {"status": "deleted", "instance_id": instance_id}


@router.post("/instances/{instance_id}/start", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))])
def start_instance(instance_id: str):
    try:
        return {"instance": instances.set_status(instance_id, "running")}
    except instances.InstanceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/instances/{instance_id}/pause", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))])
def pause_instance(instance_id: str):
    try:
        return {"instance": instances.set_status(instance_id, "paused")}
    except instances.InstanceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/instances/{instance_id}/stop", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))])
def stop_instance(instance_id: str):
    try:
        return {"instance": instances.set_status(instance_id, "stopped")}
    except instances.InstanceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


class PortfolioMemberBody(BaseModel):
    run_id: str
    weight: float = 1.0


class PortfolioBody(BaseModel):
    name: str
    description: str = ""
    members: list[PortfolioMemberBody]


@router.get("/portfolios", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_portfolios():
    return {"portfolios": portfolios.list_portfolios()}


@router.post("/portfolios", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))])
def create_portfolio(body: PortfolioBody):
    try:
        return {"portfolio": portfolios.create(
            body.name,
            body.description,
            [member.model_dump() for member in body.members],
        )}
    except portfolios.PortfolioError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/portfolios/{portfolio_id}", dependencies=[Depends(require_scope(SCOPE_READ))])
def get_portfolio(portfolio_id: str):
    row = portfolios.get(portfolio_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown portfolio '{portfolio_id}'")
    return {"portfolio": row}


@router.put("/portfolios/{portfolio_id}", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))])
def update_portfolio(portfolio_id: str, body: PortfolioBody):
    try:
        return {"portfolio": portfolios.update(
            portfolio_id,
            body.name,
            body.description,
            [member.model_dump() for member in body.members],
        )}
    except portfolios.PortfolioError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/portfolios/{portfolio_id}", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))])
def delete_portfolio(portfolio_id: str):
    if not portfolios.delete(portfolio_id):
        raise HTTPException(status_code=404, detail=f"unknown portfolio '{portfolio_id}'")
    return {"ok": True}


@router.get(
    "/portfolios/{portfolio_id}/evaluate",
    dependencies=[Depends(require_scope(SCOPE_READ))],
)
def evaluate_portfolio(portfolio_id: str):
    try:
        return portfolios.evaluate(portfolio_id)
    except portfolios.PortfolioError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{strategy_id}/instances", dependencies=[Depends(require_scope(SCOPE_READ))])
def source_instances(strategy_id: str):
    return {"instances": instances.list_instances(strategy_id)}


@router.post("/{strategy_id}/instances", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))])
def create_instance(strategy_id: str, body: InstanceBody):
    try:
        row = instances.create(
            strategy_id,
            body.name,
            market=body.market,
            universe=body.universe,
            interval=body.interval,
            execution_mode=body.execution_mode,
            account_id=body.account_id,
            params=body.params,
            config=body.config,
            source_version=body.source_version,
            status=body.status,
        )
    except instances.InstanceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"instance": row}


@router.get("/{strategy_id}", dependencies=[Depends(require_scope(SCOPE_READ))])
def get_strategy(strategy_id: str):
    row = service.get_strategy(strategy_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown strategy '{strategy_id}'")
    runs = []
    try:
        from backend.core.db import query

        runs = query(
            "SELECT run_id, name, status, metrics, created_at FROM backtest_runs "
            "WHERE strategy_id=%s ORDER BY created_at DESC LIMIT 5",
            (strategy_id,),
        )
    except Exception as exc:  # pragma: no cover - the table may not exist yet
        logger.debug("backtest history unavailable: %s", exc)
    return {"strategy": row, "backtests": runs}


@router.put("/{strategy_id}", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))])
def update_strategy(strategy_id: str, body: StrategyBody, request: Request):
    spec = _spec_from_body(body)
    actor = request_identity(request).project_name or ""
    try:
        row = service.update_strategy(strategy_id, spec, origin="ui", actor=actor)
    except StrategyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail=f"unknown strategy '{strategy_id}'")
    return {"strategy": row}


@router.delete("/{strategy_id}", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))])
def delete_strategy(strategy_id: str):
    if not service.delete_strategy(strategy_id):
        raise HTTPException(status_code=404, detail=f"unknown strategy '{strategy_id}'")
    return {"status": "deleted", "strategy_id": strategy_id}


@router.get("/{strategy_id}/versions", dependencies=[Depends(require_scope(SCOPE_READ))])
def strategy_versions(strategy_id: str, limit: int = Query(50, ge=1, le=500)):
    if not service.get_strategy(strategy_id):
        raise HTTPException(status_code=404, detail=f"unknown strategy '{strategy_id}'")
    return {"versions": versions.list_versions(strategy_id, limit)}


@router.get(
    "/{strategy_id}/versions/{version}", dependencies=[Depends(require_scope(SCOPE_READ))]
)
def strategy_version(strategy_id: str, version: int):
    row = versions.get_version(strategy_id, version)
    if not row:
        raise HTTPException(
            status_code=404, detail=f"unknown version {version} for '{strategy_id}'"
        )
    return {"version": row}


@router.post(
    "/{strategy_id}/versions/{version}/restore",
    dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))],
)
def restore_strategy_version(strategy_id: str, version: int):
    try:
        row = versions.restore_version(strategy_id, version)
    except StrategyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(
            status_code=404, detail=f"unknown version {version} for '{strategy_id}'"
        )
    return {"strategy": row, "restored_version": version}


@router.get("/{strategy_id}/logs", dependencies=[Depends(require_scope(SCOPE_READ))])
def strategy_logs(
    strategy_id: str, scope: str = "", limit: int = Query(100, ge=1, le=500)
):
    return {"logs": activity.list_logs(strategy_id, scope, limit)}


@router.post("/{strategy_id}/preview", dependencies=[Depends(require_scope(SCOPE_READ))])
def preview_strategy(strategy_id: str, body: PreviewBody, request: Request):
    """Evaluate the strategy over a window and report what it would hold."""
    row = service.get_strategy(strategy_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown strategy '{strategy_id}'")
    spec = service.row_to_spec(row)
    if spec.engine == "code":
        ident = request_identity(request)
        if is_required() and ident.source == "anonymous":
            raise HTTPException(status_code=401, detail="Missing or invalid API token.")
        if is_required() and not ident.has_scope(SCOPE_STRATEGY_WRITE):
            raise HTTPException(
                status_code=403, detail="Code preview requires the 'register' scope"
            )
        if body.start_date:
            try:
                date.fromisoformat(body.start_date)
            except ValueError:
                raise HTTPException(
                    status_code=400, detail=f"invalid date '{body.start_date}'"
                ) from None
        if body.end_date:
            try:
                date.fromisoformat(body.end_date)
            except ValueError:
                raise HTTPException(
                    status_code=400, detail=f"invalid date '{body.end_date}'"
                ) from None
        job_id = jobs.new_job_id("cj-preview")
        dedupe = (
            f"preview:{strategy_id}:{body.start_date}:{body.end_date}:{int(body.top)}"
        )
        try:
            jobs.enqueue_job(
                job_id,
                "strategy_preview",
                factor_name=strategy_id,
                total=1,
                params={
                    "strategy_id": strategy_id,
                    "start_date": body.start_date,
                    "end_date": body.end_date,
                    "top": int(body.top),
                },
                dedupe_key=dedupe,
                priority=60,
            )
        except jobs.JobConflict as exc:
            return JSONResponse(
                status_code=202,
                content={"status": "queued", "job_id": exc.job_id, "deduplicated": True},
            )
        worker.submit(job_id)
        return JSONResponse(
            status_code=202, content={"status": "queued", "job_id": job_id}
        )
    try:
        result = service.compute_signal(
            spec,
            start=date.fromisoformat(body.start_date) if body.start_date else None,
            end=date.fromisoformat(body.end_date) if body.end_date else None,
        )
    except StrategyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning("strategy preview failed: %s", exc)
        raise HTTPException(status_code=503, detail="market data unavailable") from exc

    return {"strategy_id": strategy_id, **service.preview_payload(result, body.top)}


__all__ = ["router"]
