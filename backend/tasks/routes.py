"""Task management API — task CRUD and dispatch to training workers.

PostgreSQL only. Tasks are queued; training workers poll and execute them.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from backend.core.db import execute, execute_one, query

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


class TaskCreate(BaseModel):
    name: str
    type: str = Field(..., description="Task type: training, backtest, hpo, factor_mining, factor_testing, data_update")
    params: dict = Field(default_factory=dict)
    env: str | None = Field(default=None, description="Training env name: rl, qlib, optuna, factor. Auto-inferred from type if not set.")
    priority: int = Field(default=0, ge=-10, le=10)


class TaskResponse(BaseModel):
    id: str
    name: str
    type: str
    env: str | None = None
    status: str
    progress: float
    created_at: str
    started_at: str | None = None
    completed_at: str | None = None
    duration_seconds: float | None = None
    priority: int = 0
    params: dict = Field(default_factory=dict)
    metrics: dict | None = None
    error: str | None = None


class TaskStatsByType(BaseModel):
    type: str
    total: int
    running: int
    completed: int
    failed: int


class TaskStats(BaseModel):
    total_tasks: int
    by_type: list[TaskStatsByType]
    by_status: dict[str, int]
    recent_completed: int
    avg_duration_by_type: dict[str, float]


class TaskDetailResponse(TaskResponse):
    results: dict | None = None


_TYPE_TO_ENV: dict[str, str] = {
    "training": "rl",
    "backtest": "qlib",
    "hpo": "optuna",
    "factor_mining": "factor",
    "factor_testing": "factor",
}


def _row_to_task(row: dict) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "type": row["type"],
        "env": row.get("env"),
        "status": row["status"],
        "progress": row["progress"],
        "created_at": row["created_at"].isoformat() if hasattr(row.get("created_at"), "isoformat") else str(row["created_at"]),
        "started_at": row["started_at"].isoformat() if row.get("started_at") and hasattr(row["started_at"], "isoformat") else (str(row["started_at"]) if row.get("started_at") else None),
        "completed_at": row["completed_at"].isoformat() if row.get("completed_at") and hasattr(row["completed_at"], "isoformat") else (str(row["completed_at"]) if row.get("completed_at") else None),
        "duration_seconds": row["duration_seconds"],
        "priority": row["priority"],
        "params": json.loads(row["params_json"]) if isinstance(row.get("params_json"), str) else (row.get("params_json") or {}),
        "metrics": json.loads(row["metrics_json"]) if isinstance(row.get("metrics_json"), str) else (row.get("metrics_json")),
        "error": row.get("error"),
        "results": None,
    }


def get_task(task_id: str) -> dict | None:
    row = execute_one("SELECT * FROM tasks WHERE id = %s", (task_id,))
    return _row_to_task(row) if row else None


def list_tasks(type_filter: str | None, status_filter: str | None) -> list[dict]:
    sql = "SELECT * FROM tasks WHERE 1=1"
    params: list = []
    if type_filter:
        sql += " AND type = %s"
        params.append(type_filter)
    if status_filter:
        sql += " AND status = %s"
        params.append(status_filter)
    sql += " ORDER BY created_at DESC"
    rows = query(sql, tuple(params))
    return [_row_to_task(r) for r in rows]


def insert_task(task: dict) -> None:
    execute(
        """INSERT INTO tasks
        (id, name, type, env, status, progress, priority, params_json, metrics_json, error, created_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            task["id"], task["name"], task["type"], task.get("env"),
            task["status"], task["progress"], task["priority"],
            json.dumps(task.get("params", {})),
            json.dumps(task.get("metrics")),
            task.get("error", ""),
            task["created_at"],
        ),
    )


def update_task(task: dict) -> None:
    execute(
        """UPDATE tasks SET
        status=%s, progress=%s, started_at=%s, completed_at=%s,
        duration_seconds=%s, params_json=%s, metrics_json=%s, error=%s
        WHERE id=%s""",
        (
            task["status"], task["progress"],
            task.get("started_at"),
            task.get("completed_at"),
            task.get("duration_seconds"),
            json.dumps(task.get("params", {})),
            json.dumps(task.get("metrics")),
            task.get("error", ""),
            task["id"],
        ),
    )


def _infer_env(task_type: str, params: dict) -> str:
    env = _TYPE_TO_ENV.get(task_type, "rl")
    if task_type == "training" and params.get("model") in ("qlib",):
        env = "qlib"
    return env


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------

def _compute_stats(all_tasks: list[dict]) -> TaskStats:
    now = datetime.now(UTC)

    types: dict[str, dict[str, int]] = {}
    for t in all_tasks:
        tt = t["type"]
        if tt not in types:
            types[tt] = {"total": 0, "running": 0, "completed": 0, "failed": 0}
        types[tt]["total"] += 1
        s = t["status"]
        if s == "running":
            types[tt]["running"] += 1
        elif s == "completed":
            types[tt]["completed"] += 1
        elif s == "failed":
            types[tt]["failed"] += 1

    by_type = [TaskStatsByType(type=k, **v) for k, v in sorted(types.items())]

    status_counts: dict[str, int] = {}
    for t in all_tasks:
        status_counts[t["status"]] = status_counts.get(t["status"], 0) + 1

    recent = sum(
        1 for t in all_tasks
        if t["status"] == "completed"
        and t["completed_at"]
        and (now - datetime.fromisoformat(t["completed_at"])).total_seconds() < 86400
    )

    duration_sums: dict[str, list[float]] = {}
    for t in all_tasks:
        if t["duration_seconds"] is not None:
            duration_sums.setdefault(t["type"], []).append(t["duration_seconds"])
    avg_duration = {k: round(sum(v) / len(v)) for k, v in duration_sums.items()}

    return TaskStats(
        total_tasks=len(all_tasks),
        by_type=by_type,
        by_status=status_counts,
        recent_completed=recent,
        avg_duration_by_type=avg_duration,
    )


def task_stats() -> TaskStats:
    rows = query("SELECT * FROM tasks")
    all_tasks = [_row_to_task(r) for r in rows]
    return _compute_stats(all_tasks)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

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
    task = get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
    if task["status"] not in ("running", "queued"):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot cancel task in '{task['status']}' state",
        )
    task["status"] = "cancelled"
    task["completed_at"] = datetime.now(UTC).isoformat()
    update_task(task)
    logger.info("Task %s cancelled", task_id)
    return {"status": "ok", "task_id": task_id, "message": "Task cancelled"}


@router.post("/{task_id}/retry", response_model=TaskResponse)
async def retry_task_endpoint(task_id: str):
    original = get_task(task_id)
    if not original:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
    if original["status"] != "failed":
        raise HTTPException(
            status_code=400,
            detail=f"Can only retry failed tasks (current status: '{original['status']}')",
        )

    new_id = f"{task_id}-retry"
    counter = 1
    while get_task(new_id):
        counter += 1
        new_id = f"{task_id}-retry-{counter}"

    now = datetime.now(UTC)
    new_task = {
        "id": new_id,
        "name": f"{original['name']} (retry)",
        "type": original["type"],
        "env": original.get("env"),
        "status": "queued",
        "progress": 0,
        "created_at": now.isoformat(),
        "started_at": None,
        "completed_at": None,
        "duration_seconds": None,
        "priority": original.get("priority", 0),
        "params": original.get("params", {}),
        "metrics": None,
        "error": None,
        "results": None,
    }
    insert_task(new_task)
    logger.info("Retried task %s as %s", task_id, new_id)
    return TaskResponse(**new_task)


@router.post("", response_model=TaskResponse, status_code=201)
async def create_task_endpoint(body: TaskCreate):
    task_id = f"{body.type[:2].upper()}-{uuid.uuid4().hex[:6].upper()}"
    now = datetime.now(UTC)
    env_name = body.env or _infer_env(body.type, body.params)
    task = {
        "id": task_id,
        "name": body.name,
        "type": body.type,
        "env": env_name,
        "status": "queued",
        "progress": 0,
        "created_at": now.isoformat(),
        "started_at": None,
        "completed_at": None,
        "duration_seconds": None,
        "priority": body.priority,
        "params": body.params,
        "metrics": None,
        "error": None,
        "results": None,
    }
    insert_task(task)

    nodes = query("SELECT id FROM training_nodes WHERE status IN ('online', 'busy') ORDER BY last_heartbeat DESC LIMIT 1")
    if not nodes:
        logger.warning("No training worker online — task %s will wait in queue", task_id)
    logger.info("Task %s queued (env=%s, type=%s, priority=%d)",
                task_id, env_name, body.type, body.priority)

    return TaskResponse(**task)
