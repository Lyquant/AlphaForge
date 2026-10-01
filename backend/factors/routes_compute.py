"""Factor compute routes — Qlib expression evaluation, per factor.

Each registered factor carries a Qlib expression (+ optional processors). It is
evaluated for a market's universe and scored against forward returns from Qlib;
only the resulting IC summary is stored. The factor's values themselves are not
persisted — Qlib recomputes them from the expression on demand. Job bookkeeping
(compute_jobs, compute_job_logs, compute_state, progress, cancel) lives here.
"""

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException

from backend.factors import evaluation, market_data
from backend.factors.config import get_factor_setting

logger = logging.getLogger(__name__)
router = APIRouter()

# ── State ───────────────────────────────────────────────────────────────

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False

_compute_state: dict = {"status": "idle", "progress": 0, "total": 0, "computed": 0, "error": None, "logs": []}
_compute_lock = threading.Lock()
_compute_pool = ThreadPoolExecutor(max_workers=get_factor_setting("compute_pool_workers", 2), thread_name_prefix='factor-compute')
_COMPUTE_JOB_TIMEOUT_SECONDS = 7200

# Set by /compute/cancel and polled at checkpoints in the compute thread. It is an
# Event rather than a status check because the cancel endpoint must not touch the
# database: the compute thread holds the global write lock while bulk-writing, so
# persisting from the request path would block for as long as the write takes.
_cancel_event = threading.Event()


class _ComputeCancelled(Exception):
    """Raised at a cancel checkpoint so a running job unwinds as cancelled."""


def _check_cancelled() -> None:
    if _cancel_event.is_set():
        raise _ComputeCancelled()


def reclaim_stale_compute_jobs() -> int:
    """Reclaim compute jobs that have been running longer than timeout.
    Returns number of reclaimed jobs."""
    from backend.core.db import execute, query

    cutoff = (datetime.now(UTC) - timedelta(seconds=_COMPUTE_JOB_TIMEOUT_SECONDS)).strftime("%Y-%m-%d %H:%M:%S")
    rows = query(
        "SELECT id, started_at FROM compute_jobs WHERE status = 'running' AND started_at < %s",
        (cutoff,),
    )
    count = 0
    for r in (rows or []):
        execute(
            "UPDATE compute_jobs SET status='failed', "
            "error='Job exceeded timeout (%ss)', completed_at = NOW() WHERE id = %s",
            (_COMPUTE_JOB_TIMEOUT_SECONDS, r["id"]),
        )
        count += 1
    return count


def _save_compute_state():
    from backend.core.db import execute
    try:
        execute(
            "UPDATE compute_state SET status=%s, progress=%s, total=%s, computed=%s, "
            "error=%s, logs_json=%s, task_id=%s, last_computed_at=%s, updated_at=NOW() WHERE id='global'",
            (_compute_state["status"], _compute_state["progress"],
             _compute_state.get("total", 0), _compute_state.get("computed", 0),
             _compute_state.get("error"), json.dumps(_compute_state.get("logs", [])),
             _compute_state.get("task_id") or "", _compute_state.get("last_computed_at")),
        )
    except Exception:
        pass


# ── Registry ────────────────────────────────────────────────────────────

def _load_registered_factors() -> list[dict]:
    """Registered factors that carry a Qlib expression."""
    from backend.core.db import query

    rows = query(
        "SELECT factor_name, expression, processors FROM factor_registry "
        "WHERE deleted_at IS NULL ORDER BY factor_name"
    )
    factors = []
    for r in (rows or []):
        expression = (r.get("expression") or "").strip()
        if not expression:
            continue
        processors = r.get("processors")
        if isinstance(processors, str):
            try:
                processors = json.loads(processors)
            except ValueError:
                processors = []
        factors.append({
            "name": r["factor_name"],
            "expression": expression,
            "processors": list(processors or []),
        })
    return factors


def _factor_needs_compute(factor_name: str, market: str) -> bool:
    """A factor needs computing when it has no IC summary for this market yet."""
    from backend.core.db import query

    existing = query(
        "SELECT 1 FROM factor_ic_metrics WHERE factor_name = %s AND stock_pool = %s",
        (factor_name, market),
    )
    return not existing


# ── Persistence ─────────────────────────────────────────────────────────

def _coverage(series: pd.Series) -> dict:
    """Describe the values one factor produced, without storing them.

    Only counts are kept: the detail page's coverage card needs instruments,
    dates and total values, and symbol_count doubles as the IC pooling weight.
    """
    clean = series.dropna()
    return {
        "total_values": int(len(clean)),
        "instruments": int(clean.index.get_level_values(0).nunique()),
        "dates": int(clean.index.get_level_values(1).nunique()),
    }


def _save_ic(factor_name: str, market: str, summary: dict, ic: pd.Series, coverage: dict) -> None:
    """Persist IC summary and the per-date IC series for one factor."""
    from backend.core.db import _connection, execute, execute_values

    execute(
        "INSERT INTO factor_ic_metrics (factor_name, stock_pool, ic_mean, ic_std, ic_ir, ic_positive_ratio, symbol_count, date_count, total_values, computed_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW()) "
        "ON CONFLICT (factor_name, stock_pool) DO UPDATE SET "
        "ic_mean=EXCLUDED.ic_mean, ic_std=EXCLUDED.ic_std, ic_ir=EXCLUDED.ic_ir, "
        "ic_positive_ratio=EXCLUDED.ic_positive_ratio, symbol_count=EXCLUDED.symbol_count, "
        "date_count=EXCLUDED.date_count, total_values=EXCLUDED.total_values, computed_at=NOW()",
        (factor_name, market, summary.get("ic_mean") or 0, summary.get("ic_std") or 0,
         summary.get("icir") or 0, summary.get("ic_positive_ratio") or 0,
         coverage["instruments"], coverage["dates"], coverage["total_values"]),
    )

    clean = ic.replace([np.inf, -np.inf], np.nan).dropna()
    if clean.empty:
        return
    rows = [
        (factor_name, market, dt.date().isoformat() if hasattr(dt, "date") else str(dt), float(v))
        for dt, v in clean.items()
    ]
    with _connection() as conn:
        with conn.cursor() as cur:
            execute_values(
                cur,
                "INSERT INTO factor_ic_timeseries (factor_name, stock_pool, date, ic_value) "
                "VALUES %s ON CONFLICT (factor_name, stock_pool, date) DO UPDATE SET ic_value=EXCLUDED.ic_value",
                rows,
                page_size=5000,
            )
        conn.commit()


def _compute_one(factor: dict, market: str, start_date: str = "", end_date: str = "", with_ic: bool = True) -> dict:
    """Evaluate one factor's expression and score it against forward returns.

    The values stay in memory: only the IC summary and coverage counts are stored,
    because Qlib regenerates the values from the expression whenever the detail
    page or an analysis asks for them.

    Cancellation is only polled between Qlib calls — an in-flight expression
    evaluation runs to completion because it cannot be interrupted from here.
    """
    name = factor["name"]
    _check_cancelled()
    universe = market_data.get_universe(market)
    if not universe:
        return {"factor_name": name, "rows": 0, "ic": None}

    df = market_data.evaluate(
        [factor["expression"]], symbols=universe, start_date=start_date, end_date=end_date
    )
    _check_cancelled()
    if df.empty:
        return {"factor_name": name, "rows": 0, "ic": None}
    if factor["processors"]:
        df = market_data.apply_processors(df, factor["processors"])

    series = df.iloc[:, 0]
    series.name = factor["expression"]
    coverage = _coverage(series)

    ic_summary = None
    if with_ic and coverage["total_values"]:
        _check_cancelled()
        label = market_data.forward_returns(symbols=universe, start_date=start_date, end_date=end_date, periods=1)
        _check_cancelled()
        ic, rank_ic = evaluation.ic_series(series, label)
        ic_summary = evaluation.summarize_ic(ic, rank_ic)
        _save_ic(name, market, ic_summary, ic, coverage)

    return {"factor_name": name, "rows": coverage["total_values"], "ic": ic_summary}


# ── Main compute (per-factor) ──────────────────────────────────────────

def _log(msg: str):
    _compute_state["logs"].append({"ts": datetime.now().strftime("%H:%M:%S"), "msg": msg})
    _save_compute_state()


def _progress(pct):
    _compute_state["progress"] = int(pct)
    _save_compute_state()


def _run_compute_direct(pool_name: str, job_id: str, market: str):
    """Compute every registered factor one by one, saving each immediately."""
    from backend.core.db import execute as _exec

    start_time = time.time()
    market = market or "all"

    try:
        _exec("INSERT INTO compute_jobs (id, library_id, library_name, stock_pool, status, started_at) "
              "VALUES (%s, %s, %s, %s, 'running', NOW())", (job_id, "", pool_name, market))

        _log("Phase 0: Loading factor registry")
        _progress(5)

        all_factors = _load_registered_factors()
        total_factors = len(all_factors)
        if not total_factors:
            _exec("UPDATE compute_jobs SET status='completed', progress=100, completed_at=NOW() WHERE id=%s", (job_id,))
            _compute_state.update(status="completed", progress=100, error="No factors with an expression registered")
            _save_compute_state()
            return

        _log(f"Phase 1: Computing {total_factors} factors on market '{market}'")
        computed = 0
        skipped = 0
        for fi, factor in enumerate(all_factors):
            _check_cancelled()
            _progress(10 + int((fi / total_factors) * 75))
            try:
                result = _compute_one(factor, market)
                if result["rows"]:
                    computed += 1
                else:
                    skipped += 1
            except _ComputeCancelled:
                raise
            except Exception as e:
                skipped += 1
                logger.warning(f"Factor {factor['name']} compute failed: {e}")

        _progress(95)

        duration = time.time() - start_time
        _exec("UPDATE compute_jobs SET status='completed', progress=100, computed_factors=%s, "
              "completed_at=NOW(), duration_seconds=%s WHERE id=%s",
              (computed, round(duration, 1), job_id))
        _compute_state.update(status="completed", progress=100, computed=computed, total=total_factors)
        _save_compute_state()
        _log(f"Completed in {duration:.1f}s: {computed} computed, {skipped} without data")

    except _ComputeCancelled:
        logger.info("Compute cancelled by user")
        _exec("UPDATE compute_jobs SET status='cancelled', error=%s, completed_at=NOW() WHERE id=%s",
              ("Cancelled by user", job_id))
        _compute_state.update(status="cancelled", error="Cancelled by user")
        _save_compute_state()
    except Exception as e:
        logger.exception("Compute failed")
        _exec("UPDATE compute_jobs SET status='failed', error=%s, completed_at=NOW() WHERE id=%s",
              (str(e), job_id))
        _compute_state.update(status="failed", error=str(e))
        _save_compute_state()


def _run_single_factor_compute(factor_name: str, market: str, job_id: str):
    """Compute a single factor and its IC."""
    from backend.core.db import execute as _exec
    from backend.core.db import query

    start_time = time.time()
    market = market or "all"

    try:
        _exec("INSERT INTO compute_jobs (id, library_id, library_name, stock_pool, status, started_at) "
              "VALUES (%s, %s, %s, %s, 'running', NOW())", (job_id, "", market, factor_name))

        _log(f"Computing: {factor_name}")
        _progress(5)

        rows = query(
            "SELECT factor_name, expression, processors FROM factor_registry WHERE factor_name = %s",
            (factor_name,),
        )
        if not rows or not (rows[0].get("expression") or "").strip():
            _exec("UPDATE compute_jobs SET status='failed', error=%s WHERE id=%s", ("No expression registered", job_id))
            _compute_state.update(status="failed", error="No expression registered")
            _save_compute_state()
            return

        processors = rows[0].get("processors")
        if isinstance(processors, str):
            try:
                processors = json.loads(processors)
            except ValueError:
                processors = []
        factor = {"name": factor_name, "expression": rows[0]["expression"].strip(), "processors": list(processors or [])}

        _progress(20)
        result = _compute_one(factor, market)
        _progress(90)

        if not result["rows"]:
            _exec("UPDATE compute_jobs SET status='failed', error=%s WHERE id=%s", ("No factor values produced", job_id))
            _compute_state.update(status="failed", error="No factor values produced")
            _save_compute_state()
            return

        _log(f"Saved {result['rows']:,} rows")
        if result["ic"]:
            _log(f"IC: mean={result['ic']['ic_mean']:.4f}, IR={result['ic']['icir']}")

        duration = time.time() - start_time
        _exec("UPDATE compute_jobs SET status='completed', progress=100, computed_factors=1, "
              "completed_at=NOW(), duration_seconds=%s WHERE id=%s", (round(duration, 1), job_id))
        _compute_state.update(status="completed", progress=100)
        _save_compute_state()
        _log(f"Completed in {duration:.1f}s")

    except _ComputeCancelled:
        logger.info("Single factor compute cancelled by user")
        _exec("UPDATE compute_jobs SET status='cancelled', error=%s, completed_at=NOW() WHERE id=%s",
              ("Cancelled by user", job_id))
        _compute_state.update(status="cancelled", error="Cancelled by user")
        _save_compute_state()
    except Exception as e:
        logger.exception("Single factor compute failed")
        _exec("UPDATE compute_jobs SET status='failed', error=%s, completed_at=NOW() WHERE id=%s", (str(e), job_id))
        _compute_state.update(status="failed", error=str(e))
        _save_compute_state()


# ── Routes ──────────────────────────────────────────────────────────────

@router.post("/compute")
def compute_factors(market: str = "all", priority: int = 0):
    """Trigger factor computation for all registered factors."""
    with _compute_lock:
        if _compute_state["status"] == "running":
            raise HTTPException(status_code=409, detail="Compute already running")
        job_id = f"cj-all-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        _cancel_event.clear()
        _compute_state.update(status="running", progress=0, total=0, computed=0, error=None, logs=[])
        _save_compute_state()
        _compute_pool.submit(_run_compute_direct, market or "all", job_id, market or "all")
        return {"status": "started", "job_id": job_id}


@router.post("/compute/single")
def compute_single_factor(factor_name: str, market: str = "all"):
    """Compute a single factor and its IC."""
    with _compute_lock:
        if _compute_state["status"] == "running":
            raise HTTPException(status_code=409, detail="Compute already running")
        job_id = f"cj-single-{factor_name}-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        _cancel_event.clear()
        _compute_state.update(status="running", progress=0, total=1, computed=0, error=None, logs=[])
        _save_compute_state()
        _compute_pool.submit(_run_single_factor_compute, factor_name, market or "all", job_id)
        return {"status": "started", "job_id": job_id, "factor_name": factor_name}


@router.post("/compute/missing")
def compute_missing_factors(market: str = "all"):
    """List factors that have no IC summary for this market yet."""
    factors = _load_registered_factors()
    if not factors:
        return {"status": "ok", "message": "No factors registered", "missing_factors": [], "count": 0, "total": 0}

    market = market or "all"
    missing = sorted(f["name"] for f in factors if _factor_needs_compute(f["name"], market))

    return {"status": "ok", "missing_factors": missing, "count": len(missing), "total": len(factors)}


@router.post("/compute/cancel")
def cancel_compute():
    """Signal the running job to stop at its next checkpoint.

    Deliberately performs no database work: the compute thread holds the global
    write lock while bulk-writing, so persisting the state here would block until
    that write finishes. The worker records the cancelled state as it unwinds.
    """
    with _compute_lock:
        if _compute_state["status"] != "running":
            raise HTTPException(status_code=400, detail="No running compute")
        _cancel_event.set()
    return {"status": "cancelling"}


@router.get("/compute/progress")
def compute_progress():
    reclaim_stale_compute_jobs()

    with _compute_lock:
        p = _compute_state.get("progress", 0)
        phases = {
            "0. Registry": {"start": 0, "end": 10, "current": min(p, 10), "done": p >= 10},
            "1. Expression Evaluation": {"start": 10, "end": 85, "current": max(0, min(p - 10, 75)) if 10 <= p < 85 else (75 if p >= 85 else 0), "done": p >= 85},
            "2. IC Evaluation": {"start": 85, "end": 95, "current": max(0, min(p - 85, 10)) if 85 <= p < 95 else (10 if p >= 95 else 0), "done": p >= 95},
            "3. Finalizing": {"start": 95, "end": 100, "current": max(0, p - 95) if p >= 95 else 0, "done": p >= 100},
        }
        result = dict(_compute_state)
        result["phases"] = phases
        if HAS_PSUTIL:
            import psutil
            mem = psutil.virtual_memory()
            disk = psutil.disk_usage("/")
            result["system"] = {
                "cpu_percent": psutil.cpu_percent(), "memory_percent": mem.percent,
                "memory_used_gb": round(mem.used / 1e9, 1), "memory_total_gb": round(mem.total / 1e9, 1),
                "disk_percent": disk.percent, "disk_used_gb": round(disk.used / 1e9, 1), "disk_total_gb": round(disk.total / 1e9, 1),
            }
        return result


@router.get("/compute/jobs")
def list_compute_jobs(status: str = "", limit: int = 50):
    from backend.core.db import query
    where = "WHERE 1=1"
    params: list = [limit]
    if status:
        where += " AND status = %s"
        params.insert(0, status)
        params.append(limit)
    rows = query(f"SELECT id, library_id, library_name, stock_pool, status, progress, "
                 f"started_at, completed_at, duration_seconds, error FROM compute_jobs {where} ORDER BY started_at DESC LIMIT %s", tuple(params))
    return {"jobs": [{"id": r["id"], "library_name": r.get("library_name", ""),
                      "stock_pool": r.get("stock_pool", ""), "status": r["status"],
                      "progress": r.get("progress", 0),
                      "started_at": str(r["started_at"]) if r.get("started_at") else None,
                      "completed_at": str(r["completed_at"]) if r.get("completed_at") else None,
                      "duration_seconds": r.get("duration_seconds"), "error": r.get("error")}
                    for r in (rows or [])], "total": len(rows or [])}


@router.get("/compute/jobs/{job_id}")
def get_compute_job(job_id: str):
    from backend.core.db import execute_one
    row = execute_one("SELECT * FROM compute_jobs WHERE id = %s", (job_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"id": row["id"], "status": row["status"], "progress": row.get("progress", 0),
            "started_at": str(row["started_at"]) if row.get("started_at") else None,
            "completed_at": str(row["completed_at"]) if row.get("completed_at") else None,
            "duration_seconds": row.get("duration_seconds"), "error": row.get("error")}
