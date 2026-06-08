"""Factor custom routes — correlation matrix, custom factor, analysis jobs, factor detail."""

import json
import logging
import math
import threading
import uuid
from datetime import datetime
from typing import Optional

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)
router = APIRouter()

_jobs: dict[str, dict] = {}

class MiningJobCreate(BaseModel):
    name: str
    stock_pool: str = ""
    min_abs_ic: float = 0.015
    min_ir: float = 0.1
    min_symbols: int = 50
    train_ratio: float = 0.6

class TestJobCreate(BaseModel):
    factors: list[str]
    stock_pool: str = ""
    start_date: str = ""
    end_date: str = ""
    benchmark: str = "000300"


class CorrelationRequest(BaseModel):
    factors: list[str]
    stock_pool: str = ""
    start_date: str = ""
    end_date: str = ""


class AnalysisJobCreate(BaseModel):
    type: str
    name: str = ""
    params: dict = {}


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


# ── Custom Factor Expression ──────────────────────────────────────────

class CustomFactorRequest(BaseModel):
    expression: str = Field(min_length=1, max_length=500, description="Factor formula")
    symbols: list[str] = Field(min_length=1, max_length=5000, description="Stock codes")
    start_date: str = Field(default="", description="Start date (YYYY-MM-DD)")
    end_date: str = Field(default="", description="End date (YYYY-MM-DD)")
    factor_name: str = Field(default="", description="Result factor name")
    save: bool = Field(default=False, description="Save result to factor_values")


@router.post("/custom")
def compute_custom_factor(req: CustomFactorRequest):
    """Compute a custom factor from a user-defined expression.

    Supports: close, open, high, low, volume, amount, adjusted_close fields,
    arithmetic operators, rolling_mean/std/min/max/sum, lag/shift, ewm_mean,
    rank, zscore, sign, abs, log, sqrt.

    Example: "close / rolling_mean(close, 20) - 1"
    """
    from backend.factors.custom import compute_custom_factor
    from backend.core.db import execute
    import uuid

    result_df = compute_custom_factor(
        expression=req.expression,
        symbols=req.symbols,
        start_date=req.start_date,
        end_date=req.end_date,
        factor_name=req.factor_name or req.expression[:50],
    )

    if result_df.empty:
        return {"status": "empty", "rows": 0, "expression": req.expression}

    if req.save:
        fname = req.factor_name or f"custom_{uuid.uuid4().hex[:8]}"
        rows = result_df[["instrument", "date", "factor_value"]].values.tolist()
        batch_size = 50000
        saved = 0
        for i in range(0, len(rows), batch_size):
            batch = [(str(r[0]), str(r[1]), fname, float(r[2])) for r in rows[i:i+batch_size]]
            from psycopg2.extras import execute_values
            from backend.core.db import _connection
            with _connection() as conn:
                cur = conn.cursor()
                execute_values(
                    cur,
                    "INSERT INTO factor_values (instrument, date, factor_name, factor_value) "
                    "VALUES %s ON CONFLICT (instrument, date, factor_name) "
                    "DO UPDATE SET factor_value=EXCLUDED.factor_value",
                    batch, page_size=10000,
                )
                conn.commit()
                cur.close()
            saved += len(batch)

        # Register factor
        from backend.factors.services import _infer_category
        execute(
            "INSERT INTO factor_registry (factor_id, factor_name, category, description, source, factor_type) "
            "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (factor_name) DO NOTHING",
            (f"FAC-custom-{uuid.uuid4().hex[:6]}", fname, _infer_category(fname),
             f"Custom: {req.expression}", "custom", "time_series"),
        )
    else:
        saved = 0

    return {
        "status": "completed",
        "expression": req.expression,
        "factor_name": result_df.columns[-1] if len(result_df.columns) > 1 else "factor_value",
        "rows": len(result_df),
        "symbols": int(result_df["instrument"].nunique()),
        "dates": int(result_df["date"].nunique()),
        "saved": saved,
        "sample": result_df.head(10).to_dict(orient="records"),
    }


# (factor delete moved to routes_core.py)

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
        "INSERT INTO factor_analysis_jobs (id, type, name, params, status) VALUES (%s, %s, %s, %s, 'completed')",
        (job_id, req.type, req.name, json.dumps(req.params)),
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

    row = execute_one("SELECT type, name, params FROM factor_analysis_jobs WHERE id = %s", (job_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Job not found")

    new_id = f"aj-{uuid.uuid4().hex[:8].upper()}"
    execute(
        "INSERT INTO factor_analysis_jobs (id, type, name, params, status) VALUES (%s, %s, %s, %s, 'completed')",
        (new_id, row["type"], f"{row['name']}-rerun", row["params"]),
    )
    return {"id": new_id, "status": "created"}


# (factor detail moved to routes_core.py)

# ── Production-Grade Extensions ──────────────────────────────────────
# Risk Management, Transaction Costs, Walk-Forward, Multiple Testing Correction


# ── Transaction Cost Analysis ─────────────────────────────────────────

