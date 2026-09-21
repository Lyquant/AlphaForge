"""Task service layer — business logic, no SQL."""
from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime

from backend.tasks.models import TaskCreate, TaskResponse, TaskStats
from backend.tasks.repository import get_task_row, list_task_rows, insert_task_row, update_task_row

logger = logging.getLogger(__name__)

_TYPE_TO_ENV: dict[str, str] = {
    "training": "rl",
    "backtest": "qlib",
    "hpo": "optuna",
    "factor_mining": "factor",
    "factor_testing": "factor",
    "factor_compute": "factor",
}


def _row_to_task(row: dict) -> dict:
    metrics = json.loads(row["metrics_json"]) if isinstance(row.get("metrics_json"), str) else (row.get("metrics_json") or {})
    params = json.loads(row["params_json"]) if isinstance(row.get("params_json"), str) else (row.get("params_json") or {})

    # Extract structured progress info from metrics
    progress_detail = metrics.pop("progress", None) if isinstance(metrics, dict) else None

    # Build type-specific metrics views
    task_type = row.get("type", "")
    rl_metrics = None
    factor_metrics = None

    if task_type in ("training", "hpo") and isinstance(metrics, dict):
        rl_keys = ["algorithm", "timesteps", "obs_dim", "action_dim", "training_steps",
                    "loss_curve", "reward_curve", "total_return", "sharpe",
                    "test_return", "test_sharpe", "max_drawdown"]
        rl_data = {k: metrics.get(k) for k in rl_keys if k in metrics}
        if rl_data.get("algorithm"):
            rl_metrics = rl_data
        # Remove duplicated top-level metrics that are now in rl_metrics
        for k in rl_keys:
            metrics.pop(k, None)

    elif task_type in ("factor_mining", "factor_testing", "factor_compute") and isinstance(metrics, dict):
        factor_keys = ["candidates_count", "ic_mean", "ic_ir", "factors_processed", "total_factors"]
        factor_data = {k: metrics.get(k) for k in factor_keys if k in metrics}
        if factor_data:
            factor_metrics = factor_data

    node_id = row.get("node_id")
    worker_name = None
    if node_id:
        from backend.core.db import execute_one
        node_row = execute_one("SELECT name FROM training_nodes WHERE id = %s", (node_id,))
        if node_row:
            worker_name = node_row["name"]

    result = {
        "id": row["id"],
        "name": row["name"],
        "type": task_type,
        "env": row.get("env"),
        "status": row["status"],
        "progress": row["progress"],
        "created_at": row["created_at"].isoformat() if hasattr(row.get("created_at"), "isoformat") else str(row["created_at"]),
        "started_at": row["started_at"].isoformat() if row.get("started_at") and hasattr(row["started_at"], "isoformat") else (str(row["started_at"]) if row.get("started_at") else None),
        "completed_at": row["completed_at"].isoformat() if row.get("completed_at") and hasattr(row["completed_at"], "isoformat") else (str(row["completed_at"]) if row.get("completed_at") else None),
        "duration_seconds": row["duration_seconds"],
        "priority": row["priority"],
        "params": params,
        "metrics": metrics if metrics else None,
        "error": row.get("error"),
        "results": None,
        "node_id": node_id,
        "worker_name": worker_name,
        "progress_detail": progress_detail,
        "rl_metrics": rl_metrics,
        "factor_metrics": factor_metrics,
    }
    return result


def _infer_env(task_type: str, params: dict) -> str:
    env = _TYPE_TO_ENV.get(task_type, "rl")
    if task_type == "training" and params.get("model") in ("qlib",):
        env = "qlib"
    return env


def get_task(task_id: str) -> dict | None:
    row = get_task_row(task_id)
    return _row_to_task(row) if row else None


def list_tasks(type_filter: str | None, status_filter: str | None) -> list[dict]:
    rows = list_task_rows(type_filter, status_filter)
    return [_row_to_task(r) for r in rows]


def create_task(body: TaskCreate) -> TaskResponse:
    from backend.core.db import query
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
    insert_task_row(task)

    # For training tasks, create/update experiment and run tracking
    if body.type == "training":
        try:
            from backend.backtest.experiment.store import ExperimentDB

            exp_name = body.params.get("experiment_name", body.name)
            exp_desc = body.params.get("experiment_description", f"Experiment for {body.name}")
            db = ExperimentDB()

            # Find or create experiment by name
            existing = db.list_experiments()
            exp_id = None
            for e in existing:
                if e.get("name") == exp_name:
                    exp_id = e["id"]
                    break
            if not exp_id:
                exp_id = db.create_experiment(exp_name, exp_desc)

            # Store experiment_id in task params for reference
            body.params["experiment_id"] = exp_id
            body.params["task_id"] = task_id

            # Create a run linked to this task
            run_name = body.params.get("run_name", f"v{len([r for r in db.list_runs(experiment_id=exp_id) if r.get('status') != 'failed']) + 1}")
            parent_run = body.params.get("parent_run_id")
            run_id = db.start_run(
                model_type=body.params.get("model_type", env_name),
                run_name=run_name,
                params={"task_id": task_id, **body.params},
                tags=["training", env_name],
                parent_run_id=parent_run,
                experiment_id=exp_id,
            )
            body.params["run_id"] = run_id

            # Update the task row with experiment_id and run_id
            try:
                from backend.tasks.repository import update_task_row
                task["params"] = body.params
                update_task_row(task)
            except Exception as e:
                logger.warning(f"Failed to update task row with experiment tracking: {e}")

            logger.info(f"Created experiment run {run_id} for task {task_id} in experiment {exp_name}")
        except Exception as e:
            logger.warning(f"Failed to create experiment tracking for task {task_id}: {e}")

    nodes = query("SELECT id FROM training_nodes WHERE status IN ('online', 'busy') ORDER BY last_heartbeat DESC LIMIT 1")
    if not nodes:
        logger.warning("No training worker online — task %s will wait in queue", task_id)
    logger.info("Task %s queued (env=%s, type=%s, priority=%d)",
                task_id, env_name, body.type, body.priority)

    return TaskResponse(**task)


def cancel_task(task_id: str) -> dict | None:
    task = get_task(task_id)
    if not task:
        return None
    if task["status"] not in ("running", "queued"):
        return {"status": "error", "task_id": task_id, "message": f"Cannot cancel task in '{task['status']}' state"}
    task["status"] = "cancelled"
    task["completed_at"] = datetime.now(UTC).isoformat()
    update_task_row(task)
    logger.info("Task %s cancelled", task_id)
    return {"status": "ok", "task_id": task_id, "message": "Task cancelled"}


def retry_task(task_id: str) -> TaskResponse | None:
    original = get_task(task_id)
    if not original:
        return None
    if original["status"] != "failed":
        raise ValueError(f"Can only retry failed tasks (current status: '{original['status']}')")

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
    insert_task_row(new_task)
    logger.info("Retried task %s as %s", task_id, new_id)
    return TaskResponse(**new_task)


def task_stats() -> TaskStats:
    from backend.core.db import query
    from backend.tasks.models import TaskStatsByType
    # Use SQL aggregation instead of loading all tasks into memory
    type_rows = query(
        "SELECT type, status, COUNT(*) as c FROM tasks GROUP BY type, status"
    )
    total_rows = query("SELECT COUNT(*) as total FROM tasks")
    recent_rows = query("SELECT COUNT(*) as c FROM tasks WHERE status = 'completed' AND completed_at > NOW() - INTERVAL '24 hours'")

    total = int(total_rows[0]["total"]) if total_rows else 0
    recent_completed = int(recent_rows[0]["c"]) if recent_rows else 0

    by_type_map = {}
    by_status = {}
    for r in type_rows:
        t = r["type"]
        if t not in by_type_map:
            by_type_map[t] = {"total": 0, "running": 0, "completed": 0, "failed": 0}
        by_type_map[t]["total"] += r["c"]
        status = r["status"]
        if status in ("running", "assigned"):
            by_type_map[t]["running"] += r["c"]
        elif status == "completed":
            by_type_map[t]["completed"] += r["c"]
        elif status == "failed":
            by_type_map[t]["failed"] += r["c"]
        by_status[status] = by_status.get(status, 0) + r["c"]

    by_type = [TaskStatsByType(type=k, **v) for k, v in by_type_map.items()]

    return TaskStats(
        total_tasks=total,
        by_type=by_type,
        by_status=by_status,
        recent_completed=recent_completed,
        avg_duration_by_type={},
    )


def _compute_stats(all_tasks: list[dict]) -> TaskStats:
    from backend.tasks.models import TaskStatsByType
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
