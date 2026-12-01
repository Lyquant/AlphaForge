"""Factor pool API — a factor set bound to one market/universe/interval."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.auth_tokens import SCOPE_FACTOR_WRITE, SCOPE_READ, require_scope
from backend.factors import pool_optimize, pools

router = APIRouter(tags=["factor-pools"])


class PoolMemberBody(BaseModel):
    factor_name: str
    weight: float = 1.0
    direction: str = "higher_is_long"


class PoolBody(BaseModel):
    name: str
    description: str = ""
    market: str = "cn_a"
    universe: str = "stocks"
    interval: str = "1d"
    weighting: str = "equal"
    normalization: str = "cs_zscore"
    transform: str = "none"
    members: list[PoolMemberBody] = Field(default_factory=list)


class PoolUpdateBody(BaseModel):
    name: str | None = None
    description: str | None = None
    market: str | None = None
    universe: str | None = None
    interval: str | None = None
    weighting: str | None = None
    normalization: str | None = None
    transform: str | None = None
    members: list[PoolMemberBody] | None = None
    note: str = "updated"


class EvaluateBody(BaseModel):
    start: str = ""
    end: str = ""
    forward_period: int = 1


class OptimizeBody(BaseModel):
    method: str = "max_icir"
    apply: bool = False
    note: str = ""


def _date(value: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"invalid date '{value}'") from None


def _pool_or_404(pool_id: str, version: int | None = None) -> dict:
    pool = pools.get_pool(pool_id, version)
    if not pool:
        raise HTTPException(status_code=404, detail=f"unknown factor pool '{pool_id}'")
    return pool


@router.get("/pools", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_factor_pools():
    return {"pools": pools.list_pools()}


@router.post("/pools", dependencies=[Depends(require_scope(SCOPE_FACTOR_WRITE))])
def create_factor_pool(body: PoolBody):
    try:
        pool = pools.create_pool(
            body.name,
            description=body.description,
            market=body.market,
            universe=body.universe,
            interval=body.interval,
            weighting=body.weighting,
            normalization=body.normalization,
            transform=body.transform,
            members=[member.model_dump() for member in body.members],
        )
    except pools.PoolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"pool": pool}


@router.get("/pools/{pool_id}", dependencies=[Depends(require_scope(SCOPE_READ))])
def get_factor_pool(pool_id: str, version: int = 0):
    return {"pool": _pool_or_404(pool_id, version or None)}


@router.put("/pools/{pool_id}", dependencies=[Depends(require_scope(SCOPE_FACTOR_WRITE))])
def update_factor_pool(pool_id: str, body: PoolUpdateBody):
    _pool_or_404(pool_id)
    try:
        pool = pools.update_pool(
            pool_id,
            name=body.name,
            description=body.description,
            market=body.market,
            universe=body.universe,
            interval=body.interval,
            weighting=body.weighting,
            normalization=body.normalization,
            transform=body.transform,
            members=(
                [member.model_dump() for member in body.members]
                if body.members is not None
                else None
            ),
            note=body.note,
        )
    except pools.PoolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"pool": pool}


@router.delete("/pools/{pool_id}", dependencies=[Depends(require_scope(SCOPE_FACTOR_WRITE))])
def delete_factor_pool(pool_id: str):
    if not pools.delete_pool(pool_id):
        raise HTTPException(status_code=404, detail=f"unknown factor pool '{pool_id}'")
    return {"deleted": True, "pool_id": pool_id}


@router.get("/pools/{pool_id}/versions", dependencies=[Depends(require_scope(SCOPE_READ))])
def factor_pool_versions(pool_id: str):
    _pool_or_404(pool_id)
    return {"versions": pools.list_versions(pool_id)}


@router.get(
    "/pools/{pool_id}/versions/{version}",
    dependencies=[Depends(require_scope(SCOPE_READ))],
)
def factor_pool_version(pool_id: str, version: int):
    return {"pool": _pool_or_404(pool_id, version)}


@router.post(
    "/pools/{pool_id}/restore/{version}",
    dependencies=[Depends(require_scope(SCOPE_FACTOR_WRITE))],
)
def restore_factor_pool(pool_id: str, version: int):
    _pool_or_404(pool_id)
    try:
        pool = pools.restore_version(pool_id, version)
    except pools.PoolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"pool": pool}


@router.post(
    "/pools/{pool_id}/evaluate",
    dependencies=[Depends(require_scope(SCOPE_READ))],
)
def evaluate_factor_pool(pool_id: str, body: EvaluateBody | None = None):
    _pool_or_404(pool_id)
    payload = body or EvaluateBody()
    try:
        return pools.evaluate_pool(
            pool_id,
            start=_date(payload.start),
            end=_date(payload.end),
            forward_period=max(1, int(payload.forward_period)),
        )
    except pools.PoolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.post(
    "/pools/{pool_id}/optimize",
    dependencies=[Depends(require_scope(SCOPE_FACTOR_WRITE))],
)
def optimize_factor_pool(pool_id: str, body: OptimizeBody | None = None):
    """Suggest (and optionally apply) IC-covariance / risk-parity weights."""
    _pool_or_404(pool_id)
    payload = body or OptimizeBody()
    try:
        return pool_optimize.optimize_pool(
            pool_id,
            method=payload.method,
            apply=payload.apply,
            note=payload.note,
        )
    except pools.PoolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


__all__ = ["router"]
