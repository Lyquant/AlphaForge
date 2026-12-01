"""Feedback, learning and long-task routes for the research assistant."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from backend.agent import assistant, learning, tasks
from backend.auth_tokens import (
    SCOPE_AGENT_ADMIN,
    SCOPE_READ,
    SCOPE_STRATEGY_WRITE,
    request_identity,
    require_scope,
)

router = APIRouter(prefix="/api/agent", tags=["assistant"])


class FeedbackBody(BaseModel):
    rating: str = Field(pattern="^(up|down)$")
    note: str = Field(default="", max_length=2000)


class LessonBody(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    kind: str = "lesson"
    scope: str = ""
    layer: str = "project"
    confidence: float = 0.6


class TaskBody(BaseModel):
    goal: str = Field(min_length=1, max_length=8000)
    title: str = Field(default="", max_length=120)
    max_steps: int = 0
    max_tokens: int = 0
    model_key: str = ""
    model: str = Field(default="", max_length=200)


class GuidanceBody(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


def _project(request: Request) -> str:
    return request_identity(request).project_name or "anonymous"


def _own_thread(thread_id: str, project: str) -> dict:
    thread = assistant.get_thread(thread_id)
    if not thread or str(thread.get("project") or "") != project:
        raise HTTPException(status_code=404, detail=f"unknown session '{thread_id}'")
    return thread


def _own_task(task_id: str, project: str) -> dict:
    row = tasks.get_task(task_id)
    if not row or str(row.get("project") or "") != project:
        raise HTTPException(status_code=404, detail=f"unknown task '{task_id}'")
    return row


@router.post(
    "/turns/{turn_id}/feedback",
    dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))],
)
def turn_feedback(turn_id: str, body: FeedbackBody, request: Request):
    try:
        episode = learning.feedback(
            turn_id, _project(request), body.rating, body.note
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"episode": episode}


@router.get("/learning", dependencies=[Depends(require_scope(SCOPE_READ))])
def read_learning(request: Request):
    return learning.learning_overview(_project(request))


@router.post(
    "/learning/lessons",
    dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))],
    status_code=201,
)
def add_lesson(body: LessonBody, request: Request):
    kind = body.kind.strip().lower()
    if kind not in ("lesson", "preference"):
        raise HTTPException(status_code=400, detail="kind must be lesson or preference")
    try:
        row = learning.remember_lesson(
            _project(request),
            scope=body.scope,
            layer=body.layer,
            kind=kind,
            content=body.content,
            confidence=body.confidence,
            source="user",
            status="active",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"lesson": row}


@router.post(
    "/learning/lessons/{lesson_id}/approve",
    dependencies=[Depends(require_scope(SCOPE_AGENT_ADMIN))],
)
def approve_lesson(lesson_id: int, request: Request):
    try:
        row = learning.decide_lesson(
            lesson_id,
            _project(request),
            approve=True,
            actor=request_identity(request).source or "operator",
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"lesson": row}


@router.post(
    "/learning/lessons/{lesson_id}/reject",
    dependencies=[Depends(require_scope(SCOPE_AGENT_ADMIN))],
)
def reject_lesson(lesson_id: int, request: Request):
    try:
        row = learning.decide_lesson(
            lesson_id,
            _project(request),
            approve=False,
            actor=request_identity(request).source or "operator",
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"lesson": row}


@router.get(
    "/threads/{thread_id}/tasks", dependencies=[Depends(require_scope(SCOPE_READ))]
)
def list_tasks(thread_id: str, request: Request):
    project = _project(request)
    _own_thread(thread_id, project)
    return {"tasks": tasks.list_tasks(thread_id, project)}


@router.post(
    "/threads/{thread_id}/tasks",
    dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))],
    status_code=201,
)
def create_task(thread_id: str, body: TaskBody, request: Request):
    project = _project(request)
    thread = _own_thread(thread_id, project)
    try:
        row = tasks.create_task(
            project=project,
            scope=str(thread.get("scope") or ""),
            strategy_id=str(thread.get("strategy_id") or ""),
            thread_id=thread_id,
            goal=body.goal,
            max_steps=body.max_steps,
            max_tokens=body.max_tokens,
            model_key=body.model_key,
            model=body.model,
            title=body.title,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"task": row}


@router.get("/tasks/{task_id}", dependencies=[Depends(require_scope(SCOPE_READ))])
def read_task(task_id: str, request: Request):
    return {"task": _own_task(task_id, _project(request))}


def _task_action(task_id: str, request: Request, action: str) -> dict:
    project = _project(request)
    _own_task(task_id, project)
    try:
        if action == "pause":
            return {"task": tasks.pause_task(task_id, project)}
        if action == "resume":
            return {"task": tasks.resume_task(task_id, project)}
        if action == "cancel":
            return {"task": tasks.cancel_task(task_id, project)}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    raise HTTPException(status_code=400, detail="unknown task action")


@router.post(
    "/tasks/{task_id}/pause",
    dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))],
)
def pause_task(task_id: str, request: Request):
    return _task_action(task_id, request, "pause")


@router.post(
    "/tasks/{task_id}/resume",
    dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))],
)
def resume_task(task_id: str, request: Request):
    return _task_action(task_id, request, "resume")


@router.post(
    "/tasks/{task_id}/cancel",
    dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))],
)
def cancel_task(task_id: str, request: Request):
    return _task_action(task_id, request, "cancel")


@router.post(
    "/tasks/{task_id}/guidance",
    dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))],
)
def add_guidance(task_id: str, body: GuidanceBody, request: Request):
    project = _project(request)
    _own_task(task_id, project)
    try:
        return {"task": tasks.add_guidance(task_id, project, body.text)}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post(
    "/tasks/{task_id}/tick",
    dependencies=[Depends(require_scope(SCOPE_STRATEGY_WRITE))],
)
def tick_task(task_id: str, request: Request):
    project = _project(request)
    _own_task(task_id, project)
    try:
        tasks.tick_now(task_id, project)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"status": "queued", "task_id": task_id}


__all__ = ["router"]
