"""Routes for the per-tab research assistant.

A tab is a project, so every scope gets its own thread and its own tool set:

* `/api/strategy/{id}/assistant…` — a strategy workbench (reads versions,
  saves a new one, queues backtests and sweeps).
* `/api/chart/{market}/{symbol}/assistant…` — a chart tab (reads bars,
  indicators and quotes; cannot change anything).

Both share the turn job, the transcript and the `assistant` realtime topic.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from backend.agent import assistant, definitions, llm, model_catalog, settings
from backend.auth_tokens import (
    SCOPE_READ,
    SCOPE_STRATEGY_WRITE,
    request_identity,
    require_scope,
)
from backend.core import db
from backend.markets import spec as market_spec
from backend.strategies import service

logger = logging.getLogger(__name__)

strategy_router = APIRouter(prefix="/api/strategy", tags=["assistant"])
chart_router = APIRouter(prefix="/api/chart", tags=["assistant"])


class TurnBody(BaseModel):
    prompt: str = Field(min_length=1, max_length=8000)
    # What the tab is showing, so the assistant can answer about it.
    context: str = Field(default="", max_length=2000)
    model_key: str = ""
    model: str = Field(default="", max_length=200)
    reasoning: str = Field(default="", max_length=16)


class ChartTurnBody(TurnBody):
    interval: str = "1d"


def _project(request: Request) -> str:
    return request_identity(request).project_name or "anonymous"


def _payload(scope: str, strategy_id: str, project: str, after_id: int, limit: int) -> dict:
    kind, _parts = assistant.parse_scope(scope)
    agent = definitions.for_scope(kind)
    settings = llm.config(str(agent.get("model_key") or ""))
    thread = assistant.thread_for(scope, project)
    payload: dict = {
        "agent": {
            "key": agent.get("agent_key") or "",
            "name": agent.get("name") or "",
            "model": agent.get("model") or settings["model"],
            "memory_enabled": bool(agent.get("memory_enabled", True)),
            "approval_mode": agent.get("approval_mode") or "auto",
        },
        "configured": settings["configured"],
        "provider": settings["provider"],
        "model": settings["model"],
        "scope": scope,
        "thread": thread,
        "turns": [],
        "steps": [],
        "next_after_id": int(after_id or 0),
        "active_turn": None,
        "pending_approval": None,
        "context": {},
    }
    if thread:
        thread_id = str(thread["thread_id"])
        steps = assistant.list_steps(thread_id, after_id=after_id, limit=limit)
        payload["steps"] = steps
        payload["next_after_id"] = int(steps[-1]["id"]) if steps else int(after_id or 0)
        payload["turns"] = assistant.list_turns(thread_id, limit=10)
        active = assistant.active_turn(thread_id)
        payload["active_turn"] = active
        payload["context"] = assistant.context_stats(thread_id, settings)
        if active and str(active.get("status")) == "awaiting_approval":
            rows = db.query(
                "SELECT payload FROM agent_steps WHERE turn_id=%s "
                "AND kind='approval_request' ORDER BY id DESC LIMIT 1",
                (active.get("turn_id"),),
            )
            payload["pending_approval"] = rows[0]["payload"] if rows else None
    return payload


def _start(scope: str, project: str, body: TurnBody, **fields) -> dict:
    if body.model_key and not settings.get_model(body.model_key):
        raise HTTPException(status_code=400, detail=f"unknown model '{body.model_key}'")
    model = body.model
    if model and not body.model_key:
        raise HTTPException(
            status_code=400, detail="a model id must be sent together with its model_key"
        )
    if model and body.model_key:
        allowed = model_catalog.resolve_selection(body.model_key, model)
        if not allowed:
            raise HTTPException(
                status_code=400,
                detail=f"'{model}' is not served by the provider behind '{body.model_key}'",
            )
        model = allowed
    kind, _parts = assistant.parse_scope(scope)
    agent = definitions.for_scope(kind)
    effective_key = body.model_key or str(agent.get("model_key") or "")
    if not llm.configured(effective_key):
        raise HTTPException(
            status_code=409,
            detail="the assistant has no model configured (Settings → Assistant → Models)",
        )
    thread = assistant.thread_for(scope, project)
    if thread:
        active = assistant.active_turn(str(thread["thread_id"]))
        if active:
            raise HTTPException(
                status_code=409, detail=f"turn '{active['turn_id']}' is still running"
            )
    try:
        created = assistant.create_turn(
            scope=scope,
            project=project,
            prompt=body.prompt.strip(),
            context=body.context,
            model_key=body.model_key,
            model=model,
            reasoning=body.reasoning,
            **fields,
        )
    except assistant.TurnBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - surface a readable failure
        logger.warning("assistant turn failed to queue: %s", exc)
        raise HTTPException(status_code=503, detail="could not queue the assistant turn") from exc
    return {"status": "started", **created}


# ── Draft scope ──────────────────────────────────────────────────────────────
# A new-strategy session: a conversation with no strategy behind it. The agent
# collects the definition and `create_strategy` writes it; the thread is then
# moved onto the strategy, so the workbench opens on the same transcript.


def _draft_id(draft_id: str) -> str:
    value = str(draft_id or "").strip()
    if not value or len(value) > 80 or "/" in value:
        raise HTTPException(status_code=400, detail="a draft id is required")
    return value


@strategy_router.get(
    "/draft/{draft_id}/assistant", dependencies=[Depends(require_scope(SCOPE_READ))]
)
def read_draft_assistant(
    draft_id: str,
    request: Request,
    after_id: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=500),
):
    return _payload(
        assistant.draft_scope(_draft_id(draft_id)), "", _project(request), after_id, limit
    )


@strategy_router.post(
    "/draft/{draft_id}/assistant/turns",
    dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))],
    status_code=202,
)
def start_draft_turn(draft_id: str, body: TurnBody, request: Request):
    return _start(
        assistant.draft_scope(_draft_id(draft_id)),
        _project(request),
        body,
        strategy_id="",
        label=f"draft:{draft_id}",
    )


@strategy_router.post(
    "/draft/{draft_id}/assistant/turns/{turn_id}/cancel",
    dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))],
)
def cancel_draft_turn(draft_id: str, turn_id: str, request: Request):
    if not assistant.cancel_turn(
        turn_id,
        project=_project(request),
        scope=assistant.draft_scope(_draft_id(draft_id)),
    ):
        raise HTTPException(status_code=409, detail="that turn is not running")
    return {"status": "cancelled", "turn_id": turn_id}


# ── Strategy scope ───────────────────────────────────────────────────────────


@strategy_router.get(
    "/{strategy_id}/assistant", dependencies=[Depends(require_scope(SCOPE_READ))]
)
def read_strategy_assistant(
    strategy_id: str,
    request: Request,
    after_id: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=500),
):
    row = service.get_strategy(strategy_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown strategy '{strategy_id}'")
    return _payload(assistant.strategy_scope(strategy_id), strategy_id, _project(request), after_id, limit)


@strategy_router.post(
    "/{strategy_id}/assistant/turns",
    dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))],
    status_code=202,
)
def start_strategy_turn(strategy_id: str, body: TurnBody, request: Request):
    if not service.get_strategy(strategy_id):
        raise HTTPException(status_code=404, detail=f"unknown strategy '{strategy_id}'")
    return _start(
        assistant.strategy_scope(strategy_id),
        _project(request),
        body,
        strategy_id=strategy_id,
        label=strategy_id,
    )


@strategy_router.post(
    "/{strategy_id}/assistant/turns/{turn_id}/cancel",
    dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))],
)
def cancel_strategy_turn(strategy_id: str, turn_id: str, request: Request):
    if not assistant.cancel_turn(
        turn_id,
        project=_project(request),
        scope=assistant.strategy_scope(strategy_id),
    ):
        raise HTTPException(status_code=409, detail="that turn is not running")
    return {"status": "cancelled", "turn_id": turn_id}


# ── Chart scope ──────────────────────────────────────────────────────────────


def _chart_key(market: str, symbol: str) -> tuple[str, str]:
    try:
        key = market_spec.get_market(market).key
        return key, market_spec.normalize_symbol(key, symbol)
    except market_spec.MarketError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@chart_router.get(
    "/{market}/{symbol}/assistant", dependencies=[Depends(require_scope(SCOPE_READ))]
)
def read_chart_assistant(
    market: str,
    symbol: str,
    request: Request,
    interval: str = "1d",
    after_id: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=500),
):
    key, code = _chart_key(market, symbol)
    return _payload(assistant.chart_scope(key, code), "", _project(request), after_id, limit)


@chart_router.post(
    "/{market}/{symbol}/assistant/turns",
    dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))],
    status_code=202,
)
def start_chart_turn(market: str, symbol: str, body: ChartTurnBody, request: Request):
    key, code = _chart_key(market, symbol)
    try:
        market_spec.check_interval(key, body.interval or "1d")
    except market_spec.MarketError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return _start(
        assistant.chart_scope(key, code),
        _project(request),
        body,
        market=key,
        symbol=code,
        interval=body.interval or "1d",
        label=code,
    )


@chart_router.post(
    "/{market}/{symbol}/assistant/turns/{turn_id}/cancel",
    dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))],
)
def cancel_chart_turn(market: str, symbol: str, turn_id: str, request: Request):
    key, code = _chart_key(market, symbol)
    if not assistant.cancel_turn(
        turn_id,
        project=_project(request),
        scope=assistant.chart_scope(key, code),
    ):
        raise HTTPException(status_code=409, detail="that turn is not running")
    return {"status": "cancelled", "turn_id": turn_id}


__all__ = ["chart_router", "strategy_router"]
