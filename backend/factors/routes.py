"""Factor mining and testing API endpoints."""

import logging
import uuid
from datetime import datetime
from typing import Optional

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False
    import platform
    IS_MACOS = platform.system() == 'Darwin'

from backend.factors.services import (
    _FACTOR_META, _FACTOR_FORMULAS,
    _resolve_factor_formula, _infer_category, _describe_factor,
    _safe_float, _sanitize, _compute_factor_quality_score,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/factor", tags=["factor"])

_jobs: dict[str, dict] = {}
_test_results: dict[str, dict] = {}

# ── Auto-migrate: factor_registry + seed from factor_metrics ──
try:
    from backend.core.db import query as _q, execute as _e

    # Seed factor_registry from factor_metrics if registry is empty
    _q("SELECT factor_id FROM factor_registry LIMIT 1")
except Exception:
    try:
        from backend.core.db import query as _q, execute as _e, transaction
        with transaction() as conn:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) FROM factor_registry")
            if cur.fetchone()[0] == 0:
                cur.execute("SELECT factor_name FROM factor_registry")
                for i, r in enumerate(cur.fetchall(), 1):
                    fid = f"FAC-{i:06d}"
                    fname = r["factor_name"]
                    cur.execute(
                        "INSERT INTO factor_registry (factor_id, factor_name, category, description, status, source) "
                        "VALUES (%s, %s, %s, %s, %s, %s) "
                        "ON CONFLICT (factor_name) DO NOTHING",
                        (fid, fname, _infer_category(fname), _describe_factor(fname), "active", "manual")
                    )
            conn.commit()
            cur.close()
    except Exception as e:
        logger.warning(f"factor_registry migration failed: {e}")

# ── Models ──────────────────────────────────────────────────────────

class MiningJobCreate(BaseModel):
    name: str
    stock_pool: str = ""
    min_abs_ic: float = 0.015
    min_ir: float = 0.1
    min_symbols: int = 50


class TestJobCreate(BaseModel):
    factors: list[str]
    stock_pool: str = ""
    start_date: str = ""
    end_date: str = ""
    benchmark: str = "000300"


class FactorPoolCreate(BaseModel):
    name: str
    description: str = ""
    factor_names: list[str] = []


class FactorPoolUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    factor_names: list[str] | None = None


# ── Factor Library ──────────────────────────────────────────────────

@router.get("/")
def list_factors(limit: int = 200):
    """List factors from factor_registry — fast single query."""
    from backend.core.db import query

    rows = query(
        "SELECT factor_id, factor_name, category, description, status, source, created_at "
        "FROM factor_registry ORDER BY factor_name LIMIT %s",
        (limit,),
    )
    if not rows:
        return {"factors": [], "total": 0, "note": "No factors registered yet. Use POST /api/factor/ to add one, or run factor compute."}

    return {"factors": [{
        "id": r["factor_id"],
        "factor": r["factor_name"],
        "category": r["category"],
        "description": r["description"],
        "status": r["status"],
        "source": r["source"],
        "created_at": str(r["created_at"]) if r["created_at"] else None,
    } for r in rows], "total": len(rows)}


@router.post("/")
def register_factor(
    factor_name: str,
    category: str = "other",
    description: str = "",
    source: str = "manual",
):
    """Register a new factor in factor_registry."""
    from backend.core.db import execute_returning

    # Check if already exists
    from backend.core.db import execute_one
    existing = execute_one("SELECT factor_id FROM factor_registry WHERE factor_name = %s", (factor_name,))
    if existing:
        return {"status": "exists", "factor_name": factor_name, "id": existing["factor_id"]}

    from backend.core.db import execute
    factor_id = f"FAC-{uuid.uuid4().hex[:8].upper()}"
    execute(
        "INSERT INTO factor_registry (factor_id, factor_name, category, description, source) VALUES (%s, %s, %s, %s, %s)",
        (factor_id, factor_name, category, description, source),
    )
    return {"status": "created", "factor_name": factor_name, "id": factor_id}


@router.patch("/status/{factor_name}")
def update_factor_status(factor_name: str, status: str):
    """Toggle factor status between active/inactive."""
    from backend.core.db import execute

    if status not in ("active", "inactive"):
        raise HTTPException(status_code=400, detail="status must be 'active' or 'inactive'")
    execute("UPDATE factor_registry SET status = %s WHERE factor_name = %s", (status, factor_name))
    return {"factor_name": factor_name, "status": status}


# ── Factor Pools CRUD ───────────────────────────────────────────────

@router.get("/factor-pools")
def list_factor_pools():
    """List all factor pools."""
    import json
    from backend.core.db import query
    rows = query("SELECT id, name, description, factor_names, created_at FROM factor_pools ORDER BY created_at")
    if not rows:
        return {"pools": []}

    # Build factor_id mapping
    id_rows = query("SELECT factor_name FROM factor_metrics")
    id_map = {r["factor_name"]: r["factor_id"] for r in id_rows if r.get("factor_id")}

    pools = []
    for r in rows:
        fn = r["factor_names"] if isinstance(r["factor_names"], list) else (
            json.loads(r["factor_names"]) if r["factor_names"] else []
        )
        pools.append({
            "id": r["id"], "name": r["name"], "description": r["description"] or "",
            "factor_names": fn,
            "factor_ids": [id_map.get(f, f"FAC-{f}") for f in fn],
            "created_at": str(r["created_at"]) if r["created_at"] else None,
        })
    return {"pools": pools}


@router.post("/factor-pools")
def create_factor_pool(req: FactorPoolCreate):
    """Create a new factor pool."""
    import json
    from backend.core.db import execute
    pool_id = f"fp-{uuid.uuid4().hex[:6]}"
    execute(
        "INSERT INTO factor_pools (id, name, description, factor_names) VALUES (%s, %s, %s, %s)",
        (pool_id, req.name, req.description, json.dumps(req.factor_names)),
    )
    return {"id": pool_id, "name": req.name, "description": req.description, "factor_names": req.factor_names}


@router.put("/factor-pools/{pool_id}")
def update_factor_pool(pool_id: str, req: FactorPoolUpdate):
    """Update a factor pool."""
    import json
    from backend.core.db import query, execute
    existing = query("SELECT name, description, factor_names FROM factor_pools WHERE id = %s", (pool_id,))
    if not existing:
        raise HTTPException(status_code=404, detail="Factor pool not found")
    row = existing[0]
    name = req.name if req.name is not None else row["name"]
    desc_val = req.description if req.description is not None else row.get("description", "")
    factors = req.factor_names if req.factor_names is not None else (
        row["factor_names"] if isinstance(row["factor_names"], list) else (
            json.loads(row["factor_names"]) if row["factor_names"] else []
        )
    )
    execute(
        "UPDATE factor_pools SET name=%s, description=%s, factor_names=%s WHERE id=%s",
        (name, desc_val, json.dumps(factors), pool_id),
    )
    return {"id": pool_id, "name": name, "description": desc_val, "factor_names": factors}


@router.delete("/factor-pools/{pool_id}")
def delete_factor_pool(pool_id: str):
    """Delete a factor pool."""
    from backend.core.db import execute
    execute("DELETE FROM factor_pools WHERE id = %s", (pool_id,))
    return {"deleted": pool_id}



# ── Stock Pools & Compute ────────────────────────────────────────────

@router.get("/stock-pools")
def list_stock_pools():
    """List available stock pools for IC filtering."""
    import json
    from backend.core.db import query
    rows = query("SELECT id, name, description, pool_type FROM stock_pools ORDER BY name")
    # Add "All Stocks" pseudo-pool
    pools = [{"id": "", "name": "", "description": "All stocks in the universe", "pool_type": "all"}]
    for r in (rows or []):
        pools.append({"id": r["id"], "name": r["name"], "description": r["description"] or "", "pool_type": r["pool_type"]})
    return {"pools": pools}


@router.get("/factors-with-ic")
def list_factors_with_ic(stock_pool: str = "", factor_pool: str = ""):
    """List all factors with IC metrics for a given stock pool."""
    import json
    from backend.core.db import query

    # Resolve factor pool → factor names
    factor_filter: list[str] = []
    if factor_pool:
        fp_rows = query("SELECT factor_names FROM factor_pools WHERE id = %s OR name = %s", (factor_pool, factor_pool))
        if fp_rows:
            fn = fp_rows[0]["factor_names"]
            factor_filter = fn if isinstance(fn, list) else (json.loads(fn) if fn else [])

    # Get factors from registry
    if factor_filter:
        f_rows = query("SELECT factor_id, factor_name, category, description, status, source FROM factor_registry WHERE factor_name = ANY(%s) ORDER BY factor_name", (factor_filter,))
    else:
        f_rows = query("SELECT factor_id, factor_name, category, description, status, source FROM factor_registry ORDER BY factor_name")

    if not f_rows:
        return {"factors": [], "total": 0, "stock_pool": stock_pool or "all"}

    # Get IC metrics for this stock pool
    ic_rows = query("SELECT factor_name, ic_mean, ic_std, ic_ir, ic_positive_ratio, symbol_count, date_count, computed_at FROM factor_ic_metrics WHERE stock_pool = %s", (stock_pool,))
    ic_map = {r["factor_name"]: r for r in (ic_rows or [])}

    factors = []
    for r in f_rows:
        fname = r["factor_name"]
        ic = ic_map.get(fname)
        factors.append({
            "factor_id": r["factor_id"],
            "factor_name": fname,
            "category": r["category"],
            "description": r["description"] or "",
            "status": r["status"],
            "source": r["source"],
            "ic_mean": float(ic["ic_mean"]) if ic and ic["ic_mean"] else None,
            "ic_std": float(ic["ic_std"]) if ic and ic["ic_std"] else None,
            "ic_ir": float(ic["ic_ir"]) if ic and ic["ic_ir"] else None,
            "ic_positive_ratio": float(ic["ic_positive_ratio"]) if ic and ic["ic_positive_ratio"] else None,
            "symbol_count": int(ic["symbol_count"]) if ic and ic["symbol_count"] else None,
            "date_count": int(ic["date_count"]) if ic and ic["date_count"] else None,
            "computed_at": str(ic["computed_at"]) if ic and ic["computed_at"] else None,
        })

    return {"factors": factors, "total": len(factors), "stock_pool": stock_pool or "all"}


# ── Compute state (single, always full-universe) ──
_compute_state: dict = {"status": "idle", "progress": 0, "total": 0, "computed": 0, "error": None, "last_computed_at": None, "logs": []}
_compute_lock = __import__("threading").Lock()


@router.post("/compute")
def compute_all_factors(stock_pool: str = "", factor_pool: str = ""):
    """Compute factors (full universe) and IC metrics for a stock pool.

    Dispatches to the task queue for worker execution instead of
    running as an in-process daemon thread.
    """
    from backend.tasks.models import TaskCreate
    from backend.tasks.service import create_task

    pool_name = stock_pool or ""
    factor_pool_name = factor_pool or ""

    job_id = f"cj-{pool_name or 'all'}-{datetime.now().strftime('%Y%m%d%H%M%S')}"

    task = create_task(TaskCreate(
        name=f"Compute Factors [{pool_name or 'all'}]",
        type="factor_compute",
        params={
            "action": "compute",
            "stock_pool": pool_name,
            "factor_pool": factor_pool_name,
            "job_id": job_id,
        },
        priority=0,
    ))

    _compute_state.update(
        status="running",
        progress=0,
        computed=0,
        total=0,
        error=None,
        logs=[{"ts": datetime.now().strftime("%H:%M:%S"), "msg": f"Task {task.id} dispatched to worker"}],
        task_id=task.id,
    )

    return {"status": "started", "task_id": task.id, "job_id": job_id, "stock_pool": pool_name or "all"}


# ── Compute Job History ─────────────────────────────────────────────

@router.get("/compute/jobs")
def list_compute_jobs(
    status: str = "",
    limit: int = 50,
    offset: int = 0,
):
    """List compute job history from DB."""
    from backend.core.db import query
    import json

    where = ""
    params: list = []
    if status:
        where = " WHERE status = %s"
        params.append(status)

    # Get total count
    count_rows = query(f"SELECT COUNT(*) as cnt FROM compute_jobs{where}", tuple(params))
    total = int(count_rows[0]["cnt"]) if count_rows else 0

    # Get jobs
    rows = query(
        f"SELECT id, library_id, library_name, stock_pool, factor_pool, status, "
        f"progress, total_factors, computed_factors, error, created_at, started_at, "
        f"completed_at, duration_seconds "
        f"FROM compute_jobs{where} ORDER BY created_at DESC LIMIT %s OFFSET %s",
        tuple(params) + (limit, offset),
    )

    jobs = []
    for r in (rows or []):
        jobs.append({
            "id": r["id"],
            "library_id": r["library_id"],
            "library_name": r["library_name"],
            "stock_pool": r["stock_pool"] or "",
            "factor_pool": r["factor_pool"] or "",
            "status": r["status"],
            "progress": int(r["progress"]),
            "total_factors": r["total_factors"],
            "computed_factors": r["computed_factors"],
            "error": r.get("error", ""),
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
        "SELECT id, library_id, library_name, stock_pool, factor_pool, status, "
        "progress, total_factors, computed_factors, error, created_at, started_at, "
        "completed_at, duration_seconds "
        "FROM compute_jobs WHERE id = %s",
        (job_id,),
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Compute job not found")

    r = rows[0]
    job = {
        "id": r["id"],
        "library_id": r["library_id"],
        "library_name": r["library_name"],
        "stock_pool": r["stock_pool"] or "",
        "factor_pool": r["factor_pool"] or "",
        "status": r["status"],
        "progress": int(r["progress"]),
        "total_factors": r["total_factors"],
        "computed_factors": r["computed_factors"],
        "error": r.get("error", ""),
        "created_at": str(r["created_at"]) if r["created_at"] else None,
        "started_at": str(r["started_at"]) if r["started_at"] else None,
        "completed_at": str(r["completed_at"]) if r["completed_at"] else None,
        "duration_seconds": r.get("duration_seconds", 0),
    }

    # Get logs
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


def _get_system_metrics():
    """Get current system resource usage (CPU, memory, disk)."""
    if HAS_PSUTIL:
        cpu = psutil.cpu_percent(interval=0.1)
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
        return {
            "cpu_percent": round(cpu, 1),
            "memory_percent": round(mem.percent, 1),
            "memory_used_gb": round(mem.used / (1024**3), 1),
            "memory_total_gb": round(mem.total / (1024**3), 1),
            "disk_percent": round(disk.percent, 1),
            "disk_used_gb": round(disk.used / (1024**3), 1),
            "disk_total_gb": round(disk.total / (1024**3), 1),
        }

    # Fallback: macOS built-in commands
    import subprocess
    import shutil

    def _run(cmd):
        try:
            return subprocess.check_output(cmd, shell=True, text=True).strip()
        except Exception:
            return ""

    # CPU: top -l 1 gives overall CPU usage
    cpu_line = _run("top -l 1 | head -5")
    cpu_pct = 0
    for line in cpu_line.split("\n"):
        if "CPU usage" in line:
            # "CPU usage: 1.67% user, 10.5% sys, 88.26% idle"
            parts = line.split(",")
            if len(parts) >= 2:
                try:
                    user = float(parts[0].split("%")[0].split()[-1])
                    sys_val = float(parts[1].split("%")[0].strip())
                    cpu_pct = user + sys_val
                except (ValueError, IndexError):
                    pass
            break

    # Memory: vm_stat
    mem_total = 0
    mem_used = 0
    mem_line = _run("sysctl -n hw.memsize")
    if mem_line:
        mem_total = int(mem_line)
    mem_free_line = _run("vm_stat | head -5")
    pages_free = 0
    for line in mem_free_line.split("\n"):
        if "Pages free" in line:
            try:
                pages_free = int(line.split(":")[-1].strip().rstrip("."))
            except (ValueError, IndexError):
                pass
    if mem_total and pages_free:
        page_size = 4096  # macOS default
        mem_used = mem_total - pages_free * page_size

    # Disk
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


@router.get("/compute/progress")
def compute_progress():
    """Get current compute state with per-phase progress and system metrics.
    Also syncs with task system for worker-dispatched compute jobs.
    """
    state = _compute_state

    # Sync state from task system if a task is running
    task_id = state.get("task_id")
    if task_id and state["status"] == "running":
        from backend.tasks.service import get_task
        task = get_task(task_id)
        if task:
            if task["status"] == "completed":
                state.update(status="completed", progress=100, task_id=None)
            elif task["status"] == "failed":
                state.update(status="failed", error=task.get("error"), task_id=None)
            elif task["status"] == "running":
                state["progress"] = task.get("progress", state.get("progress", 0))

    p = state.get("progress", 0)
    phases = {
        "0. Data Inspection":       {"start": 0, "end": 10, "current": min(100, max(0, p / 10 * 100)) if p > 0 and p <= 10 else (0 if p == 0 else 100), "done": p > 10},
        "1. Factor Computation":    {"start": 10, "end": 30, "current": min(100, max(0, (p - 10) / 20 * 100)) if 10 < p <= 30 else (0 if p <= 10 else 100), "done": p > 30},
        "2. Forward Returns":       {"start": 30, "end": 40, "current": min(100, max(0, (p - 30) / 10 * 100)) if 30 < p <= 40 else (0 if p <= 30 else 100), "done": p > 40},
        "3. IC Evaluation":         {"start": 40, "end": 80, "current": min(100, max(0, (p - 40) / 40 * 100)) if 40 < p <= 80 else (0 if p <= 40 else 100), "done": p > 80},
        "4. Analysis Precompute":   {"start": 80, "end": 100, "current": min(100, max(0, (p - 80) / 20 * 100)) if 80 < p <= 100 else (0 if p <= 80 else 100), "done": p >= 100},
    }
    return {
        **state,
        "phases": phases,
        "system": _get_system_metrics(),
    }


# ── Analysis cache helpers ──


def _load_analysis_cache(factor_name: str, stock_pool: str, periods: str = "1M,3M,6M,1Y"):
    """Load pre-computed analysis from separate cache tables. Returns None if IC cache not found."""
    from backend.core.db import query
    import json

    # IC metrics (required) — if not cached, full recompute will be triggered
    ic_rows = query(
        "SELECT * FROM factor_analysis_cache WHERE factor_name = %s AND stock_pool = %s",
        (factor_name, stock_pool),
    )
    if not ic_rows:
        return None
    r = ic_rows[0]
    ic_stats = json.loads(r["ic_stats"]) if isinstance(r["ic_stats"], str) else r["ic_stats"] or {}
    ic_histogram = json.loads(r["ic_histogram"]) if isinstance(r["ic_histogram"], str) else r["ic_histogram"] or []
    decay = json.loads(r["decay"]) if isinstance(r["decay"], str) else r["decay"] or []
    period_stats = json.loads(r["period_stats"]) if isinstance(r["period_stats"], str) else r["period_stats"] or []

    # Load IC time series
    ts_rows = query(
        "SELECT date, ic_value FROM factor_ic_timeseries WHERE factor_name = %s AND stock_pool = %s ORDER BY date",
        (factor_name, stock_pool),
    )
    ic_series = [{"date": str(r["date"]), "ic": round(float(r["ic_value"]), 4)} for r in (ts_rows or [])] if ts_rows else []

    # Economic Value (optional — may be computed on-demand)
    econ_data = _load_cached_economic(factor_name, stock_pool)
    group_summary = econ_data.get("group_summary", []) if econ_data else []
    # Ensure sharpe field exists in group_summary (legacy cache may lack it)
    for g in group_summary:
        if "sharpe" not in g:
            g["sharpe"] = 0
    ls_cumulative = econ_data.get("ls_cumulative", []) if econ_data else []
    nav = econ_data.get("nav", []) if econ_data else []
    signal_stability = econ_data.get("signal_stability", {}) if econ_data else {}
    n_groups = int(econ_data["n_groups"]) if econ_data else int(r.get("date_count", 0) or 0) // 50 + 1
    econ_stats = econ_data.get("stats", {}) if econ_data else {}

    # Peer correlation (optional)
    peer_corr = _load_cached_peer_correlation(factor_name, stock_pool) or []

    # Get factor info
    fid_rows = query("SELECT factor_id FROM factor_registry WHERE factor_name = %s", (factor_name,))
    fid = (fid_rows[0]["factor_id"] or f"FAC-{factor_name}") if fid_rows else f"FAC-{factor_name}"

    ls_annualized = float(econ_stats.get("ls_annualized", 0))
    ls_sharpe = float(econ_stats.get("ls_sharpe", 0))
    mean_ls_return = float(econ_stats.get("mean_ls_return", 0))
    max_dd = float(econ_stats.get("max_drawdown", 0))
    if group_summary and len(group_summary) > 3:
        if not ls_annualized:
            ls_annualized = float(group_summary[3].get("annualized", 0))
        if not mean_ls_return:
            mean_ls_return = float(group_summary[3].get("mean_return", 0))

    return _sanitize({
        "id": fid,
        "analysis_id": None,
        "library_id": None,
        "library_name": None,
        "stock_pool": stock_pool or None,
        "factor_pool": None,
        "factor_name": factor_name,
        "category": _infer_category(factor_name),
        "description": _describe_factor(factor_name),
        "formula": _resolve_factor_formula(factor_name),
        "symbol_count": int(r["symbol_count"]),
        "date_count": int(r["date_count"]),
        "ic_stats": ic_stats,
        "ic_series": ic_series,
        "ic_histogram": ic_histogram,
        "decay": decay,
        "period_stats": period_stats,
        "peer_correlation": peer_corr,
        "n_groups": int(econ_data["n_groups"]) if econ_data else 5,
        "nav": nav,
        "ls_cumulative": ls_cumulative,
        "group_summary": group_summary,
        "stats": {
            "total_dates": len(ic_series),
            "n_groups": int(econ_data["n_groups"]) if econ_data else 5,
            "mean_ls_return": mean_ls_return,
            "ls_annualized": ls_annualized,
            "ls_sharpe": ls_sharpe,
            "max_drawdown": max_dd,
            "hit_rate": float(econ_stats.get("hit_rate", 0)) if econ_data else 0,
        },
        "signal_stability": signal_stability,
        "computed_at": str(r["computed_at"]),
    })


def _write_ic_cache(factor_name: str, stock_pool: str, result: dict):
    """Write IC metrics to cache (fast path, called during compute_library)."""
    from backend.core.db import execute
    import json

    ic_stats = result.get("ic_stats", {})
    ic_histogram = result.get("ic_histogram", [])
    decay = result.get("decay", [])
    period_stats = result.get("period_stats", [])

    execute(
        """INSERT INTO factor_analysis_cache
           (factor_name, stock_pool, ic_stats, ic_histogram, decay, period_stats,
            symbol_count, date_count, computed_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
           ON CONFLICT (factor_name, stock_pool) DO UPDATE SET
               ic_stats=EXCLUDED.ic_stats, ic_histogram=EXCLUDED.ic_histogram,
               decay=EXCLUDED.decay, period_stats=EXCLUDED.period_stats,
               symbol_count=EXCLUDED.symbol_count, date_count=EXCLUDED.date_count,
               computed_at=NOW()""",
        (factor_name, stock_pool,
         json.dumps(ic_stats), json.dumps(ic_histogram), json.dumps(decay),
         json.dumps(period_stats),
         result.get("symbol_count", 0), result.get("date_count", 0)),
    )

    # Upsert IC time series (bulk)
    ic_series = result.get("ic_series", [])
    if ic_series:
        ts_values = [(factor_name, stock_pool, d["date"], float(d["ic"])) for d in ic_series]
        if ts_values:
            from psycopg2.extras import execute_values
            from backend.core.db import _connection
            with _connection() as conn:
                with conn.cursor() as cur:
                    execute_values(
                        cur,
                        """INSERT INTO factor_ic_timeseries (factor_name, stock_pool, date, ic_value)
                           VALUES %s ON CONFLICT (factor_name, stock_pool, date) DO UPDATE SET ic_value=EXCLUDED.ic_value""",
                        ts_values,
                        page_size=5000,
                    )
                conn.commit()


def _write_economic_cache(factor_name: str, stock_pool: str, result: dict):
    """Write Economic Value to cache (slow path, called on-demand by analyze_factor)."""
    from backend.core.db import execute
    import json

    stats = result.get("stats", {})
    signal_stability = result.get("signal_stability", {})
    n_groups = result.get("n_groups", 5)

    execute(
        """INSERT INTO factor_economic_cache
           (factor_name, stock_pool, group_summary, ls_cumulative, nav, signal_stability,
            n_groups, total_dates, ls_annualized, ls_sharpe, max_drawdown, hit_rate, computed_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
           ON CONFLICT (factor_name, stock_pool) DO UPDATE SET
               group_summary=EXCLUDED.group_summary, ls_cumulative=EXCLUDED.ls_cumulative,
               nav=EXCLUDED.nav, signal_stability=EXCLUDED.signal_stability,
               n_groups=EXCLUDED.n_groups, total_dates=EXCLUDED.total_dates,
               ls_annualized=EXCLUDED.ls_annualized, ls_sharpe=EXCLUDED.ls_sharpe,
               max_drawdown=EXCLUDED.max_drawdown, hit_rate=EXCLUDED.hit_rate,
               computed_at=NOW()""",
        (factor_name, stock_pool,
         json.dumps(result.get("group_summary", [])),
         json.dumps(result.get("ls_cumulative", [])),
         json.dumps(result.get("nav", [])),
         json.dumps(signal_stability),
         n_groups,
         stats.get("total_dates", 0),
         float(stats.get("ls_annualized", 0)),
         float(stats.get("ls_sharpe", 0)),
         float(stats.get("max_drawdown", 0)),
         float(stats.get("hit_rate", 0))),
    )


def _write_peer_correlation(factor_name: str, stock_pool: str, peer_corrs: list[dict]):
    """Write peer factor correlations to cache (on-demand)."""
    from psycopg2.extras import execute_values
    from backend.core.db import _connection

    if not peer_corrs:
        return

    rows = [(factor_name, stock_pool, p["factor"], float(p["correlation"])) for p in peer_corrs]
    with _connection() as conn:
        with conn.cursor() as cur:
            execute_values(
                cur,
                """INSERT INTO factor_peer_correlation (factor_name, stock_pool, peer_factor, correlation)
                   VALUES %s ON CONFLICT (factor_name, stock_pool, peer_factor) DO UPDATE SET
                   correlation=EXCLUDED.correlation, computed_at=NOW()""",
                rows,
                page_size=5000,
            )
        conn.commit()


def _load_cached_economic(factor_name: str, stock_pool: str) -> dict | None:
    """Load Economic Value from cache if available."""
    from backend.core.db import query
    import json

    rows = query(
        "SELECT * FROM factor_economic_cache WHERE factor_name = %s AND stock_pool = %s",
        (factor_name, stock_pool),
    )
    if not rows:
        return None
    r = rows[0]
    return {
        "group_summary": json.loads(r["group_summary"]) if isinstance(r["group_summary"], str) else r["group_summary"],
        "ls_cumulative": json.loads(r["ls_cumulative"]) if isinstance(r["ls_cumulative"], str) else r["ls_cumulative"],
        "nav": json.loads(r["nav"]) if isinstance(r["nav"], str) else r["nav"],
        "signal_stability": json.loads(r["signal_stability"]) if isinstance(r["signal_stability"], str) else r["signal_stability"],
        "n_groups": int(r["n_groups"]),
        "stats": {
            "total_dates": int(r["total_dates"]),
            "n_groups": int(r["n_groups"]),
            "ls_annualized": float(r["ls_annualized"]),
            "ls_sharpe": float(r["ls_sharpe"]),
            "max_drawdown": float(r["max_drawdown"]),
            "mean_ls_return": 0,  # derived from ls_cumulative if needed
            "hit_rate": float(r["hit_rate"]),
        },
    }


def _load_cached_peer_correlation(factor_name: str, stock_pool: str) -> list[dict] | None:
    """Load peer correlations from cache if available."""
    from backend.core.db import query

    rows = query(
        "SELECT peer_factor, correlation FROM factor_peer_correlation WHERE factor_name = %s AND stock_pool = %s ORDER BY correlation DESC",
        (factor_name, stock_pool),
    )
    if not rows:
        return None
    return [{"factor": r["peer_factor"], "correlation": float(r["correlation"])} for r in rows]



def _compute_peer_correlation(factor_name: str, stock_pool: str, symbols: list[str] = None) -> list[dict]:
    """Compute correlation between this factor and other top factors by |IC|."""
    from backend.core.db import query
    from scipy.stats import spearmanr

    # Get top 20 factors by |IC|
    top_factors = query(
        "SELECT factor_name, ABS(ic_mean) as abs_ic FROM factor_metrics ORDER BY abs_ic DESC LIMIT 20"
    )
    if not top_factors:
        return []

    target_factors = [r["factor_name"] for r in top_factors if r["factor_name"] != factor_name]
    if not target_factors:
        return []

    # Load this factor's values — limit to last 2 years for chunk pruning
    date_cutoff = (datetime.now() - pd.DateOffset(years=2)).strftime('%Y-%m-%d')
    if symbols:
        target_rows = query(
            "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s AND instrument = ANY(%s) AND date >= %s",
            (factor_name, symbols, date_cutoff),
        )
    else:
        target_rows = query(
            "SELECT fv.instrument, fv.date, fv.factor_value FROM factor_values fv "
            "WHERE fv.factor_name = %s AND fv.date >= %s AND fv.instrument IN ("
            "  SELECT DISTINCT instrument FROM factor_values WHERE factor_name = %s ORDER BY instrument LIMIT 100"
            ")",
            (factor_name, date_cutoff, factor_name),
        )
    if not target_rows:
        return []
    target_df = pd.DataFrame(target_rows)
    target_df["date"] = pd.to_datetime(target_df["date"])
    target_pivot = target_df.set_index(["date", "instrument"])[["factor_value"]].rename(columns={"factor_value": factor_name})

    result = []
    for other in target_factors[:10]:
        try:
            if symbols:
                other_rows = query(
                    "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s AND instrument = ANY(%s) AND date >= %s",
                    (other, symbols, date_cutoff),
                )
            else:
                other_rows = query(
                    "SELECT fv.instrument, fv.date, fv.factor_value FROM factor_values fv "
                    "WHERE fv.factor_name = %s AND fv.date >= %s AND fv.instrument IN ("
                    "  SELECT DISTINCT instrument FROM factor_values WHERE factor_name = %s ORDER BY instrument LIMIT 100"
                    ")",
                    (other, date_cutoff, other),
                )
            if not other_rows:
                continue
            other_df = pd.DataFrame(other_rows)
            other_df["date"] = pd.to_datetime(other_df["date"])
            other_pivot = other_df.set_index(["date", "instrument"])[["factor_value"]].rename(columns={"factor_value": other})

            # Find common indices
            common = target_pivot.index.intersection(other_pivot.index)
            if len(common) < 10:
                continue

            t_vals = target_pivot.loc[common, factor_name].dropna().values
            o_vals = other_pivot.loc[common, other].dropna().values
            if len(t_vals) < 10 or len(o_vals) < 10:
                continue

            corr, _ = spearmanr(t_vals, o_vals)
            if not np.isnan(corr):
                result.append({"factor": other, "correlation": round(float(corr), 3)})
        except Exception:
            continue

    result.sort(key=lambda x: abs(x["correlation"]), reverse=True)
    return result[:10]


@router.get("/analysis")
def analyze_factor(factor_name: str, stock_pool: str = "", library_id: str = "", periods: str = "1M,3M,6M,1Y", recompute: bool = False):
    """Deep analysis for a single factor: IC stats, time series, decay, period breakdown."""
    from backend.factors.evaluator import FactorEvaluator
    from backend.core.db import query
    import json
    import pandas as pd

    # Resolve stock pool
    effective_pool = stock_pool or ""
    pool_symbols: list[str] = []
    if effective_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (effective_pool, effective_pool))
        if pool_rows:
            all_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []
            # Limit to 50 symbols for fast interactive analysis
            pool_symbols = all_symbols[:50] if len(all_symbols) > 50 else all_symbols

    # Fast path: serve from pre-computed cache (IC + Economic + Robustness)
    if not recompute:
        cached = _load_analysis_cache(factor_name, effective_pool, periods)
        if cached:
            cached["stock_pool"] = effective_pool
            return cached
        # Cache miss but empty cache exists (symbol_count=0) — return empty result instead of recomputing
        empty_check = query(
            "SELECT symbol_count FROM factor_analysis_cache WHERE factor_name = %s AND stock_pool = %s",
            (factor_name, effective_pool),
        )
        if empty_check and int(empty_check[0]["symbol_count"]) == 0:
            return {
                "factor_name": factor_name, "symbol_count": 0, "date_count": 0,
                "ic_stats": {"ic_mean": 0, "ic_ir": 0, "ic_std": 0, "ic_positive_ratio": 0,
                             "ic_abs_mean": 0, "t_stat": 0, "monotonicity": 0, "quality_score": 0,
                             "ic_min": 0, "ic_max": 0},
                "ic_series": [], "ic_histogram": [], "decay": [], "period_stats": [],
                "peer_correlation": [], "n_groups": 5, "nav": [], "ls_cumulative": [],
                "group_summary": [], "stats": {}, "signal_stability": {},
            }

    # Load factor values — default to last 2 years for interactive analysis speed
    factor_sql = "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s"
    factor_params: list = [factor_name]
    # Add date range for hypertable chunk pruning (default: last 2 years)
    default_start = (datetime.now() - pd.DateOffset(years=2)).strftime('%Y-%m-%d')
    factor_sql += " AND date >= %s"
    factor_params.append(default_start)
    limit_instruments = not pool_symbols  # No pool → limit instruments to avoid loading millions of rows
    if pool_symbols:
        factor_sql += " AND instrument = ANY(%s)"
        factor_params.append(pool_symbols)
    if limit_instruments:
        # Use a subquery to get first 100 instruments with data
        factor_sql = (
            "SELECT fv.instrument, fv.date, fv.factor_value FROM factor_values fv "
            "WHERE fv.factor_name = %s AND fv.instrument IN ("
            "  SELECT DISTINCT instrument FROM factor_values WHERE factor_name = %s ORDER BY instrument LIMIT 100"
            ")"
        )
        factor_params = [factor_name, factor_name]
    factor_rows = query(factor_sql, tuple(factor_params))
    if not factor_rows:
        # Factor exists in registry but has no computed data — return empty result
        # instead of 404 to avoid frontend loading spinner
        empty_result = {
            "factor_name": factor_name, "symbol_count": 0, "date_count": 0,
            "ic_stats": {"ic_mean": 0, "ic_ir": 0, "ic_std": 0, "ic_positive_ratio": 0,
                         "ic_abs_mean": 0, "t_stat": 0, "monotonicity": 0, "quality_score": 0,
                         "ic_min": 0, "ic_max": 0},
            "ic_series": [], "ic_histogram": [], "decay": [], "period_stats": [],
            "peer_correlation": [], "n_groups": 5, "nav": [], "ls_cumulative": [],
            "group_summary": [], "stats": {}, "signal_stability": {},
            "computed_at": None,
        }
        if library_id:
            empty_result["library_id"] = library_id
        return empty_result

    factor_df = pd.DataFrame(factor_rows)
    factor_df["factor_name"] = factor_name

    # Narrow pool_symbols to only instruments that have factor data — avoids loading
    # millions of bar rows for the full pool when factors cover far fewer stocks.
    actual_instruments = sorted(factor_df["instrument"].unique().tolist())

    pivot = factor_df.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")

    # Build forward returns — only for instruments with factor data
    bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s) ORDER BY symbol, date"
    bar_rows = query(bar_sql, (actual_instruments,))
    if not bar_rows:
        raise HTTPException(status_code=404, detail="No bar data available")
    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

    evaluator = FactorEvaluator()
    ic_ts_dict = evaluator.compute_ic(pivot, fwd.to_frame())
    if factor_name not in ic_ts_dict:
        raise HTTPException(status_code=404, detail=f"No IC data for '{factor_name}'")

    ic_ts = ic_ts_dict[factor_name]

    # Ensure DatetimeIndex for period breakdown comparisons
    if not isinstance(ic_ts.index, pd.DatetimeIndex):
        ic_ts.index = pd.to_datetime(ic_ts.index)
        ic_ts = ic_ts.sort_index()

    # ── Overall IC statistics ──
    ic_mean = float(ic_ts.mean())
    ic_std = float(ic_ts.std())
    ic_ir = ic_mean / (ic_std + 1e-8)
    ic_positive_ratio = float((ic_ts > 0).mean())
    ic_abs_mean = float(ic_ts.abs().mean())
    t_stat = ic_mean / (ic_std / np.sqrt(len(ic_ts)) + 1e-8) if len(ic_ts) > 0 else 0.0

    # ── Monotonicity (use evaluator.evaluate) ──
    monotonicity = 0.0
    try:
        eval_results = evaluator.evaluate(pivot[[factor_name]].dropna(), fwd.to_frame())
        if eval_results:
            monotonicity = float(eval_results[0].monotonicity or 0)
    except Exception:
        pass

    # ── Composite quality score ──
    quality_score = _compute_factor_quality_score(
        ic_abs=abs(ic_mean), ir=ic_ir, mono=monotonicity,
        t_stat=abs(t_stat), ic_pos=ic_positive_ratio,
    )

    # ── IC distribution histogram ──
    ic_values = ic_ts.dropna().values
    ic_min = float(ic_values.min()) if len(ic_values) > 0 else 0.0
    ic_max = float(ic_values.max()) if len(ic_values) > 0 else 0.0
    hist_bins = np.linspace(-0.1, 0.1, 12)
    hist_counts, hist_edges = np.histogram(ic_values, bins=hist_bins)
    ic_histogram = [
        {"bin": f"{round(float(hist_edges[i]), 3)}", "count": int(hist_counts[i])}
        for i in range(len(hist_counts)) if hist_counts[i] > 0
    ]

    # ── IC time series ──
    ic_series = [{"date": str(d), "ic": round(float(v), 4)} for d, v in ic_ts.dropna().items()]

    # ── IC Decay ──
    decay = []
    for lag in [1, 2, 3, 5, 10, 20]:
        ret_lagged = fwd.groupby(level=0).shift(-lag) if lag > 1 else fwd
        ret_lagged = ret_lagged.dropna()
        if ret_lagged.empty or pivot.empty:
            continue
        try:
            common_dates = pivot.index.get_level_values(0).intersection(ret_lagged.index.get_level_values(0))
            if len(common_dates) < 5:
                continue
            fac_slice = pivot.loc[(slice(None),), [factor_name]].dropna()
            fac_aligned = fac_slice[fac_slice.index.get_level_values(0).isin(common_dates)]
            ret_aligned = ret_lagged[ret_lagged.index.get_level_values(0).isin(common_dates)]
            common_idx = fac_aligned.index.intersection(ret_aligned.index)
            if len(common_idx) < 10:
                continue
            fac_v = fac_aligned.loc[common_idx, factor_name]
            ret_v = ret_aligned.loc[common_idx]
            ic_lag = fac_v.rank().corr(ret_v.rank(), method="spearman")
            if not np.isnan(ic_lag):
                decay.append({"lag": lag, "ic": round(float(ic_lag), 4)})
        except Exception:
            continue

    if not decay:
        decay.append({"lag": 1, "ic": ic_mean})

    # ── Period breakdown ──
    period_list = [p.strip() for p in periods.split(",")]
    period_stats = []
    for period in period_list:
        months = {"1M": 1, "3M": 3, "6M": 6, "1Y": 12}.get(period, None)
        if months is None:
            continue
        cutoff = pd.Timestamp.now() - pd.DateOffset(months=months)
        ic_subset = ic_ts[ic_ts.index >= cutoff]
        if len(ic_subset) < 5:
            continue
        p_mean = float(ic_subset.mean())
        p_std = float(ic_subset.std())
        p_ir = p_mean / (p_std + 1e-8)
        period_stats.append({
            "period": period,
            "ic": round(p_mean, 4),
            "ir": round(p_ir, 2),
            "rankIC": round(p_mean, 4),  # Approximate
        })

    # ── Sector/Industry breakdown — skipped (no industry data) ──

    # ── Group returns (quintile analysis) ──
    n_groups = 10
    fac_col = pivot[[factor_name]].squeeze()
    group_daily = []
    ls_returns = []
    total_qs_dates = 0
    mono_count = 0

    # Normalize pivot index dates to Timestamp so they match fwd's index type
    if len(pivot) > 0:
        first_date = pivot.index.get_level_values(0)[0]
        if not isinstance(first_date, pd.Timestamp):
            pivot = pivot.copy()
            pivot.index = pd.MultiIndex.from_arrays(
                [pd.to_datetime(pivot.index.get_level_values(0)), pivot.index.get_level_values(1)],
                names=pivot.index.names,
            )
            fac_col = pivot[[factor_name]].squeeze()

    if len(fwd) > 0:
        first_fwd_date = fwd.index.get_level_values(0)[0]
        if not isinstance(first_fwd_date, pd.Timestamp):
            fwd = fwd.copy()
            fwd.index = pd.MultiIndex.from_arrays(
                [pd.to_datetime(fwd.index.get_level_values(0)), fwd.index.get_level_values(1)],
                names=fwd.index.names,
            )

    # Adaptive: find max stocks available across dates, set threshold accordingly
    # Only consider dates present in both fac_col and fwd indices
    fwd_dates = set(fwd.index.get_level_values(0))
    common_dates = [d for d in pivot.index.get_level_values(0).unique()[:50] if d in fwd_dates]
    max_avail = max(
        len(fac_col.loc[date].dropna().index.intersection(fwd.loc[date].dropna().index))
        for date in common_dates
    ) if common_dates else 0

    # Dynamic grouping: more stocks → finer granularity
    if max_avail >= 100:
        pass  # keep n_groups=10 (decile)
    elif max_avail >= 20:
        n_groups = 5  # quintile
    elif max_avail >= 6:
        n_groups = 3  # tercile
    elif max_avail >= 4:
        n_groups = 2  # binary split

    min_stocks = n_groups + 2  # at least n_groups+2 for basic qcut feasibility
    dates_list = pivot.index.get_level_values(0).unique().tolist()

    for date in dates_list:
        fac = fac_col.loc[date].dropna()
        if date not in fwd.index.get_level_values(0):
            continue
        ret = fwd.loc[date].dropna()
        common = fac.index.intersection(ret.index)
        if len(common) < min_stocks:
            continue
        if fac.loc[common].std() < 1e-10:
            continue
        try:
            q = pd.qcut(
                fac.loc[common].rank(method="first"),
                n_groups, labels=False, duplicates="drop"
            )
            if q.nunique() < 2:
                continue
            grp_ret = ret.loc[common].groupby(q).mean()
            day_groups = {f"Q{i+1}": round(float(grp_ret.get(i, 0)), 6)
                          for i in range(len(grp_ret))}
            day_groups["_date"] = str(date)
            if len(grp_ret) >= 2:
                day_groups["_ls"] = round(float(grp_ret.iloc[-1] - grp_ret.iloc[0]), 6)
            group_daily.append(day_groups)
            diffs = grp_ret.diff().dropna()
            if len(diffs) > 0 and (diffs > 0).all():
                mono_count += 1
            if len(grp_ret) >= 2:
                ls_returns.append(float(grp_ret.iloc[-1] - grp_ret.iloc[0]))
            total_qs_dates += 1
        except (ValueError, KeyError):
            pass

    # Fallback: reduce groups if still not enough dates
    if len(group_daily) < 5 and n_groups > 2:
        prev_n = n_groups
        n_groups = max(2, n_groups - 2)
        min_stocks = n_groups + 2

        group_daily = []
        ls_returns = []
        total_qs_dates = 0
        mono_count = 0

        for date in dates_list:
            fac = fac_col.loc[date].dropna()
            if date not in fwd.index.get_level_values(0):
                continue
            ret = fwd.loc[date].dropna()
            common = fac.index.intersection(ret.index)
            if len(common) < min_stocks:
                continue
            if fac.loc[common].std() < 1e-10:
                continue
            try:
                q = pd.qcut(
                    fac.loc[common].rank(method="first"),
                    n_groups, labels=False, duplicates="drop"
                )
                if q.nunique() < 2:
                    continue
                grp_ret = ret.loc[common].groupby(q).mean()
                day_groups = {f"Q{i+1}": round(float(grp_ret.get(i, 0)), 6)
                              for i in range(len(grp_ret))}
                day_groups["_date"] = str(date)
                if len(grp_ret) >= 2:
                    day_groups["_ls"] = round(float(grp_ret.iloc[-1] - grp_ret.iloc[0]), 6)
                group_daily.append(day_groups)
                diffs = grp_ret.diff().dropna()
                if len(diffs) > 0 and (diffs > 0).all():
                    mono_count += 1
                if len(grp_ret) >= 2:
                    ls_returns.append(float(grp_ret.iloc[-1] - grp_ret.iloc[0]))
                total_qs_dates += 1
            except (ValueError, KeyError):
                pass

    # ── Quintile NAV curves ──
    quintile_nav = []
    ls_cumulative = []
    if group_daily:
        nav_accum = {f"Q{i+1}": 1.0 for i in range(n_groups)}
        nav_accum["LS"] = 1.0
        for g in group_daily:
            row = {"date": g["_date"]}
            for qi in range(n_groups):
                qn = f"Q{qi+1}"
                ret_val = g.get(qn, 0)
                nav_accum[qn] *= (1 + ret_val)
                row[qn] = round(nav_accum[qn], 4)
            ls_val = g.get("_ls", 0)
            if not np.isnan(ls_val):
                nav_accum["LS"] *= (1 + ls_val)
            row["LS"] = round(nav_accum["LS"], 4)
            quintile_nav.append(row)
            if not np.isnan(ls_val):
                ls_cumulative.append({
                    "date": g["_date"],
                    "ls_return": ls_val,
                    "cumulative": round(nav_accum["LS"] - 1, 4),
                })

    group_quintile = []
    if group_daily:
        for q_idx in range(n_groups):
            q_name = f"Q{q_idx+1}"
            vals = [g.get(q_name, 0) for g in group_daily]
            if not any(v == 0 for v in vals):
                mean_ret = float(np.mean(vals))
                std_ret = float(np.std(vals))
                group_quintile.append({
                    "group": q_name,
                    "mean_return": round(mean_ret, 6),
                    "annualized": round(mean_ret * 252, 4),
                    "sharpe": round(mean_ret / (std_ret + 1e-8), 2),
                })
        if ls_returns:
            ls_vals = [v for v in ls_returns if not np.isnan(v)]
            if ls_vals:
                ls_mean = float(np.mean(ls_vals))
                ls_std = float(np.std(ls_vals))
                group_quintile.append({
                    "group": "Long-Short",
                    "mean_return": round(ls_mean, 6),
                    "annualized": round(ls_mean * 252, 4),
                    "sharpe": round(ls_mean / (ls_std + 1e-8), 2),
                })

    # ── Factor correlation (with peer factors) — limit to actual_instruments ──
    peer_corr = []
    try:
        if actual_instruments:
            all_factor_rows = query(
                "SELECT factor_name FROM factor_registry WHERE factor_name != %s LIMIT 20",
                (factor_name,),
            )
            peer_names = [r["factor_name"] for r in (all_factor_rows or [])] if all_factor_rows else []
            if peer_names:
                all_names = peer_names + [factor_name]
                corr_ph = ",".join(["%s"] * len(all_names))
                inst_ph = ",".join(["%s"] * len(actual_instruments))
                peer_rows = query(
                    f"SELECT instrument, date, factor_name, factor_value FROM factor_values "
                    f"WHERE factor_name IN ({corr_ph}) AND instrument IN ({inst_ph}) ORDER BY date, instrument",
                    tuple(all_names) + tuple(actual_instruments),
                )
            if peer_rows:
                peer_df = pd.DataFrame(peer_rows)
                peer_pivot = peer_df.pivot_table(
                    index=["date", "instrument"], columns="factor_name", values="factor_value"
                )
                peer_corr_matrix = peer_pivot.corr(method="spearman")
                if factor_name in peer_corr_matrix.columns:
                    for fname in peer_corr_matrix.columns:
                        if fname == factor_name:
                            continue
                        cval = peer_corr_matrix[fname].get(factor_name)
                        if cval is not None and not np.isnan(cval):
                            peer_corr.append({
                                "factor": fname,
                                "correlation": round(float(cval), 4),
                            })
                    peer_corr.sort(key=lambda x: abs(x["correlation"]), reverse=True)
                    peer_corr = peer_corr[:10]
    except Exception:
        logger.exception("peer correlation failed")

    # ── Signal stability (rank turnover) ──
    signal_stability = {"avg_rank_corr": 0, "avg_turnover": 0, "top10_turnover": 0}
    turnover_series = []
    try:
        if len(pivot) > 2:
            rank_ts = pivot[[factor_name]].groupby(level=0).rank(method="first").squeeze()
            if isinstance(rank_ts, pd.Series) and rank_ts.nunique() > 1:
                dates_ranked = pivot.index.get_level_values(0).unique()
                prev_ranks = None
                rank_corrs = []
                top10_turns = []
                prev_date = None
                for date in dates_ranked:
                    cur_ranks = rank_ts.loc[date].dropna()
                    if prev_ranks is not None:
                        common_idx = cur_ranks.index.intersection(prev_ranks.index)
                        if len(common_idx) >= 3:
                            rc = cur_ranks.loc[common_idx].rank().corr(prev_ranks.loc[common_idx].rank(), method="spearman")
                            if not np.isnan(rc):
                                rank_corrs.append(float(rc))
                            prev_top = set(prev_ranks.loc[common_idx].nsmallest(10).index)
                            cur_top = set(cur_ranks.loc[common_idx].nsmallest(10).index)
                            if prev_top and cur_top:
                                turnover = len(cur_top - prev_top) / len(prev_top)
                                top10_turns.append(turnover)
                                turnover_series.append({"date": str(prev_date), "turnover": round(turnover, 4)})
                    prev_ranks = cur_ranks
                    prev_date = date
                if rank_corrs:
                    signal_stability["avg_rank_corr"] = round(float(np.mean(rank_corrs)), 4)
                if top10_turns:
                    signal_stability["avg_turnover"] = round(float(np.mean(top10_turns)), 4)
                    signal_stability["top10_turnover"] = round(float(np.mean(top10_turns)), 4)
    except Exception:
        logger.exception("signal stability failed")

    # Get factor_id
    fid_rows = query("SELECT factor_id FROM factor_registry WHERE factor_name = %s", (factor_name,))
    fid = (fid_rows[0]["factor_id"] or f"FAC-{factor_name}") if fid_rows else f"FAC-{factor_name}"

    result = {
        "id": fid,
        "analysis_id": None,
        "library_id": None,
        "library_name": None,
        "stock_pool": effective_pool,
        "factor_pool": None,
        "factor_name": factor_name,
        "category": _infer_category(factor_name),
        "description": _describe_factor(factor_name),
        "formula": _resolve_factor_formula(factor_name),
        "symbol_count": int(factor_df["instrument"].nunique()),
        "date_count": int(factor_df["date"].nunique()),
        "ic_stats": {
            "ic_mean": round(ic_mean, 4),
            "ic_ir": round(ic_ir, 2),
            "ic_std": round(ic_std, 4),
            "ic_positive_ratio": round(ic_positive_ratio, 4),
            "ic_abs_mean": round(ic_abs_mean, 4),
            "t_stat": round(t_stat, 2),
            "monotonicity": round(monotonicity, 4),
            "quality_score": quality_score,
            "ic_min": round(ic_min, 4),
            "ic_max": round(ic_max, 4),
        },
        "ic_series": ic_series,
        "ic_histogram": ic_histogram,
        "decay": decay,
        "period_stats": period_stats,
        "peer_correlation": peer_corr,
        "n_groups": n_groups,
        "nav": quintile_nav,
        "ls_cumulative": ls_cumulative,
        "group_summary": group_quintile,
        "stats": {
            "total_dates": len(ic_series),
            "n_groups": n_groups,
            "mean_ls_return": float(np.mean([v for v in ls_returns if not np.isnan(v)])) if ls_returns else 0,
            "ls_annualized": float(np.mean([v for v in ls_returns if not np.isnan(v)]) * 252) if ls_returns else 0,
            "ls_sharpe": 0,
            "max_drawdown": 0,
        },
        "signal_stability": signal_stability,
    }

    # Compute LS sharpe and max drawdown from ls_returns
    ls_vals = [v for v in ls_returns if not np.isnan(v)] if ls_returns else []
    if ls_vals:
        result["stats"]["ls_sharpe"] = round(float(np.mean(ls_vals)) / (float(np.std(ls_vals)) + 1e-8), 2)
        cum = np.cumprod(1 + np.array(ls_vals)) - 1
        if len(cum) > 0:
            result["stats"]["max_drawdown"] = round(float((cum - np.maximum.accumulate(cum)).min()), 4)

    # Write computed result to separate cache tables
    try:
        _write_ic_cache(factor_name, effective_pool, result)
    except Exception:
        logger.warning(f"Failed to write IC cache for {factor_name}/{effective_pool}")
    try:
        _write_economic_cache(factor_name, effective_pool, result)
    except Exception:
        logger.warning(f"Failed to write economic cache for {factor_name}/{effective_pool}")
    try:
        _write_peer_correlation(factor_name, effective_pool, result.get("peer_correlation", []))
    except Exception:
        logger.warning(f"Failed to write peer correlation for {factor_name}/{effective_pool}")

    return _sanitize(result)


@router.post("/analysis/{factor_name}/compute")
def compute_factor_analysis(factor_name: str, stock_pool: str = ""):
    """Trigger pre-computation of factor analysis and cache the result."""
    state_key = f"{factor_name}:{stock_pool}"
    state = _jobs.get(state_key)
    if state and state.get("status") == "running":
        return {"status": "already_running", "factor": factor_name, "stock_pool": stock_pool}

    import threading

    def _run():
        _jobs[state_key] = {"status": "running", "factor": factor_name, "stock_pool": stock_pool}
        try:
            # Call the analysis endpoint logic directly (triggers compute + cache)
            import httpx
            from backend.core.db import query
            import json

            pool_symbols: list[str] = []
            if stock_pool:
                pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
                if pool_rows:
                    all_syms = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []
                    pool_symbols = all_syms[:200] if len(all_syms) > 200 else all_syms

            # Load factor values
            factor_sql = "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s"
            factor_params: list = [factor_name]
            if pool_symbols:
                factor_sql += " AND instrument = ANY(%s)"
                factor_params.append(pool_symbols)
            factor_rows = query(factor_sql, tuple(factor_params))
            if not factor_rows:
                _jobs[state_key] = {"status": "failed", "error": "No factor data"}
                return

            factor_df = pd.DataFrame(factor_rows)
            factor_df["factor_name"] = factor_name
            actual_instruments = sorted(factor_df["instrument"].unique().tolist())

            pivot = factor_df.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")

            bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s) ORDER BY symbol, date"
            bar_rows = query(bar_sql, (actual_instruments,))
            if not bar_rows:
                _jobs[state_key] = {"status": "failed", "error": "No bar data"}
                return
            bar_df = pd.DataFrame(bar_rows)
            bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
            bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
            fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

            evaluator = FactorEvaluator()
            ic_ts_dict = evaluator.compute_ic(pivot, fwd.to_frame())
            if factor_name not in ic_ts_dict:
                _jobs[state_key] = {"status": "failed", "error": "No IC data"}
                return

            ic_ts = ic_ts_dict[factor_name]
            if not isinstance(ic_ts.index, pd.DatetimeIndex):
                ic_ts.index = pd.to_datetime(ic_ts.index)
                ic_ts = ic_ts.sort_index()

            # Build minimal result dict for cache
            ic_mean = float(ic_ts.mean())
            ic_std = float(ic_ts.std())
            ic_ir = ic_mean / (ic_std + 1e-8)
            ic_positive_ratio = float((ic_ts > 0).mean())
            ic_abs_mean = float(ic_ts.abs().mean())
            ic_values = ic_ts.dropna().values
            ic_min = float(ic_values.min()) if len(ic_values) > 0 else 0.0
            ic_max = float(ic_values.max()) if len(ic_values) > 0 else 0.0

            hist_bins = np.linspace(-0.1, 0.1, 12)
            hist_counts, hist_edges = np.histogram(ic_values, bins=hist_bins)
            ic_histogram = [
                {"bin": f"{round(float(hist_edges[i]), 3)}", "count": int(hist_counts[i])}
                for i in range(len(hist_counts)) if hist_counts[i] > 0
            ]

            ic_series = [{"date": str(d), "ic": round(float(v), 4)} for d, v in ic_ts.dropna().items()]

            # IC decay (simplified)
            decay = []
            for lag in [1, 2, 3, 5, 10, 20]:
                ret_lagged = fwd.groupby(level=0).shift(-lag) if lag > 1 else fwd
                ret_lagged = ret_lagged.dropna()
                if ret_lagged.empty or pivot.empty:
                    continue
                try:
                    common_dates = pivot.index.get_level_values(0).intersection(ret_lagged.index.get_level_values(0))
                    if len(common_dates) < 5:
                        continue
                    fac_aligned = pivot.loc[(slice(None),), [factor_name]].dropna()
                    fac_aligned = fac_aligned[fac_aligned.index.get_level_values(0).isin(common_dates)]
                    ret_aligned = ret_lagged[ret_lagged.index.get_level_values(0).isin(common_dates)]
                    common_idx = fac_aligned.index.intersection(ret_aligned.index)
                    if len(common_idx) < 10:
                        continue
                    ic_lag = fac_aligned.loc[common_idx, factor_name].rank().corr(ret_aligned.loc[common_idx].rank(), method="spearman")
                    if not np.isnan(ic_lag):
                        decay.append({"lag": lag, "ic": round(float(ic_lag), 4)})
                except Exception:
                    continue
            if not decay:
                decay.append({"lag": 1, "ic": ic_mean})

            # Period stats
            period_stats = []
            for period, months in [("1M", 1), ("3M", 3), ("6M", 6), ("1Y", 12)]:
                cutoff = pd.Timestamp.now() - pd.DateOffset(months=months)
                ic_subset = ic_ts[ic_ts.index >= cutoff]
                if len(ic_subset) < 5:
                    continue
                p_mean = float(ic_subset.mean())
                p_std = float(ic_subset.std())
                p_ir = p_mean / (p_std + 1e-8)
                period_stats.append({"period": period, "ic": round(p_mean, 4), "ir": round(p_ir, 2), "rankIC": round(p_mean, 4)})

            # Group returns
            grp_result = _compute_group_returns(pivot, fwd, factor_name)

            result = {
                "factor_name": factor_name,
                "symbol_count": int(factor_df["instrument"].nunique()),
                "date_count": int(factor_df["date"].nunique()),
                "ic_stats": {
                    "ic_mean": round(ic_mean, 4), "ic_ir": round(ic_ir, 2), "ic_std": round(ic_std, 4),
                    "ic_positive_ratio": round(ic_positive_ratio, 4), "ic_abs_mean": round(ic_abs_mean, 4),
                    "t_stat": round(ic_mean / (ic_std / np.sqrt(len(ic_ts)) + 1e-8), 2),
                    "monotonicity": 0, "quality_score": 0, "ic_min": round(ic_min, 4), "ic_max": round(ic_max, 4),
                },
                "ic_series": ic_series,
                "ic_histogram": ic_histogram,
                "decay": decay,
                "period_stats": period_stats,
                "n_groups": grp_result.get("n_groups", 10),
                **grp_result,
            }

            _write_ic_cache(factor_name, stock_pool, result)
            _write_economic_cache(factor_name, stock_pool, result)
            _write_peer_correlation(factor_name, stock_pool, result.get("peer_correlation", []))
            _jobs[state_key] = {"status": "completed", "factor": factor_name, "stock_pool": stock_pool}

        except Exception as e:
            _jobs[state_key] = {"status": "failed", "error": str(e)}
            logger.exception(f"Compute analysis failed for {factor_name}/{stock_pool}")

    threading.Thread(target=_run, daemon=True).start()
    return {"status": "started", "factor": factor_name, "stock_pool": stock_pool}


@router.get("/analysis/{factor_name}/compute/progress")
def compute_analysis_progress(factor_name: str, stock_pool: str = ""):
    """Check progress of a factor analysis computation."""
    state_key = f"{factor_name}:{stock_pool}"
    state = _jobs.get(state_key, {})
    return state


def _compute_group_returns(pivot, fwd, factor_name, start_date="", end_date=""):
    """Compute factor group returns (daily grouping, NAV, LS cumulative, stats).
    Reusable by both analyze_factor and factor_backtest."""

    # Normalize pivot index dates to Timestamp so they match fwd's index type
    if len(pivot) > 0:
        first_date = pivot.index.get_level_values(0)[0]
        if not isinstance(first_date, pd.Timestamp):
            pivot = pivot.copy()
            pivot.index = pd.MultiIndex.from_arrays(
                [pd.to_datetime(pivot.index.get_level_values(0)), pivot.index.get_level_values(1)],
                names=pivot.index.names,
            )
            fac_col = pivot[[factor_name]].squeeze()

    if len(fwd) > 0:
        first_fwd_date = fwd.index.get_level_values(0)[0]
        if not isinstance(first_fwd_date, pd.Timestamp):
            fwd = fwd.copy()
            fwd.index = pd.MultiIndex.from_arrays(
                [pd.to_datetime(fwd.index.get_level_values(0)), fwd.index.get_level_values(1)],
                names=fwd.index.names,
            )

    n_groups = 5
    fac_col = pivot[[factor_name]].squeeze()

    # Apply date range filter if provided
    all_dates = pivot.index.get_level_values(0).unique().tolist()
    if start_date:
        try:
            sd = pd.Timestamp(start_date)
            all_dates = [d for d in all_dates if d >= sd]
        except Exception:
            pass
    if end_date:
        try:
            ed = pd.Timestamp(end_date)
            all_dates = [d for d in all_dates if d <= ed]
        except Exception:
            pass

    group_daily = []
    ls_returns = []

    # Filter dates to those present in both pivot and fwd
    fwd_dates = set(fwd.index.get_level_values(0))
    all_dates = [d for d in all_dates if d in fwd_dates]

    # Adaptive n_groups based on available stocks
    max_avail = max(
        len(fac_col.loc[date].dropna().index.intersection(fwd.loc[date].dropna().index))
        for date in all_dates[:50]
    ) if all_dates else 0

    if max_avail >= 15:
        pass  # keep n_groups=5
    elif max_avail >= 6:
        n_groups = 3
    elif max_avail >= 4:
        n_groups = 2

    min_stocks = n_groups + 2

    for date in all_dates:
        fac = fac_col.loc[date].dropna()
        if date not in fwd.index.get_level_values(0):
            continue
        ret = fwd.loc[date].dropna()
        common = fac.index.intersection(ret.index)
        if len(common) < min_stocks:
            continue
        if fac.loc[common].std() < 1e-10:
            continue
        try:
            q = pd.qcut(
                fac.loc[common].rank(method="first"),
                n_groups, labels=False, duplicates="drop"
            )
            if q.nunique() < 2:
                continue
            grp_ret = ret.loc[common].groupby(q).mean()
            day_groups = {f"Q{i+1}": round(float(grp_ret.get(i, 0)), 6)
                          for i in range(len(grp_ret))}
            day_groups["_date"] = str(date)
            if len(grp_ret) >= 2:
                day_groups["_ls"] = round(float(grp_ret.iloc[-1] - grp_ret.iloc[0]), 6)
            group_daily.append(day_groups)
            if len(grp_ret) >= 2:
                ls_returns.append(float(grp_ret.iloc[-1] - grp_ret.iloc[0]))
        except (ValueError, KeyError):
            pass

    # Fallback: reduce groups if still not enough dates
    if len(group_daily) < 5 and n_groups > 2:
        n_groups = max(2, n_groups - 2)
        min_stocks = n_groups + 2
        group_daily = []
        ls_returns = []

        for date in all_dates:
            fac = fac_col.loc[date].dropna()
            if date not in fwd.index.get_level_values(0):
                continue
            ret = fwd.loc[date].dropna()
            common = fac.index.intersection(ret.index)
            if len(common) < min_stocks:
                continue
            if fac.loc[common].std() < 1e-10:
                continue
            try:
                q = pd.qcut(
                    fac.loc[common].rank(method="first"),
                    n_groups, labels=False, duplicates="drop"
                )
                if q.nunique() < 2:
                    continue
                grp_ret = ret.loc[common].groupby(q).mean()
                day_groups = {f"Q{i+1}": round(float(grp_ret.get(i, 0)), 6)
                              for i in range(len(grp_ret))}
                day_groups["_date"] = str(date)
                if len(grp_ret) >= 2:
                    day_groups["_ls"] = round(float(grp_ret.iloc[-1] - grp_ret.iloc[0]), 6)
                group_daily.append(day_groups)
                if len(grp_ret) >= 2:
                    ls_returns.append(float(grp_ret.iloc[-1] - grp_ret.iloc[0]))
            except (ValueError, KeyError):
                pass

    # Build NAV curves
    nav = []
    ls_cumulative = []
    if group_daily:
        nav_accum = {f"Q{i+1}": 1.0 for i in range(n_groups)}
        nav_accum["LS"] = 1.0
        for g in group_daily:
            row = {"date": g["_date"]}
            for qi in range(n_groups):
                qn = f"Q{qi+1}"
                ret_val = g.get(qn, 0)
                nav_accum[qn] *= (1 + ret_val)
                row[qn] = round(nav_accum[qn], 4)
            ls_val = g.get("_ls", 0)
            if not np.isnan(ls_val):
                nav_accum["LS"] *= (1 + ls_val)
            row["LS"] = round(nav_accum["LS"], 4)
            nav.append(row)
            if not np.isnan(ls_val):
                ls_cumulative.append({
                    "date": g["_date"],
                    "ls_return": round(ls_val, 6),
                    "cumulative": round(nav_accum["LS"] - 1, 4),
                })

    # Group summary
    group_summary = []
    if group_daily:
        for q_idx in range(n_groups):
            q_name = f"Q{q_idx+1}"
            vals = [g.get(q_name, 0) for g in group_daily]
            mean_ret = float(np.mean(vals))
            group_summary.append({
                "group": q_name,
                "mean_return": round(mean_ret, 6),
                "annualized": round(mean_ret * 252, 4),
                "sharpe": round(mean_ret / (float(np.std(vals)) + 1e-8), 2),
            })
        ls_vals = [v for v in ls_returns if not np.isnan(v)]
        if ls_vals:
            ls_mean = float(np.mean(ls_vals))
            ls_std = float(np.std(ls_vals))
            group_summary.append({
                "group": "Long-Short",
                "mean_return": round(ls_mean, 6),
                "annualized": round(ls_mean * 252, 4),
                "sharpe": round(ls_mean / (ls_std + 1e-8), 2),
            })

    # Stats
    ls_vals = [v for v in ls_returns if not np.isnan(v)]
    stats = {
        "total_dates": len(group_daily),
        "n_groups": n_groups,
        "mean_ls_return": round(float(np.mean(ls_vals)), 6) if ls_vals else 0,
        "ls_annualized": round(float(np.mean(ls_vals) * 252), 4) if ls_vals else 0,
        "ls_sharpe": 0,
        "max_drawdown": 0,
    }
    if ls_vals:
        ls_std = float(np.std(ls_vals))
        stats["ls_sharpe"] = round(float(np.mean(ls_vals)) / (ls_std + 1e-8), 2)
        cum = np.cumprod(1 + np.array(ls_vals)) - 1
        if len(cum) > 0:
            running_max = np.maximum.accumulate(cum)
            drawdowns = cum - running_max
            stats["max_drawdown"] = round(float(drawdowns.min()), 4)

    # Signal stability — rank turnover
    rank_corrs = []
    top10_turns = []
    if group_daily and len(pivot) > 2:
        try:
            rank_ts = pivot[[factor_name]].groupby(level=0).rank(method="first").squeeze()
            if isinstance(rank_ts, pd.Series) and rank_ts.nunique() > 1:
                dates_ranked = pivot.index.get_level_values(0).unique()
                date_set = set(pd.Timestamp(g["_date"]) for g in group_daily)
                prev_ranks = None
                for date in dates_ranked:
                    cur_ranks = rank_ts.loc[date].dropna()
                    if prev_ranks is not None and pd.Timestamp(date) in date_set:
                        common_idx = cur_ranks.index.intersection(prev_ranks.index)
                        if len(common_idx) >= 3:
                            rc = cur_ranks.loc[common_idx].rank().corr(prev_ranks.loc[common_idx].rank(), method="spearman")
                            if not np.isnan(rc):
                                rank_corrs.append(float(rc))
                            prev_top = set(prev_ranks.loc[common_idx].nsmallest(10).index)
                            cur_top = set(cur_ranks.loc[common_idx].nsmallest(10).index)
                            if prev_top and cur_top:
                                turnover = len(cur_top - prev_top) / len(prev_top)
                                top10_turns.append(turnover)
                    prev_ranks = cur_ranks
        except Exception:
            pass

    signal_stability = {
        "avg_rank_corr": round(float(np.mean(rank_corrs)), 4) if rank_corrs else 0,
        "avg_turnover": round(float(np.mean(top10_turns)), 4) if top10_turns else 0,
        "top10_turnover": round(float(np.mean(top10_turns)), 4) if top10_turns else 0,
    }

    return {
        "factor_name": factor_name,
        "n_groups": n_groups,
        "nav": nav,
        "ls_cumulative": ls_cumulative,
        "group_summary": group_summary,
        "stats": stats,
        "signal_stability": signal_stability,
    }


# ── Backtest cache helpers ──

def _load_backtest_cache(factor_name: str, stock_pool: str) -> dict | None:
    """Load cached backtest result. Returns None on miss."""
    from backend.core.db import query
    import json
    rows = query(
        "SELECT * FROM factor_backtest_cache WHERE factor_name = %s AND stock_pool = %s",
        (factor_name, stock_pool),
    )
    if not rows:
        return None
    r = rows[0]
    def _json(k):
        v = r.get(k)
        if v is None:
            return []
        return json.loads(v) if isinstance(v, str) else v
    return {
        "factor_name": factor_name,
        "n_groups": int(r["n_groups"]),
        "nav": _json("nav"),
        "ls_cumulative": _json("ls_cumulative"),
        "group_summary": _json("group_summary"),
        "stats": {
            "total_dates": int(r.get("total_dates") or 0),
            "n_groups": int(r.get("n_groups") or 5),
            "mean_ls_return": 0,
            "ls_annualized": float(r.get("ls_annualized") or 0),
            "ls_sharpe": float(r.get("ls_sharpe") or 0),
            "max_drawdown": float(r.get("max_drawdown") or 0),
        },
        "signal_stability": {"avg_rank_corr": 0, "avg_turnover": 0, "top10_turnover": 0},
    }


def _write_backtest_cache(factor_name: str, stock_pool: str, bt_result: dict, score: float = 0):
    """Write backtest result to cache."""
    from backend.core.db import execute
    import json
    stats = bt_result.get("stats", {})
    ls_cum = bt_result.get("ls_cumulative", [])
    grp = bt_result.get("group_summary", [])
    nav = bt_result.get("nav", [])

    def _j(v):
        return json.dumps(v) if v else "[]"

    execute(
        """INSERT INTO factor_backtest_cache
           (factor_name, stock_pool, ls_cumulative, group_summary, nav, stats,
            n_groups, total_dates, ls_annualized, ls_sharpe, max_drawdown, hit_rate, score, computed_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
           ON CONFLICT (factor_name, stock_pool) DO UPDATE SET
               ls_cumulative=EXCLUDED.ls_cumulative, group_summary=EXCLUDED.group_summary,
               nav=EXCLUDED.nav, stats=EXCLUDED.stats,
               n_groups=EXCLUDED.n_groups, total_dates=EXCLUDED.total_dates,
               ls_annualized=EXCLUDED.ls_annualized, ls_sharpe=EXCLUDED.ls_sharpe,
               max_drawdown=EXCLUDED.max_drawdown, hit_rate=EXCLUDED.hit_rate,
               score=EXCLUDED.score, computed_at=NOW()""",
        (factor_name, stock_pool,
         _j(ls_cum), _j(grp), _j(nav), _j(stats),
         bt_result.get("n_groups", 5), stats.get("total_dates", 0),
         stats.get("ls_annualized", 0), stats.get("ls_sharpe", 0),
         stats.get("max_drawdown", 0), 0, score),
    )


@router.get("/backtest")
def factor_backtest(factor_name: str, stock_pool: str = "", start_date: str = "", end_date: str = ""):
    """Backtest a factor via daily group-return analysis."""
    from backend.core.db import query
    import json

    # Fast path: serve from cache when no date filter
    if not start_date and not end_date:
        cached = _load_backtest_cache(factor_name, stock_pool)
        if cached:
            return cached

    pool_symbols: list[str] = []
    if stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
        if pool_rows:
            pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

    factor_sql = "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s"
    factor_params: list = [factor_name]
    if pool_symbols:
        factor_sql += " AND instrument = ANY(%s)"
        factor_params.append(pool_symbols)
    if start_date:
        factor_sql += " AND date >= %s"
        factor_params.append(start_date)
    if end_date:
        factor_sql += " AND date <= %s"
        factor_params.append(end_date)
    factor_rows = query(factor_sql, tuple(factor_params))
    if not factor_rows:
        raise HTTPException(status_code=404, detail=f"No factor data for '{factor_name}'")

    factor_df = pd.DataFrame(factor_rows)
    factor_df["factor_name"] = factor_name
    pivot = factor_df.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")

    # Limit bar data to instruments with factor data and date range
    bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol IN (SELECT DISTINCT instrument FROM factor_values WHERE factor_name = %s"
    bar_params: list = [factor_name]
    if start_date:
        bar_sql += " AND date >= %s"
        bar_params.append(start_date)
    if end_date:
        bar_sql += " AND date <= %s"
        bar_params.append(end_date)
    bar_sql += ")"
    if pool_symbols:
        bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s)"
        bar_params = [pool_symbols]
        if start_date:
            bar_sql += " AND date >= %s"
            bar_params.append(start_date)
        if end_date:
            bar_sql += " AND date <= %s"
            bar_params.append(end_date)
    bar_sql += " ORDER BY symbol, date"
    bar_rows = query(bar_sql, tuple(bar_params))
    if not bar_rows:
        raise HTTPException(status_code=404, detail="No bar data available")
    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

    result = _compute_group_returns(pivot, fwd, factor_name, start_date, end_date)

    # Cache result when no date filter applied
    if not start_date and not end_date:
        try:
            _write_backtest_cache(factor_name, stock_pool, result)
        except Exception:
            logger.warning("Failed to write backtest cache for %s", factor_name)

    return result


@router.post("/backtest/batch")
def batch_backtest(stock_pool: str = "", start_date: str = "", end_date: str = ""):
    """Batch backtest all factors, returning summary metrics for ranking."""
    from backend.core.db import query
    import json

    # Fast path: serve from cache when no date filter
    if not start_date and not end_date:
        cache_rows = query(
            "SELECT factor_name, ls_annualized, ls_sharpe, max_drawdown, hit_rate, score, total_dates, n_groups "
            "FROM factor_backtest_cache WHERE stock_pool = %s ORDER BY score DESC",
            (stock_pool,),
        )
        if cache_rows:
            return {"results": [{
                "factor_name": r["factor_name"],
                "ls_annualized": float(r["ls_annualized"]),
                "ls_sharpe": float(r["ls_sharpe"]),
                "max_drawdown": float(r["max_drawdown"]),
                "hit_rate": float(r["hit_rate"]),
                "score": float(r["score"]),
                "total_dates": int(r["total_dates"]),
                "n_groups": int(r["n_groups"]),
            } for r in cache_rows], "cached": True}

    pool_symbols: list[str] = []
    if stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
        if pool_rows:
            pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

    # Get all distinct factor names
    factor_sql = "SELECT DISTINCT factor_name FROM factor_values"
    factor_params: list = []
    if pool_symbols:
        factor_sql += " WHERE instrument = ANY(%s)"
        factor_params.append(pool_symbols)
    if start_date:
        factor_sql += (" AND " if pool_symbols else " WHERE ") + "date >= %s"
        factor_params.append(start_date)
    if end_date:
        factor_sql += " AND date <= %s"
        factor_params.append(end_date)
    factor_names = [r["factor_name"] for r in query(factor_sql, tuple(factor_params))]
    if not factor_names:
        raise HTTPException(status_code=404, detail="No factors found")

    # Load bar data once (shared across all factors)
    bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol IN (SELECT DISTINCT instrument FROM factor_values WHERE factor_name = ANY(%s)"
    bar_params = [factor_names] if factor_names else []
    if start_date:
        bar_sql += " AND date >= %s"
        bar_params.append(start_date)
    if end_date:
        bar_sql += " AND date <= %s"
        bar_params.append(end_date)
    bar_sql += ")"
    if pool_symbols:
        bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s)"
        bar_params = [pool_symbols]
        if start_date:
            bar_sql += " AND date >= %s"
            bar_params.append(start_date)
        if end_date:
            bar_sql += " AND date <= %s"
            bar_params.append(end_date)
    bar_sql += " ORDER BY symbol, date"
    bar_rows = query(bar_sql, tuple(bar_params))
    if not bar_rows:
        raise HTTPException(status_code=404, detail="No bar data available")
    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

    results = []
    for fname in factor_names:
        try:
            fv_sql = "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s"
            fv_params: list = [fname]
            if pool_symbols:
                fv_sql += " AND instrument = ANY(%s)"
                fv_params.append(pool_symbols)
            if start_date:
                fv_sql += " AND date >= %s"
                fv_params.append(start_date)
            if end_date:
                fv_sql += " AND date <= %s"
                fv_params.append(end_date)
            fv_rows = query(fv_sql, tuple(fv_params))
            if not fv_rows:
                continue
            pivot = pd.DataFrame(fv_rows).pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")
            bt = _compute_group_returns(pivot, fwd, fname, start_date, end_date)
            stats = bt["stats"]
            hit_rate = sum(1 for r in bt.get("ls_cumulative", []) if r.get("ls_return", 0) > 0) / max(stats["total_dates"], 1)
            sharpe = stats["ls_sharpe"]
            score = min(100, max(0, round(
                30 * min(abs(sharpe) / 2, 1) +
                30 * min(stats["ls_annualized"] / 0.2, 1) +
                20 * hit_rate +
                20 * (1 - abs(stats["max_drawdown"])) if stats["max_drawdown"] != 0 else 0.5
            )))
            results.append({
                "factor_name": fname,
                "ls_annualized": stats["ls_annualized"],
                "ls_sharpe": sharpe,
                "max_drawdown": stats["max_drawdown"],
                "hit_rate": round(hit_rate, 4),
                "score": score,
                "total_dates": stats["total_dates"],
                "n_groups": bt["n_groups"],
            })

            # Cache individual factor result for single-factor backtest endpoint
            if not start_date and not end_date:
                try:
                    _write_backtest_cache(fname, stock_pool, bt, score)
                except Exception:
                    pass

        except Exception:
            logger.exception("batch backtest failed for %s", fname)
            continue

    return {"results": results}


# ── Mining Jobs ─────────────────────────────────────────────────────

@router.get("/mining/jobs")
def list_mining_jobs(status: Optional[str] = None):
    """List factor mining jobs from task service."""
    from backend.tasks.service import list_tasks
    tasks = list_tasks(type_filter="factor_mining", status_filter=status)
    return {"jobs": tasks, "total": len(tasks)}


@router.get("/mining/jobs/{job_id}")
def get_mining_job(job_id: str):
    """Get a factor mining job from task service."""
    from backend.tasks.service import get_task
    task = get_task(job_id)
    if not task:
        raise HTTPException(status_code=404, detail="Job not found")
    return task


@router.post("/mining/jobs")
def create_mining_job(req: MiningJobCreate):
    """Start a real factor mining job via task dispatch system."""
    from backend.tasks.models import TaskCreate
    from backend.tasks.service import create_task

    task = create_task(TaskCreate(
        name=req.name,
        type="factor_mining",
        params={
            "action": "mining",
            "stock_pool": req.stock_pool,
            "min_abs_ic": req.min_abs_ic,
            "min_ir": req.min_ir,
            "min_symbols": req.min_symbols,
        },
        priority=0,
    ))
    return {"status": "started", "job_id": task.id}


@router.post("/mining/jobs/{job_id}/cancel")
def cancel_mining_job(job_id: str):
    from backend.tasks.service import cancel_task
    result = cancel_task(job_id)
    if result and result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    if not result:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"status": "cancelled"}


@router.get("/mining/templates")
def list_mining_templates():
    """List available factor mining categories."""
    return {
        "templates": [
            {"id": "momentum", "name": "Momentum (ROC)", "count": 11},
            {"id": "volatility", "name": "Volatility", "count": 13},
            {"id": "trend", "name": "MA Ratio", "count": 8},
            {"id": "rsi", "name": "RSI", "count": 7},
            {"id": "macd", "name": "MACD", "count": 4},
            {"id": "bollinger", "name": "Bollinger", "count": 6},
            {"id": "volume_price", "name": "Vol-Return Corr", "count": 7},
            {"id": "volume", "name": "Volume MA Ratio", "count": 7},
            {"id": "reversal", "name": "Reversal", "count": 5},
            {"id": "kdj", "name": "KDJ", "count": 5},
        ],
        "total_variants": 73,
    }


# ── Factor Testing ──────────────────────────────────────────────────

@router.get("/testing")
def list_test_results(status: Optional[str] = None):
    """List factor test results."""
    results = list(_test_results.values())
    if status:
        results = [r for r in results if r["status"] == status]
    results.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return {"results": results, "total": len(results)}


@router.post("/testing")
def run_factor_test(req: TestJobCreate):
    """Run factor testing — uses real IC evaluator."""
    job_id = f"FT-{uuid.uuid4().hex[:6]}"
    result = {
        "id": job_id,
        "factors": req.factors,
        "start_date": req.start_date,
        "end_date": req.end_date,
        "benchmark": req.benchmark,
        "status": "running",
        "progress": 0,
        "created_at": datetime.now().isoformat(),
        "metrics": [],
        "error": None,
    }
    _test_results[job_id] = result

    import threading
    def _run_test():
        try:
            from backend.factors.evaluator import FactorEvaluator
            from backend.factors.research import FactorResearch
            from backend.core.db import query
            import pandas as pd

            # Resolve stock pool → symbols
            pool_symbols: list[str] = []
            if req.stock_pool:
                pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (req.stock_pool, req.stock_pool))
                if pool_rows:
                    pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

            # Load factor values — filtered by stock pool
            factor_sql = "SELECT instrument, date, factor_name, factor_value FROM factor_values WHERE factor_name = ANY(%s)"
            factor_params: list = [req.factors]
            if pool_symbols:
                factor_sql += " AND instrument = ANY(%s)"
                factor_params.append(pool_symbols)
            factor_rows = query(factor_sql, tuple(factor_params))
            if not factor_rows:
                result["status"] = "completed"
                result["metrics"] = [{"factor": f, "ic_mean": 0, "ic_std": 0, "ic_ir": 0, "sharpe": 0, "turnover": 0, "returns": 0} for f in req.factors]
                result["completed_at"] = datetime.now().isoformat()
                return

            factor_df = pd.DataFrame(factor_rows)
            pivot = factor_df.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")

            # Build forward returns from daily_bars — limit to instruments with factor data
            bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol IN (SELECT DISTINCT instrument FROM factor_values WHERE factor_name = ANY(%s))"
            bar_params: list = [req.factors]
            if pool_symbols:
                bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s)"
                bar_params = [pool_symbols]
            bar_sql += " ORDER BY symbol, date"
            bar_rows = query(bar_sql, tuple(bar_params))
            bar_df = pd.DataFrame(bar_rows) if bar_rows else pd.DataFrame()

            if not bar_df.empty:
                bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
                bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
                fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]
            else:
                fwd = pd.Series(dtype=float)

            evaluator = FactorEvaluator()
            metrics = []
            for i, factor_name in enumerate(req.factors):
                if factor_name not in pivot.columns:
                    metrics.append({"factor": factor_name, "ic_mean": 0, "ic_std": 0, "ic_ir": 0, "sharpe": 0, "turnover": 0, "returns": 0})
                    continue

                factor_col = pivot[[factor_name]].dropna()
                if factor_col.empty or fwd.empty:
                    metrics.append({"factor": factor_name, "ic_mean": 0, "ic_std": 0, "ic_ir": 0, "sharpe": 0, "turnover": 0, "returns": 0})
                    continue

                eval_results = evaluator.evaluate(factor_col, fwd.to_frame())
                if eval_results:
                    fm = eval_results[0]
                    metrics.append({
                        "factor": factor_name,
                        "ic_mean": round(float(fm.ic_mean or 0), 4),
                        "ic_std": round(float(fm.ic_std or 0), 4),
                        "ic_ir": round(float(fm.ir or 0), 4),
                        "sharpe": 0,
                        "turnover": 0,
                        "returns": 0,
                    })
                else:
                    metrics.append({"factor": factor_name, "ic_mean": 0, "ic_std": 0, "ic_ir": 0, "sharpe": 0, "turnover": 0, "returns": 0})

                result["progress"] = int((i + 1) / len(req.factors) * 100)

            # Factor correlation and screening
            if len(req.factors) > 1 and len(metrics) > 1:
                research = FactorResearch()
                try:
                    corr = research.factor_correlation(pivot)
                    result["correlation_matrix"] = corr
                except Exception:
                    pass
                try:
                    screened = research.screen(metrics)
                    result["screening"] = screened
                except Exception:
                    pass

            result["status"] = "completed"
            result["completed_at"] = datetime.now().isoformat()
            result["metrics"] = metrics
        except Exception as e:
            result["status"] = "failed"
            result["error"] = str(e)
            result["completed_at"] = datetime.now().isoformat()
            logger.exception(f"Factor test job {job_id} failed")

    threading.Thread(target=_run_test, daemon=True).start()
    return {"status": "started", "job_id": job_id}


@router.get("/testing/comparison")
def compare_factors(stock_pool: str = ""):
    """Compare factor test results using cached IC metrics. Falls back to on-the-fly eval if cache is empty."""
    from backend.core.db import query, execute
    import json

    # Fast path: dedicated comparison cache
    cache_rows = query(
        "SELECT results, n_factors, universe_size, computed_at FROM factor_comparison_cache WHERE stock_pool = %s",
        (stock_pool,),
    )
    if cache_rows:
        return {
            "comparison": cache_rows[0]["results"],
            "stock_pool": stock_pool,
            "universe_size": cache_rows[0]["universe_size"],
            "n_factors": cache_rows[0]["n_factors"],
            "cached": True,
            "computed_at": str(cache_rows[0]["computed_at"]),
        }

    # Second fast path: read pre-computed IC stats from factor_analysis_cache
    cache_sql = "SELECT factor_name, ic_stats FROM factor_analysis_cache WHERE stock_pool = %s"
    cache_rows = query(cache_sql, (stock_pool,))
    if cache_rows:
        all_metrics = []
        id_rows = query("SELECT factor_name FROM factor_metrics")
        id_map = {r["factor_name"]: r["factor_id"] for r in id_rows if r.get("factor_id")}
        for r in cache_rows:
            ic = json.loads(r["ic_stats"]) if isinstance(r["ic_stats"], str) else r["ic_stats"] or {}
            ic_mean = float(ic.get("ic_mean", 0))
            ic_ir = float(ic.get("ic_ir", 0))
            all_metrics.append({
                "id": id_map.get(r["factor_name"], f"FAC-{r['factor_name']}"),
                "factor": r["factor_name"],
                "ic_mean": round(ic_mean, 4),
                "ic_ir": round(ic_ir, 4),
                "monotonicity": round(float(ic.get("monotonicity", 0)), 4),
            })
        all_metrics.sort(key=lambda x: abs(x["ic_mean"]), reverse=True)
        pool_symbols: list[str] = []
        if stock_pool:
            pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
            if pool_rows:
                pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []
        result = {"comparison": all_metrics[:20], "stock_pool": stock_pool, "universe_size": len(pool_symbols) if pool_symbols else 0, "cached": True}
        # Write to comparison cache
        execute(
            "INSERT INTO factor_comparison_cache (stock_pool, results, n_factors, universe_size) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (stock_pool) DO UPDATE SET results = %s, n_factors = %s, universe_size = %s, computed_at = NOW()",
            (stock_pool, json.dumps(result["comparison"]), len(all_metrics), result["universe_size"],
             json.dumps(result["comparison"]), len(all_metrics), result["universe_size"]),
        )
        return result

    # Cache miss: fall back to full evaluation (original logic)
    from backend.factors.evaluator import FactorEvaluator
    import pandas as pd

    # Resolve stock pool → symbols
    pool_symbols = []
    if stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
        if pool_rows:
            pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

    # Build forward returns — limit to instruments with factor data
    bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol IN (SELECT DISTINCT instrument FROM factor_values LIMIT 10000)"
    bar_params: list = []
    if pool_symbols:
        bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s)"
        bar_params = [pool_symbols]
    bar_sql += " ORDER BY symbol, date"
    bar_rows = query(bar_sql, tuple(bar_params))
    if not bar_rows:
        return {"comparison": [], "note": "No bar data available"}
    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

    factor_sql = "SELECT DISTINCT factor_name FROM factor_values LIMIT 50"
    factor_rows = query(factor_sql)
    if not factor_rows:
        return {"comparison": [], "note": "No factor data available"}

    evaluator = FactorEvaluator()
    all_metrics = []
    id_rows = query("SELECT factor_name FROM factor_metrics")
    id_map = {r["factor_name"]: r["factor_id"] for r in id_rows if r.get("factor_id")}

    for fn in factor_rows[:20]:
        fname = fn["factor_name"]
        rows_sql = "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s"
        rows_params: list = [fname]
        if pool_symbols:
            rows_sql += " AND instrument = ANY(%s)"
            rows_params.append(pool_symbols)
        rows = query(rows_sql, tuple(rows_params))
        if not rows:
            continue
        df = pd.DataFrame(rows)
        try:
            pivot = df.set_index(["date", "instrument"])[["factor_value"]]
            eval_results = evaluator.evaluate(pivot, fwd.to_frame())
            if eval_results:
                fm = eval_results[0]
                all_metrics.append({
                    "id": id_map.get(fname, f"FAC-{fname}"),
                    "factor": fname,
                    "ic_mean": round(float(fm.ic_mean or 0), 4),
                    "ic_ir": round(float(fm.ir or 0), 4),
                    "monotonicity": round(float(fm.monotonicity or 0), 4),
                })
        except Exception:
            continue

    all_metrics.sort(key=lambda x: abs(x["ic_mean"]), reverse=True)
    universe_size = len(pool_symbols) if pool_symbols else "all"
    result = {"comparison": all_metrics[:10], "stock_pool": stock_pool, "universe_size": universe_size, "cached": False}
    # Write fallback result to comparison cache
    try:
        execute(
            "INSERT INTO factor_comparison_cache (stock_pool, results, n_factors, universe_size) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (stock_pool) DO UPDATE SET results = %s, n_factors = %s, universe_size = %s, computed_at = NOW()",
            (stock_pool, json.dumps(all_metrics[:10]), len(all_metrics), universe_size if isinstance(universe_size, int) else 0,
             json.dumps(all_metrics[:10]), len(all_metrics), universe_size if isinstance(universe_size, int) else 0),
        )
    except Exception:
        pass
    return result


@router.get("/testing/{job_id}")
def get_test_result(job_id: str):
    if job_id not in _test_results:
        raise HTTPException(status_code=404, detail="Test result not found")
    return _test_results[job_id]


# ── Factor Portfolio / Strategy Builder ──────────────────────────────

class PortfolioRequest(BaseModel):
    """Build a factor portfolio strategy."""
    factors: list[str] = Field(min_length=1, description="Factor names to combine")
    stock_pool: str = Field(default="", description="Stock pool ID or name (required)")
    method: str = Field(default="equal_weight", description="equal_weight, ic_weight, ir_weight")
    top_n: int = Field(default=3, ge=1, le=20, description="Number of stocks to hold")
    initial_capital: float = Field(default=1_000_000.0)
    start_date: str = Field(default="")
    end_date: str = Field(default="")


@router.post("/portfolio")
def build_factor_portfolio(req: PortfolioRequest):
    """Build a factor portfolio: combine factors → backtest → return metrics + signals.

    This is the bridge between factor research and strategy deployment:
    1. Load factor values from DB
    2. Normalize and combine into composite signal
    3. Run backtest with top-N stock selection
    4. Return performance metrics + recent signals
    """
    from backend.core.db import query
    from backend.factors.combiner import combine_factors
    from backend.backtest.portfolio import Portfolio
    import json
    import pandas as pd

    # Resolve stock pool
    pool_symbols: list[str] = []
    if req.stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (req.stock_pool, req.stock_pool))
        if pool_rows:
            pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []
        if not pool_symbols:
            raise HTTPException(status_code=400, detail=f"Stock pool '{req.stock_pool}' not found or empty")

    # 1. Load factor values — default to limited universe if no stock pool
    placeholders = ",".join(["%s"] * len(req.factors))
    pool_filter = ""
    params: list = list(req.factors)

    # Default: if no stock pool, use first 500 symbols from the first factor
    if not pool_symbols:
        sample_rows = query(
            "SELECT DISTINCT instrument FROM factor_values WHERE factor_name = %s ORDER BY instrument LIMIT 500",
            (req.factors[0],),
        )
        pool_symbols = [r["instrument"] for r in sample_rows] if sample_rows else []

    if pool_symbols:
        pool_filter = " AND instrument = ANY(%s)"
        params.append(pool_symbols)

    # Add date range for hypertable chunk pruning
    date_filter = ""
    if req.start_date:
        date_filter += " AND date >= %s"
        params.append(req.start_date)
    if req.end_date:
        date_filter += " AND date <= %s"
        params.append(req.end_date)

    factor_rows = query(
        f"SELECT instrument, date, factor_name, factor_value FROM factor_values "
        f"WHERE factor_name IN ({placeholders}){pool_filter}{date_filter} ORDER BY date, instrument",
        tuple(params),
    )
    if not factor_rows:
        raise HTTPException(status_code=404, detail="No factor data found")

    factor_df = pd.DataFrame(factor_rows)
    pivot = factor_df.pivot_table(
        index=["date", "instrument"], columns="factor_name", values="factor_value"
    )

    # 2. Load forward returns — use subquery to avoid massive IN clause
    # Get unique symbols from factor data (limit to avoid OOM on huge universes)
    all_symbols = sorted(factor_df["instrument"].unique().tolist())[:1000]
    date_range = sorted(factor_df["date"].unique().tolist())
    min_date = str(date_range[0]) if date_range else None
    max_date = str(date_range[-1]) if date_range else None

    # Apply request date filters
    if req.start_date and req.start_date > (min_date or ""):
        min_date = req.start_date
    if req.end_date and req.end_date < (max_date or ""):
        max_date = req.end_date

    bar_rows = []
    if min_date and max_date and all_symbols:
        # Use PostgreSQL ANY() for efficient array-based filtering
        bar_rows = query(
            "SELECT symbol, date, close FROM daily_bars "
            "WHERE date BETWEEN %s AND %s AND symbol = ANY(%s) "
            "ORDER BY symbol, date",
            (min_date, max_date, all_symbols),
        )
    bar_df = pd.DataFrame(bar_rows) if bar_rows else pd.DataFrame()
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1

    # 3. Compute IC scores for weighting
    ic_scores: dict[str, float] = {}
    if req.method in ("ic_weight", "ir_weight"):
        from backend.factors.evaluator import FactorEvaluator
        evaluator = FactorEvaluator()
        fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]
        for fname in req.factors:
            if fname not in pivot.columns:
                continue
            col_data = pivot[[fname]].dropna()
            if col_data.empty or fwd.empty:
                continue
            try:
                result = evaluator.evaluate(col_data, fwd.to_frame())
                if result:
                    fm = result[0]
                    ic_scores[fname] = abs(float(fm.ir if req.method == "ir_weight" else fm.ic_mean))
            except Exception:
                ic_scores[fname] = 0.0

    # 4. Combine factors into composite signal
    available_cols = [c for c in req.factors if c in pivot.columns]
    if not available_cols:
        raise HTTPException(status_code=400, detail="None of the requested factors exist")

    composite = combine_factors(pivot[available_cols], ic_scores=ic_scores, method=req.method)

    # 5. Run backtest: each day pick top-N stocks by composite signal
    portfolio = Portfolio(initial_capital=req.initial_capital)
    cost_model = {"cost_rate": 0.001}  # 0.1% transaction cost
    portfolio_values = []
    all_dates = sorted(pivot.index.get_level_values(0).unique())

    # Apply date filters
    if req.start_date:
        all_dates = [d for d in all_dates if str(d) >= req.start_date]
    if req.end_date:
        all_dates = [d for d in all_dates if str(d) <= req.end_date]

    for i, date in enumerate(all_dates):
        portfolio.on_new_day(str(date))

        signals = composite.loc[date].dropna() if date in composite.index.get_level_values(0) else pd.Series(dtype=float)
        if signals.empty:
            continue

        # Get prices for this date
        date_bars = bar_df[bar_df["date"] == date]
        price_map = {}
        for _, row in date_bars.iterrows():
            price_map[row["symbol"]] = row["close"]

        # Pick top-N
        top_stocks = signals.nlargest(req.top_n).index.tolist()

        # Sell positions not in target
        for symbol in list(portfolio.positions.keys()):
            if portfolio.positions[symbol].quantity > 0 and symbol not in top_stocks:
                if portfolio.positions[symbol].can_sell():
                    price = price_map.get(symbol, 0)
                    if price > 0:
                        portfolio.sell(symbol, portfolio.positions[symbol].quantity, price, cost_model, str(date))

        # Buy target stocks with equal dollar allocation
        if top_stocks:
            alloc_capital = portfolio.cash * 0.95  # 5% cash buffer
            per_stock = alloc_capital / len(top_stocks)
            for symbol in top_stocks:
                price = price_map.get(symbol, 0)
                if price > 0:
                    shares = int(per_stock / price)
                    portfolio.buy(symbol, shares, price, cost_model, str(date))

        # Mark to market
        value = portfolio.compute_market_value(price_map)
        portfolio_values.append({"date": str(date), "value": value})

    # 6. Compute metrics
    if len(portfolio_values) < 2:
        return {"status": "insufficient_data", "days": len(portfolio_values)}

    pv = pd.DataFrame(portfolio_values)
    pv["date"] = pd.to_datetime(pv["date"])
    pv = pv.set_index("date").sort_index()
    pv["daily_return"] = pv["value"].pct_change()

    returns = pv["daily_return"].dropna()
    n_days = len(returns)
    total_return = float((1 + returns).prod() - 1)
    ann_return = float(((1 + returns).prod() ** (252 / n_days) - 1)) if n_days > 0 else 0.0
    sharpe = float(returns.mean() / (returns.std() + 1e-8) * (252 ** 0.5))
    cum = (1 + returns).cumprod()
    drawdown = (cum / cum.cummax() - 1)
    max_dd = float(drawdown.min())
    win_rate = float((returns > 0).mean())

    # 7. Get recent signals (last 5 dates)
    recent_signals = []
    for date in all_dates[-5:]:
        if date not in composite.index.get_level_values(0):
            continue
        sig = composite.loc[date].dropna()
        top = sig.nlargest(req.top_n)
        recent_signals.append({
            "date": str(date),
            "stocks": [{"symbol": s, "score": round(float(v), 4)} for s, v in top.items()],
        })

    return {
        "status": "completed",
        "stock_pool": req.stock_pool,
        "pool_universe_size": len(pool_symbols),
        "factors_used": available_cols,
        "combination_method": req.method,
        "top_n": req.top_n,
        "metrics": {
            "total_return": round(total_return, 4),
            "annual_return": round(ann_return, 4),
            "sharpe_ratio": round(sharpe, 4),
            "max_drawdown": round(max_dd, 4),
            "win_rate": round(win_rate, 4),
            "trading_days": len(returns),
        },
        "portfolio_value": pv.reset_index().to_dict(orient="records")[-20:],  # last 20 days
        "recent_signals": recent_signals,
        "ic_scores": {k: round(v, 4) for k, v in ic_scores.items()},
    }


@router.get("/{factor_name}")
def get_factor_detail(factor_name: str):
    """Get factor metadata + per-Library IC results. Must be last route — catch-all."""
    from backend.core.db import query

    # 1. Try factor_registry (metadata)
    rows = query(
        "SELECT factor_id, factor_name, category, description, status, source, created_at "
        "FROM factor_registry WHERE factor_name = %s",
        (factor_name,),
    )
    if rows:
        r = rows[0]
        detail = {
            "id": r.get("factor_id") or f"FAC-{r['factor_name']}",
            "factor": r["factor_name"],
            "category": r.get("category") or _infer_category(factor_name),
            "description": r.get("description") or _describe_factor(factor_name),
            "formula": _resolve_factor_formula(factor_name),
            "status": r.get("status", "active"),
            "source": r.get("source", "manual"),
            "created_at": str(r["created_at"]) if r.get("created_at") else None,
            "computed_at": None,
        }
    else:
        raise HTTPException(status_code=404, detail=f"Factor '{factor_name}' not found")

    lib_rows = query(
        "SELECT sp.name as stock_pool, sp.description, "
        "fic.ic_mean, fic.ic_ir, fic.ic_positive_ratio, "
        "fic.symbol_count, fic.date_count, fic.computed_at "
        "FROM factor_ic_metrics fic "
        "LEFT JOIN stock_pools sp ON fic.stock_pool = sp.name "
        "WHERE fic.factor_name = %s "
        "ORDER BY ABS(fic.ic_mean) DESC",
        (factor_name,),
    )
    # Get factor_id mapping for this factor in each library
    all_id_rows = query("SELECT factor_name FROM factor_metrics")
    id_map = {r["factor_name"]: r["factor_id"] for r in all_id_rows if r.get("factor_id")}

    libraries = []
    total_ic_symbols = 0
    total_ic_sum = 0
    total_weight = 0
    for lr in (lib_rows or []):
        ic_mean = float(lr["ic_mean"])
        n = int(lr["symbol_count"])
        pool_name = lr["stock_pool"] or ""
        libraries.append({
            "library_id": "",
            "factor_id": id_map.get(factor_name, f"FAC-{factor_name}"),
            "analysis_id": f"IC-{pool_name}-{factor_name}",
            "name": pool_name or "All Stocks",
            "stock_pool": pool_name,
            "factor_pool": "",
            "ic_mean": round(ic_mean, 4),
            "ic_ir": round(float(lr["ic_ir"]), 2),
            "ic_positive_ratio": round(float(lr["ic_positive_ratio"]), 4),
            "symbol_count": n,
            "date_count": int(lr["date_count"]),
            "computed_at": str(lr["computed_at"]) if lr["computed_at"] else None,
        })
        # Accumulate for weighted average
        total_ic_sum += ic_mean * n
        total_ic_symbols += n
        total_weight += n

    # ── Cross-library IC summary ──
    ic_summary = None
    if libraries:
        weighted_ic = round(total_ic_sum / (total_ic_symbols + 1e-8), 4)
        all_ics = [lr["ic_mean"] for lr in libraries if lr["symbol_count"] > 0]
        all_irs = [lr["ic_ir"] for lr in libraries if lr["symbol_count"] > 0]
        all_hits = [lr["ic_positive_ratio"] for lr in libraries if lr["symbol_count"] > 0]
        ic_summary = {
            "ic_mean": weighted_ic,
            "ic_ir": round(float(np.mean(all_irs)) if all_irs else 0, 2),
            "hit_rate": round(float(np.mean(all_hits)) if all_hits else 0, 4),
            "n_libraries": len(libraries),
            "best_ic": round(max(all_ics, key=abs) if all_ics else 0, 4),
        }

    # ── Factor rank (among all factors with IC data) ──
    rank = None
    all_factors_ic = query(
        "SELECT factor_name, ABS(ic_mean) as abs_ic FROM factor_metrics ORDER BY abs_ic DESC"
    )
    if all_factors_ic:
        for idx, r in enumerate(all_factors_ic):
            if r["factor_name"] == factor_name:
                rank = idx + 1
                break
    if rank is None and libraries:
        # Fallback: rank from factor_ic_metrics
        lib_rank_rows = query(
            "SELECT DISTINCT ON (factor_name) factor_name, ABS(ic_mean) as abs_ic "
            "FROM factor_ic_metrics ORDER BY factor_name, abs_ic DESC"
        )
        if lib_rank_rows:
            sorted_lib = sorted(lib_rank_rows, key=lambda x: float(x["abs_ic"]), reverse=True)
            for idx, r in enumerate(sorted_lib):
                if r["factor_name"] == factor_name:
                    rank = idx + 1
                    break

    # ── Coverage from factor_values ──
    coverage = None
    cv_rows = query(
        "SELECT COUNT(*) as total, "
        "COUNT(DISTINCT instrument) as instruments, "
        "COUNT(DISTINCT date) as dates "
        "FROM factor_values WHERE factor_name = %s",
        (factor_name,),
    )
    if cv_rows and int(cv_rows[0]["total"]) > 0:
        cv = cv_rows[0]
        total_cells = int(cv["total"])
        n_inst = int(cv["instruments"])
        n_dates = int(cv["dates"])
        # Estimate full grid size
        max_dates_row = query("SELECT COUNT(DISTINCT date) as cnt FROM daily_bars")
        max_dates = int(max_dates_row[0]["cnt"]) if max_dates_row else n_dates
        full_grid = n_inst * n_dates
        coverage = {
            "instruments": n_inst,
            "dates": n_dates,
            "total_values": total_cells,
            "completeness": round(float(total_cells) / (full_grid + 1e-8), 4),
            "sparsity": round(1.0 - float(total_cells) / (full_grid + 1e-8), 4),
        }

    # ── Peer correlation (top 5) ──
    peer_corr = []
    corr_rows = query(
        "SELECT peer_factor, correlation FROM factor_peer_correlation "
        "WHERE factor_name = %s AND stock_pool = '' "
        "ORDER BY ABS(correlation) DESC LIMIT 5",
        (factor_name,),
    )
    if corr_rows:
        peer_corr = [{"factor": r["peer_factor"], "correlation": round(float(r["correlation"]), 3)} for r in corr_rows]

    # ── Long-Short summary ──
    ls_summary = None
    econ_rows = query(
        "SELECT ls_annualized, ls_sharpe, max_drawdown, total_dates "
        "FROM factor_economic_cache WHERE factor_name = %s LIMIT 5",
        (factor_name,),
    )
    if econ_rows:
        vals = [r for r in econ_rows if r.get("ls_sharpe") is not None and r["ls_sharpe"] != 0]
        if vals:
            best = max(vals, key=lambda x: abs(float(x["ls_sharpe"] or 0)))
            ls_summary = {
                "ls_annualized": round(float(best.get("ls_annualized", 0)), 4),
                "ls_sharpe": round(float(best.get("ls_sharpe", 0)), 2),
                "max_drawdown": round(float(best.get("max_drawdown", 0)), 4),
                "n_economic_runs": len(econ_rows),
            }

    return {
        "factor": detail,
        "libraries": libraries,
        "ic_summary": ic_summary,
        "rank": rank,
        "total_factors": len(all_factors_ic) if all_factors_ic else 0,
        "coverage": coverage,
        "peer_correlation": peer_corr,
        "ls_summary": ls_summary,
    }
