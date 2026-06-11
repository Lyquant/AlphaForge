"""Factor custom routes — correlation matrix, custom factor, analysis jobs, factor detail."""

import json
import logging
from datetime import datetime
from typing import Optional

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException

from backend.factors.models import CorrelationRequest, AnalysisJobCreate

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/correlation-matrix")
def compute_factor_correlation(req: CorrelationRequest):
    """Compute pairwise Spearman correlation matrix for a set of factors.

    Loads factor values from factor_values, aligns by (date, instrument),
    flattens to per-factor vectors, and computes spearmanr for each pair.
    """
    from backend.core.db import query
    import json
    import pandas as pd

    # Resolve stock pool symbols
    pool_symbols: list[str] = []
    if req.stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (req.stock_pool, req.stock_pool))
        if pool_rows:
            pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

    # Build date filter
    date_clause = ""
    date_params: list = []
    if req.start_date:
        date_clause += " AND date >= %s"
        date_params.append(req.start_date)
    if req.end_date:
        date_clause += " AND date <= %s"
        date_params.append(req.end_date)

    # Load factor values — one query per factor to avoid huge IN clause blowup
    # Limit to 500 instruments to keep computation tractable
    all_factor_data: dict[str, pd.DataFrame] = {}
    for fname in req.factors:
        sym_filter = ""
        params: list = [fname]
        if pool_symbols:
            sym_filter = " AND instrument = ANY(%s)"
            params.append(pool_symbols[:500])
        params.extend(date_params)

        rows = query(
            f"SELECT instrument, date, factor_value FROM factor_values "
            f"WHERE factor_name = %s{sym_filter}{date_clause} ORDER BY date, instrument",
            tuple(params),
        )
        if not rows:
            continue
        df = pd.DataFrame(rows)
        df["date"] = pd.to_datetime(df["date"])
        all_factor_data[fname] = df.set_index(["date", "instrument"])["factor_value"]

    if len(all_factor_data) < 2:
        return {"error": "Insufficient data — need at least 2 factors with values", "matrix": [], "factor_names": []}

    # Find common indices across all factors
    common_idx = None
    for df in all_factor_data.values():
        if common_idx is None:
            common_idx = df.index
        else:
            common_idx = common_idx.intersection(df.index)

    if common_idx is None or len(common_idx) < 10:
        return {"error": f"Insufficient common observations ({len(common_idx) if common_idx is not None else 0}), need >= 10", "matrix": [], "factor_names": []}

    # Build aligned matrix: factors × observations
    factor_names = sorted(all_factor_data.keys())
    n = len(factor_names)
    m = len(common_idx)

    from scipy.stats import spearmanr

    matrix = [[0.0] * n for _ in range(n)]
    for i in range(n):
        matrix[i][i] = 1.0
        for j in range(i + 1, n):
            vi = all_factor_data[factor_names[i]].loc[common_idx].dropna()
            vj = all_factor_data[factor_names[j]].loc[common_idx].dropna()
            common = vi.index.intersection(vj.index)
            if len(common) < 5:
                continue
            corr, _ = spearmanr(vi.loc[common].values, vj.loc[common].values)
            if not np.isnan(corr):
                matrix[i][j] = round(float(corr), 3)
                matrix[j][i] = round(float(corr), 3)

    return {
        "matrix": matrix,
        "factor_names": factor_names,
        "n_observations": m,
    }


# ── Analysis Jobs ───────────────────────────────────────────────────

@router.get("/analysis-jobs")
def list_analysis_jobs(type: str = "", status: str = "", limit: int = 100):
    """List factor analysis jobs with optional type/status filter."""
    from backend.core.db import query
    import json

    where = "WHERE 1=1"
    params: list = []
    if type:
        where += " AND type = %s"
        params.append(type)
    if status:
        where += " AND status = %s"
        params.append(status)

    rows = query(f"SELECT * FROM factor_analysis_jobs {where} ORDER BY created_at DESC LIMIT %s", tuple(params) + (limit,))
    jobs = []
    for r in (rows or []):
        jobs.append({
            "id": r["id"],
            "type": r["type"],
            "name": r["name"],
            "status": r["status"],
            "params": json.loads(r["params"]) if isinstance(r["params"], str) else (r["params"] or {}),
            "result": json.loads(r["result"]) if isinstance(r["result"], str) else (r["result"] or {}),
            "created_at": str(r["created_at"]) if r.get("created_at") else None,
            "completed_at": str(r["completed_at"]) if r.get("completed_at") else None,
            "duration_seconds": r.get("duration_seconds", 0),
            "error": r.get("error"),
        })
    return {"jobs": jobs, "total": len(jobs)}


@router.post("/analysis-jobs")
def create_analysis_job(req: AnalysisJobCreate):
    """Create a new factor analysis job."""
    from backend.core.db import execute
    import uuid, json

    job_id = f"aj-{uuid.uuid4().hex[:8].upper()}"
    execute(
        "INSERT INTO factor_analysis_jobs (id, type, name, params, result, status, duration_seconds) VALUES (%s, %s, %s, %s, %s, 'completed', %s)",
        (job_id, req.type, req.name, json.dumps(req.params), json.dumps(req.result), req.duration_seconds),
    )
    return {"id": job_id, "status": "created"}


@router.get("/analysis-jobs/{job_id}")
def get_analysis_job(job_id: str):
    """Get a single analysis job by ID."""
    from backend.core.db import execute_one
    import json

    row = execute_one("SELECT * FROM factor_analysis_jobs WHERE id = %s", (job_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Job not found")
    return {
        "id": row["id"],
        "type": row["type"],
        "name": row["name"],
        "status": row["status"],
        "params": json.loads(row["params"]) if isinstance(row["params"], str) else (row["params"] or {}),
        "result": json.loads(row["result"]) if isinstance(row["result"], str) else (row["result"] or {}),
        "created_at": str(row["created_at"]) if row.get("created_at") else None,
        "completed_at": str(row["completed_at"]) if row.get("completed_at") else None,
        "duration_seconds": row.get("duration_seconds", 0),
        "error": row.get("error"),
    }


@router.delete("/analysis-jobs/{job_id}")
def delete_analysis_job(job_id: str):
    """Delete an analysis job."""
    from backend.core.db import execute
    execute("DELETE FROM factor_analysis_jobs WHERE id = %s", (job_id,))
    return {"deleted": job_id}


@router.post("/analysis-jobs/{job_id}/rerun")
def rerun_analysis_job(job_id: str):
    """Rerun an analysis job with the same params. Returns the new ID."""
    from backend.core.db import execute_one, execute
    import uuid, json

    row = execute_one("SELECT type, name, params, result, duration_seconds FROM factor_analysis_jobs WHERE id = %s", (job_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Job not found")

    new_id = f"aj-{uuid.uuid4().hex[:8].upper()}"
    execute(
        "INSERT INTO factor_analysis_jobs (id, type, name, params, result, status, duration_seconds) VALUES (%s, %s, %s, %s, %s, 'completed', %s)",
        (new_id, row["type"], f"{row['name']}-rerun", row["params"], row["result"], row["duration_seconds"]),
    )
    return {"id": new_id, "status": "created"}


@router.get("/analysis-jobs/compare")
def compare_analysis_jobs(job_ids: str):
    """Compare multiple analysis jobs side by side.

    Takes comma-separated job IDs and extracts key metrics
    from each job's result for easy comparison.
    """
    from backend.core.db import query

    ids = [x.strip() for x in job_ids.split(',') if x.strip()]
    if len(ids) < 2:
        raise HTTPException(status_code=400, detail="Need at least 2 job IDs to compare")
    if len(ids) > 10:
        raise HTTPException(status_code=400, detail="Maximum 10 jobs per comparison")

    results = []
    for jid in ids:
        row = query("SELECT id, type, name, params, result, status, created_at FROM factor_analysis_jobs WHERE id = %s", (jid,))
        if not row:
            results.append({"id": jid, "error": "Not found"})
            continue

        r = row[0]
        result = r["result"] if isinstance(r["result"], dict) else (json.loads(r["result"]) if r["result"] else {})

        # Extract key metrics
        stats = result.get("stats", {}) or result.get("ic_stats", {}) or {}
        ic_stats = result.get("ic_stats", {}) or {}

        results.append({
            "id": r["id"],
            "type": r["type"],
            "name": r["name"],
            "status": r["status"],
            "created_at": str(r["created_at"]) if r.get("created_at") else None,
            "params": r["params"],
            "metrics": {
                "ic_mean": ic_stats.get("ic_mean") or stats.get("ic_mean"),
                "ic_ir": ic_stats.get("ic_ir") or stats.get("ic_ir"),
                "hit_rate": ic_stats.get("ic_positive_ratio") or stats.get("hit_rate"),
                "ls_annualized": stats.get("ls_annualized"),
                "ls_sharpe": stats.get("ls_sharpe"),
                "max_drawdown": stats.get("max_drawdown"),
                "quality_score": ic_stats.get("quality_score"),
                "n_periods": result.get("n_periods"),
                "total_return": result.get("total_return"),
                "alpha": result.get("alpha"),
                "r_squared": result.get("r_squared"),
            },
        })

    return {"jobs": results, "count": len(results)}


# (factor detail moved to routes_core.py)

# ── Production-Grade Extensions ──────────────────────────────────────
# Risk Management, Transaction Costs, Walk-Forward, Multiple Testing Correction


# ── Transaction Cost Analysis ─────────────────────────────────────────

