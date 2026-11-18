"""Strategies API — the strategy registry and its signal preview."""

from __future__ import annotations

import logging
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.auth_tokens import SCOPE_READ, SCOPE_REGISTER, require_scope
from backend.strategies import service
from backend.strategies.spec import SPEC_SCHEMA, StrategyError, StrategySpec

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/strategy", tags=["strategy"])


class StrategyBody(BaseModel):
    name: str
    expression: str
    description: str = ""
    market: str = "cn_a"
    universe: str = "stocks"
    interval: str = "1d"
    factor_name: str = ""
    direction: str = "higher_is_long"
    rebalance: str = "weekly"
    selection: dict = Field(default_factory=dict)
    weighting: str = "equal"
    constraints: dict = Field(default_factory=dict)
    cost_model: dict = Field(default_factory=dict)


class PreviewBody(BaseModel):
    start_date: str = ""
    end_date: str = ""
    top: int = 10


def _spec_from_body(body: StrategyBody) -> StrategySpec:
    return StrategySpec.from_dict(body.model_dump())


@router.get("/schema", dependencies=[Depends(require_scope(SCOPE_READ))])
def strategy_schema():
    """The specification vocabulary (directions, rebalances, weightings, defaults)."""
    return SPEC_SCHEMA


@router.get("/", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_strategies(status: str = ""):
    rows = service.list_strategies(status)
    return {"strategies": rows, "total": len(rows)}


@router.post("/", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def create_strategy(body: StrategyBody):
    spec = _spec_from_body(body)
    try:
        row = service.create_strategy(spec)
    except StrategyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"strategy": row}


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


@router.put("/{strategy_id}", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def update_strategy(strategy_id: str, body: StrategyBody):
    spec = _spec_from_body(body)
    try:
        row = service.update_strategy(strategy_id, spec)
    except StrategyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail=f"unknown strategy '{strategy_id}'")
    return {"strategy": row}


@router.delete("/{strategy_id}", dependencies=[Depends(require_scope(SCOPE_REGISTER))])
def delete_strategy(strategy_id: str):
    if not service.delete_strategy(strategy_id):
        raise HTTPException(status_code=404, detail=f"unknown strategy '{strategy_id}'")
    return {"status": "deleted", "strategy_id": strategy_id}


@router.post("/{strategy_id}/preview", dependencies=[Depends(require_scope(SCOPE_READ))])
def preview_strategy(strategy_id: str, body: PreviewBody):
    """Evaluate the strategy over a window and report what it would hold."""
    row = service.get_strategy(strategy_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown strategy '{strategy_id}'")
    spec = service.row_to_spec(row)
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

    weights = result.weights
    holdings = weights.index
    counts = (weights > 0).sum(axis=1)
    last = weights.iloc[-1] if len(weights) else weights
    selected = last[last > 0].sort_values(ascending=False)
    return {
        "strategy_id": strategy_id,
        "dates": [d.strftime("%Y-%m-%d") for d in holdings],
        "holding_counts": [int(c) for c in counts.tolist()],
        "latest_holdings": [
            {"ts_code": code, "weight": float(weight)}
            for code, weight in selected.head(max(1, body.top)).items()
        ],
        "latest_date": holdings[-1].strftime("%Y-%m-%d") if len(holdings) else None,
    }


__all__ = ["router"]
