"""Task management API — task CRUD and dispatch to training workers.

PostgreSQL only. Tasks are queued; training workers poll and execute them.
"""
from __future__ import annotations

import logging

from backend.tasks.models import TaskCreate, TaskResponse, TaskDetailResponse, TaskStats
from backend.tasks.service import create_task, get_task, list_tasks, cancel_task, retry_task, task_stats

logger = logging.getLogger(__name__)

from fastapi import APIRouter, HTTPException, Query

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


@router.get("", response_model=list[TaskResponse])
async def list_tasks_endpoint(
    type: str | None = Query(None, description="Filter by task type"),
    status: str | None = Query(None, description="Filter by status"),
):
    return [TaskResponse(**t) for t in list_tasks(type, status)]


@router.get("/stats", response_model=TaskStats)
async def task_stats_endpoint():
    return task_stats()


@router.get("/{task_id}", response_model=TaskDetailResponse)
async def get_task_endpoint(task_id: str):
    task = get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
    return TaskDetailResponse(**task)


@router.post("/{task_id}/cancel")
async def cancel_task_endpoint(task_id: str):
    result = cancel_task(task_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
    return result


@router.post("/{task_id}/retry", response_model=TaskResponse)
async def retry_task_endpoint(task_id: str):
    task = retry_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
    return task


@router.post("", response_model=TaskResponse, status_code=201)
async def create_task_endpoint(body: TaskCreate):
    return create_task(body)
