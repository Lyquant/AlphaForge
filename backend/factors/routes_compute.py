"""Factor compute routes — compute, cancel, progress, job history."""

import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pandas as pd
from fastapi import APIRouter, HTTPException

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False
    import platform
    IS_MACOS = platform.system() == 'Darwin'

logger = logging.getLogger(__name__)
router = APIRouter()

# ── Compute state (backed by DB, with in-memory cache) ──────────────

def _load_compute_state() -> dict:
    """Load compute state from DB, falling back to defaults."""
    from backend.core.db import execute_one
    row = execute_one("SELECT status, progress, total, computed, error, logs_json, task_id, last_computed_at FROM compute_state WHERE id = 'global'")
    if row:
        return {
            "status": row.get("status") or "idle",
            "progress": int(row.get("progress") or 0),
            "total": int(row.get("total") or 0),
            "computed": int(row.get("computed") or 0),
            "error": row.get("error") or None,
            "logs": json.loads(row["logs_json"]) if isinstance(row.get("logs_json"), str) else (row.get("logs_json") or []),
            "task_id": row.get("task_id") or None,
            "last_computed_at": row.get("last_computed_at"),
        }
    return {"status": "idle", "progress": 0, "total": 0, "computed": 0, "error": None, "logs": []}

_compute_state: dict = _load_compute_state()
_compute_lock = threading.Lock()

# Thread pool for background compute jobs (max 2 concurrent)
_compute_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='factor-compute')


def _save_compute_state():
    """Persist compute state to DB."""
    import json as _json

    from backend.core.db import execute
    try:
        execute(
            "UPDATE compute_state SET status=%s, progress=%s, total=%s, computed=%s, "
            "error=%s, logs_json=%s, task_id=%s, last_computed_at=%s, updated_at=NOW() WHERE id='global'",
            (
                _compute_state["status"], _compute_state["progress"],
                _compute_state.get("total", 0), _compute_state.get("computed", 0),
                _compute_state.get("error"), _json.dumps(_compute_state.get("logs", [])),
                _compute_state.get("task_id") or "", _compute_state.get("last_computed_at"),
            ),
        )
    except Exception:
        pass


def _run_compute_direct(pool_name: str, job_id: str):
    """Run factor compute directly in a background thread (no worker needed)."""
    import time
    import warnings

    from backend.core.db import execute as _exec
    from backend.core.db import query
    from backend.factors.pipeline import FactorPipeline
    warnings.filterwarnings("ignore", category=UserWarning, module="pandas")
    warnings.filterwarnings("ignore", category=RuntimeWarning)

    start_time = time.time()

    def _progress(pct: float):
        _compute_state["progress"] = int(pct)
        _save_compute_state()

    def _log(msg: str):
        _compute_state["logs"].append({"ts": datetime.now().strftime("%H:%M:%S"), "msg": msg})
        if len(_compute_state["logs"]) % 10 == 0:
            _save_compute_state()

    try:
        _exec(
            "INSERT INTO compute_jobs (id, library_id, library_name, stock_pool, status, started_at) "
            "VALUES (%s, %s, %s, %s, 'running', NOW())",
            (job_id, "", pool_name, pool_name),
        )

        _log("Phase 0/4: Data Inspection")
        _progress(5)

        _log("Phase 1/4: Factor Computation")
        pipeline = FactorPipeline()
        summary = pipeline.compute_universe_factors(
            symbols=None, save=True,
            progress_callback=lambda c, t, s: _progress(10 + int(c / t * 20)),
            factor_batch_size=None,
        )

        if not summary or not summary.get("factor_names"):
            _log("No factor data computed")
            _exec("UPDATE compute_jobs SET status='completed', progress=100, completed_at=NOW() WHERE id=%s", (job_id,))
            _compute_state.update(status="completed", progress=100, error="No factor data computed")
            _save_compute_state()
            return

        _progress(30)

        all_names = sorted(summary["factor_names"])
        actual_instruments = summary["symbols"]

        bar_rows = query("SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s) ORDER BY symbol, date", (actual_instruments,))
        bar_df = pd.DataFrame(bar_rows) if bar_rows else pd.DataFrame()
        if not bar_df.empty:
            bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
            bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
            ic_fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]
        else:
            ic_fwd = pd.Series(dtype=float)

        _log(f"Phase 2/4: IC Evaluation for {len(all_names)} factors")
        ic_results = pipeline.compute_factor_ic_incremental(
            factor_names=all_names, symbols=actual_instruments,
            fwd=ic_fwd, stock_pool=pool_name,
            progress_callback=lambda c, t, f: _progress(40 + int(c / t * 40)),
        )

        for fname, result in ic_results.items():
            if result is None:
                continue
            _exec(
                "INSERT INTO factor_ic_metrics (factor_name, stock_pool, ic_mean, ic_std, ic_ir, ic_positive_ratio, symbol_count, date_count, computed_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW()) "
                "ON CONFLICT (factor_name, stock_pool) DO UPDATE SET "
                "ic_mean=EXCLUDED.ic_mean, ic_std=EXCLUDED.ic_std, ic_ir=EXCLUDED.ic_ir, "
                "ic_positive_ratio=EXCLUDED.ic_positive_ratio, "
                "symbol_count=EXCLUDED.symbol_count, date_count=EXCLUDED.date_count, computed_at=NOW()",
                (fname, pool_name, result["ic_mean"], result["ic_std"], result["ic_ir"],
                 result["ic_positive_ratio"], result["symbol_count"], result["date_count"]),
            )

        _progress(80)
        _log(f"Phase 2/4 done: {len(ic_results)} factors evaluated")

        _log("Phase 3/4: Analysis Precompute")
        _progress(100)

        duration = time.time() - start_time
        _exec(
            "UPDATE compute_jobs SET status='completed', progress=100, computed_factors=%s, "
            "completed_at=NOW(), duration_seconds=%s WHERE id=%s",
            (len(ic_results), round(duration, 1), job_id),
        )

        _compute_state.update(status="completed", progress=100, computed=len(ic_results), total=len(all_names), error=None)
        _save_compute_state()
        _log(f"Compute completed in {duration:.1f}s: {len(ic_results)} factors")

        # Send notification
        try:
            from backend.factors.routes_notifications import notify_compute_complete
            notify_compute_complete(job_id, len(ic_results), duration)
        except Exception:
            pass

    except Exception as e:
        logger.exception("Direct compute failed")
        _exec(
            "UPDATE compute_jobs SET status='failed', error=%s, completed_at=NOW() WHERE id=%s",
            (str(e), job_id),
        )
        _compute_state.update(status="failed", error=str(e))
        _save_compute_state()

        # Send notification
        try:
            from backend.factors.routes_notifications import notify_compute_failed
            notify_compute_failed(job_id, str(e))
        except Exception:
            pass


# ── Compute endpoint ────────────────────────────────────────────────

@router.post("/compute")
def compute_all_factors(stock_pool: str = "", priority: int = 0):
    """Compute factors (full universe) and IC metrics for a stock pool.

    Args:
        priority: 0=low (full universe), 1=normal, 2=high (single factor)
    """
    try:
        from backend.tasks.models import TaskCreate
        from backend.tasks.service import create_task, list_tasks
        workers = list_tasks(status_filter="running")
        has_active_worker = any(t.get("worker_id") for t in workers[:5])
    except Exception:
        has_active_worker = False

    pool_name = stock_pool or ""
    job_id = f"cj-{pool_name or 'all'}-{datetime.now().strftime('%Y%m%d%H%M%S')}"

    if has_active_worker:
        task = create_task(TaskCreate(
            name=f"Compute Factors [{pool_name or 'all'}]", type="factor_compute",
            params={"action": "compute", "stock_pool": pool_name, "job_id": job_id},
            priority=priority,
        ))
        _compute_state.update(
            status="running", progress=0, computed=0, total=0, error=None,
            logs=[{"ts": datetime.now().strftime("%H:%M:%S"), "msg": f"Task {task.id} dispatched to worker"}],
            task_id=task.id,
        )
        _save_compute_state()
        return {"status": "started", "task_id": task.id, "job_id": job_id, "stock_pool": pool_name or "all", "mode": "worker"}
    else:
        _compute_state.update(
            status="running", progress=0, computed=0, total=0, error=None,
            logs=[{"ts": datetime.now().strftime("%H:%M:%S"), "msg": "No worker available, running in background thread"}],
            task_id=None,
        )
        _compute_pool.submit(_run_compute_direct, pool_name, job_id)
        return {"status": "started", "job_id": job_id, "stock_pool": pool_name or "all", "mode": "direct"}


# ── Compute job history ─────────────────────────────────────────────

@router.get("/compute/jobs")
def list_compute_jobs(status: str = "", limit: int = 50, offset: int = 0):
    """List compute job history from DB."""
    from backend.core.db import query
    where = ""
    params: list = []
    if status:
        where = " WHERE status = %s"
        params.append(status)
    count_rows = query(f"SELECT COUNT(*) as cnt FROM compute_jobs{where}", tuple(params))
    total = int(count_rows[0]["cnt"]) if count_rows else 0
    rows = query(
        f"SELECT id, library_id, library_name, stock_pool, status, "
        f"progress, total_factors, computed_factors, error, created_at, started_at, "
        f"completed_at, duration_seconds "
        f"FROM compute_jobs{where} ORDER BY created_at DESC LIMIT %s OFFSET %s",
        tuple(params) + (limit, offset),
    )
    jobs = []
    for r in (rows or []):
        jobs.append({
            "id": r["id"], "library_id": r["library_id"], "library_name": r["library_name"],
            "stock_pool": r["stock_pool"] or "", "status": r["status"],
            "progress": int(r["progress"]), "total_factors": r["total_factors"],
            "computed_factors": r["computed_factors"], "error": r.get("error", ""),
            "created_at": str(r["created_at"]) if r["created_at"] else None,
            "started_at": str(r["started_at"]) if r["started_at"] else None,
            "completed_at": str(r["completed_at"]) if r["completed_at"] else None,
            "duration_seconds": r.get("duration_seconds", 0),
        })
    return {"jobs": jobs, "total": total, "limit": limit, "offset": offset}


@router.get("/compute/jobs/{job_id}")
def get_compute_job(job_id: str, log_limit: int = 500):
    """Get a single compute job with logs."""
    from backend.core.db import query
    rows = query(
        "SELECT id, library_id, library_name, stock_pool, status, "
        "progress, total_factors, computed_factors, error, created_at, started_at, "
        "completed_at, duration_seconds "
        "FROM compute_jobs WHERE id = %s",
        (job_id,),
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Compute job not found")
    r = rows[0]
    job = {
        "id": r["id"], "library_id": r["library_id"], "library_name": r["library_name"],
        "stock_pool": r["stock_pool"] or "", "status": r["status"],
        "progress": int(r["progress"]), "total_factors": r["total_factors"],
        "computed_factors": r["computed_factors"], "error": r.get("error", ""),
        "created_at": str(r["created_at"]) if r["created_at"] else None,
        "started_at": str(r["started_at"]) if r["started_at"] else None,
        "completed_at": str(r["completed_at"]) if r["completed_at"] else None,
        "duration_seconds": r.get("duration_seconds", 0),
    }
    log_rows = query(
        "SELECT log_ts, log_msg FROM compute_job_logs WHERE job_id = %s ORDER BY id ASC LIMIT %s",
        (job_id, log_limit),
    )
    job["logs"] = [{"ts": r["log_ts"], "msg": r["log_msg"]} for r in (log_rows or [])]
    return job


@router.delete("/compute/jobs/{job_id}")
def delete_compute_job(job_id: str):
    """Delete a compute job and its logs."""
    from backend.core.db import execute
    execute("DELETE FROM compute_job_logs WHERE job_id = %s", (job_id,))
    execute("DELETE FROM compute_jobs WHERE id = %s", (job_id,))
    return {"deleted": job_id}


# ── System metrics ──────────────────────────────────────────────────

def _get_system_metrics():
    """Get current system resource usage (CPU, memory, disk)."""
    if HAS_PSUTIL:
        cpu = psutil.cpu_percent(interval=0.1)
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
        return {
            "cpu_percent": round(cpu, 1), "memory_percent": round(mem.percent, 1),
            "memory_used_gb": round(mem.used / (1024**3), 1), "memory_total_gb": round(mem.total / (1024**3), 1),
            "disk_percent": round(disk.percent, 1), "disk_used_gb": round(disk.used / (1024**3), 1),
            "disk_total_gb": round(disk.total / (1024**3), 1),
        }
    import subprocess
    def _run(args: list[str]) -> str:
        try:
            return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL).strip()
        except Exception:
            return ""
    # Parse top output without shell pipe — run top, then take first 5 lines
    cpu_line = ""
    try:
        top_out = subprocess.check_output(["top", "-l", "1"], text=True, stderr=subprocess.DEVNULL)
        cpu_line = "\n".join(top_out.split("\n")[:5])
    except Exception:
        pass
    cpu_pct = 0
    for line in cpu_line.split("\n"):
        if "CPU usage" in line:
            parts = line.split(",")
            if len(parts) >= 2:
                try:
                    user = float(parts[0].split("%")[0].split()[-1])
                    sys_val = float(parts[1].split("%")[0].strip())
                    cpu_pct = user + sys_val
                except (ValueError, IndexError):
                    pass
            break
    mem_total = 0
    mem_used = 0
    mem_line = _run(["sysctl", "-n", "hw.memsize"])
    if mem_line:
        mem_total = int(mem_line)
    # Parse vm_stat without shell pipe
    mem_free_pages = 0
    try:
        vm_out = subprocess.check_output(["vm_stat"], text=True, stderr=subprocess.DEVNULL)
        for line in vm_out.split("\n")[:5]:
            if "Pages free" in line:
                try:
                    mem_free_pages = int(line.split(":")[-1].strip().rstrip("."))
                except (ValueError, IndexError):
                    pass
    except Exception:
        pass
    if mem_total and mem_free_pages:
        page_size = 4096
        mem_used = mem_total - mem_free_pages * page_size
    import shutil
    disk_stat = shutil.disk_usage("/")
    disk_pct = round(disk_stat.used / disk_stat.total * 100, 1)
    return {
        "cpu_percent": round(cpu_pct, 1),
        "memory_percent": round(mem_used / mem_total * 100, 1) if mem_total else 0,
        "memory_used_gb": round(mem_used / (1024**3), 1),
        "memory_total_gb": round(mem_total / (1024**3), 1),
        "disk_percent": disk_pct,
        "disk_used_gb": round(disk_stat.used / (1024**3), 1),
        "disk_total_gb": round(disk_stat.total / (1024**3), 1),
    }


@router.post("/compute/cancel")
def cancel_compute():
    """Cancel the currently running compute job."""
    from backend.tasks.service import cancel_task
    state = _compute_state
    task_id = state.get("task_id")
    if not task_id or state["status"] != "running":
        raise HTTPException(status_code=400, detail="No running compute job to cancel")
    result = cancel_task(task_id)
    if result and result.get("status") == "error":
        raise HTTPException(status_code=400, detail=result.get("message", "Failed to cancel"))
    state.update(status="cancelled", error="Cancelled by user", task_id=None)
    _save_compute_state()
    return {"status": "cancelled", "task_id": task_id}


@router.get("/compute/progress")
def compute_progress():
    """Get current compute state with per-phase progress and system metrics."""
    state = _compute_state
    task_id = state.get("task_id")
    if task_id and state["status"] == "running":
        from backend.tasks.service import get_task
        task = get_task(task_id)
        if task:
            if task["status"] == "completed":
                state.update(status="completed", progress=100, task_id=None)
                _save_compute_state()
            elif task["status"] == "failed":
                state.update(status="failed", error=task.get("error"), task_id=None)
                _save_compute_state()
            elif task["status"] == "running":
                state["progress"] = task.get("progress", state.get("progress", 0))
    p = state.get("progress", 0)
    phases = {
        "0. Data Inspection":     {"start": 0, "end": 10, "current": min(100, max(0, p / 10 * 100)) if p > 0 and p <= 10 else (0 if p == 0 else 100), "done": p > 10},
        "1. Factor Computation":  {"start": 10, "end": 30, "current": min(100, max(0, (p - 10) / 20 * 100)) if 10 < p <= 30 else (0 if p <= 10 else 100), "done": p > 30},
        "2. Forward Returns":     {"start": 30, "end": 40, "current": min(100, max(0, (p - 30) / 10 * 100)) if 30 < p <= 40 else (0 if p <= 30 else 100), "done": p > 40},
        "3. IC Evaluation":       {"start": 40, "end": 80, "current": min(100, max(0, (p - 40) / 40 * 100)) if 40 < p <= 80 else (0 if p <= 40 else 100), "done": p > 80},
        "4. Analysis Precompute": {"start": 80, "end": 100, "current": min(100, max(0, (p - 80) / 20 * 100)) if 80 < p <= 100 else (0 if p <= 80 else 100), "done": p >= 100},
    }
    return {**state, "phases": phases, "system": _get_system_metrics()}


# ---------------------------------------------------------------------------
# Stale job reclaimer — auto-fail jobs stuck in "running" too long
# ---------------------------------------------------------------------------

_COMPUTE_JOB_TIMEOUT_SECONDS = 1800  # 30 minutes


def reclaim_stale_compute_jobs() -> int:
    """Find compute jobs that have been running longer than the timeout
    and mark them as failed.

    Called periodically from the app lifespan background loop.
    Returns the number of jobs reclaimed.
    """
    from backend.core.db import execute, query

    rows = query(
        "SELECT id FROM compute_jobs WHERE status = 'running' "
        "AND started_at < NOW() - INTERVAL '%s seconds'",
        (_COMPUTE_JOB_TIMEOUT_SECONDS,),
    )
    if not rows:
        return 0

    reclaimed = 0
    for row in rows:
        job_id = row["id"]
        try:
            execute(
                "UPDATE compute_jobs SET status = 'failed', "
                "error = 'Job exceeded timeout (%ss)', completed_at = NOW() "
                "WHERE id = %s AND status = 'running'",
                (_COMPUTE_JOB_TIMEOUT_SECONDS, job_id),
            )
            logger.warning("Reclaimed stale compute job %s (timeout > %ss)", job_id, _COMPUTE_JOB_TIMEOUT_SECONDS)
            reclaimed += 1
        except Exception as e:
            logger.error("Failed to reclaim compute job %s: %s", job_id, e)

    # Also reset the in-memory compute_state if it's stuck
    if reclaimed > 0:
        global _compute_state
        with _compute_lock:
            if _compute_state.get("status") == "running":
                _compute_state.update(status="idle", error=None)
                _save_compute_state()

    return reclaimed
