"""Training node management — register GPU workers and dispatch tasks.

Training workers poll this server for tasks via HTTP. No public IP needed
on the worker side — all communication is outbound from worker to server.

API:
    POST /api/training/nodes/register        Register a new worker
    POST /api/training/nodes/{node_id}/unregister
    GET  /api/training/nodes                  List all workers
    POST /api/training/nodes/{node_id}/heartbeat
    GET  /api/training/nodes/{node_id}/poll   Worker pulls next task
    POST /api/training/nodes/{node_id}/progress  Worker reports progress
    POST /api/training/nodes/{node_id}/result    Worker reports completion
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Query, UploadFile, File
from pydantic import BaseModel, Field

from backend.core.db import _connection, execute, execute_one, query, transaction

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/training/nodes", tags=["training-nodes"])

# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class NodeRegister(BaseModel):
    name: str
    hostname: str = ""
    gpu_info: dict = Field(default_factory=dict)
    envs: list[str] = Field(default_factory=list)
    system_info: dict = Field(default_factory=dict)
    max_concurrent_tasks: int = Field(default=1, ge=1, le=32, description="Max tasks this node can run simultaneously")
    capacity: dict = Field(default_factory=dict, description="Detailed capacity info (max_factor_tasks, max_rl_tasks, etc.)")


class NodeProgress(BaseModel):
    task_id: str
    progress: float = Field(ge=0, le=100)
    # ── Extended progress info (optional) ──
    stage: str = ""  # "Data Loading", "Training", "IC Evaluation", "Mining", etc.
    stage_progress: float = Field(default=0, ge=0, le=100)  # % within current stage
    progress_detail: str = ""  # Human-readable detail: "Training 3/5 factors..."
    worker_cpu: float = Field(default=0, ge=0, le=100)  # CPU usage %
    worker_memory: float = Field(default=0, ge=0, le=100)  # Memory usage %
    eta_seconds: float = Field(default=0)  # Estimated remaining time in seconds


class NodeResult(BaseModel):
    task_id: str
    status: str = "completed"
    metrics: dict = Field(default_factory=dict)
    error: str = ""
    duration_seconds: float = 0
    artifact_path: str = ""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ts():
    return datetime.now(UTC)


def _row_to_node(row: dict) -> dict:
    sys_info = json.loads(row["system_info"]) if isinstance(row.get("system_info"), str) else (row.get("system_info") or {})
    gpu_row = json.loads(row["gpu_info"]) if isinstance(row.get("gpu_info"), str) else (row.get("gpu_info") or {})

    cpu_info = sys_info.get("cpu", {}) if isinstance(sys_info, dict) else {}
    mem_info = sys_info.get("memory", {}) if isinstance(sys_info, dict) else {}

    return {
        "id": row["id"],
        "name": row["name"],
        "hostname": row.get("hostname", ""),
        "gpu_info": gpu_row,
        "envs": json.loads(row["envs"]) if isinstance(row.get("envs"), str) else [],
        "system_info": sys_info,
        "status": row["status"],
        "last_heartbeat": row["last_heartbeat"].isoformat() if row.get("last_heartbeat") else None,
        "current_task_id": row.get("current_task_id"),
        "total_completed": row.get("total_completed", 0),
        "total_failed": row.get("total_failed", 0),
        "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
        # Structured hardware resources
        "hardware": {
            "cpu_cores": cpu_info.get("cpu_count", 0),
            "cpu_pct": cpu_info.get("cpu_pct", 0),
            "memory_gb": mem_info.get("total_gb", 0),
            "memory_pct": mem_info.get("used_pct", 0),
            "disk_gb": sys_info.get("disk_total_gb", 0) if isinstance(sys_info, dict) else 0,
            "gpu_count": gpu_row.get("gpu_count", 0),
            "gpu_name": gpu_row.get("gpu_name", ""),
            "gpu_vram_mb": gpu_row.get("vram_mb", 0),
        },
        "capacity": {
            "max_concurrent_tasks": sys_info.get("max_concurrent_tasks", 1) if isinstance(sys_info, dict) else 1,
        },
    }


def _register_model(task_id: str, task_row: dict, metrics: dict, artifact_path: str):
    """Register a trained model in the model registry after task completion."""
    try:
        from backend.backtest.model_registry import get_registry
        registry = get_registry()

        task_type = task_row.get("type", "training")
        params = json.loads(task_row.get("params_json", "{}")) if isinstance(task_row.get("params_json"), str) else (task_row.get("params_json") or {})
        env_name = task_row.get("env", "rl")
        model_type = f"rl_{env_name}" if env_name else "rl"

        model_id = f"mdl-{task_id}"
        registry.register_model(
            model_id=model_id,
            name=f"{model_type}_{task_id[:8]}",
            model_type=model_type,
            version="1",
            qlib_config={},
            metrics=metrics,
            path=artifact_path,
            description=f"Trained via task {task_id}",
            rl_config=params,
        )
        logger.info("Registered model %s for task %s", model_id, task_id)
    except Exception as e:
        logger.error("Failed to register model for task %s: %s", task_id, e)


def _record_experiment_run(task_id: str, task_row: dict, metrics: dict):
    """Update existing experiment run with final metrics, or create new one.

    The run may already exist from create_task(). If params contain run_id,
    update that run; otherwise start a new one.
    """
    try:
        from backend.backtest.experiment.store import ExperimentDB
        exp = ExperimentDB()

        params = json.loads(task_row.get("params_json", "{}")) if isinstance(task_row.get("params_json"), str) else (task_row.get("params_json") or {})
        run_id = params.get("run_id", "")

        if run_id and exp.get_run(run_id):
            # Update existing run with final metrics
            exp.log_metrics(run_id, metrics)
            exp.end_run(run_id, "completed")
            logger.info("Updated experiment run %s for task %s", run_id, task_id)
        else:
            # Create new run (fallback if create_task didn't create one)
            env_name = task_row.get("env", "rl")
            model_type = env_name if env_name else "selection"
            run_name = params.get("run_name", f"run_{task_id[:8]}")
            exp_id = params.get("experiment_id")

            run_id = exp.start_run(
                model_type=model_type,
                run_name=run_name,
                params=params,
                tags=[f"task:{task_id}"],
                experiment_id=exp_id,
            )
            exp.log_metrics(run_id, metrics)
            exp.end_run(run_id, "completed")
            logger.info("Created fallback experiment run %s for task %s", run_id, task_id)
    except Exception as e:
        logger.error("Failed to record experiment run for task %s: %s", task_id, e)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.post("/register")
async def register_node(body: NodeRegister):
    """Register a new training worker node. Idempotent — reuses existing node_id by name.

    Enforces one-worker-per-hostname: if a node with the same name is already
    online or busy, the registration is rejected unless the heartbeat is stale.
    """
    existing = query("SELECT id, status, last_heartbeat FROM training_nodes WHERE name = %s", (body.name,))

    if existing:
        node_id = existing[0]["id"]
        current_status = existing[0]["status"]
        hb = existing[0].get("last_heartbeat")
        hb_age = (datetime.now(UTC) - hb).total_seconds() if hb else 99999

        # Reject if same-name node is still alive (heartbeat within 120s)
        if current_status in ("online", "busy") and hb_age < 120:
            raise HTTPException(
                status_code=409,
                detail=f"Worker '{body.name}' is already {current_status} "
                       f"(last heartbeat {hb_age:.0f}s ago). Only one instance per host allowed.",
            )

        # Store max_concurrent_tasks in system_info for capacity-aware scheduling
        sys_info = body.system_info.copy() if body.system_info else {}
        sys_info["max_concurrent_tasks"] = body.max_concurrent_tasks

        execute(
            """UPDATE training_nodes SET status = 'online', hostname = %s,
            gpu_info = %s, envs = %s, system_info = %s, last_heartbeat = %s
            WHERE id = %s""",
            (
                body.hostname,
                json.dumps(body.gpu_info),
                json.dumps(body.envs),
                json.dumps(sys_info),
                _ts(),
                node_id,
            ),
        )
        logger.info("Training node re-registered: %s (%s)", node_id, body.name)
    else:
        node_id = f"node_{uuid.uuid4().hex[:8]}"
        sys_info = body.system_info.copy() if body.system_info else {}
        execute(
            """INSERT INTO training_nodes
            (id, name, hostname, gpu_info, envs, system_info, status, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, 'online', %s)""",
            (
                node_id,
                body.name,
                body.hostname,
                json.dumps(body.gpu_info),
                json.dumps(body.envs),
                json.dumps(sys_info),
                _ts(),
            ),
        )
        logger.info("Training node registered: %s (%s)", node_id, body.name)

    return {
        "ok": True,
        "node_id": node_id,
        "name": body.name,
        "status": "online",
        "token": _generate_worker_token(node_id, body.name),
    }


def _generate_worker_token(node_id: str, node_name: str) -> str:
    """Generate a JWT token for a worker node."""
    from backend.auth import create_worker_token
    return create_worker_token(node_id, node_name)


@router.post("/register-jwt")
async def register_node_with_jwt(body: NodeRegister):
    """Register a training worker and return a JWT token.

    Uses Bearer token auth (JWT) instead of shared secret.
    For initial registration, use /register with WORKER_SECRET first.
    """
    existing = query("SELECT id FROM training_nodes WHERE name = %s", (body.name,))

    if existing:
        node_id = existing[0]["id"]
        execute(
            """UPDATE training_nodes SET status = 'online', hostname = %s,
            gpu_info = %s, envs = %s, system_info = %s, last_heartbeat = %s
            WHERE id = %s""",
            (body.hostname, json.dumps(body.gpu_info), json.dumps(body.envs),
             json.dumps(body.system_info), _ts(), node_id),
        )
        logger.info("Training node re-registered: %s (%s)", node_id, body.name)
    else:
        node_id = f"node_{uuid.uuid4().hex[:8]}"
        execute(
            """INSERT INTO training_nodes
            (id, name, hostname, gpu_info, envs, system_info, status, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, 'online', %s)""",
            (node_id, body.name, body.hostname, json.dumps(body.gpu_info),
             json.dumps(body.envs), json.dumps(body.system_info), _ts()),
        )
        logger.info("Training node registered: %s (%s)", node_id, body.name)

    from backend.auth import create_worker_token
    token = create_worker_token(node_id, body.name)
    return {"ok": True, "node_id": node_id, "name": body.name, "status": "online", "token": token}


@router.post("/{node_id}/unregister")
async def unregister_node(node_id: str):
    """Remove a training worker node."""
    rows = query("SELECT id FROM training_nodes WHERE id = %s", (node_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Node not found")

    execute("DELETE FROM training_nodes WHERE id = %s", (node_id,))
    logger.info("Training node unregistered: %s", node_id)
    return {"ok": True, "node_id": node_id}


@router.get("")
async def list_nodes():
    """List all registered training worker nodes."""
    rows = query("SELECT * FROM training_nodes ORDER BY created_at DESC")
    return [_row_to_node(r) for r in rows]


class HeartbeatBody(BaseModel):
    system_info: dict = Field(default_factory=dict)


@router.post("/{node_id}/heartbeat")
async def heartbeat(node_id: str, body: HeartbeatBody | None = None):
    """Worker sends heartbeat to stay online."""
    rows = query("SELECT id FROM training_nodes WHERE id = %s", (node_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Node not found")

    if body and body.system_info:
        execute(
            "UPDATE training_nodes SET last_heartbeat = %s, system_info = %s WHERE id = %s",
            (_ts(), json.dumps(body.system_info), node_id),
        )
    else:
        execute("UPDATE training_nodes SET last_heartbeat = %s WHERE id = %s", (_ts(), node_id))
    return {"ok": True, "status": "ok"}


@router.get("/{node_id}/poll")
async def poll_task(node_id: str):
    """Worker pulls next queued task(s). Returns multiple tasks if node
    supports concurrent execution (max_concurrent_tasks > 1).

    Backward compatible: returns both 'task' (first) and 'tasks' (array).
    """
    rows = query("SELECT id, status FROM training_nodes WHERE id = %s", (node_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Node not found")

    if rows[0]["status"] == "offline":
        execute("UPDATE training_nodes SET status = 'online' WHERE id = %s", (node_id,))

    # Get node capacity (from system_info)
    node_info = execute_one(
        "SELECT system_info FROM training_nodes WHERE id = %s", (node_id,)
    )
    sys_info = node_info.get("system_info", {}) if node_info else {}
    if isinstance(sys_info, str):
        sys_info = json.loads(sys_info)

    max_tasks = sys_info.get("max_concurrent_tasks", 1)
    max_factor = sys_info.get("max_factor_tasks", max(1, max_tasks - 1))
    max_rl = sys_info.get("max_rl_tasks", 1)

    # Count currently active tasks
    active_count = execute_one(
        "SELECT COUNT(*) as c FROM node_active_tasks WHERE node_id = %s", (node_id,)
    )
    current_active = int(active_count["c"]) if active_count else 0

    # Dispatch tasks based on available capacity
    dispatched = []
    remaining_slots = max_tasks - current_active

    if remaining_slots > 0:
        # Claim factor-type tasks first (factor_mining, hpo, factor_compute)
        factor_envs = ["factor", "optuna"]
        node_envs = set(_node_envs(node_id))
        factor_task_types = [t for t, e in _TYPE_TO_ENV.items() if e in node_envs and e in factor_envs]
        rl_task_types = [t for t, e in _TYPE_TO_ENV.items() if e in node_envs and e not in factor_envs]

        # Count active factor tasks
        active_factor = execute_one(
            "SELECT COUNT(*) as c FROM node_active_tasks WHERE node_id = %s AND task_type IN ('factor_mining', 'hpo', 'factor_compute')",
            (node_id,)
        )
        current_factor = int(active_factor["c"]) if active_factor else 0
        factor_slots = min(remaining_slots, max_factor - current_factor)

        # Count active RL tasks
        active_rl = execute_one(
            "SELECT COUNT(*) as c FROM node_active_tasks WHERE node_id = %s AND task_type = 'training'",
            (node_id,)
        )
        current_rl = int(active_rl["c"]) if active_rl else 0
        rl_slots = min(remaining_slots - factor_slots, max_rl - current_rl)

        # Claim factor tasks
        for _ in range(factor_slots):
            task = _claim_task_by_types(node_id, factor_task_types)
            if task:
                dispatched.append(task)

        # Claim RL tasks
        for _ in range(rl_slots):
            task = _claim_task_by_types(node_id, rl_task_types)
            if task:
                dispatched.append(task)

    if not dispatched:
        return {"task": None, "tasks": []}

    # Format response
    task_list = []
    for t in dispatched:
        params = json.loads(t.get("params_json", "{}")) if isinstance(t.get("params_json"), str) else {}
        task_list.append({
            "id": t["id"],
            "name": t["name"],
            "type": t["type"],
            "env": t.get("env", ""),
            "params": params,
        })

    # Backward compatible: return first task as 'task'
    return {
        "task": task_list[0] if task_list else None,
        "tasks": task_list,
    }


def _claim_task_by_types(node_id: str, task_types: list[str]) -> dict | None:
    """Claim a single task of the given types for the specified node."""
    if not task_types:
        return None

    with _connection() as conn:
        if conn is None:
            return None
        try:
            cur = conn.cursor()
            placeholders = ",".join(["%s"] * len(task_types))
            cur.execute(
                f"""SELECT * FROM tasks
                   WHERE status = 'queued'
                     AND type IN ({placeholders})
                   ORDER BY priority DESC, created_at ASC
                   LIMIT 1
                   FOR UPDATE SKIP LOCKED""",
                tuple(task_types),
            )
            if cur.description is None:
                cur.close()
                return None
            columns = [desc[0] for desc in cur.description]
            row = cur.fetchone()
            if row is None:
                cur.close()
                return None
            task = dict(zip(columns, row, strict=True))
            task_id = task["id"]

            # Assign task
            now = _ts()
            cur.execute(
                """UPDATE tasks SET status = 'assigned', node_id = %s, started_at = %s
                   WHERE id = %s""",
                (node_id, now, task_id),
            )
            # Track in active tasks table (handle conflicts from stale entries)
            cur.execute(
                """INSERT INTO node_active_tasks (node_id, task_id, task_type)
                   VALUES (%s, %s, %s)
                   ON CONFLICT (task_id) DO UPDATE SET node_id = %s, task_type = %s""",
                (node_id, task_id, task["type"], node_id, task["type"]),
            )
            # Update node status
            cur.execute(
                """UPDATE training_nodes SET status = 'busy',
                   current_task_id = COALESCE(current_task_id, %s)
                   WHERE id = %s""",
                (task_id, node_id),
            )
            conn.commit()
            cur.close()
            logger.info("Task %s (%s) dispatched to node %s", task_id, task["type"], node_id)
            return task
        except Exception as e:
            try:
                conn.rollback()
            except Exception:
                pass
            logger.error("Failed to claim task for node %s: %s", node_id, e)
            return None


_TYPE_TO_ENV: dict[str, str] = {
    "training": "rl",
    "backtest": "qlib",
    "hpo": "optuna",
    "factor_mining": "factor",
    "factor_testing": "factor",
    "factor_compute": "factor",
}


def _node_envs(node_id: str) -> list[str]:
    """Get the list of env names supported by a training node."""
    row = execute_one("SELECT envs FROM training_nodes WHERE id = %s", (node_id,))
    if not row:
        return []
    envs = row["envs"]
    if isinstance(envs, str):
        envs = json.loads(envs)
    return envs or []


def _node_compatible_task_types(node_id: str) -> list[str]:
    """Return task types compatible with this node's available envs."""
    node_envs = set(_node_envs(node_id))
    return [t for t, e in _TYPE_TO_ENV.items() if e in node_envs]


def _claim_task_atomically(node_id: str) -> dict | None:
    """Atomically claim the next queued task matching this node's env capabilities.

    Only claims tasks whose type maps to an env supported by this node.
    Uses SELECT FOR UPDATE SKIP LOCKED for race-free concurrent polling.
    """
    compatible_types = _node_compatible_task_types(node_id)
    if not compatible_types:
        logger.debug("Node %s has no compatible task types (envs=%s)", node_id, _node_envs(node_id))
        return None

    # Capacity check: skip if node already has a running task
    node_row = execute_one("SELECT current_task_id, status, system_info FROM training_nodes WHERE id = %s", (node_id,))
    if node_row:
        if node_row.get("current_task_id"):
            logger.debug("Node %s already has task %s — skipping", node_id, node_row["current_task_id"])
            return None
        # Check max_concurrent_tasks from system_info
        sys_info = node_row.get("system_info", {})
        if isinstance(sys_info, str):
            sys_info = json.loads(sys_info)
        max_tasks = sys_info.get("max_concurrent_tasks", 1) if isinstance(sys_info, dict) else 1
        # Currently only 1 task per node is supported for simplicity

    with _connection() as conn:
        if conn is None:
            return None
        try:
            cur = conn.cursor()
            placeholders = ",".join(["%s"] * len(compatible_types))
            cur.execute(
                f"""SELECT * FROM tasks
                   WHERE status = 'queued'
                     AND type IN ({placeholders})
                   ORDER BY priority DESC, created_at ASC
                   LIMIT 1
                   FOR UPDATE SKIP LOCKED""",
                tuple(compatible_types),
            )
            if cur.description is None:
                cur.close()
                return None
            columns = [desc[0] for desc in cur.description]
            row = cur.fetchone()
            if row is None:
                cur.close()
                return None
            task = dict(zip(columns, row, strict=True))
            task_id = task["id"]

            # Assign to this node
            now = _ts()
            cur.execute(
                """UPDATE tasks SET status = 'assigned', node_id = %s, started_at = %s
                   WHERE id = %s""",
                (node_id, now, task_id),
            )
            cur.execute(
                """UPDATE training_nodes SET status = 'busy', current_task_id = %s
                   WHERE id = %s""",
                (task_id, node_id),
            )
            conn.commit()
            cur.close()
            return task
        except Exception as e:
            try:
                conn.rollback()
            except Exception:
                pass
            logger.error(f"Task claim failed for {node_id}: {e}")
            return None


@router.post("/{node_id}/progress")
async def report_progress(node_id: str, body: NodeProgress):
    """Worker reports task progress with structured detail."""
    task_row = execute_one("SELECT id, status FROM tasks WHERE id = %s AND node_id = %s", (body.task_id, node_id))
    if not task_row:
        raise HTTPException(status_code=404, detail="Task not found or not assigned to this node")

    # Build structured progress info
    progress_detail = {}
    if body.stage or body.progress_detail:
        progress_detail["stage"] = body.stage
        progress_detail["stage_progress"] = body.stage_progress
        progress_detail["detail"] = body.progress_detail
        progress_detail["eta_seconds"] = body.eta_seconds
    if body.worker_cpu > 0 or body.worker_memory > 0:
        progress_detail["worker"] = {
            "cpu_pct": body.worker_cpu,
            "memory_pct": body.worker_memory,
        }

    if progress_detail:
        # Merge progress_detail into existing metrics_json (TEXT column)
        existing = query("SELECT metrics_json FROM tasks WHERE id = %s", (body.task_id,))
        merged = {} if body.progress is not None else {}
        if existing and existing[0].get("metrics_json"):
            try:
                existing_data = json.loads(existing[0]["metrics_json"])
                if isinstance(existing_data, dict):
                    merged.update(existing_data)
            except (json.JSONDecodeError, TypeError):
                pass
        merged["progress_detail"] = progress_detail
        execute(
            "UPDATE tasks SET progress = %s, metrics_json = %s WHERE id = %s",
            (body.progress, json.dumps(merged), body.task_id),
        )
    else:
        execute(
            "UPDATE tasks SET progress = %s WHERE id = %s",
            (body.progress, body.task_id),
        )
    return {"ok": True, "task_id": body.task_id, "progress": body.progress}


@router.post("/{node_id}/upload-model")
async def upload_model(node_id: str, task_id: str = Query(...), file: UploadFile = File(...)):
    """Upload a trained model file from worker to server storage."""
    from pathlib import Path

    # Validate node exists
    row = execute_one("SELECT id FROM training_nodes WHERE id = %s", (node_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Node not found")

    # Create storage directory
    model_dir = Path("/home/ubuntu/AlphaForge/backend/data/runtime/models")
    model_dir.mkdir(parents=True, exist_ok=True)

    # Save file with task_id as name
    file_path = model_dir / f"{task_id}.pt"
    content = await file.read()
    file_path.write_bytes(content)

    logger.info("Uploaded model for task %s to %s (%d bytes)", task_id, file_path, len(content))
    return {"ok": True, "path": str(file_path), "size": len(content)}


@router.post("/{node_id}/result")
async def report_result(node_id: str, body: NodeResult):
    """Worker reports task completion or failure. Both task and node updates
    happen in a single transaction so they are always consistent."""
    task_row = execute_one("SELECT id, status, type, params_json, env FROM tasks WHERE id = %s AND node_id = %s", (body.task_id, node_id))
    if not task_row:
        raise HTTPException(status_code=404, detail="Task not found or not assigned to this node")

    now = _ts()

    if body.status == "completed":
        with transaction() as conn:
            cur = conn.cursor()
            # Merge final metrics
            existing = query("SELECT metrics_json FROM tasks WHERE id = %s", (body.task_id,))
            final_metrics = dict(body.metrics)
            if existing and existing[0].get("metrics_json"):
                try:
                    existing_data = json.loads(existing[0]["metrics_json"])
                    if isinstance(existing_data, dict) and "progress_detail" in existing_data:
                        final_metrics["progress_detail"] = existing_data["progress_detail"]
                except (json.JSONDecodeError, TypeError):
                    pass
            cur.execute(
                """UPDATE tasks SET status = 'completed', progress = 100,
                metrics_json = %s, duration_seconds = %s, completed_at = %s
                WHERE id = %s""",
                (json.dumps(final_metrics), body.duration_seconds, now, body.task_id),
            )
            # Remove from active tasks
            cur.execute("DELETE FROM node_active_tasks WHERE node_id = %s AND task_id = %s", (node_id, body.task_id))
            # Update node status only if no more active tasks
            cur.execute("SELECT COUNT(*) as c FROM node_active_tasks WHERE node_id = %s", (node_id,))
            remaining = cur.fetchone()
            remaining_count = int(remaining[0]) if remaining and remaining[0] else 0
            if remaining_count == 0:
                cur.execute(
                    """UPDATE training_nodes SET status = 'online', current_task_id = NULL,
                    total_completed = total_completed + 1
                    WHERE id = %s""",
                    (node_id,),
                )
            else:
                cur.execute(
                    """UPDATE training_nodes SET total_completed = total_completed + 1
                    WHERE id = %s""",
                    (node_id,),
                )
            cur.close()

        # Register model if artifact path is provided
        if body.artifact_path:
            _register_model(body.task_id, task_row, body.metrics, body.artifact_path)

        # Record run in experiment store
        _record_experiment_run(body.task_id, task_row, body.metrics)
    else:
        with transaction() as conn:
            cur = conn.cursor()
            cur.execute(
                """UPDATE tasks SET status = 'failed', error = %s,
                completed_at = %s, duration_seconds = %s
                WHERE id = %s""",
                (body.error or "Unknown error", now, body.duration_seconds, body.task_id),
            )
            # Remove from active tasks
            cur.execute("DELETE FROM node_active_tasks WHERE node_id = %s AND task_id = %s", (node_id, body.task_id))
            # Update node status only if no more active tasks
            cur.execute("SELECT COUNT(*) as c FROM node_active_tasks WHERE node_id = %s", (node_id,))
            remaining = cur.fetchone()
            remaining_count = int(remaining[0]) if remaining and remaining[0] else 0
            if remaining_count == 0:
                cur.execute(
                    """UPDATE training_nodes SET status = 'online', current_task_id = NULL,
                    total_failed = total_failed + 1
                    WHERE id = %s""",
                    (node_id,),
                )
            else:
                cur.execute(
                    """UPDATE training_nodes SET total_failed = total_failed + 1
                    WHERE id = %s""",
                    (node_id,),
                )
            cur.close()

    logger.info("Task %s finished on node %s (status=%s)", body.task_id, node_id, body.status)
    return {"ok": True, "task_id": body.task_id}


# ---------------------------------------------------------------------------
# Heartbeat timeout recovery — reclaim tasks from dead workers
# ---------------------------------------------------------------------------

_HEARTBEAT_TIMEOUT_SECONDS = 120


def reclaim_stale_tasks() -> int:
    """Find workers whose heartbeat exceeded timeout, mark their running
    tasks as failed, and reset the worker to offline status."""
    rows = query(
        "SELECT id FROM training_nodes "
        "WHERE status IN ('online', 'busy') "
        "AND last_heartbeat < NOW() - INTERVAL '%s seconds'",
        (_HEARTBEAT_TIMEOUT_SECONDS,),
    )
    if not rows:
        return 0

    reclaimed = 0
    for node_row in rows:
        node_id = node_row["id"]

        # Get all active tasks for this node
        active = query(
            "SELECT task_id FROM node_active_tasks WHERE node_id = %s",
            (node_id,)
        )

        for task_row in (active or []):
            task_id = task_row["task_id"]
            try:
                execute(
                    "UPDATE tasks SET status = 'failed', "
                    "error = 'Worker heartbeat lost (timeout > %ss)', "
                    "completed_at = NOW() "
                    "WHERE id = %s AND status IN ('assigned', 'running')",
                    (_HEARTBEAT_TIMEOUT_SECONDS, task_id),
                )
                logger.warning("Reclaimed stale task %s from dead worker %s", task_id, node_id)
                reclaimed += 1
            except Exception as e:
                logger.error("Failed to reclaim task %s: %s", task_id, e)

        # Clean up active tasks and mark worker offline
        try:
            with transaction() as conn:
                cur = conn.cursor()
                cur.execute("DELETE FROM node_active_tasks WHERE node_id = %s", (node_id,))
                cur.execute(
                    "UPDATE training_nodes SET status = 'offline', current_task_id = NULL "
                    "WHERE id = %s",
                    (node_id,),
                )
                cur.close()
        except Exception as e:
            logger.error("Failed to offline worker %s: %s", node_id, e)

    return reclaimed


# ---------------------------------------------------------------------------
# Remote Worker Data API — serve data to workers without direct DB access
# ---------------------------------------------------------------------------

@router.post("/{node_id}/cleanup-active")
async def cleanup_active_tasks(node_id: str):
    """Clean up stale active task entries for a node.

    Called by workers on re-registration to clear orphaned entries
    from previous runs where result reporting failed.
    """
    with transaction() as conn:
        cur = conn.cursor()
        cur.execute(
            """DELETE FROM node_active_tasks
               WHERE node_id = %s AND task_id IN (
                   SELECT nat.task_id FROM node_active_tasks nat
                   LEFT JOIN tasks t ON nat.task_id = t.id
                   WHERE nat.node_id = %s AND t.status != 'assigned'
               )""",
            (node_id, node_id),
        )
        deleted = cur.rowcount
        cur.close()
    logger.info("Cleaned up %d stale active tasks for node %s", deleted, node_id)
    return {"ok": True, "cleaned": deleted}


@router.get("/{node_id}/mining-data")
async def get_mining_data(node_id: str, stock_pool: str = ""):
    """Serve bar data to remote workers via HTTP (compressed).

    Returns gzipped JSON with symbol, date, OHLCV columns.
    For large datasets (>10MB), streams in chunks.
    """
    import gzip
    from fastapi.responses import Response

    # Get symbols from stock pool
    symbols = []
    if stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
        if pool_rows:
            raw = pool_rows[0]["symbols"]
            symbols = json.loads(raw) if isinstance(raw, str) else raw
            symbols = symbols[:2000]

    # Query bar data
    if symbols:
        placeholders = ",".join(["%s"] * len(symbols))
        sql = f"SELECT symbol, date, open, high, low, close, volume FROM daily_bars WHERE symbol IN ({placeholders}) ORDER BY symbol, date"
        rows = query(sql, tuple(symbols))
    else:
        rows = query("SELECT symbol, date, open, high, low, close, volume FROM daily_bars ORDER BY symbol, date LIMIT 500000")

    # Convert to dict
    data = []
    for r in (rows or []):
        data.append({
            "symbol": r["symbol"],
            "date": str(r["date"]) if hasattr(r["date"], "isoformat") else str(r["date"]),
            "open": float(r["open"]) if r.get("open") else None,
            "high": float(r["high"]) if r.get("high") else None,
            "low": float(r["low"]) if r.get("low") else None,
            "close": float(r["close"]) if r.get("close") else None,
            "volume": float(r["volume"]) if r.get("volume") else None,
        })

    # Compress with gzip
    raw_json = json.dumps(data, separators=(",", ":")).encode("utf-8")
    compressed = gzip.compress(raw_json, level=6)

    logger.info("Serving %d bar rows to node %s (%d bytes compressed)", len(data), node_id, len(compressed))

    return Response(
        content=compressed,
        media_type="application/gzip",
        headers={
            "Content-Encoding": "gzip",
            "X-Row-Count": str(len(data)),
            "X-Raw-Size": str(len(raw_json)),
            "X-Compressed-Size": str(len(compressed)),
        },
    )
