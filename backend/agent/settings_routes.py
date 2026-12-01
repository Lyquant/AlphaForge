"""Settings, sessions and memory for the assistants.

The model is now a list of profiles (`agent_models`), one of them default; a
turn may name any of them. A project can open several sessions (threads), each
of which runs its own turn, so two tasks can progress at once.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from backend.agent import (
    assistant,
    catalog,
    definitions,
    discovery,
    embeddings,
    knowledge,
    llm,
    memory,
    model_catalog,
    schedule,
    settings,
    skills,
)
from backend.auth_tokens import (
    SCOPE_AGENT_ADMIN,
    SCOPE_READ,
    SCOPE_STRATEGY_WRITE,
    request_identity,
    require_scope,
)
from backend.core import db, jobs

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/agent", tags=["assistant"])


class GlobalSettingsBody(BaseModel):
    default_model_key: str = ""
    max_steps: int = 16
    turn_timeout: int = 600
    monthly_token_budget: int | None = None


class ModelBody(BaseModel):
    label: str = ""
    provider: str = "deepseek"
    model: str = ""
    base_url: str = ""
    credential_env: str = ""
    max_tokens: int = 8192
    context_window: int = 0
    price_in: float = 0
    price_out: float = 0
    reasoning_effort: str | None = None
    enabled: bool = True
    make_default: bool = False


class AgentBody(BaseModel):
    agent_key: str = ""
    name: str = ""
    scope_kind: str | None = None
    description: str | None = None
    system_prompt: str | None = None
    soul: str | None = None
    skills: list[str] | None = None
    tools: list[str] | None = None
    model: str | None = None
    model_key: str | None = None
    max_steps: int | None = None
    temperature: float | None = None
    memory_enabled: bool | None = None
    memory_limit: int | None = None
    approval_mode: str | None = None
    max_writes: int | None = None
    enabled: bool | None = None


class MemoryBody(BaseModel):
    scope: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=2000)
    layer: str = "project"
    pinned: bool = False


class MemoryPatch(BaseModel):
    content: str | None = None
    pinned: bool | None = None


class DocumentBody(BaseModel):
    scope: str = ""
    title: str = ""
    content: str = Field(min_length=1, max_length=200_000)
    source: str = "user"


class DocumentPatch(BaseModel):
    scope: str | None = None
    title: str | None = None
    content: str | None = Field(default=None, min_length=1, max_length=200_000)


class TriggerBody(BaseModel):
    trigger_id: str = ""
    scope: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=4000)
    every_minutes: int = 1440
    model_key: str = ""
    interval: str = "1d"
    enabled: bool = True


class SkillBody(BaseModel):
    name: str = ""
    description: str = ""
    scope_kind: str = "any"
    content: str = ""
    enabled: bool = True


class ThreadBody(BaseModel):
    scope: str = Field(min_length=1, max_length=200)
    title: str = ""
    strategy_id: str = ""


class ThreadPatch(BaseModel):
    title: str = ""


class TurnBody(BaseModel):
    prompt: str = Field(min_length=1, max_length=8000)
    context: str = Field(default="", max_length=2000)
    model_key: str = ""
    model: str = Field(default="", max_length=200)
    reasoning: str = Field(default="", max_length=16)
    interval: str = "1d"


def _project(request: Request) -> str:
    return request_identity(request).project_name or "anonymous"


# ── Model profiles and global limits ─────────────────────────────────────────


@router.get("/settings", dependencies=[Depends(require_scope(SCOPE_READ))])
def read_settings():
    globals_row = settings.load() or {}
    default_key = settings.default_model_key()
    models = settings.list_models()
    return {
        "settings": {
            "default_model_key": default_key or (models[0]["model_key"] if models else ""),
            "max_steps": int(globals_row.get("max_steps") or settings.DEFAULT_MAX_STEPS),
            "turn_timeout": int(
                globals_row.get("turn_timeout") or settings.DEFAULT_TURN_TIMEOUT
            ),
            "monthly_token_budget": int(globals_row.get("monthly_token_budget") or 0),
        },
        "models": models,
        "effective": settings.public(settings.effective(default_key)),
        "providers": list(settings.PROVIDERS),
        "defaults": {
            "models": settings.DEFAULT_MODELS,
            "base_urls": settings.DEFAULT_BASE_URLS,
            "credential_envs": settings.DEFAULT_CREDENTIAL_ENV,
        },
        "provider_catalog": settings.provider_catalog(),
    }


@router.put("/settings", dependencies=[Depends(require_scope(SCOPE_AGENT_ADMIN))])
def write_settings(body: GlobalSettingsBody):
    row = settings.save_global(body.model_dump(exclude_none=True))
    return {
        "settings": {
            key: row.get(key)
            for key in (
                "default_model_key",
                "max_steps",
                "turn_timeout",
                "monthly_token_budget",
            )
        }
    }


class DiscoverBody(BaseModel):
    provider: str = "deepseek"
    base_url: str = ""
    credential_env: str = ""


@router.post(
    "/models/discover", dependencies=[Depends(require_scope(SCOPE_AGENT_ADMIN))]
)
def discover_models(body: DiscoverBody):
    """Ask a provider which models it serves (values from the unsaved form)."""
    try:
        return discovery.discover(body.provider, body.base_url, body.credential_env)
    except discovery.DiscoverError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/providers", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_providers():
    return {"providers": settings.provider_catalog()}


@router.get("/models", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_models():
    return {
        "models": settings.list_models(),
        "default_model_key": settings.default_model_key(),
        "providers": list(settings.PROVIDERS),
        "defaults": {
            "models": settings.DEFAULT_MODELS,
            "base_urls": settings.DEFAULT_BASE_URLS,
            "credential_envs": settings.DEFAULT_CREDENTIAL_ENV,
        },
    }


@router.get("/model-catalog", dependencies=[Depends(require_scope(SCOPE_READ))])
def read_model_catalog():
    """Every model the configured providers serve, as one grouped list."""
    return model_catalog.catalog()


@router.post(
    "/models/{model_key}/discover", dependencies=[Depends(require_scope(SCOPE_AGENT_ADMIN))]
)
def discover_saved_model(model_key: str):
    row = settings.get_model(model_key)
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown model '{model_key}'")
    try:
        return discovery.discover(
            str(row.get("provider") or ""),
            str(row.get("base_url") or ""),
            str(row.get("credential_env") or ""),
        )
    except discovery.DiscoverError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/models/{model_key}", dependencies=[Depends(require_scope(SCOPE_AGENT_ADMIN))])
def write_model(model_key: str, body: ModelBody):
    try:
        row = settings.save_model(model_key, body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"model": row, "default_model_key": settings.default_model_key()}


@router.delete("/models/{model_key}", dependencies=[Depends(require_scope(SCOPE_AGENT_ADMIN))])
def remove_model(model_key: str):
    return {"deleted": settings.delete_model(model_key), "default_model_key": settings.default_model_key()}


@router.post(
    "/models/{model_key}/test", dependencies=[Depends(require_scope(SCOPE_AGENT_ADMIN))]
)
def test_model(model_key: str):
    profile = settings.effective(model_key)
    if not profile["configured"]:
        raise HTTPException(
            status_code=409, detail="no API key: set the credential environment variable first"
        )
    try:
        reply = llm.chat(
            [{"role": "user", "content": "Reply with the single word: OK"}], profile=profile
        )
    except llm.LLMError as exc:
        return {"ok": False, "model": profile["model"], "key": model_key, "error": str(exc)}
    return {
        "ok": True,
        "key": model_key,
        "model": profile["model"],
        "provider": profile["provider"],
        "reply": (reply.content or "")[:200],
        "usage": reply.usage,
    }


# ── Agent definitions ────────────────────────────────────────────────────────


@router.get("/definitions", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_definitions():
    return {
        "agents": definitions.list_all(),
        "tools": catalog.as_dicts(),
        "skills": skills.list_all(),
        "models": settings.list_models(),
        "memory_layers": list(memory.LAYERS),
    }


def _actor(request: Request) -> tuple[str, str]:
    identity = request_identity(request)
    project = identity.project_name or "anonymous"
    return project, identity.source or project


def _agent_payload(body: AgentBody, *, creating: bool = False) -> dict:
    payload = body.model_dump(exclude_unset=True)
    # None means "not provided" for every field except temperature, where an
    # explicit null clears the override.
    payload = {
        key: value
        for key, value in payload.items()
        if value is not None or key == "temperature"
    }
    if creating:
        payload.pop("agent_key", None)
    return payload


@router.post(
    "/definitions", dependencies=[Depends(require_scope(SCOPE_AGENT_ADMIN))], status_code=201
)
def create_definition(body: AgentBody, request: Request):
    project, actor = _actor(request)
    try:
        row = definitions.create(
            {
                "agent_key": body.agent_key,
                "name": body.name,
                "scope_kind": body.scope_kind or "strategy",
                "description": body.description or "",
                "system_prompt": body.system_prompt or "",
                "soul": body.soul or "",
                "skills": body.skills or [],
                "tools": body.tools,
                "model": body.model or "",
                "model_key": body.model_key or "",
                "max_steps": body.max_steps or 0,
                "temperature": body.temperature,
                "memory_enabled": body.memory_enabled if body.memory_enabled is not None else True,
                "memory_limit": body.memory_limit if body.memory_limit is not None else 20,
                "approval_mode": body.approval_mode or "auto",
                "max_writes": body.max_writes if body.max_writes is not None else 5,
                "enabled": body.enabled if body.enabled is not None else False,
            },
            origin="ui",
            actor=actor,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"agent": row, "project": project}


@router.put(
    "/definitions/{agent_key}", dependencies=[Depends(require_scope(SCOPE_AGENT_ADMIN))]
)
def write_definition(agent_key: str, body: AgentBody, request: Request):
    _project, actor = _actor(request)
    try:
        row = definitions.save(
            agent_key, _agent_payload(body), origin="ui", actor=actor
        )
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"agent": row}


@router.delete(
    "/definitions/{agent_key}", dependencies=[Depends(require_scope(SCOPE_AGENT_ADMIN))]
)
def delete_definition(agent_key: str):
    try:
        removed = definitions.remove(agent_key)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not removed:
        raise HTTPException(status_code=404, detail=f"unknown agent '{agent_key}'")
    return {"deleted": True, "agent_key": agent_key}


@router.post(
    "/definitions/{agent_key}/duplicate",
    dependencies=[Depends(require_scope(SCOPE_AGENT_ADMIN))],
    status_code=201,
)
def duplicate_definition(agent_key: str, body: AgentBody, request: Request):
    _project, actor = _actor(request)
    new_key = str(body.agent_key or "").strip()
    if not new_key:
        raise HTTPException(status_code=400, detail="agent_key is required for the copy")
    try:
        row = definitions.duplicate(
            agent_key, new_key, body.name or "", origin="ui", actor=actor
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"agent": row}


@router.post(
    "/definitions/{agent_key}/activate",
    dependencies=[Depends(require_scope(SCOPE_AGENT_ADMIN))],
)
def activate_definition(agent_key: str):
    row = definitions.activate(agent_key)
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown agent '{agent_key}'")
    return {"agent": row}


@router.get(
    "/definitions/{agent_key}/versions",
    dependencies=[Depends(require_scope(SCOPE_READ))],
)
def definition_versions(agent_key: str, limit: int = Query(50, ge=1, le=200)):
    if not definitions.get(agent_key):
        raise HTTPException(status_code=404, detail=f"unknown agent '{agent_key}'")
    return {"versions": definitions.list_versions(agent_key, limit)}


@router.get(
    "/definitions/{agent_key}/versions/{version}",
    dependencies=[Depends(require_scope(SCOPE_READ))],
)
def definition_version(agent_key: str, version: int):
    row = definitions.get_version(agent_key, version)
    if not row:
        raise HTTPException(status_code=404, detail=f"version {version} does not exist")
    return {"version": row}


@router.post(
    "/definitions/{agent_key}/versions/{version}/restore",
    dependencies=[Depends(require_scope(SCOPE_AGENT_ADMIN))],
)
def restore_definition(agent_key: str, version: int, request: Request):
    _project, actor = _actor(request)
    try:
        row = definitions.restore_version(agent_key, version, origin="ui", actor=actor)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"agent": row}


# ── Usage ────────────────────────────────────────────────────────────────────


@router.get("/usage", dependencies=[Depends(require_scope(SCOPE_READ))])
def agent_usage(request: Request, days: int = Query(30, ge=1, le=365)):
    project = _project(request)
    window = f"{int(days)} days"
    totals = db.query(
        """
        SELECT count(*) AS turns,
               count(*) FILTER (WHERE status='failed') AS failed,
               COALESCE(sum((usage->>'input_tokens')::bigint), 0) AS input_tokens,
               COALESCE(sum((usage->>'output_tokens')::bigint), 0) AS output_tokens,
               COALESCE(sum((usage->>'total_tokens')::bigint), 0) AS total_tokens,
               COALESCE(sum(cost_usd), 0) AS cost_usd,
               COALESCE(avg(latency_ms) FILTER (WHERE latency_ms > 0), 0) AS avg_latency_ms
          FROM agent_turns
         WHERE project=%s AND created_at > NOW() - %s::interval
        """,
        (project, window),
    )
    by_model = db.query(
        """
        SELECT COALESCE(NULLIF(agent_key, ''), 'unknown') AS agent_key,
               COALESCE(NULLIF(model, ''), 'unknown') AS model,
               count(*) AS turns,
               count(*) FILTER (WHERE status='failed') AS failed,
               COALESCE(sum((usage->>'input_tokens')::bigint), 0) AS input_tokens,
               COALESCE(sum((usage->>'output_tokens')::bigint), 0) AS output_tokens,
               COALESCE(sum((usage->>'total_tokens')::bigint), 0) AS total_tokens,
               COALESCE(sum(cost_usd), 0) AS cost_usd,
               COALESCE(avg(latency_ms) FILTER (WHERE latency_ms > 0), 0) AS avg_latency_ms
          FROM agent_turns
         WHERE project=%s AND created_at > NOW() - %s::interval
         GROUP BY 1, 2
         ORDER BY total_tokens DESC
        """,
        (project, window),
    )
    by_day = db.query(
        """
        SELECT to_char(date_trunc('day', created_at), 'YYYY-MM-DD') AS day,
               count(*) AS turns,
               COALESCE(sum((usage->>'total_tokens')::bigint), 0) AS total_tokens,
               COALESCE(sum(cost_usd), 0) AS cost_usd
          FROM agent_turns
         WHERE project=%s AND created_at > NOW() - %s::interval
         GROUP BY 1 ORDER BY 1
        """,
        (project, window),
    )
    return {
        "project": project,
        "days": int(days),
        "totals": totals[0] if totals else {},
        "by_model": by_model,
        "by_day": by_day,
    }


# ── Approval ────────────────────────────────────────────────────────────────


@router.post(
    "/turns/{turn_id}/approve", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))]
)
def approve_turn(turn_id: str, request: Request):
    project, actor = _actor(request)
    try:
        result = assistant.resolve_approval(turn_id, project, approve=True, actor=actor)
    except assistant.TurnNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return result


@router.post(
    "/turns/{turn_id}/deny", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))]
)
def deny_turn(turn_id: str, request: Request):
    project, actor = _actor(request)
    try:
        result = assistant.resolve_approval(turn_id, project, approve=False, actor=actor)
    except assistant.TurnNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return result


# ── Skills ───────────────────────────────────────────────────────────────────


@router.get("/skills", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_skills():
    return {"skills": skills.list_all()}


@router.put("/skills/{skill_key}", dependencies=[Depends(require_scope(SCOPE_AGENT_ADMIN))])
def write_skill(skill_key: str, body: SkillBody):
    try:
        row = skills.save(skill_key, body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"skill": row}


@router.delete("/skills/{skill_key}", dependencies=[Depends(require_scope(SCOPE_AGENT_ADMIN))])
def delete_skill(skill_key: str):
    return {"deleted": skills.remove(skill_key)}


# ── Sessions ─────────────────────────────────────────────────────────────────


def _own_thread(thread_id: str, project: str) -> dict:
    thread = assistant.get_thread(thread_id)
    if not thread or str(thread.get("project") or "") != project:
        raise HTTPException(status_code=404, detail=f"unknown session '{thread_id}'")
    return thread


@router.get("/threads", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_threads(
    request: Request, scope: str = Query(..., min_length=1), limit: int = Query(50, ge=1, le=200)
):
    return {"scope": scope, "threads": assistant.list_threads(scope, _project(request), limit)}


@router.post("/threads", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))], status_code=201)
def create_thread(body: ThreadBody, request: Request):
    thread_id = assistant.ensure_thread(
        body.scope, body.strategy_id, _project(request), body.title
    )
    return {"session": assistant.get_thread(thread_id)}


@router.get("/threads/{thread_id}", dependencies=[Depends(require_scope(SCOPE_READ))])
def read_thread(
    thread_id: str,
    request: Request,
    after_id: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=500),
):
    thread = _own_thread(thread_id, _project(request))
    return assistant.transcript(thread, after_id=after_id, limit=limit)


@router.patch(
    "/threads/{thread_id}", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))]
)
def patch_thread(thread_id: str, body: ThreadPatch, request: Request):
    _own_thread(thread_id, _project(request))
    return {"session": assistant.rename_thread(thread_id, body.title)}


@router.delete(
    "/threads/{thread_id}", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))]
)
def remove_thread(thread_id: str, request: Request):
    _own_thread(thread_id, _project(request))
    return {"deleted": assistant.delete_thread(thread_id)}


@router.post(
    "/threads/{thread_id}/clear", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))]
)
def clear_thread(thread_id: str, request: Request):
    """Drop the session's transcript and context (the `/clear` command)."""
    _own_thread(thread_id, _project(request))
    try:
        return assistant.clear_thread_context(thread_id, _project(request))
    except assistant.TurnBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/threads/{thread_id}/compact", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))]
)
def compact_thread(thread_id: str, request: Request):
    """Fold the session's history into its summary (the `/compact` command)."""
    _own_thread(thread_id, _project(request))
    try:
        return assistant.compact_thread(thread_id, _project(request))
    except assistant.TurnBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/threads/{thread_id}/turns",
    dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))],
    status_code=202,
)
def start_thread_turn(thread_id: str, body: TurnBody, request: Request):
    thread = _own_thread(thread_id, _project(request))
    if body.model_key and not settings.get_model(body.model_key):
        raise HTTPException(status_code=400, detail=f"unknown model '{body.model_key}'")
    kind, parts = assistant.parse_scope(str(thread.get("scope") or ""))
    agent = definitions.for_scope(kind)
    effective_key = body.model_key or str(agent.get("model_key") or "")
    if not llm.configured(effective_key):
        raise HTTPException(
            status_code=409,
            detail="that model has no API key configured (Settings → Assistant → models)",
        )
    active = assistant.active_turn(thread_id)
    if active:
        raise HTTPException(status_code=409, detail=f"turn '{active['turn_id']}' is still running")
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
    fields: dict = {
        "thread_id": thread_id,
        "model_key": body.model_key,
        "model": model,
        "reasoning": body.reasoning,
    }
    if kind == "chart":
        if len(parts) < 2:
            raise HTTPException(status_code=400, detail="the session scope is not a chart")
        fields.update(market=parts[0], symbol=parts[1], interval=body.interval or "1d", label=parts[1])
    else:
        fields.update(strategy_id=str(thread.get("strategy_id") or ""), label=str(thread.get("strategy_id") or ""))
    try:
        created = assistant.create_turn(
            scope=str(thread["scope"]),
            project=_project(request),
            prompt=body.prompt.strip(),
            context=body.context,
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


@router.post(
    "/threads/{thread_id}/cancel", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))]
)
def cancel_thread_turn(thread_id: str, request: Request):
    thread = _own_thread(thread_id, _project(request))
    active = assistant.active_turn(thread_id)
    if not active:
        raise HTTPException(status_code=409, detail="that session has no running turn")
    assistant.cancel_turn(
        str(active["turn_id"]),
        project=_project(request),
        scope=str(thread.get("scope") or ""),
    )
    return {"status": "cancelled", "turn_id": active["turn_id"]}


# ── Memory ───────────────────────────────────────────────────────────────────


@router.get("/memory", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_memory(
    request: Request,
    scope: str = Query(..., min_length=1),
    layer: str = "",
    query: str = "",
    limit: int = Query(50, ge=1, le=200),
):
    rows = memory.list_memories(scope, _project(request), query, limit, layer=layer)
    return {"scope": scope, "layer": layer or "all", "memories": rows, "total": len(rows)}


@router.post("/memory", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))])
def create_memory(body: MemoryBody, request: Request):
    try:
        row = memory.remember(
            body.scope,
            _project(request),
            body.content,
            layer=body.layer,
            source="user",
            pinned=body.pinned,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"memory": row}


def _own_memory(memory_id: int, project: str) -> dict:
    row = memory.get(memory_id)
    if not row or str(row.get("project") or "") != project:
        raise HTTPException(status_code=404, detail=f"unknown memory '{memory_id}'")
    return row


@router.patch(
    "/memory/{memory_id}", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))]
)
def patch_memory(memory_id: int, body: MemoryPatch, request: Request):
    _own_memory(memory_id, _project(request))
    payload = {key: value for key, value in body.model_dump().items() if value is not None}
    try:
        row = memory.update(memory_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown memory '{memory_id}'")
    return {"memory": row}


@router.delete(
    "/memory/{memory_id}", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))]
)
def delete_memory(memory_id: int, request: Request):
    _own_memory(memory_id, _project(request))
    return {"deleted": memory.forget(memory_id)}


# ── Knowledge ────────────────────────────────────────────────────────────────


@router.get("/documents", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_documents(
    request: Request, scope: str = "", limit: int = Query(50, ge=1, le=200)
):
    return {
        "documents": knowledge.list_documents(_project(request), scope, limit),
    }


@router.post(
    "/documents", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))], status_code=201
)
def create_document(body: DocumentBody, request: Request):
    try:
        row = knowledge.add(
            _project(request), body.scope, body.title, body.content, body.source
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"document": row}


@router.patch(
    "/documents/{document_id}", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))]
)
def patch_document(document_id: int, body: DocumentPatch, request: Request):
    try:
        row = knowledge.update(_project(request), document_id, body.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not row:
        raise HTTPException(status_code=404, detail=f"unknown document '{document_id}'")
    return {"document": row}


@router.delete(
    "/documents/{document_id}", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))]
)
def delete_document(document_id: int, request: Request):
    return {"deleted": knowledge.delete(_project(request), document_id)}


# ── Embeddings ───────────────────────────────────────────────────────────────


@router.get("/embeddings", dependencies=[Depends(require_scope(SCOPE_READ))])
def embedding_status(request: Request):
    return embeddings.status(_project(request))


@router.post(
    "/embeddings/reindex", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))]
)
def reindex_embeddings(request: Request):
    project = _project(request)
    job_id = jobs.new_job_id("idx")
    try:
        jobs.enqueue_job(
            job_id,
            "agent_reindex",
            params={"project": project},
            priority=80,
            project=project,
        )
    except Exception as exc:  # noqa: BLE001 - queue full or unavailable
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    from backend.core import worker

    worker.submit(job_id)
    return {
        "status": "queued",
        "job_id": job_id,
        "ready": embeddings.ready(),
        "embedding": embeddings.status(project),
    }


# ── Scheduled turns ──────────────────────────────────────────────────────────


@router.get("/triggers", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_triggers(request: Request):
    return {"triggers": schedule.list_triggers(_project(request))}


@router.post(
    "/triggers", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))], status_code=201
)
def save_trigger(body: TriggerBody, request: Request):
    try:
        row = schedule.save_trigger(_project(request), body.model_dump(), body.trigger_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"trigger": row}


@router.delete(
    "/triggers/{trigger_id}", dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))]
)
def delete_trigger(trigger_id: str, request: Request):
    return {"deleted": schedule.delete_trigger(_project(request), trigger_id)}


@router.post(
    "/triggers/{trigger_id}/run",
    dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))],
)
def run_trigger(trigger_id: str, request: Request):
    rows = db.query(
        "SELECT * FROM agent_triggers WHERE trigger_id=%s AND project=%s",
        (trigger_id, _project(request)),
    )
    if not rows:
        raise HTTPException(status_code=404, detail=f"unknown trigger '{trigger_id}'")
    try:
        created = schedule.run_trigger(rows[0])
    except assistant.TurnBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not created:
        raise HTTPException(status_code=409, detail="that session already has a running turn")
    return {"status": "started", **created}


__all__ = ["router"]
