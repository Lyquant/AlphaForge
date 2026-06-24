"""Task management API — task CRUD, dispatch health, and compute resource monitoring.

All task orchestration flows through this module: creation, dispatch to
compatible workers, progress tracking, and compute health monitoring.
"""
from __future__ import annotations

import json
import logging

from backend.tasks.models import TaskCreate, TaskResponse, TaskDetailResponse, TaskStats
from backend.tasks.service import create_task, get_task, list_tasks, cancel_task, retry_task, task_stats

logger = logging.getLogger(__name__)

from fastapi import APIRouter, HTTPException, Query

router = APIRouter(prefix="/api/tasks", tags=["tasks"])

# ── Env compatibility map (same as training_nodes._TYPE_TO_ENV) ──
_TYPE_TO_ENV: dict[str, str] = {
    "training": "rl",
    "backtest": "qlib",
    "hpo": "optuna",
    "factor_mining": "factor",
    "factor_testing": "factor",
    "factor_compute": "factor",
}


@router.get("", response_model=list[TaskResponse])
async def list_tasks_endpoint(
    type: str | None = Query(None, description="Filter by task type"),
    status: str | None = Query(None, description="Filter by status"),
):
    return [TaskResponse(**t) for t in list_tasks(type, status)]


@router.get("/stats", response_model=TaskStats)
async def task_stats_endpoint():
    return task_stats()


@router.get("/health")
async def task_health_endpoint():
    """Compute resource health — queue status, worker availability, env coverage.

    Integrates task queue monitoring with training node health, so the
    frontend can show a unified "compute health" view without needing
    the separate system health module.
    """
    from backend.core.db import query
    from backend.system.training_nodes import _node_envs, _node_compatible_task_types

    # ── Task queue health ──
    queue_rows = query(
        "SELECT type, status, COUNT(*) as cnt FROM tasks "
        "WHERE status IN ('queued', 'assigned', 'running') "
        "GROUP BY type, status ORDER BY type, status"
    )
    queue_by_type: dict[str, dict] = {}
    for r in (queue_rows or []):
        t = r["type"]
        if t not in queue_by_type:
            queue_by_type[t] = {"queued": 0, "assigned": 0, "running": 0, "required_env": _TYPE_TO_ENV.get(t, "unknown")}
        queue_by_type[t][r["status"]] = int(r["cnt"])

    # ── Worker node health ──
    node_rows = query(
        "SELECT id, name, hostname, status, envs, system_info, gpu_info, last_heartbeat, "
        "current_task_id, total_completed, total_failed FROM training_nodes ORDER BY name"
    )
    nodes = []
    online = 0
    busy = 0
    env_availability: dict[str, int] = {}  # env → online count
    for n in (node_rows or []):
        envs = json.loads(n["envs"]) if isinstance(n.get("envs"), str) else (n.get("envs") or [])
        sys_info = json.loads(n["system_info"]) if isinstance(n.get("system_info"), str) else (n.get("system_info") or {})
        hb = n.get("last_heartbeat")
        last_hb = hb.isoformat() if hasattr(hb, "isoformat") else str(hb) if hb else None
        status = n["status"]
        if status in ("online",):
            online += 1
            for e in envs:
                env_availability[e] = env_availability.get(e, 0) + 1
        elif status == "busy":
            busy += 1
            for e in envs:
                env_availability[e] = env_availability.get(e, 0) + 1

        # Extract hardware resources from system_info
        cpu_info = {}
        mem_info = {}
        disk_info = {}
        if isinstance(sys_info, dict):
            cpu_info = sys_info.get("cpu", {})
            mem_info = sys_info.get("memory", {})
            disk_gb = sys_info.get("disk_total_gb")
        max_tasks = sys_info.get("max_concurrent_tasks", 1) if isinstance(sys_info, dict) else 1

        gpu_row = json.loads(n.get("gpu_info")) if isinstance(n.get("gpu_info"), str) else (n.get("gpu_info") or {})
        gpu_info = {
            "count": gpu_row.get("gpu_count", 0),
            "name": gpu_row.get("gpu_name", ""),
            "vram_mb": gpu_row.get("vram_mb", 0),
        }

        nodes.append({
            "id": n["id"], "name": n["name"], "hostname": n.get("hostname", ""),
            "status": status, "envs": envs,
            "last_heartbeat": last_hb,
            "current_task_id": n.get("current_task_id"),
            "total_completed": n.get("total_completed", 0),
            "total_failed": n.get("total_failed", 0),
            # Surface hardware resources
            "hardware": {
                "cpu_cores": cpu_info.get("cpu_count", 0),
                "cpu_pct": cpu_info.get("cpu_pct", 0),
                "memory_gb": mem_info.get("total_gb", 0),
                "memory_pct": mem_info.get("used_pct", 0),
                "disk_gb": disk_gb,
                "gpu_count": gpu_info["count"],
                "gpu_name": gpu_info["name"],
                "gpu_vram_mb": gpu_info["vram_mb"],
            },
            "capacity": {"max_concurrent_tasks": max_tasks},
        })

    # ── Compute coverage analysis ──
    # Which task types have compatible workers online?
    all_envs = set(_TYPE_TO_ENV.values())
    env_to_task_types: dict[str, list[str]] = {}
    for tt, ev in _TYPE_TO_ENV.items():
        env_to_task_types.setdefault(ev, []).append(tt)

    coverage: dict[str, dict] = {}
    for ev in sorted(all_envs):
        online_nodes = env_availability.get(ev, 0)
        task_types = env_to_task_types.get(ev, [])
        queue_backlog = sum(queue_by_type.get(tt, {}).get("queued", 0) for tt in task_types)
        coverage[ev] = {
            "env": ev,
            "online_workers": online_nodes,
            "compatible_types": task_types,
            "queue_backlog": queue_backlog,
            "can_execute": online_nodes > 0,
        }

    return {
        "queue_by_type": queue_by_type,
        "nodes": nodes,
        "node_count": len(nodes),
        "online_nodes": online,
        "busy_nodes": busy,
        "env_availability": env_availability,
        "env_coverage": coverage,
    }


@router.get("/envs")
async def task_envs_endpoint():
    """List task type → env mapping with availability status."""
    from backend.core.db import query

    rows = query("SELECT envs FROM training_nodes WHERE status IN ('online', 'busy')")
    active_envs: set[str] = set()
    for r in (rows or []):
        envs = json.loads(r["envs"]) if isinstance(r.get("envs"), str) else (r.get("envs") or [])
        active_envs.update(envs)

    return {
        "envs": [
            {
                "env": ev,
                "task_types": [tt for tt, e in _TYPE_TO_ENV.items() if e == ev],
                "available": ev in active_envs,
            }
            for ev in sorted(set(_TYPE_TO_ENV.values()))
        ],
    }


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
    """Create a task for worker execution."""
    return create_task(body)
