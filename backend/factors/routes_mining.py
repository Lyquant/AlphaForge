"""Factor mining and testing routes — mining jobs, templates, factor testing."""

import json
import logging
import threading
import uuid
from datetime import datetime
from typing import Optional

import pandas as pd
from fastapi import APIRouter, HTTPException

from backend.factors.models import MiningJobCreate, TestJobCreate

logger = logging.getLogger(__name__)
router = APIRouter()

# ── Mining Jobs ─────────────────────────────────────────────────────

@router.get("/mining/jobs")
def list_mining_jobs(status: Optional[str] = None):
    """List factor mining jobs from task service (all mining goes through Worker queue)."""
    try:
        from backend.tasks.service import list_tasks
        task_jobs = list_tasks(type_filter="factor_mining", status_filter=status)
    except Exception:
        task_jobs = []

    task_jobs.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return {"jobs": task_jobs, "total": len(task_jobs)}


@router.get("/mining/jobs/{job_id}")
def get_mining_job(job_id: str):
    """Get a factor mining job by ID (all mining goes through Worker queue)."""
    try:
        from backend.tasks.service import get_task
        task = get_task(job_id)
        if task:
            return task
    except Exception:
        pass
    raise HTTPException(status_code=404, detail="Job not found")


@router.post("/mining/jobs")
def create_mining_job(req: MiningJobCreate):
    """Start a factor mining job via Worker task queue.

    The task is created in the queue and executed by an available Worker.
    Direct execution on backend is NOT supported (4GB server is insufficient).
    """
    from backend.tasks.service import create_task
    from backend.tasks.models import TaskCreate

    # Create task in queue for Worker to pick up
    task = create_task(TaskCreate(
        name=req.name,
        type="factor_mining",
        params={
            "action": "mining",
            "stock_pool": req.stock_pool,
            "min_abs_ic": req.min_abs_ic,
            "min_ir": req.min_ir,
            "min_symbols": req.min_symbols,
            "train_ratio": req.train_ratio,
        },
        priority=0,
    ))

    logger.info("Mining task %s created in queue — waiting for Worker to claim", task.id)
    return {"status": "queued", "task_id": task.id, "mode": "worker"}


@router.post("/mining/jobs/genetic")
def create_genetic_mining_job(
    name: str,
    base_factors: list[str],
    stock_pool: str = "",
    n_generations: int = 20,
    population_size: int = 50,
):
    """Start a genetic factor mining job via Worker task queue.

    Uses genetic programming to evolve new factors from base factors.
    """
    from backend.tasks.service import create_task
    from backend.tasks.models import TaskCreate

    task = create_task(TaskCreate(
        name=name,
        type="factor_mining",
        params={
            "action": "genetic_mining",
            "base_factors": base_factors,
            "stock_pool": stock_pool,
            "n_generations": n_generations,
            "population_size": population_size,
        },
        priority=0,
    ))

    logger.info("Genetic mining task %s created in queue", task.id)
    return {"status": "queued", "task_id": task.id, "mode": "worker"}


@router.post("/mining/jobs/{job_id}/cancel")
def cancel_mining_job(job_id: str):
    """Cancel a mining job through task service."""
    try:
        from backend.tasks.service import cancel_task
        result = cancel_task(job_id)
        if result and result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        if not result:
            raise HTTPException(status_code=404, detail="Job not found")
        return {"status": "cancelled"}
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/mining/templates")
def list_mining_templates():
    """List available factor mining categories."""
    return {
        "templates": [
            {"id": "momentum", "name": "Momentum (ROC)", "count": 11,
             "description": "Rate of Change over various windows. Captures trend-following momentum."},
            {"id": "volatility", "name": "Volatility", "count": 13,
             "description": "Historical volatility and ATR-based factors. Measures price fluctuation intensity."},
            {"id": "trend", "name": "MA Ratio", "count": 8,
             "description": "Moving average ratio factors. Identifies trend strength via MA crossovers."},
            {"id": "rsi", "name": "RSI", "count": 7,
             "description": "Relative Strength Index over various windows. Measures overbought/oversold conditions."},
            {"id": "macd", "name": "MACD", "count": 4,
             "description": "Moving Average Convergence Divergence. Captures trend changes via EMA crossovers."},
            {"id": "bollinger", "name": "Bollinger", "count": 6,
             "description": "Bollinger Band position and bandwidth. Measures volatility and price extremes."},
            {"id": "volume_price", "name": "Vol-Return Corr", "count": 7,
             "description": "Volume-return correlation factors. Captures volume-driven price signals."},
            {"id": "volume", "name": "Volume MA Ratio", "count": 7,
             "description": "Volume moving average ratios. Detects unusual volume patterns."},
            {"id": "reversal", "name": "Reversal", "count": 5,
             "description": "Mean-reversion factors. Identifies over-extended price movements."},
            {"id": "kdj", "name": "KDJ", "count": 5,
             "description": "KDJ stochastic oscillator factors. Measures momentum with J-line sensitivity."},
        ],
        "total_variants": 73,
    }


# ── Factor Testing (DB-persisted) ─────────────────────────────────────

@router.get("/testing")
def list_test_results(status: Optional[str] = None):
    """List factor test results from DB."""
    from backend.core.db import query
    where = ""
    params: list = []
    if status:
        where = " WHERE status = %s"
        params.append(status)
    rows = query(
        f"SELECT id, factors, stock_pool, benchmark, status, progress, "
        f"metrics_json, error, created_at, completed_at "
        f"FROM factor_test_results{where} ORDER BY created_at DESC LIMIT 100",
        tuple(params),
    )
    results = []
    for r in (rows or []):
        metrics = r["metrics_json"] if isinstance(r["metrics_json"], list) else (json.loads(r["metrics_json"]) if r["metrics_json"] else [])
        results.append({
            "id": r["id"],
            "factors": r["factors"] if isinstance(r["factors"], list) else (json.loads(r["factors"]) if r["factors"] else []),
            "stock_pool": r["stock_pool"] or "",
            "benchmark": r["benchmark"] or "000300",
            "status": r["status"],
            "progress": float(r["progress"] or 0),
            "metrics": metrics,
            "error": r.get("error", ""),
            "created_at": str(r["created_at"]) if r.get("created_at") else "",
            "completed_at": str(r["completed_at"]) if r.get("completed_at") else None,
        })
    return {"results": results, "total": len(results)}


@router.post("/testing")
def run_factor_test(req: TestJobCreate):
    """Run factor testing — uses real IC evaluator."""
    from backend.core.db import execute
    import threading

    job_id = f"FT-{uuid.uuid4().hex[:6]}"

    # Insert initial row
    execute(
        "INSERT INTO factor_test_results (id, factors, stock_pool, benchmark, status, progress, metrics_json, created_at) "
        "VALUES (%s, %s, %s, %s, 'running', 0, '[]', NOW())",
        (job_id, json.dumps(req.factors), req.stock_pool, req.benchmark),
    )

    def _run_test():
        try:
            from backend.factors.evaluator import FactorEvaluator
            from backend.factors.research import FactorResearch
            from backend.core.db import query as _q, execute as _e

            # Resolve stock pool → symbols
            pool_symbols: list[str] = []
            if req.stock_pool:
                pool_rows = _q("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (req.stock_pool, req.stock_pool))
                if pool_rows:
                    pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

            # Load factor values
            factor_sql = "SELECT instrument, date, factor_name, factor_value FROM factor_values WHERE factor_name = ANY(%s)"
            factor_params: list = [req.factors]
            if pool_symbols:
                factor_sql += " AND instrument = ANY(%s)"
                factor_params.append(pool_symbols)
            factor_rows = _q(factor_sql, tuple(factor_params))
            if not factor_rows:
                _e("UPDATE factor_test_results SET status='completed', metrics_json=%s, completed_at=NOW() WHERE id=%s",
                   (json.dumps([{"factor": f, "ic_mean": 0, "ic_std": 0, "ic_ir": 0, "sharpe": 0, "turnover": 0, "returns": 0} for f in req.factors]), job_id))
                return

            factor_df = pd.DataFrame(factor_rows)
            pivot = factor_df.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")

            bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol IN (SELECT DISTINCT instrument FROM factor_values WHERE factor_name = ANY(%s))"
            bar_params: list = [req.factors]
            if pool_symbols:
                bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s)"
                bar_params = [pool_symbols]
            bar_sql += " ORDER BY symbol, date"
            bar_rows = _q(bar_sql, tuple(bar_params))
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

                _e("UPDATE factor_test_results SET progress=%s WHERE id=%s",
                   (int((i + 1) / len(req.factors) * 100), job_id))

            # Factor correlation and screening
            if len(req.factors) > 1 and len(metrics) > 1:
                research = FactorResearch()
                try:
                    corr = research.factor_correlation(pivot)
                    # Convert DataFrame to serializable format
                    if corr is not None and not corr.empty:
                        corr_list = corr.to_dict()
                    else:
                        corr_list = {}
                    _e("UPDATE factor_test_results SET correlation_matrix=%s WHERE id=%s",
                       (json.dumps(corr_list, default=str), job_id))
                except Exception:
                    pass
                try:
                    screened = research.screen(metrics)
                    _e("UPDATE factor_test_results SET screening=%s WHERE id=%s",
                       (json.dumps(screened, default=str), job_id))
                except Exception:
                    pass

            _e("UPDATE factor_test_results SET status='completed', metrics_json=%s, completed_at=NOW() WHERE id=%s",
               (json.dumps(metrics), job_id))
        except Exception as e:
            _e("UPDATE factor_test_results SET status='failed', error=%s, completed_at=NOW() WHERE id=%s",
               (str(e), job_id))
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
        id_rows = query("SELECT factor_name FROM factor_ic_metrics")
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
    id_rows = query("SELECT factor_name FROM factor_ic_metrics")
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
    from backend.core.db import execute_one
    row = execute_one(
        "SELECT id, factors, stock_pool, benchmark, status, progress, "
        "metrics_json, correlation_matrix, screening, error, created_at, completed_at "
        "FROM factor_test_results WHERE id = %s",
        (job_id,),
    )
    if not row:
        raise HTTPException(status_code=404, detail="Test result not found")
    metrics = row["metrics_json"] if isinstance(row["metrics_json"], list) else (json.loads(row["metrics_json"]) if row["metrics_json"] else [])
    return {
        "id": row["id"],
        "factors": row["factors"] if isinstance(row["factors"], list) else (json.loads(row["factors"]) if row["factors"] else []),
        "stock_pool": row["stock_pool"] or "",
        "benchmark": row["benchmark"] or "000300",
        "status": row["status"],
        "progress": float(row["progress"] or 0),
        "metrics": metrics,
        "correlation_matrix": json.loads(row["correlation_matrix"]) if isinstance(row.get("correlation_matrix"), str) else (row.get("correlation_matrix") or {}),
        "screening": json.loads(row["screening"]) if isinstance(row.get("screening"), str) else (row.get("screening") or {}),
        "error": row.get("error", ""),
        "created_at": str(row["created_at"]) if row.get("created_at") else "",
        "completed_at": str(row["completed_at"]) if row.get("completed_at") else None,
    }


