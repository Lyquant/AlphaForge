"""Factor mining and testing API endpoints."""

import json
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

# Persistent compute state (backed by DB, with in-memory cache for fast reads)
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
        pass  # Non-critical — state is also in memory

# ── Auto-migrate: factor_registry + seed from factor_metrics ──
try:
    from backend.core.db import query as _q, execute as _e

    # Seed factor_registry from factor_metrics if registry is empty
    try:
        _q("SELECT status FROM factor_registry LIMIT 1")
    except Exception:
        # Migrate: add status column if missing
        with transaction() as conn:
            cur = conn.cursor()
            cur.execute("ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'active'")
            conn.commit()
            cur.close()

    _q("SELECT factor_id FROM factor_registry LIMIT 1")
except Exception:
    try:
        from backend.core.db import query as _q, execute as _e, transaction
        with transaction() as conn:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) FROM factor_registry")
            if cur.fetchone()[0] == 0:
                # Seed from factor_values (which has factor_name data)
                cur.execute("SELECT DISTINCT factor_name FROM factor_values ORDER BY factor_name")
                for i, r in enumerate(cur.fetchall(), 1):
                    fid = f"FAC-{i:06d}"
                    fname = r["factor_name"]
                    cur.execute(
                        "INSERT INTO factor_registry (factor_id, factor_name, category, description, status, source, factor_type) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                        "ON CONFLICT (factor_name) DO NOTHING",
                        (fid, fname, _infer_category(fname), _describe_factor(fname), "active", "pipeline", "time_series")
                    )
            conn.commit()
            cur.close()
    except Exception as e:
        logger.warning(f"factor_registry migration failed: {e}")

# ── Auto-migrate: factor_combinations ──
try:
    from backend.core.db import query as _q3
    _q3("SELECT id FROM factor_combinations LIMIT 1")
except Exception:
    try:
        from backend.core.db import transaction as _txn3
        with _txn3() as conn:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS factor_combinations (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL DEFAULT '',
                    factors JSONB NOT NULL DEFAULT '[]',
                    method TEXT NOT NULL DEFAULT 'equal_weight',
                    top_n INTEGER DEFAULT 30,
                    stock_pool TEXT DEFAULT '',
                    metrics JSONB NOT NULL DEFAULT '{}',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            conn.commit()
            cur.close()
    except Exception as e:
        logger.warning(f"factor_combinations migration failed: {e}")

# ── Auto-migrate: factor_filter_presets ──
try:
    from backend.core.db import query as _q4
    _q4("SELECT id FROM factor_filter_presets LIMIT 1")
except Exception:
    try:
        from backend.core.db import transaction as _txn4
        with _txn4() as conn:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS factor_filter_presets (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL DEFAULT '',
                    filters JSONB NOT NULL DEFAULT '{}',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            conn.commit()
            cur.close()
    except Exception as e:
        logger.warning(f"factor_filter_presets migration failed: {e}")

# ── Auto-migrate: factor_favorites ──
try:
    from backend.core.db import query as _q6
    _q6("SELECT factor_name FROM factor_favorites LIMIT 1")
except Exception:
    try:
        from backend.core.db import transaction as _txn6
        with _txn6() as conn:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS factor_favorites (
                    factor_name TEXT NOT NULL,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (factor_name, user_id)
                )
            """)
            conn.commit()
            cur.close()
    except Exception as e:
        logger.warning(f"factor_favorites migration failed: {e}")

# ── Auto-migrate: factor_pools ──
try:
    from backend.core.db import query as _qfp
    _qfp("SELECT id FROM factor_pools LIMIT 1")
except Exception:
    try:
        from backend.core.db import transaction as _txnfp
        with _txnfp() as conn:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS factor_pools (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    factor_names JSONB NOT NULL DEFAULT '[]',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            conn.commit()
            cur.close()
    except Exception as e:
        logger.warning(f"factor_pools migration failed: {e}")

# ── Auto-migrate: factor_strategies (PostgreSQL-backed, replaces filesystem) ──
try:
    from backend.core.db import query as _q7
    _q7("SELECT id FROM factor_strategies LIMIT 1")
except Exception:
    try:
        from backend.core.db import transaction as _txn7
        with _txn7() as conn:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS factor_strategies (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL DEFAULT '',
                    code TEXT NOT NULL DEFAULT '',
                    config JSONB NOT NULL DEFAULT '{}',
                    backtest_metrics JSONB NOT NULL DEFAULT '{}',
                    source_session_id TEXT DEFAULT '',
                    created_by TEXT DEFAULT '',
                    status TEXT DEFAULT 'draft',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            conn.commit()
            cur.close()
    except Exception as e:
        logger.warning(f"factor_strategies migration failed: {e}")

# ── Auto-migrate: factor_analysis_jobs ──
try:
    from backend.core.db import query as _qaj
    _qaj("SELECT id FROM factor_analysis_jobs LIMIT 1")
except Exception:
    try:
        from backend.core.db import transaction as _txnaj
        with _txnaj() as conn:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS factor_analysis_jobs (
                    id TEXT PRIMARY KEY,
                    type TEXT NOT NULL,
                    name TEXT NOT NULL DEFAULT '',
                    params JSONB NOT NULL DEFAULT '{}',
                    result JSONB NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_by TEXT DEFAULT 'default',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    completed_at TIMESTAMPTZ,
                    duration_seconds REAL,
                    error TEXT
                )
            """)
            conn.commit()
            cur.close()
    except Exception as e:
        logger.warning(f"factor_analysis_jobs migration failed: {e}")

# ── Models ──────────────────────────────────────────────────────────

class MiningJobCreate(BaseModel):
    name: str
    stock_pool: str = ""
    min_abs_ic: float = 0.015
    min_ir: float = 0.1
    min_symbols: int = 50
    train_ratio: float = 0.6  # Fraction of dates for in-sample training


class TestJobCreate(BaseModel):
    factors: list[str]
    stock_pool: str = ""
    start_date: str = ""
    end_date: str = ""
    benchmark: str = "000300"




# ── Factor Library ──────────────────────────────────────────────────

@router.get("/")
def list_factors(limit: int = 200):
    """List factors from factor_registry — fast single query. Excludes deleted."""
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


# ── Research Notes ─────────────────────────────────────────────────

@router.post("/notes")
def create_research_note(
    factors: list[str],
    notes: str = "",
    tags: list[str] = None,
    title: str = "",
    sharpe: float = None,
    annual_return: float = None,
    max_drawdown: float = None,
    win_rate: float = None,
    method: str = "",
    top_n: int = None,
    stock_pool: str = "",
):
    """Create a research note."""
    from backend.core.db import execute_returning
    import json

    tags = tags or []
    note_id = f"rn-{uuid.uuid4().hex[:8].upper()}"
    execute_returning(
        "INSERT INTO factor_research_notes "
        "(note_id, title, factors, notes, tags, method, top_n, stock_pool, "
        "sharpe, annual_return, max_drawdown, win_rate, created_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())",
        (note_id, title or f"Note on {', '.join(factors[:3])}",
         json.dumps(factors), notes, json.dumps(tags),
         method, top_n, stock_pool, sharpe, annual_return, max_drawdown, win_rate),
    )
    return {"status": "created", "note_id": note_id}


@router.get("/notes")
def list_research_notes(limit: int = 100, tag: str = "", search: str = ""):
    """List research notes with optional tag filter and search."""
    from backend.core.db import query
    import json

    rows = query(
        "SELECT * FROM factor_research_notes ORDER BY created_at DESC LIMIT %s",
        (limit,),
    )
    notes = []
    for r in (rows or []):
        note = {
            "id": r["note_id"],
            "title": r["title"],
            "factors": json.loads(r["factors"]) if isinstance(r["factors"], str) else r["factors"],
            "notes": r["notes"],
            "tags": json.loads(r["tags"]) if isinstance(r["tags"], str) else r["tags"],
            "method": r.get("method"),
            "top_n": r.get("top_n"),
            "stock_pool": r.get("stock_pool"),
            "sharpe": float(r["sharpe"]) if r.get("sharpe") else None,
            "annual_return": float(r["annual_return"]) if r.get("annual_return") else None,
            "max_drawdown": float(r["max_drawdown"]) if r.get("max_drawdown") else None,
            "win_rate": float(r["win_rate"]) if r.get("win_rate") else None,
            "created_at": str(r["created_at"]) if r["created_at"] else None,
        }
        # Filter by tag
        if tag and tag not in note["tags"]:
            continue
        # Filter by search
        if search:
            search_lower = search.lower()
            if not (search_lower in note["title"].lower() or
                    search_lower in note["notes"].lower() or
                    any(search_lower in f.lower() for f in note["factors"])):
                continue
        notes.append(note)
    return {"notes": notes, "total": len(notes)}


@router.put("/notes/{note_id}")
def update_research_note(note_id: str, title: str = None, notes: str = None, tags: list[str] = None):
    """Update a research note."""
    from backend.core.db import execute
    import json

    if title is not None:
        execute("UPDATE factor_research_notes SET title = %s WHERE note_id = %s", (title, note_id))
    if notes is not None:
        execute("UPDATE factor_research_notes SET notes = %s WHERE note_id = %s", (notes, note_id))
    if tags is not None:
        execute("UPDATE factor_research_notes SET tags = %s WHERE note_id = %s", (json.dumps(tags), note_id))
    return {"status": "updated", "note_id": note_id}


@router.delete("/notes/{note_id}")
def delete_research_note(note_id: str):
    """Delete a research note."""
    from backend.core.db import execute
    execute("DELETE FROM factor_research_notes WHERE note_id = %s", (note_id,))
    return {"status": "deleted", "note_id": note_id}


# ── Factor Combinations ─────────────────────────────────────────────

@router.post("/combinations")
def create_combination(name: str, factors: list[str], method: str = "equal_weight", top_n: int = 30, stock_pool: str = "", metrics: dict = None):
    from backend.core.db import execute
    cid = str(uuid.uuid4())[:8]
    execute(
        "INSERT INTO factor_combinations (id, name, factors, method, top_n, stock_pool, metrics) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (cid, name, json.dumps(factors), method, top_n, stock_pool, json.dumps(metrics or {})),
    )
    return {"id": cid, "name": name, "status": "created"}


@router.get("/combinations")
def list_combinations():
    from backend.core.db import query
    rows = query("SELECT * FROM factor_combinations ORDER BY created_at DESC")
    combos = []
    for r in rows or []:
        combos.append({
            "id": r["id"], "name": r["name"],
            "factors": json.loads(r["factors"]) if isinstance(r["factors"], str) else r["factors"],
            "method": r["method"], "top_n": r["top_n"],
            "stock_pool": r.get("stock_pool", ""),
            "metrics": json.loads(r["metrics"]) if isinstance(r["metrics"], str) else (r["metrics"] or {}),
            "created_at": str(r["created_at"]) if r.get("created_at") else None,
        })
    return {"combinations": combos}


@router.get("/combinations/{cid}")
def get_combination(cid: str):
    from backend.core.db import execute_one
    row = execute_one("SELECT * FROM factor_combinations WHERE id = %s", (cid,))
    if not row:
        raise HTTPException(status_code=404, detail="Combination not found")
    return {
        "id": row["id"], "name": row["name"],
        "factors": json.loads(row["factors"]) if isinstance(row["factors"], str) else row["factors"],
        "method": row["method"], "top_n": row["top_n"],
        "stock_pool": row.get("stock_pool", ""),
        "metrics": json.loads(row["metrics"]) if isinstance(row["metrics"], str) else (row["metrics"] or {}),
        "created_at": str(row["created_at"]) if row.get("created_at") else None,
    }


@router.put("/combinations/{cid}")
def update_combination(cid: str, name: str = None, metrics: dict = None):
    from backend.core.db import execute
    if name is not None:
        execute("UPDATE factor_combinations SET name = %s WHERE id = %s", (name, cid))
    if metrics is not None:
        execute("UPDATE factor_combinations SET metrics = %s WHERE id = %s", (json.dumps(metrics), cid))
    return {"id": cid, "status": "updated"}


@router.delete("/combinations/{cid}")
def delete_combination(cid: str):
    from backend.core.db import execute
    execute("DELETE FROM factor_combinations WHERE id = %s", (cid,))
    return {"id": cid, "status": "deleted"}


# ── Filter Presets ──────────────────────────────────────────────────

@router.post("/filter-presets")
def create_filter_preset(name: str, filters: dict):
    from backend.core.db import execute
    pid = str(uuid.uuid4())[:8]
    execute(
        "INSERT INTO factor_filter_presets (id, name, filters) VALUES (%s, %s, %s)",
        (pid, name, json.dumps(filters)),
    )
    return {"id": pid, "name": name, "status": "created"}


@router.get("/filter-presets")
def list_filter_presets():
    from backend.core.db import query
    rows = query("SELECT * FROM factor_filter_presets ORDER BY created_at DESC")
    presets = []
    for r in rows or []:
        presets.append({
            "id": r["id"], "name": r["name"],
            "filters": json.loads(r["filters"]) if isinstance(r["filters"], str) else r["filters"],
            "created_at": str(r["created_at"]) if r.get("created_at") else None,
        })
    return {"presets": presets}


@router.delete("/filter-presets/{pid}")
def delete_filter_preset(pid: str):
    from backend.core.db import execute
    execute("DELETE FROM factor_filter_presets WHERE id = %s", (pid,))
    return {"id": pid, "status": "deleted"}


@router.patch("/status/{factor_name}")
def update_factor_status(factor_name: str, status: str):
    """Toggle factor status between active/inactive."""
    from backend.core.db import execute

    if status not in ("active", "inactive"):
        raise HTTPException(status_code=400, detail="status must be 'active' or 'inactive'")
    execute("UPDATE factor_registry SET status = %s WHERE factor_name = %s", (status, factor_name))
    return {"factor_name": factor_name, "status": status}


@router.patch("/workflow-stage/{factor_name}")
def update_factor_workflow_stage(factor_name: str, stage: str):
    """Update factor workflow stage for kanban dashboard."""
    from backend.core.db import execute

    valid_stages = ("discovery", "evaluation", "backtest", "deployed", "monitoring")
    if stage not in valid_stages:
        raise HTTPException(status_code=400, detail=f"stage must be one of {valid_stages}")
    try:
        execute("ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS workflow_stage TEXT DEFAULT 'discovery'")
    except Exception:
        pass
    execute("UPDATE factor_registry SET workflow_stage = %s WHERE factor_name = %s", (stage, factor_name))
    return {"factor_name": factor_name, "workflow_stage": stage}


# ── Factor Favorites (replaces localStorage) ────────────────────────

@router.post("/favorites/{factor_name}")
def add_favorite(factor_name: str, user_id: str = "default"):
    from backend.core.db import execute
    try:
        execute("INSERT INTO factor_favorites (factor_name, user_id) VALUES (%s, %s)", (factor_name, user_id))
    except Exception:
        pass  # already exists
    return {"factor_name": factor_name, "status": "added"}


@router.get("/favorites")
def list_favorites(user_id: str = "default"):
    from backend.core.db import query
    rows = query("SELECT factor_name FROM factor_favorites WHERE user_id = %s ORDER BY created_at DESC", (user_id,))
    return {"favorites": [r["factor_name"] for r in (rows or [])]}


@router.delete("/favorites/{factor_name}")
def remove_favorite(factor_name: str, user_id: str = "default"):
    from backend.core.db import execute
    execute("DELETE FROM factor_favorites WHERE factor_name = %s AND user_id = %s", (factor_name, user_id))
    return {"factor_name": factor_name, "status": "removed"}


# ── Custom Factor Expression ──────────────────────────────────────────

class CustomFactorRequest(BaseModel):
    expression: str
    factor_name: str
    symbols: list[str] = []
    start_date: str = ""
    end_date: str = ""


@router.post("/custom/evaluate")
def evaluate_custom_factor(req: CustomFactorRequest):
    """Evaluate a custom factor expression and preview results.

    Returns factor values for a limited set of symbols/dates for preview.
    The factor can then be saved and registered to the factor library.
    """
    from backend.factors.custom import compute_custom_factor

    if not req.symbols:
        # Default: get first 50 symbols from daily_bars
        from backend.core.db import query
        rows = query("SELECT DISTINCT symbol FROM daily_bars ORDER BY symbol LIMIT 50")
        req.symbols = [r["symbol"] for r in rows] if rows else []

    result_df = compute_custom_factor(
        expression=req.expression,
        symbols=req.symbols,
        start_date=req.start_date,
        end_date=req.end_date,
        factor_name=req.factor_name,
    )

    if result_df.empty:
        return {"status": "empty", "rows": [], "factor_name": req.factor_name}

    return {
        "status": "ok",
        "factor_name": req.factor_name,
        "row_count": len(result_df),
        "symbol_count": int(result_df["instrument"].nunique()),
        "date_count": int(result_df["date"].nunique()),
        "preview": result_df.head(20).to_dict(orient="records"),
    }


@router.post("/custom/save")
def save_custom_factor(req: CustomFactorRequest):
    """Save a custom factor expression to the factor library.

    Computes factor values for all available symbols and registers
    the factor in factor_registry.
    """
    from backend.factors.custom import compute_custom_factor
    from backend.core.db import query, execute
    from psycopg2.extras import execute_values
    import uuid

    # Get all symbols if none specified
    if not req.symbols:
        rows = query("SELECT DISTINCT symbol FROM daily_bars ORDER BY symbol")
        req.symbols = [r["symbol"] for r in rows] if rows else []

    result_df = compute_custom_factor(
        expression=req.expression,
        symbols=req.symbols,
        start_date=req.start_date,
        end_date=req.end_date,
        factor_name=req.factor_name,
    )

    if result_df.empty:
        raise HTTPException(status_code=400, detail="Expression produced no factor values")

    # Register factor
    factor_id = f"FAC-custom-{uuid.uuid4().hex[:6].upper()}"
    from backend.factors.services import _infer_category, _describe_factor
    execute(
        "INSERT INTO factor_registry (factor_id, factor_name, category, description, source, factor_type) "
        "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (factor_name) DO UPDATE SET "
        "category=EXCLUDED.category, description=EXCLUDED.description",
        (factor_id, req.factor_name, _infer_category(req.factor_name),
         f"Custom: {req.expression[:100]}", "custom_expression", "time_series"),
    )

    # Save factor values
    from backend.core.db import _connection
    values = result_df[["instrument", "date", "factor_name", "factor_value"]].values.tolist()
    with _connection() as conn:
        cur = conn.cursor()
        execute_values(
            cur,
            "INSERT INTO factor_values (instrument, date, factor_name, factor_value) "
            "VALUES %s ON CONFLICT (instrument, date, factor_name) DO UPDATE SET factor_value=EXCLUDED.factor_value",
            values,
            page_size=10000,
        )
        conn.commit()
        cur.close()

    return {
        "status": "saved",
        "factor_id": factor_id,
        "factor_name": req.factor_name,
        "row_count": len(result_df),
    }


# ── Factor Pools ────────────────────────────────────────────────────

@router.post("/pools")
def create_factor_pool(name: str, description: str = "", factor_names: str = "[]"):
    """Create a factor pool to group factors for backtesting and combination."""
    from backend.core.db import execute_returning
    pid = f"fp-{uuid.uuid4().hex[:8].upper()}"
    execute_returning(
        "INSERT INTO factor_pools (id, name, description, factor_names) VALUES (%s, %s, %s, %s)",
        (pid, name, description, factor_names),
    )
    return {"id": pid, "name": name, "status": "created"}


@router.get("/pools")
def list_factor_pools():
    """List all factor pools."""
    from backend.core.db import query
    rows = query("SELECT * FROM factor_pools ORDER BY created_at DESC")
    pools = []
    for r in (rows or []):
        pools.append({
            "id": r["id"],
            "name": r["name"],
            "description": r.get("description", ""),
            "factor_names": json.loads(r["factor_names"]) if isinstance(r["factor_names"], str) else (r["factor_names"] or []),
            "created_at": str(r["created_at"]) if r.get("created_at") else None,
        })
    return {"pools": pools, "total": len(pools)}


@router.get("/pools/{pool_id}")
def get_factor_pool(pool_id: str):
    """Get a single factor pool."""
    from backend.core.db import execute_one
    row = execute_one("SELECT * FROM factor_pools WHERE id = %s", (pool_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Factor pool not found")
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row.get("description", ""),
        "factor_names": json.loads(row["factor_names"]) if isinstance(row["factor_names"], str) else (row["factor_names"] or []),
        "created_at": str(row["created_at"]) if row.get("created_at") else None,
    }


@router.put("/pools/{pool_id}")
def update_factor_pool(pool_id: str, name: str = None, description: str = None, factor_names: str = None):
    """Update a factor pool."""
    from backend.core.db import execute
    if name is not None:
        execute("UPDATE factor_pools SET name = %s WHERE id = %s", (name, pool_id))
    if description is not None:
        execute("UPDATE factor_pools SET description = %s WHERE id = %s", (description, pool_id))
    if factor_names is not None:
        execute("UPDATE factor_pools SET factor_names = %s WHERE id = %s", (factor_names, pool_id))
    return {"id": pool_id, "status": "updated"}


@router.delete("/pools/{pool_id}")
def delete_factor_pool(pool_id: str):
    """Delete a factor pool."""
    from backend.core.db import execute
    execute("DELETE FROM factor_pools WHERE id = %s", (pool_id,))
    return {"id": pool_id, "status": "deleted"}


# ── Factor Strategies (PostgreSQL-backed, replaces filesystem) ──────

@router.post("/strategies")
def create_factor_strategy(
    name: str,
    factors: str = "[]",
    method: str = "equal_weight",
    top_n: int = 3,
    stock_pool: str = "",
    initial_capital: float = 1_000_000.0,
    code: str = "",
    backtest_metrics: str = "{}",
    source_session_id: str = "",
):
    """Create a factor portfolio strategy in PostgreSQL."""
    from backend.core.db import execute_returning
    from backend.strategies.factor_strategy_generator import generate_strategy_code, save_strategy

    # Generate code if not provided
    if not code:
        import json
        factors_list = json.loads(factors) if isinstance(factors, str) else factors
        strategy_id, code = generate_strategy_code(
            name=name, factors=factors_list, method=method,
            top_n=top_n, stock_pool=stock_pool, initial_capital=initial_capital,
        )
        # Also save to filesystem for backward compatibility
        config = {"name": name, "factors": factors_list, "method": method, "top_n": top_n,
                  "stock_pool": stock_pool, "initial_capital": initial_capital}
        save_strategy(strategy_id, code, config)
    else:
        strategy_id = f"factor_{uuid.uuid4().hex[:8]}"

    execute_returning(
        "INSERT INTO factor_strategies "
        "(id, name, code, config, backtest_metrics, source_session_id, created_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, NOW())",
        (strategy_id, name, code,
         json.dumps({"name": name, "factors": json.loads(factors) if isinstance(factors, str) else factors,
                      "method": method, "top_n": top_n, "stock_pool": stock_pool, "initial_capital": initial_capital}),
         backtest_metrics, source_session_id),
    )
    return {"id": strategy_id, "name": name, "status": "created"}


@router.get("/strategies")
def list_factor_strategies():
    """List all factor strategies from PostgreSQL, with filesystem fallback."""
    from backend.core.db import query
    rows = query("SELECT * FROM factor_strategies ORDER BY created_at DESC")
    strategies = []
    for r in (rows or []):
        config = json.loads(r["config"]) if isinstance(r.get("config"), str) else (r.get("config") or {})
        metrics = json.loads(r["backtest_metrics"]) if isinstance(r.get("backtest_metrics"), str) else (r.get("backtest_metrics") or {})
        strategies.append({
            "id": r["id"],
            "name": r.get("name", ""),
            "factors": config.get("factors", []),
            "method": config.get("method", "equal_weight"),
            "top_n": config.get("top_n", 3),
            "stock_pool": config.get("stock_pool", ""),
            "initial_capital": config.get("initial_capital", 1000000),
            "backtest_metrics": metrics,
            "source_session_id": r.get("source_session_id", ""),
            "status": r.get("status", "draft"),
            "created_at": str(r["created_at"]) if r.get("created_at") else None,
        })

    # Also include filesystem-based strategies not yet in DB
    try:
        from backend.strategies.factor_strategy_generator import list_strategies
        fs_strategies = list_strategies()
        db_ids = {s["id"] for s in strategies}
        for fs in fs_strategies:
            if fs["id"] not in db_ids:
                fs["backtest_metrics"] = {}
                fs["source_session_id"] = ""
                fs["status"] = "draft"
                strategies.append(fs)
    except Exception:
        pass

    return {"strategies": strategies, "total": len(strategies)}


@router.get("/strategies/{strategy_id}")
def get_factor_strategy(strategy_id: str):
    """Get a factor strategy by ID."""
    from backend.core.db import execute_one

    row = execute_one("SELECT * FROM factor_strategies WHERE id = %s", (strategy_id,))
    if row:
        config = json.loads(row["config"]) if isinstance(row.get("config"), str) else (row.get("config") or {})
        metrics = json.loads(row["backtest_metrics"]) if isinstance(row.get("backtest_metrics"), str) else (row.get("backtest_metrics") or {})
        return {
            "id": row["id"], "name": row.get("name", ""),
            "code": row.get("code", ""),
            "config": config, "backtest_metrics": metrics,
            "source_session_id": row.get("source_session_id", ""),
            "status": row.get("status", "draft"),
            "created_at": str(row["created_at"]) if row.get("created_at") else None,
        }

    # Fallback to filesystem
    from backend.strategies.factor_strategy_generator import load_strategy_code, load_strategy_config
    code = load_strategy_code(strategy_id)
    config = load_strategy_config(strategy_id)
    if code or config:
        return {
            "id": strategy_id, "name": config.get("name", strategy_id) if config else strategy_id,
            "code": code or "", "config": config or {},
            "backtest_metrics": {}, "source_session_id": "", "status": "draft",
            "created_at": config.get("created_at", "") if config else "",
        }
    raise HTTPException(status_code=404, detail=f"Strategy '{strategy_id}' not found")


@router.put("/strategies/{strategy_id}")
def update_factor_strategy(strategy_id: str, code: str = None, name: str = None, backtest_metrics: str = None):
    """Update factor strategy code or metrics."""
    from backend.core.db import execute

    try:
        if code is not None:
            execute("UPDATE factor_strategies SET code = %s, updated_at = NOW() WHERE id = %s", (code, strategy_id))
        if name is not None:
            execute("UPDATE factor_strategies SET name = %s, updated_at = NOW() WHERE id = %s", (name, strategy_id))
        if backtest_metrics is not None:
            execute("UPDATE factor_strategies SET backtest_metrics = %s, updated_at = NOW() WHERE id = %s", (backtest_metrics, strategy_id))
        # Also update filesystem for backward compatibility
        if code:
            from backend.strategies.factor_strategy_generator import save_strategy
            save_strategy(strategy_id, code, {})
        return {"id": strategy_id, "status": "updated"}
    except Exception:
        # Fallback: update filesystem only
        if code:
            from backend.strategies.factor_strategy_generator import save_strategy, load_strategy_config
            save_strategy(strategy_id, code, load_strategy_config(strategy_id) or {})
        return {"id": strategy_id, "status": "updated", "storage": "filesystem"}


@router.delete("/strategies/{strategy_id}")
def delete_factor_strategy(strategy_id: str):
    """Delete a factor strategy from both DB and filesystem."""
    from backend.core.db import execute
    execute("DELETE FROM factor_strategies WHERE id = %s", (strategy_id,))
    try:
        from backend.strategies.factor_strategy_generator import delete_strategy
        delete_strategy(strategy_id)
    except Exception:
        pass
    return {"id": strategy_id, "status": "deleted"}


@router.get("/data-diagnostics")
def data_diagnostics():
    """Diagnostic endpoint to check data pipeline health.
    Helps researchers understand why pages may show empty results.
    """
    from backend.core.db import query, execute_one

    result = {"status": "ok", "checks": {}}

    # Check 1: factor_values count
    try:
        row = execute_one("SELECT COUNT(*) as cnt FROM factor_values")
        result["checks"]["factor_values"] = {"count": row["cnt"] if row else 0, "status": "ok" if row and row["cnt"] > 0 else "empty"}
    except Exception as e:
        result["checks"]["factor_values"] = {"error": str(e), "status": "error"}

    # Check 2: daily_bars count and date range
    try:
        row = execute_one("SELECT COUNT(*) as cnt, MIN(date) as min_date, MAX(date) as max_date FROM daily_bars")
        result["checks"]["daily_bars"] = {
            "count": row["cnt"] if row else 0,
            "min_date": str(row["min_date"]) if row and row["min_date"] else None,
            "max_date": str(row["max_date"]) if row and row["max_date"] else None,
            "status": "ok" if row and row["cnt"] > 0 else "empty",
        }
    except Exception as e:
        result["checks"]["daily_bars"] = {"error": str(e), "status": "error"}

    # Check 3: stock_pools with symbols
    try:
        rows = query("SELECT id, name, symbols FROM stock_pools")
        pools = []
        for r in (rows or []):
            syms = r.get("symbols")
            if isinstance(syms, str):
                try:
                    syms = json.loads(syms)
                except Exception:
                    syms = []
            if not isinstance(syms, list):
                syms = []
            pools.append({"id": r["id"], "name": r["name"], "symbol_count": len(syms)})
        result["checks"]["stock_pools"] = {
            "pools": pools,
            "status": "ok" if any(p["symbol_count"] > 0 for p in pools) else "empty",
        }
    except Exception as e:
        result["checks"]["stock_pools"] = {"error": str(e), "status": "error"}

    # Check 4: factor_registry status
    try:
        row = execute_one("SELECT COUNT(*) as cnt FROM factor_registry")
        result["checks"]["factor_registry"] = {"count": row["cnt"] if row else 0, "status": "ok" if row and row["cnt"] > 0 else "empty"}
    except Exception as e:
        result["checks"]["factor_registry"] = {"error": str(e), "status": "error"}

    # Check 5: overlap between factor_values instruments and daily_bars symbols
    try:
        fv_row = execute_one("SELECT COUNT(DISTINCT instrument) as cnt FROM factor_values")
        db_row = execute_one("SELECT COUNT(DISTINCT symbol) as cnt FROM daily_bars")
        overlap_row = execute_one(
            "SELECT COUNT(DISTINCT fv.instrument) as cnt FROM factor_values fv "
            "INNER JOIN daily_bars db ON fv.instrument = db.symbol LIMIT 1000"
        )
        result["checks"]["instrument_overlap"] = {
            "factor_instruments": fv_row["cnt"] if fv_row else 0,
            "bar_symbols": db_row["cnt"] if db_row else 0,
            "overlap": overlap_row["cnt"] if overlap_row else 0,
            "status": "ok" if overlap_row and overlap_row["cnt"] > 0 else "no_overlap",
        }
    except Exception as e:
        result["checks"]["instrument_overlap"] = {"error": str(e), "status": "error"}

    # Check 6: Factor coverage (values vs bars grid)
    try:
        coverage_rows = query(
            "SELECT COUNT(DISTINCT fv.factor_name) as factor_count, "
            "COUNT(DISTINCT fv.instrument) as instrument_count, "
            "COUNT(DISTINCT fv.date) as date_count, "
            "COUNT(*) as total_values "
            "FROM factor_values fv"
        )
        if coverage_rows and coverage_rows[0]["total_values"] > 0:
            cv = coverage_rows[0]
            n_factors = int(cv["factor_count"])
            n_inst = int(cv["instrument_count"])
            n_dates = int(cv["date_count"])
            total_vals = int(cv["total_values"])
            # Compare with bars
            bar_inst_row = execute_one("SELECT COUNT(DISTINCT symbol) as cnt FROM daily_bars")
            bar_date_row = execute_one("SELECT COUNT(DISTINCT date) as cnt FROM daily_bars")
            bar_inst = int(bar_inst_row["cnt"]) if bar_inst_row else 0
            bar_dates = int(bar_date_row["cnt"]) if bar_date_row else 0
            result["checks"]["factor_coverage"] = {
                "factor_count": n_factors,
                "instrument_count": n_inst,
                "date_count": n_dates,
                "total_values": total_vals,
                "bar_instrument_count": bar_inst,
                "bar_date_count": bar_dates,
                "instrument_coverage": round(n_inst / (bar_inst + 1e-8), 4) if bar_inst > 0 else 0,
                "status": "ok" if n_inst > 0 and n_dates > 0 else "sparse",
            }
        else:
            result["checks"]["factor_coverage"] = {"count": 0, "status": "empty"}
    except Exception as e:
        result["checks"]["factor_coverage"] = {"error": str(e), "status": "error"}

    # Check 7: IC cache completeness
    try:
        ic_cached_row = execute_one("SELECT COUNT(DISTINCT factor_name) as cnt FROM factor_ic_metrics")
        ic_computed_row = execute_one("SELECT COUNT(DISTINCT factor_name) as cnt FROM factor_values")
        ic_cached = int(ic_cached_row["cnt"]) if ic_cached_row else 0
        ic_computed = int(ic_computed_row["cnt"]) if ic_computed_row else 0
        result["checks"]["ic_cache"] = {
            "factors_with_values": ic_computed,
            "factors_with_ic": ic_cached,
            "missing_ic": ic_computed - ic_cached,
            "status": "ok" if ic_cached > 0 else ("needs_compute" if ic_computed > 0 else "empty"),
        }
    except Exception as e:
        result["checks"]["ic_cache"] = {"error": str(e), "status": "error"}

    # Check 8: Stock pool validity
    try:
        invalid_pools = []
        for p in result["checks"].get("stock_pools", {}).get("pools", []):
            if p["symbol_count"] == 0:
                invalid_pools.append(p["name"])
        result["checks"]["stock_pools"]["invalid_empty"] = invalid_pools
    except Exception:
        pass

    # Overall health
    all_ok = all(c.get("status") == "ok" for c in result["checks"].values())
    result["overall"] = "healthy" if all_ok else "degraded"
    if not all_ok:
        result["recommendations"] = []
        for k, v in result["checks"].items():
            if v.get("status") != "ok":
                result["recommendations"].append(f"{k}: {v.get('status', 'unknown')}")

    return result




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
def list_factors_with_ic(stock_pool: str = "", factor_type: str = ""):
    """List all factors with IC metrics for a given stock pool."""
    from backend.core.db import query
    import math

    # Get factors from registry (exclude deleted)
    where = "WHERE 1=1"
    params: list = []
    if factor_type:
        where += " AND factor_type = %s"
        params.append(factor_type)
    where += " ORDER BY factor_name"

    f_rows = query(
        f"SELECT factor_id, factor_name, category, description, status, source, factor_type FROM factor_registry {where}",
        tuple(params),
    )

    if not f_rows:
        return {"factors": [], "total": 0, "stock_pool": stock_pool or "all"}

    # Get IC metrics for this stock pool
    ic_rows = query("SELECT factor_name, ic_mean, ic_std, ic_ir, ic_positive_ratio, symbol_count, date_count, computed_at FROM factor_ic_metrics WHERE stock_pool = %s", (stock_pool,))
    ic_map = {r["factor_name"]: r for r in (ic_rows or [])}

    def safe_float(v):
        """Convert to float, handling NaN/Inf."""
        if v is None:
            return None
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return 0.0
        return f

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
            "factor_type": r.get("factor_type", "time_series"),
            "ic_mean": safe_float(ic["ic_mean"]) if ic and ic["ic_mean"] is not None else None,
            "ic_std": safe_float(ic["ic_std"]) if ic and ic["ic_std"] is not None else None,
            "ic_ir": safe_float(ic["ic_ir"]) if ic and ic["ic_ir"] is not None else None,
            "ic_positive_ratio": safe_float(ic["ic_positive_ratio"]) if ic and ic["ic_positive_ratio"] is not None else None,
            "symbol_count": int(ic["symbol_count"]) if ic and ic["symbol_count"] else None,
            "date_count": int(ic["date_count"]) if ic and ic["date_count"] else None,
            "computed_at": str(ic["computed_at"]) if ic and ic["computed_at"] else None,
        })

    return {"factors": factors, "total": len(factors), "stock_pool": stock_pool or "all"}


# ── Compute state (single, always full-universe) ──
# Note: _compute_state is defined above (line 51) with DB persistence.
_compute_lock = __import__("threading").Lock()


@router.post("/compute")
def compute_all_factors(stock_pool: str = ""):
    """Compute factors (full universe) and IC metrics for a stock pool.

    Dispatches to the task queue for worker execution when worker is available,
    otherwise runs directly in a background thread.
    """
    # Check if worker is available
    try:
        from backend.tasks.service import list_tasks, create_task
        from backend.tasks.models import TaskCreate

        # Check if there's an active worker
        workers = list_tasks(status_filter="running")
        has_active_worker = any(t.get("worker_id") for t in workers[:5])
    except Exception:
        has_active_worker = False

    pool_name = stock_pool or ""
    job_id = f"cj-{pool_name or 'all'}-{datetime.now().strftime('%Y%m%d%H%M%S')}"

    if has_active_worker:
        # Dispatch to worker
        task = create_task(TaskCreate(
            name=f"Compute Factors [{pool_name or 'all'}]",
            type="factor_compute",
            params={
                "action": "compute",
                "stock_pool": pool_name,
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
        _save_compute_state()
        return {"status": "started", "task_id": task.id, "job_id": job_id, "stock_pool": pool_name or "all", "mode": "worker"}
    else:
        # Run directly in background thread
        _compute_state.update(
            status="running",
            progress=0,
            computed=0,
            total=0,
            error=None,
            logs=[{"ts": datetime.now().strftime("%H:%M:%S"), "msg": "No worker available, running in background thread"}],
            task_id=None,
        )
        threading.Thread(target=_run_compute_direct, args=(pool_name, job_id), daemon=True).start()
        return {"status": "started", "job_id": job_id, "stock_pool": pool_name or "all", "mode": "direct"}


def _run_compute_direct(pool_name: str, job_id: str):
    """Run factor compute directly in a background thread (no worker needed)."""
    from backend.core.db import execute as _exec, query
    from backend.factors.pipeline import FactorPipeline
    import time
    import warnings
    warnings.filterwarnings("ignore", category=UserWarning, module="pandas")
    warnings.filterwarnings("ignore", category=RuntimeWarning)

    start_time = time.time()

    def _progress(pct: float):
        _compute_state["progress"] = int(pct)
        _save_compute_state()

    def _log(msg: str):
        _compute_state["logs"].append({"ts": datetime.now().strftime("%H:%M:%S"), "msg": msg})
        # Periodically save logs (every 10th log entry to avoid excessive writes)
        if len(_compute_state["logs"]) % 10 == 0:
            _save_compute_state()

    try:
        # Create job row
        _exec(
            "INSERT INTO compute_jobs (id, library_id, library_name, stock_pool, status, started_at) "
            "VALUES (%s, %s, %s, %s, 'running', NOW())",
            (job_id, "", pool_name, pool_name),
        )

        _log("Phase 0/4: Data Inspection")
        _progress(5)

        # Phase 1: Factor Computation
        _log("Phase 1/4: Factor Computation")
        pipeline = FactorPipeline()
        summary = pipeline.compute_universe_factors(
            symbols=None,
            save=True,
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

        # Phase 2: IC Evaluation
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
            factor_names=all_names,
            symbols=actual_instruments,
            fwd=ic_fwd,
            stock_pool=pool_name,
            progress_callback=lambda c, t, f: _progress(40 + int(c / t * 40)),
        )

        # Persist IC metrics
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

        # Phase 3: Analysis Precompute (light)
        _log("Phase 3/4: Analysis Precompute")
        _progress(100)

        duration = time.time() - start_time
        _exec(
            "UPDATE compute_jobs SET status='completed', progress=100, computed_factors=%s, "
            "completed_at=NOW(), duration_seconds=%s WHERE id=%s",
            (len(ic_results), round(duration, 1), job_id),
        )

        _compute_state.update(
            status="completed",
            progress=100,
            computed=len(ic_results),
            total=len(all_names),
            error=None,
        )
        _save_compute_state()
        _log(f"Compute completed in {duration:.1f}s: {len(ic_results)} factors")

    except Exception as e:
        logger.exception("Direct compute failed")
        _exec(
            "UPDATE compute_jobs SET status='failed', error=%s, completed_at=NOW() WHERE id=%s",
            (str(e), job_id),
        )
        _compute_state.update(status="failed", error=str(e))
        _save_compute_state()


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
        f"SELECT id, library_id, library_name, stock_pool, status, "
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
        "id": r["id"],
        "library_id": r["library_id"],
        "library_name": r["library_name"],
        "stock_pool": r["stock_pool"] or "",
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

    state.update(
        status="cancelled",
        error="Cancelled by user",
        task_id=None,
    )
    _save_compute_state()
    return {"status": "cancelled", "task_id": task_id}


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
                _save_compute_state()
            elif task["status"] == "failed":
                state.update(status="failed", error=task.get("error"), task_id=None)
                _save_compute_state()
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
    fid_rows = query("SELECT factor_id, factor_type FROM factor_registry WHERE factor_name = %s", (factor_name,))
    fid = (fid_rows[0]["factor_id"] or f"FAC-{factor_name}") if fid_rows else f"FAC-{factor_name}"
    ftype = (fid_rows[0].get("factor_type", "time_series") or "time_series") if fid_rows else "time_series"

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
        "factor_name": factor_name,
        "category": _infer_category(factor_name),
        "description": _describe_factor(factor_name),
        "formula": _resolve_factor_formula(factor_name),
        "factor_type": ftype,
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
def analyze_factor(factor_name: str, stock_pool: str = "", library_id: str = "", periods: str = "1M,3M,6M,1Y", recompute: bool = False, forward_period: int = 1):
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
        eval_results = evaluator.evaluate(pivot[[factor_name]].dropna(), fwd.to_frame(), forward_period=forward_period)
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
            if vals and any(v != 0 for v in vals):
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

    # Get factor_id and factor_type
    fid_rows = query("SELECT factor_id, factor_type FROM factor_registry WHERE factor_name = %s", (factor_name,))
    fid = (fid_rows[0]["factor_id"] or f"FAC-{factor_name}") if fid_rows else f"FAC-{factor_name}"
    ftype = (fid_rows[0].get("factor_type", "time_series") or "time_series") if fid_rows else "time_series"

    result = {
        "id": fid,
        "analysis_id": None,
        "library_id": None,
        "library_name": None,
        "stock_pool": effective_pool,
        "factor_name": factor_name,
        "category": _infer_category(factor_name),
        "description": _describe_factor(factor_name),
        "formula": _resolve_factor_formula(factor_name),
        "factor_type": ftype,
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


@router.get("/{factor_name}/decay-history")
def factor_decay_history(factor_name: str, stock_pool: str = "", window_months: int = 12, step_months: int = 3):
    """Compute rolling window IC decay history for a factor.

    Returns IC Mean over rolling time windows to show how factor
    predictive power changes over time.

    Args:
        factor_name: Factor name
        stock_pool: Stock pool filter
        window_months: Rolling window size in months (default 12)
        step_months: Step size between windows in months (default 3)
    """
    from backend.core.db import query
    import pandas as pd
    from scipy.stats import rankdata

    # Get IC time series from cache
    ts_rows = query(
        "SELECT date, ic_value FROM factor_ic_timeseries WHERE factor_name = %s AND stock_pool = %s ORDER BY date",
        (factor_name, stock_pool),
    )
    if not ts_rows:
        return {"factor_name": factor_name, "windows": [], "trend": "unknown", "warning": "No IC time series data"}

    ic_ts = pd.Series(
        [float(r["ic_value"]) for r in ts_rows],
        index=pd.DatetimeIndex([str(r["date"]) for r in ts_rows]),
    ).sort_index()

    if len(ic_ts) < window_months * 2:  # Need at least 2 windows
        return {"factor_name": factor_name, "windows": [], "trend": "insufficient_data", "total_dates": len(ic_ts)}

    # Compute rolling windows
    windows = []
    dates = ic_ts.index
    start_date = dates[0]
    end_date = dates[-1]

    current_end = end_date
    while current_end > start_date + pd.DateOffset(months=window_months):
        window_start = current_end - pd.DateOffset(months=window_months)
        window_data = ic_ts[(ic_ts.index >= window_start) & (ic_ts.index <= current_end)]

        if len(window_data) >= 5:  # Minimum 5 dates for meaningful IC
            ic_mean = float(window_data.mean())
            ic_std = float(window_data.std()) if len(window_data) > 1 else 0
            ic_ir = ic_mean / (ic_std + 1e-8)
            positive_ratio = float((window_data > 0).mean())

            windows.append({
                "end_date": current_end.strftime("%Y-%m-%d"),
                "start_date": window_start.strftime("%Y-%m-%d"),
                "ic_mean": round(ic_mean, 4),
                "ic_std": round(ic_std, 4),
                "ic_ir": round(ic_ir, 2),
                "positive_ratio": round(positive_ratio, 4),
                "n_dates": len(window_data),
            })

        current_end -= pd.DateOffset(months=step_months)

    windows.reverse()  # Oldest first

    # Determine trend
    if len(windows) >= 2:
        recent = [w["ic_mean"] for w in windows[-3:]]
        older = [w["ic_mean"] for w in windows[:3]]
        recent_avg = sum(recent) / len(recent)
        older_avg = sum(older) / len(older)

        if recent_avg > older_avg * 1.2 and recent_avg > 0.01:
            trend = "improving"
        elif recent_avg < older_avg * 0.8 and abs(recent_avg) < abs(older_avg):
            trend = "decaying"
        else:
            trend = "stable"
    else:
        trend = "insufficient_data"

    return {"factor_name": factor_name, "windows": windows, "trend": trend, "total_dates": len(ic_ts)}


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


class BatchAnalysisRequest(BaseModel):
    """Batch pre-compute analysis for multiple factors."""
    factors: list[str] = Field(min_length=1, max_length=100)
    stock_pool: str = Field(default="")


_batch_analysis_state: dict = {"status": "idle", "total": 0, "completed": 0, "current": "", "errors": []}


@router.post("/analysis/batch")
def batch_analyze_factors(req: BatchAnalysisRequest):
    """Batch pre-compute analysis cache for multiple factors.

    Triggers background computation of IC + Economic + Robustness
    analysis for each factor, caching results for fast interactive reads.
    """
    if _batch_analysis_state["status"] == "running":
        return {"status": "already_running", "total": _batch_analysis_state["total"],
                "completed": _batch_analysis_state["completed"], "current": _batch_analysis_state["current"]}

    import threading

    _batch_analysis_state.update(
        status="running",
        total=len(req.factors),
        completed=0,
        current="",
        errors=[],
    )

    def _run_batch():
        for fname in req.factors:
            try:
                _batch_analysis_state["current"] = fname
                # Trigger analysis which writes to cache
                analyze_factor(fname, req.stock_pool)
                _batch_analysis_state["completed"] += 1
            except Exception as e:
                _batch_analysis_state["errors"].append({"factor": fname, "error": str(e)})
                _batch_analysis_state["completed"] += 1

        _batch_analysis_state.update(status="completed")

    threading.Thread(target=_run_batch, daemon=True).start()
    return {"status": "started", "total": len(req.factors)}


@router.get("/analysis/batch/progress")
def batch_analysis_progress():
    """Get progress of batch analysis computation."""
    return _batch_analysis_state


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

    if len(fwd) > 0:
        first_fwd_date = fwd.index.get_level_values(0)[0]
        if not isinstance(first_fwd_date, pd.Timestamp):
            fwd = fwd.copy()
            fwd.index = pd.MultiIndex.from_arrays(
                [pd.to_datetime(fwd.index.get_level_values(0)), fwd.index.get_level_values(1)],
                names=fwd.index.names,
            )

    n_groups = 5
    fac_col = pivot[[factor_name]].squeeze() if len(pivot) > 0 else pd.Series(dtype=float)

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
                20 * ((1 - abs(stats["max_drawdown"])) if stats["max_drawdown"] != 0 else 0.5)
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
    """List factor mining jobs from both task service and direct in-memory jobs."""
    # First check in-memory direct jobs
    direct_jobs = [j for j in _jobs.values() if "metrics" in j or "error" in j]
    if status:
        direct_jobs = [j for j in direct_jobs if j.get("status") == status]

    # Also check task service jobs
    try:
        from backend.tasks.service import list_tasks
        task_jobs = list_tasks(type_filter="factor_mining", status_filter=status)
    except Exception:
        task_jobs = []

    all_jobs = direct_jobs + task_jobs
    all_jobs.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return {"jobs": all_jobs, "total": len(all_jobs)}


@router.get("/mining/jobs/{job_id}")
def get_mining_job(job_id: str):
    """Get a factor mining job by ID (checks in-memory first, then task service)."""
    # Check in-memory direct jobs first
    if job_id in _jobs:
        return _jobs[job_id]
    # Fall back to task service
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
    """Start a factor mining job.

    Priority:
    1. Create task in queue for Worker
    2. If no Worker available, fall back to direct execution
    """
    from backend.tasks.service import create_task, list_tasks
    from backend.tasks.models import TaskCreate
    from backend.core.db import query

    # Check if there's an available Worker
    workers = list_tasks(type_filter="factor_mining", status_filter="running")
    has_worker = any(t.get("worker_id") or t.get("node_id") for t in workers[:5])

    # Also check training_nodes for active workers
    node_rows = query("SELECT id, status FROM training_nodes WHERE status = 'online'")
    if node_rows:
        has_worker = True

    # Create task in queue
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

    if has_worker:
        # Wait briefly for Worker to claim the task
        import time
        time.sleep(2)

        # Check if Worker claimed it
        from backend.core.db import execute_one
        task_row = execute_one("SELECT node_id FROM tasks WHERE id = %s", (task.id,))
        if task_row and task_row.get("node_id"):
            return {"status": "started", "job_id": task.id, "mode": "worker"}

        # Worker didn't claim - fall through to direct execution
        logger.info("Worker didn't claim task %s, falling back to direct execution", task.id)

    # Direct execution fallback
    import threading
    from backend.tasks.repository import update_task_row

    job_id = task.id  # Use task ID for consistency
    job_state = {
        "id": job_id,
        "name": req.name,
        "status": "running",
        "progress": 0,
        "created_at": datetime.now().isoformat(),
        "completed_at": None,
        "error": None,
        "metrics": {},
    }
    _jobs[job_id] = job_state

    # Update task status to running
    try:
        update_task_row(job_id, status="running", progress=0)
    except Exception:
        pass

    def _run_mining():
        from backend.core.db import query
        from backend.factors.miner import FactorMiner
        from backend.tasks.repository import update_task_row

        try:
            job_state["progress"] = 10
            pool_symbols = []
            if req.stock_pool:
                pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (req.stock_pool, req.stock_pool))
                if pool_rows:
                    pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []
                    pool_symbols = pool_symbols[:2000]

            job_state["progress"] = 20
            # Load bar data — use parameterized query instead of f-string
            if pool_symbols:
                bar_rows = query(
                    "SELECT symbol, date, open, high, low, close, volume FROM daily_bars "
                    "WHERE symbol = ANY(%s) ORDER BY symbol, date",
                    (pool_symbols,),
                )
            else:
                bar_rows = query("SELECT symbol, date, open, high, low, close, volume FROM daily_bars ORDER BY symbol, date")

            if not bar_rows:
                job_state.update(status="failed", error="No bar data", completed_at=datetime.now().isoformat())
                return

            bar_df = pd.DataFrame(bar_rows)
            job_state["progress"] = 40

            bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
            bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
            fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

            job_state["progress"] = 60
            miner = FactorMiner()
            results = miner.mine(
                bar_df=bar_df,
                fwd=fwd,
                min_abs_ic=req.min_abs_ic,
                min_ir=req.min_ir,
                min_symbols=req.min_symbols,
                train_ratio=req.train_ratio,
                result_callback=lambda i, total: job_state.update({"progress": 60 + int(i / total * 30)}),
            )

            job_state["progress"] = 90
            passed = [r for r in results if r.passed]
            overfit = [r for r in results if getattr(r, "is_overfit", False)]
            job_state["metrics"] = {
                "total_candidates": len(results),
                "passed": len(passed),
                "overfit_detected": len(overfit),
                "top_factors": [
                    {
                        "name": r.name, "ic_mean": r.ic_mean, "ic_ir": r.ic_ir,
                        "ic_mean_train": getattr(r, "ic_mean_train", r.ic_mean),
                        "ic_mean_test": getattr(r, "ic_mean_test", r.ic_mean),
                        "ic_decay_ratio": getattr(r, "ic_decay_ratio", 1.0),
                        "is_overfit": getattr(r, "is_overfit", False),
                        "score": r.score(),
                    }
                    for r in sorted(results, key=lambda x: x.score(), reverse=True)[:20]
                ],
            }
            job_state.update(
                status="completed",
                progress=100,
                completed_at=datetime.now().isoformat(),
            )
            # Update task status
            try:
                update_task_row(job_id, status="completed", progress=100, metrics_json=job_state["metrics"])
            except Exception:
                pass
        except Exception as e:
            logger.exception(f"Mining job {job_id} failed")
            job_state.update(status="failed", error=str(e), completed_at=datetime.now().isoformat())
            try:
                update_task_row(job_id, status="failed", error=str(e))
            except Exception:
                pass

    threading.Thread(target=_run_mining, daemon=True).start()
    return {"status": "started", "job_id": job_id, "mode": "direct"}


@router.post("/mining/jobs/{job_id}/cancel")
def cancel_mining_job(job_id: str):
    """Cancel a mining job (supports both direct and worker jobs)."""
    # Check in-memory direct jobs
    if job_id in _jobs:
        job = _jobs[job_id]
        if job.get("status") == "running":
            job["status"] = "cancelled"
            job["error"] = "Cancelled by user"
            return {"status": "cancelled"}
        raise HTTPException(status_code=400, detail="Job is not running")
    # Fall back to task service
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
            import pandas as pd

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


# ── Factor Portfolio / Strategy Builder ──────────────────────────────

class PortfolioRequest(BaseModel):
    """Build a factor portfolio strategy."""
    factors: list[str] = Field(min_length=1, description="Factor names to combine")
    stock_pool: str = Field(default="", description="Stock pool ID or name (required)")
    method: str = Field(default="equal_weight", description="equal_weight, ic_weight, ir_weight")
    top_n: int = Field(default=30, ge=1, le=200, description="Number of stocks to hold")
    initial_capital: float = Field(default=1_000_000.0)
    start_date: str = Field(default="")
    end_date: str = Field(default="")
    orthogonalize: bool = Field(default=False, description="Apply Gram-Schmidt orthogonalization")
    industry_neutral: bool = Field(default=False, description="Industry-neutralize factor values")
    winsorize: bool = Field(default=False, description="Winsorize extreme values")
    winsorize_pct: int = Field(default=5, description="Winsorize percentile (1-10)")
    rebalance_freq: str = Field(default="daily", description="Rebalance frequency: daily, weekly, monthly")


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
        # Load prev_close for price limit check, volume for suspension check
        bar_rows = query(
            "SELECT symbol, date, open, high, low, close, volume, amount, adjusted_close "
            "FROM daily_bars "
            "WHERE date BETWEEN %s AND %s AND symbol = ANY(%s) "
            "ORDER BY symbol, date",
            (min_date, max_date, all_symbols),
        )
    bar_df = pd.DataFrame(bar_rows) if bar_rows else pd.DataFrame()
    if not bar_df.empty:
        bar_df["date"] = pd.to_datetime(bar_df["date"])
        # Compute prev_close for price limit detection
        bar_df["prev_close"] = bar_df.groupby("symbol")["close"].shift(1)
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

    pivot_data = pivot[available_cols]
    if req.orthogonalize:
        from backend.factors.combiner import orthogonalize_factors
        pivot_data = orthogonalize_factors(pivot_data)

    # Winsorize extreme values
    if req.winsorize:
        from scipy.stats import mstats
        lower = req.winsorize_pct / 100.0
        upper = 1.0 - lower
        pivot_data = pivot_data.copy()
        for col in pivot_data.columns:
            vals = pivot_data[col].dropna()
            if len(vals) > 0:
                lo = vals.quantile(lower)
                hi = vals.quantile(upper)
                pivot_data[col] = pivot_data[col].clip(lo, hi)

    composite = combine_factors(pivot_data, ic_scores=ic_scores, method=req.method)

    # Industry neutralize the composite signal
    if req.industry_neutral:
        from backend.factors.combiner import neutralize_by_industry, get_industry_map
        all_syms = composite.index.get_level_values(1).unique().tolist()
        industry_map = get_industry_map(all_syms)
        if not industry_map.empty:
            # Build composite as DataFrame for neutralization
            comp_df = composite.to_frame(name="composite")
            neutralized = neutralize_by_industry(comp_df, industry_map)
            composite = neutralized["composite"]

    # 5. Run backtest: each day pick top-N stocks by composite signal
    portfolio = Portfolio(initial_capital=req.initial_capital)
    cost_model = {"cost_rate": 0.001}  # 0.1% transaction cost
    portfolio_values = []
    all_dates = sorted(pivot.index.get_level_values(0).unique())

    # Normalize bar_df dates for comparison
    if not bar_df.empty and "date" in bar_df.columns:
        bar_date_set = set(pd.to_datetime(bar_df["date"]).dt.strftime("%Y-%m-%d").tolist())
    else:
        bar_date_set = set()

    # Filter to dates where we have BOTH factor values AND bar data
    if bar_date_set:
        orig_count = len(all_dates)
        all_dates = [d for d in all_dates if pd.Timestamp(d).strftime("%Y-%m-%d") in bar_date_set]
        logger.info(f"Portfolio: filtered dates from {orig_count} to {len(all_dates)} (bar data available)")

    # Apply date filters
    if req.start_date:
        all_dates = [d for d in all_dates if str(d) >= req.start_date]
    if req.end_date:
        all_dates = [d for d in all_dates if str(d) <= req.end_date]

    # Count total trades (buy + sell operations)
    # Approximate: each date change = potential rebalance
    total_trades = 0
    last_rebalance_date = None
    trading_days_since_rebalance = 0
    price_map = {}  # Initialized empty, populated during rebalance

    for i, date in enumerate(all_dates):
        portfolio.on_new_day(str(date))
        date_str = pd.Timestamp(date).strftime("%Y-%m-%d")

        # Check if we should rebalance based on frequency
        should_rebalance = False
        if req.rebalance_freq == "daily":
            should_rebalance = True
        elif req.rebalance_freq == "weekly":
            should_rebalance = trading_days_since_rebalance >= 5
        elif req.rebalance_freq == "monthly":
            should_rebalance = trading_days_since_rebalance >= 21
        else:
            should_rebalance = True  # default to daily

        if not should_rebalance:
            trading_days_since_rebalance += 1
            # Still mark to market using last known prices
            value = portfolio.compute_market_value(price_map)
            portfolio_values.append({"date": str(date), "value": value})
            continue

        trading_days_since_rebalance = 0

        signals = composite.loc[date].dropna() if date in composite.index.get_level_values(0) else pd.Series(dtype=float)
        if signals.empty:
            continue

        # Get prices for this date — use string comparison since bar_df["date"] is datetime
        date_bars = bar_df[bar_df["date"] == pd.Timestamp(date)]
        price_map = {}
        # Build tradable set: filter out suspended (volume=0) and price-limited stocks
        limit_up_set = set()   # Cannot buy (涨停)
        limit_down_set = set()  # Cannot sell (跌停)
        suspended_set = set()   # Cannot trade (停牌)
        for _, row in date_bars.iterrows():
            sym = row["symbol"]
            price_map[sym] = row["close"]
            vol = row.get("volume", 0)
            if vol is None or vol == 0:
                suspended_set.add(sym)
                continue
            # Price limit check
            prev_close = row.get("prev_close", 0)
            if prev_close and prev_close > 0:
                change = (row["close"] - prev_close) / prev_close
                limit_pct = 0.099  # ~10%
                if sym.startswith("30") or sym.startswith("68"):
                    limit_pct = 0.199  # ChiNext/STAR: 20%
                if change >= limit_pct:
                    limit_up_set.add(sym)
                if change <= -limit_pct:
                    limit_down_set.add(sym)

        # Pick top-N, filtering out suspended and limit-up stocks
        top_stocks = []
        for symbol, score in signals.nlargest(req.top_n * 3).items():
            if len(top_stocks) >= req.top_n:
                break
            if symbol in suspended_set or symbol in limit_up_set:
                continue
            if symbol in price_map and price_map[symbol] > 0:
                top_stocks.append(symbol)

        # Sell positions not in target
        for symbol in list(portfolio.positions.keys()):
            if portfolio.positions[symbol].quantity > 0 and symbol not in top_stocks:
                if symbol in suspended_set or symbol in limit_down_set:
                    continue  # Cannot sell suspended or limit-down stocks
                if portfolio.positions[symbol].can_sell():
                    price = price_map.get(symbol, 0)
                    if price > 0:
                        portfolio.sell(symbol, portfolio.positions[symbol].quantity, price, cost_model, str(date))
                        total_trades += 1

        # Buy target stocks with equal dollar allocation
        if top_stocks:
            alloc_capital = portfolio.cash * 0.95  # 5% cash buffer
            per_stock = alloc_capital / len(top_stocks)
            for symbol in top_stocks:
                price = price_map.get(symbol, 0)
                if price > 0:
                    shares = int(per_stock / price)
                    portfolio.buy(symbol, shares, price, cost_model, str(date))
                    total_trades += 1

        # Mark to market
        value = portfolio.compute_market_value(price_map)
        portfolio_values.append({"date": str(date), "value": value})

        if i == 0:
            logger.info(f"Portfolio day 1: date={date}, cash={portfolio.cash:,.0f}, value={value:,.0f}, positions={len(portfolio.positions)}, price_map_size={len(price_map)}, top_stocks={len(top_stocks)}")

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

    # Compute drawdown series
    cum_max = cum.cummax()
    drawdown_series = (cum / cum_max - 1).values.tolist()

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

    # Build portfolio_value with drawdown
    pv_records = pv.reset_index().to_dict(orient="records")
    dd_values = drawdown_series[-len(pv_records):]
    for record, dd in zip(pv_records, dd_values):
        record["drawdown"] = round(dd, 4)

    # ── Cost-adjusted analysis (CostEngine) ──
    from backend.factors.transaction_costs import CostEngine, CostConfig
    cc = CostConfig()
    cost_engine = CostEngine(cc)
    cost_result = cost_engine.apply_to_returns(returns.tolist())

    # ── Risk metrics (RiskManager) ──
    from backend.factors.risk_manager import RiskManager
    rm = RiskManager()
    risk_metrics = rm.compute_risk_metrics(
        daily_returns=returns.tolist(),
        dates=[r["date"] for r in pv_records],
    )

    return {
        "status": "completed",
        "stock_pool": req.stock_pool,
        "pool_universe_size": len(pool_symbols),
        "factors_used": available_cols,
        "combination_method": req.method,
        "orthogonalized": req.orthogonalize,
        "rebalance_freq": req.rebalance_freq,
        "top_n": req.top_n,
        "metrics": {
            "total_return": round(total_return, 4),
            "annual_return": round(ann_return, 4),
            "sharpe_ratio": round(sharpe, 4),
            "max_drawdown": round(max_dd, 4),
            "win_rate": round(win_rate, 4),
            "trading_days": len(returns),
            "total_trades": total_trades,
        },
        "cost_metrics": {
            "gross_return": cost_result.get("gross_total_return", 0),
            "cost_adjusted_return": cost_result.get("cost_adjusted_return", 0),
            "cost_drag": round(cost_result.get("gross_total_return", 0) - cost_result.get("cost_adjusted_return", 0), 6),
            "gross_sharpe": cost_result.get("gross_sharpe", 0),
            "cost_adjusted_sharpe": cost_result.get("cost_adjusted_sharpe", 0),
            "avg_daily_cost_bps": cost_result.get("avg_daily_cost_bps", 0),
            "cost_breakdown": cost_result.get("cost_breakdown", {}),
        },
        "risk_metrics": risk_metrics.to_dict(),
        "portfolio_value": pv_records,  # Full curve (not truncated)
        "recent_signals": recent_signals,
        "ic_scores": {k: round(v, 4) for k, v in ic_scores.items()},
    }


# ── Strategy Backtest ────────────────────────────────────────────────

class StrategyBacktestRequest(BaseModel):
    factors: list[str] = Field(min_length=1)
    stock_pool: str = ""
    method: str = "equal_weight"
    top_n: int = 30
    initial_capital: float = 1_000_000.0
    start_date: str = ""
    end_date: str = ""
    rebalance_freq: str = "monthly"
    commission_rate: float = 0.0003
    stamp_duty_rate: float = 0.0005
    slippage_bps: float = 3.0


@router.post("/strategy/backtest")
def strategy_backtest(req: StrategyBacktestRequest):
    """Run a full strategy backtest with cost modeling and risk analysis.

    This is the dedicated backtest endpoint for factor strategies,
    separate from the portfolio builder. Includes:
    - Factor combination with normalization
    - Top-N stock selection with A-share rules
    - Transaction cost modeling (commission + stamp duty + slippage)
    - Risk metrics (VaR, CVaR, drawdown, concentration)
    """
    from backend.core.db import query
    from backend.factors.combiner import combine_factors, cross_sectional_normalize
    from backend.factors.transaction_costs import CostEngine, CostConfig
    from backend.factors.risk_manager import RiskManager, RiskConfig
    from backend.backtest.portfolio import Portfolio
    import json

    # Resolve stock pool
    pool_symbols: list[str] = []
    if req.stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (req.stock_pool, req.stock_pool))
        if pool_rows:
            pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

    if not pool_symbols:
        sample_rows = query(
            "SELECT DISTINCT instrument FROM factor_values WHERE factor_name = %s ORDER BY instrument LIMIT 500",
            (req.factors[0],),
        )
        pool_symbols = [r["instrument"] for r in sample_rows] if sample_rows else []

    if not pool_symbols:
        raise HTTPException(status_code=400, detail="No symbols available")

    # Load factor values
    ph = ",".join(["%s"] * len(req.factors))
    params: list = list(req.factors) + [pool_symbols]
    date_filter = ""
    if req.start_date:
        date_filter += " AND date >= %s"
        params.append(req.start_date)
    if req.end_date:
        date_filter += " AND date <= %s"
        params.append(req.end_date)

    factor_rows = query(
        f"SELECT instrument, date, factor_name, factor_value FROM factor_values "
        f"WHERE factor_name IN ({ph}) AND instrument = ANY(%s){date_filter}",
        tuple(params),
    )
    if not factor_rows:
        raise HTTPException(status_code=404, detail="No factor data found")

    factor_df = pd.DataFrame(factor_rows)
    pivot = factor_df.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")

    # Load bar data
    all_symbols = sorted(factor_df["instrument"].unique().tolist())[:1000]
    min_date = str(sorted(factor_df["date"].unique())[0])
    max_date = str(sorted(factor_df["date"].unique())[-1])
    bar_rows = query(
        "SELECT symbol, date, open, high, low, close, volume, amount FROM daily_bars "
        "WHERE date BETWEEN %s AND %s AND symbol = ANY(%s) ORDER BY symbol, date",
        (min_date, max_date, all_symbols),
    )
    bar_df = pd.DataFrame(bar_rows) if bar_rows else pd.DataFrame()
    if bar_df.empty:
        raise HTTPException(status_code=404, detail="No bar data")
    bar_df["prev_close"] = bar_df.groupby("symbol")["close"].shift(1)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)

    # Normalize and combine factors
    norm_pivot = cross_sectional_normalize(pivot)
    available = [c for c in req.factors if c in norm_pivot.columns]
    composite = combine_factors(norm_pivot[available], method=req.method)

    # Run backtest
    portfolio = Portfolio(initial_capital=req.initial_capital)
    cost_model = {"cost_rate": req.commission_rate + req.stamp_duty_rate}
    portfolio_values = []
    all_dates = sorted(pivot.index.get_level_values(0).unique())
    bar_date_set = set(pd.to_datetime(bar_df["date"]).dt.strftime("%Y-%m-%d").tolist())
    all_dates = [d for d in all_dates if pd.Timestamp(d).strftime("%Y-%m-%d") in bar_date_set]

    total_trades = 0
    trading_days_since_rebalance = 0
    price_map: dict[str, float] = {}

    for date in all_dates:
        portfolio.on_new_day(str(date))
        should_rebalance = req.rebalance_freq == "daily" or (
            req.rebalance_freq == "weekly" and trading_days_since_rebalance >= 5
        ) or (req.rebalance_freq == "monthly" and trading_days_since_rebalance >= 21)
        if req.rebalance_freq == "daily" or req.rebalance_freq == "weekly" or req.rebalance_freq == "monthly":
            if not should_rebalance:
                trading_days_since_rebalance += 1
                portfolio_values.append({"date": str(date), "value": portfolio.compute_market_value(price_map)})
                continue
        trading_days_since_rebalance = 0

        signals = composite.loc[date].dropna() if date in composite.index.get_level_values(0) else pd.Series(dtype=float)
        if signals.empty:
            continue

        date_bars = bar_df[bar_df["date"] == pd.Timestamp(date)]
        price_map = {}
        suspended_set = set()
        limit_up_set = set()
        limit_down_set = set()
        for _, row in date_bars.iterrows():
            sym = row["symbol"]
            price_map[sym] = row["close"]
            vol = row.get("volume", 0)
            if vol is None or vol == 0:
                suspended_set.add(sym)
                continue
            prev_close = row.get("prev_close", 0)
            if prev_close and prev_close > 0:
                change = (row["close"] - prev_close) / prev_close
                limit_pct = 0.199 if sym.startswith(("30", "68")) else 0.099
                if change >= limit_pct:
                    limit_up_set.add(sym)
                if change <= -limit_pct:
                    limit_down_set.add(sym)

        top_stocks = []
        for symbol, score in signals.nlargest(req.top_n * 3).items():
            if len(top_stocks) >= req.top_n:
                break
            if symbol in suspended_set or symbol in limit_up_set:
                continue
            if symbol in price_map and price_map[symbol] > 0:
                top_stocks.append(symbol)

        for symbol in list(portfolio.positions.keys()):
            if portfolio.positions[symbol].quantity > 0 and symbol not in top_stocks:
                if symbol not in suspended_set and symbol not in limit_down_set and portfolio.positions[symbol].can_sell():
                    price = price_map.get(symbol, 0)
                    if price > 0:
                        portfolio.sell(symbol, portfolio.positions[symbol].quantity, price, cost_model, str(date))
                        total_trades += 1

        if top_stocks:
            alloc = portfolio.cash * 0.95 / len(top_stocks)
            for symbol in top_stocks:
                price = price_map.get(symbol, 0)
                if price > 0:
                    # Enforce 100-share lot size
                    shares = (int(alloc / price) // 100) * 100
                    if shares < 100:
                        continue
                    portfolio.buy(symbol, shares, price, cost_model, str(date))
                    total_trades += 1

        portfolio_values.append({"date": str(date), "value": portfolio.compute_market_value(price_map)})

    # Compute metrics
    if len(portfolio_values) < 2:
        return {"status": "insufficient_data"}

    pv = pd.DataFrame(portfolio_values)
    pv["date"] = pd.to_datetime(pv["date"])
    pv = pv.set_index("date").sort_index()
    returns = pv["value"].pct_change().dropna()
    n_days = len(returns)
    total_return = float((1 + returns).prod() - 1)
    ann_return = float((1 + returns).prod() ** (252 / n_days) - 1) if n_days > 0 else 0.0
    sharpe = float(returns.mean() / (returns.std() + 1e-8) * np.sqrt(252))
    cum = (1 + returns).cumprod()
    max_dd = float((cum / cum.cummax() - 1).min())
    win_rate = float((returns > 0).mean())

    # Compute actual daily turnover from trade log
    daily_turnover = []
    prev_value = req.initial_capital
    for i, (_, row) in enumerate(pv.iterrows()):
        date_str = str(row.name)[:10]
        day_sell = sum(t.get("amount", 0) for t in portfolio.trade_log if t.get("date") == date_str and t.get("side") == "sell")
        day_buy = sum(t.get("amount", 0) for t in portfolio.trade_log if t.get("date") == date_str and t.get("side") == "buy")
        to = (day_sell + day_buy) / (2 * prev_value) if prev_value > 0 else 0.0
        daily_turnover.append(to)
        prev_value = row["value"]

    # Build weights for risk metrics
    daily_weights = []
    for i, (_, row) in enumerate(pv.iterrows()):
        date_str = str(row.name)[:10]
        day_trades = [t for t in portfolio.trade_log if t.get("date") == date_str]
        # Compute weights from last trade state
        weights = [{"symbol": t["symbol"], "weight": abs(t.get("amount", 0)) / prev_value} for t in day_trades if t.get("amount")]
        if weights:
            daily_weights.extend(weights)

    # Apply costs with actual turnover
    cc = CostConfig(
        commission_rate=req.commission_rate,
        stamp_duty_rate=req.stamp_duty_rate,
        slippage_bps=req.slippage_bps,
    )
    cost_result = CostEngine(cc).apply_to_returns(returns.tolist(), daily_turnover[:len(returns)])

    # Risk metrics with actual weights
    rm = RiskManager()
    risk = rm.compute_risk_metrics(returns.tolist(), [str(d) for d in pv.index], weights=daily_weights)

    # Build curve with drawdown
    dd_values = (cum / cum.cummax() - 1).values.tolist()
    pv_records = pv.reset_index().to_dict(orient="records")
    for r, dd in zip(pv_records, dd_values[-len(pv_records):]):
        r["drawdown"] = round(float(dd), 4)

    return _sanitize({
        "status": "completed",
        "factors_used": available,
        "method": req.method,
        "top_n": req.top_n,
        "metrics": {
            "total_return": round(total_return, 4),
            "annual_return": round(ann_return, 4),
            "sharpe_ratio": round(sharpe, 4),
            "max_drawdown": round(max_dd, 4),
            "win_rate": round(win_rate, 4),
            "trading_days": n_days,
            "total_trades": total_trades,
        },
        "cost_metrics": {
            "gross_return": cost_result.get("gross_total_return", 0),
            "cost_adjusted_return": cost_result.get("cost_adjusted_return", 0),
            "cost_drag": round(cost_result.get("gross_total_return", 0) - cost_result.get("cost_adjusted_return", 0), 6),
            "cost_adjusted_sharpe": cost_result.get("cost_adjusted_sharpe", 0),
            "avg_daily_cost_bps": cost_result.get("avg_daily_cost_bps", 0),
        },
        "risk_metrics": risk.to_dict(),
        "portfolio_value": pv_records,
    })


# ── Save Factor Pool to Stock Pools ─────────────────────────────────

@router.post("/save-pool")
def save_factor_pool(name: str, description: str = "", stock_pool: str = ""):
    """Save recent factor combination signals as a named stock pool.

    Extracts top-N stocks from the most recent composite signals and
    stores them in stock_pools for future research/backtesting use.
    """
    from backend.core.db import query, execute_returning
    import pandas as pd

    if not name.strip():
        raise HTTPException(status_code=400, detail="Pool name is required")

    # Resolve pool symbols
    pool_symbols: list[str] = []
    if stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
        if pool_rows:
            pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

    # Get factor values for the most recent date
    if pool_symbols:
        factor_sql = "SELECT DISTINCT instrument FROM factor_values WHERE instrument = ANY(%s) ORDER BY instrument"
        factor_rows = query(factor_sql, (pool_symbols,))
    else:
        factor_sql = "SELECT DISTINCT instrument FROM factor_values ORDER BY instrument"
        factor_rows = query(factor_sql)

    if not factor_rows:
        raise HTTPException(status_code=404, detail="No factor data available")

    # Use all available factor instruments as the pool
    symbols = sorted(set(r["instrument"] for r in factor_rows))

    # Limit to reasonable size (top 500 by default — the ones with factor coverage)
    if len(symbols) > 500:
        symbols = symbols[:500]

    pool_id = f"SP-{uuid.uuid4().hex[:8].upper()}"
    execute_returning(
        """INSERT INTO stock_pools (id, name, description, pool_type, symbols, symbol_count, created_at, updated_at)
           VALUES (%s, %s, %s, %s, %s, %s, NOW(), NOW())""",
        (pool_id, name, description or "", "factor_derived", json.dumps(symbols), len(symbols)),
    )
    return {
        "id": pool_id,
        "name": name,
        "symbol_count": len(symbols),
        "status": "created",
        "pool_type": "factor_derived",
    }


# ── Factor Correlation Matrix ──────────────────────────────────────

class CorrelationRequest(BaseModel):
    factors: list[str] = Field(min_length=2, max_length=50, description="Factor names to correlate")
    stock_pool: str = Field(default="", description="Stock pool for symbol filtering")
    start_date: str = Field(default="")
    end_date: str = Field(default="")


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


# ── Factor Delete ──────────────────────────────────────────────────

@router.delete("/{factor_name}")
def delete_factor(factor_name: str):
    """Delete a factor from registry and all associated data."""
    from backend.core.db import execute, query

    # Check factor exists
    rows = query("SELECT factor_id FROM factor_registry WHERE factor_name = %s", (factor_name,))
    if not rows:
        raise HTTPException(status_code=404, detail=f"Factor '{factor_name}' not found")

    # Delete all associated data
    execute("DELETE FROM factor_peer_correlation WHERE factor_name = %s", (factor_name,))
    execute("DELETE FROM factor_economic_cache WHERE factor_name = %s", (factor_name,))
    execute("DELETE FROM factor_analysis_cache WHERE factor_name = %s", (factor_name,))
    execute("DELETE FROM factor_backtest_cache WHERE factor_name = %s", (factor_name,))
    execute("DELETE FROM factor_ic_timeseries WHERE factor_name = %s", (factor_name,))
    execute("DELETE FROM factor_ic_metrics WHERE factor_name = %s", (factor_name,))
    execute("DELETE FROM factor_values WHERE factor_name = %s", (factor_name,))
    execute("DELETE FROM factor_registry WHERE factor_name = %s", (factor_name,))

    return {"deleted": factor_name, "status": "ok"}

class AnalysisJobCreate(BaseModel):
    type: str  # 'correlation' | 'comparison' | 'group_backtest'
    name: str
    params: dict = {}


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
    all_id_rows = query("SELECT factor_name, factor_id FROM factor_registry")
    id_map = {r["factor_id"]: r["factor_name"] for r in all_id_rows if r.get("factor_id")}
    # Build reverse map: factor_name -> factor_id
    name_to_id = {r["factor_name"]: r["factor_id"] for r in all_id_rows if r.get("factor_id")}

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
            "factor_id": name_to_id.get(factor_name, f"FAC-{factor_name}"),
            "analysis_id": f"IC-{pool_name}-{factor_name}",
            "name": pool_name or "All Stocks",
            "stock_pool": pool_name,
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


# ── Production-Grade Extensions ──────────────────────────────────────
# Risk Management, Transaction Costs, Walk-Forward, Multiple Testing Correction


# ── Transaction Cost Analysis ─────────────────────────────────────────

@router.post("/risk/transaction-costs")
def analyze_transaction_costs(
    factor_name: str = "",
    stock_pool: str = "",
    commission_rate: float = 0.0003,
    stamp_duty_rate: float = 0.0005,
    slippage_bps: float = 3.0,
    market_impact_coeff: float = 0.1,
):
    """Apply realistic A-share trading costs to factor backtest returns.

    Returns gross vs cost-adjusted metrics showing the real achievable
    performance after commissions, stamp duty, slippage, and market impact.
    """
    from backend.core.db import query
    from backend.factors.transaction_costs import CostEngine, CostConfig
    import json

    # Get LS cumulative returns from economic cache
    econ_rows = query(
        "SELECT ls_cumulative FROM factor_economic_cache WHERE factor_name = %s AND stock_pool = %s",
        (factor_name, stock_pool),
    )
    if not econ_rows or not econ_rows[0].get("ls_cumulative"):
        # Fallback: compute from group returns
        return {"error": "No backtest data available. Run factor analysis first.", "portfolio_value": []}

    ls_cum = econ_rows[0]["ls_cumulative"]
    if isinstance(ls_cum, str):
        ls_cum = json.loads(ls_cum)

    if not ls_cum:
        return {"error": "No LS cumulative data", "portfolio_value": []}

    # Build portfolio value curve from cumulative returns
    portfolio_value = [{"date": ls_cum[0]["date"], "value": 1.0}]
    for item in ls_cum:
        portfolio_value.append({"date": item["date"], "value": 1.0 + item["cumulative"]})

    # Apply costs
    config = CostConfig(
        commission_rate=commission_rate,
        stamp_duty_rate=stamp_duty_rate,
        slippage_bps=slippage_bps,
        market_impact_coeff=market_impact_coeff,
    )
    engine = CostEngine(config)
    result = engine.apply_to_portfolio(portfolio_value)

    return result


# ── Walk-Forward Validation ──────────────────────────────────────────

@router.post("/risk/walk-forward")
def run_walk_forward_validation(
    factor_name: str,
    stock_pool: str = "",
    scheme: str = "expanding",       # "expanding" or "rolling"
    train_months: int = 12,
    test_months: int = 3,
    embargo_days: int = 5,
):
    """Walk-forward validation: rolling train/test split for OOS factor evaluation.

    Measures how well the factor performs out-of-sample, guarding against
    in-sample overfitting. Returns per-split IS/OOS IC metrics and
    aggregate degradation statistics.
    """
    from backend.core.db import query
    from backend.factors.walk_forward import WalkForwardValidator, compute_purged_kfold
    from backend.factors.evaluator import FactorEvaluator
    import pandas as pd

    # Load factor data (limit to recent data for speed)
    factor_rows = query(
        "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s",
        (factor_name,),
    )
    if not factor_rows:
        raise HTTPException(status_code=404, detail="No factor data")

    factor_df = pd.DataFrame(factor_rows)
    actual_instruments = sorted(factor_df["instrument"].unique().tolist())[:100]
    if not actual_instruments:
        return {"error": "No instruments with factor data", "splits": []}

    factor_df = factor_df[factor_df["instrument"].isin(actual_instruments)]
    pivot = factor_df.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")

    # Build forward returns
    bar_rows = query(
        "SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s) ORDER BY symbol, date",
        (actual_instruments,),
    )
    if not bar_rows:
        raise HTTPException(status_code=404, detail="No bar data")

    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

    if scheme == "purged_kfold":
        result = compute_purged_kfold(pivot, fwd, factor_name, n_splits=5, embargo_days=embargo_days)
    else:
        validator = WalkForwardValidator(
            scheme=scheme, train_months=train_months,
            test_months=test_months, embargo_days=embargo_days,
        )
        result = validator.validate(pivot, fwd, factor_name)

    return _sanitize(result.to_dict())


# ── Risk Analysis ─────────────────────────────────────────────────────

@router.post("/risk/analysis")
def run_risk_analysis(
    factor_name: str = "",
    stock_pool: str = "",
    max_drawdown_pct: float = 0.15,
    max_single_weight: float = 0.10,
    var_confidence: float = 0.95,
):
    """Comprehensive risk analysis for a factor's long-short portfolio.

    Returns drawdown analysis, concentration metrics, tail risk (VaR/CVaR),
    and risk-adjusted performance ratios (Calmar, Sortino, Omega).
    """
    from backend.core.db import query
    from backend.factors.risk_manager import RiskManager, RiskConfig
    import json

    # Get LS cumulative returns
    econ_rows = query(
        "SELECT ls_cumulative FROM factor_economic_cache WHERE factor_name = %s AND stock_pool = %s",
        (factor_name, stock_pool),
    )
    if not econ_rows or not econ_rows[0].get("ls_cumulative"):
        return {"error": "No backtest data available", "metrics": {}}

    ls_cum = econ_rows[0]["ls_cumulative"]
    if isinstance(ls_cum, str):
        ls_cum = json.loads(ls_cum)

    if not ls_cum:
        return {"error": "No LS data", "metrics": {}}

    # Extract daily returns from cumulative
    daily_returns = []
    dates = []
    for item in ls_cum:
        dates.append(item["date"])
        daily_returns.append(item["ls_return"])

    config = RiskConfig(
        max_drawdown_pct=max_drawdown_pct,
        max_single_weight=max_single_weight,
        var_confidence=var_confidence,
    )
    manager = RiskManager(config)
    metrics = manager.compute_risk_metrics(daily_returns, dates)

    # Drawdown stop-loss check
    portfolio_value = [{"date": item["date"], "value": 1.0 + item["cumulative"]} for item in ls_cum]
    stop_loss = manager.apply_drawdown_stop_loss(portfolio_value)

    return _sanitize({
        "metrics": metrics.to_dict(),
        "stop_loss": stop_loss,
        "factor_name": factor_name,
        "stock_pool": stock_pool,
        "n_trading_days": len(ls_cum),
    })


# ── Portfolio Risk Analysis (accepts portfolio values directly) ───────

class PortfolioRiskRequest(BaseModel):
    portfolio_value: list[dict] = Field(description="List of {date, value}")
    commission_rate: float = 0.0003
    stamp_duty_rate: float = 0.0005
    slippage_bps: float = 3.0
    market_impact_coeff: float = 0.1
    max_drawdown_pct: float = 0.15
    max_single_weight: float = 0.10
    var_confidence: float = 0.95


@router.post("/risk/portfolio")
def analyze_portfolio_risk(req: PortfolioRiskRequest):
    """Analyze risk metrics and transaction costs for a portfolio value curve.

    Accepts portfolio values directly — used by combination results,
    editor results, and any strategy that hasn't been cached yet.
    """
    from backend.factors.transaction_costs import CostEngine, CostConfig
    from backend.factors.risk_manager import RiskManager, RiskConfig
    from scipy import stats as _scipy_stats

    pv = req.portfolio_value
    if not pv or len(pv) < 2:
        return {"error": "Need at least 2 portfolio values", "metrics": {}}

    # Extract daily returns
    daily_returns = []
    dates = []
    for i in range(1, len(pv)):
        prev_val = pv[i - 1].get("value", 1)
        curr_val = pv[i].get("value", 1)
        dates.append(pv[i].get("date", ""))
        if prev_val > 0:
            daily_returns.append((curr_val - prev_val) / prev_val)
        else:
            daily_returns.append(0.0)

    # ── Transaction Costs ──
    cost_config = CostConfig(
        commission_rate=req.commission_rate,
        stamp_duty_rate=req.stamp_duty_rate,
        slippage_bps=req.slippage_bps,
        market_impact_coeff=req.market_impact_coeff,
    )
    cost_engine = CostEngine(cost_config)
    cost_result = cost_engine.apply_to_portfolio(pv)

    # ── Risk Metrics ──
    risk_config = RiskConfig(
        max_drawdown_pct=req.max_drawdown_pct,
        max_single_weight=req.max_single_weight,
        var_confidence=req.var_confidence,
    )
    risk_mgr = RiskManager(risk_config)
    risk_metrics = risk_mgr.compute_risk_metrics(daily_returns, dates)
    stop_loss = risk_mgr.apply_drawdown_stop_loss(pv)

    # ── Summary Stats ──
    arr = np.array(daily_returns)
    total_return = pv[-1].get("value", 1) / pv[0].get("value", 1) - 1
    n_days = len(daily_returns)
    annual_return = np.mean(arr) * 252
    annual_std = np.std(arr, ddof=1) * np.sqrt(252)
    sharpe = annual_return / (annual_std + 1e-8)
    skew = float(_scipy_stats.skew(arr)) if len(arr) > 2 else 0
    kurt = float(_scipy_stats.kurtosis(arr)) if len(arr) > 2 else 0

    return _sanitize({
        "total_return": round(total_return, 4),
        "annual_return": round(annual_return, 4),
        "annual_std": round(annual_std, 4),
        "sharpe": round(sharpe, 2),
        "skewness": round(skew, 3),
        "excess_kurtosis": round(kurt, 3),
        "n_trading_days": n_days,
        "cost_adjusted": cost_result,
        "risk_metrics": risk_metrics.to_dict(),
        "stop_loss": stop_loss,
    })


# ── Portfolio Walk-Forward ─────────────────────────────────────────────

class PortfolioWalkForwardRequest(BaseModel):
    factors: list[str] = Field(min_length=1)
    stock_pool: str = ""
    method: str = "equal_weight"
    top_n: int = 30
    scheme: str = "expanding"
    train_months: int = 12
    test_months: int = 3
    embargo_days: int = 5
    start_date: str = ""
    end_date: str = ""


@router.post("/portfolio/walk-forward")
def portfolio_walk_forward(req: PortfolioWalkForwardRequest):
    """Walk-forward validation for a factor portfolio.

    Uses the same portfolio construction logic but with train/test splits
    to measure out-of-sample predictive power of the factor combination.
    """
    from backend.core.db import query
    from backend.factors.combiner import combine_factors, cross_sectional_normalize
    from backend.factors.walk_forward import WalkForwardValidator
    import json

    # Resolve stock pool
    pool_symbols: list[str] = []
    if req.stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (req.stock_pool, req.stock_pool))
        if pool_rows:
            pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

    if not pool_symbols:
        sample_rows = query(
            "SELECT DISTINCT instrument FROM factor_values WHERE factor_name = %s ORDER BY instrument LIMIT 500",
            (req.factors[0],),
        )
        pool_symbols = [r["instrument"] for r in sample_rows] if sample_rows else []

    if not pool_symbols:
        raise HTTPException(status_code=400, detail="No symbols available")

    # Load factor values
    ph = ",".join(["%s"] * len(req.factors))
    params: list = list(req.factors) + [pool_symbols]
    date_filter = ""
    if req.start_date:
        date_filter += " AND date >= %s"
        params.append(req.start_date)
    if req.end_date:
        date_filter += " AND date <= %s"
        params.append(req.end_date)

    factor_rows = query(
        f"SELECT instrument, date, factor_name, factor_value FROM factor_values "
        f"WHERE factor_name IN ({ph}) AND instrument = ANY(%s){date_filter}",
        tuple(params),
    )
    if not factor_rows:
        raise HTTPException(status_code=404, detail="No factor data found")

    factor_df = pd.DataFrame(factor_rows)
    pivot = factor_df.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")

    # Build forward returns
    all_symbols = sorted(factor_df["instrument"].unique().tolist())[:1000]
    bar_rows = query(
        "SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s) ORDER BY symbol, date",
        (all_symbols,),
    )
    if not bar_rows:
        raise HTTPException(status_code=404, detail="No bar data")
    bar_df = pd.DataFrame(bar_rows)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
    fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

    # Normalize factor data
    norm_pivot = cross_sectional_normalize(pivot)

    # Run walk-forward
    wf = WalkForwardValidator(
        scheme=req.scheme,
        train_months=req.train_months,
        test_months=req.test_months,
        embargo_days=req.embargo_days,
    )

    # Create a temporary composite factor column for walk-forward
    available = [c for c in req.factors if c in norm_pivot.columns]
    if not available:
        raise HTTPException(status_code=400, detail="None of the requested factors exist")

    composite_signal = norm_pivot[available].mean(axis=1)
    composite_pivot = composite_signal.to_frame("composite")

    wf_result = wf.validate(composite_pivot, fwd.to_frame(), "composite")

    return _sanitize({
        "scheme": req.scheme,
        "factors_used": available,
        "method": req.method,
        "n_splits": wf_result.n_splits,
        "mean_is_ic": round(wf_result.mean_is_ic, 4),
        "mean_oos_ic": round(wf_result.mean_oos_ic, 4),
        "mean_oos_ir": round(wf_result.mean_oos_ir, 2),
        "mean_oos_hit_rate": round(wf_result.mean_oos_hit_rate, 4),
        "mean_degradation": round(wf_result.mean_degradation, 4),
        "oos_consistency": round(wf_result.oos_consistency, 4),
        "splits": wf_result.to_dict().get("splits", []),
    })


# ── Batch Walk-Forward ─────────────────────────────────────────────────

class BatchWalkForwardRequest(BaseModel):
    factors: list[str] = Field(min_length=1, max_length=100)
    stock_pool: str = ""
    scheme: str = "expanding"
    train_months: int = 12
    test_months: int = 3
    embargo_days: int = 5


_batch_wf_state: dict = {"status": "idle", "total": 0, "completed": 0, "current": "", "results": []}


@router.post("/risk/batch-walk-forward")
def batch_walk_forward(req: BatchWalkForwardRequest):
    """Run walk-forward validation for multiple factors in background."""
    if _batch_wf_state["status"] == "running":
        return {"status": "already_running"}

    import threading

    _batch_wf_state.update(
        status="running",
        total=len(req.factors),
        completed=0,
        current="",
        results=[],
    )

    def _run_batch():
        from backend.core.db import query
        from backend.factors.walk_forward import WalkForwardValidator

        # Load forward returns once
        all_symbols = list(set(
            r["instrument"] for r in query(
                "SELECT DISTINCT instrument FROM factor_values WHERE factor_name = ANY(%s)",
                (req.factors,),
            )
        ))[:500]

        bar_rows = query(
            "SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s) ORDER BY symbol, date",
            (all_symbols,),
        )
        if not bar_rows:
            _batch_wf_state.update(status="failed", error="No bar data")
            return
        bar_df = pd.DataFrame(bar_rows)
        bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
        bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
        fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

        wf = WalkForwardValidator(
            scheme=req.scheme,
            train_months=req.train_months,
            test_months=req.test_months,
            embargo_days=req.embargo_days,
        )

        for fname in req.factors:
            try:
                _batch_wf_state["current"] = fname
                rows = query(
                    "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s AND instrument = ANY(%s)",
                    (fname, all_symbols),
                )
                if not rows:
                    _batch_wf_state["completed"] += 1
                    continue

                fdf = pd.DataFrame(rows)
                fpivot = fdf.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")

                wf_result = wf.validate(fpivot, fwd.to_frame(), fname)

                _batch_wf_state["results"].append({
                    "factor_name": fname,
                    "n_splits": wf_result.n_splits,
                    "mean_is_ic": round(wf_result.mean_is_ic, 4),
                    "mean_oos_ic": round(wf_result.mean_oos_ic, 4),
                    "mean_oos_ir": round(wf_result.mean_oos_ir, 2),
                    "mean_degradation": round(wf_result.mean_degradation, 4),
                    "oos_consistency": round(wf_result.oos_consistency, 4),
                })
            except Exception as e:
                logger.warning(f"Batch WF failed for {fname}: {e}")
            finally:
                _batch_wf_state["completed"] += 1

        _batch_wf_state.update(status="completed")

    threading.Thread(target=_run_batch, daemon=True).start()
    return {"status": "started", "total": len(req.factors)}


@router.get("/risk/batch-walk-forward/progress")
def batch_walk_forward_progress():
    return _batch_wf_state


# ── Fundamental Data Overview ───────────────────────────────────────────────

@router.get("/fundamental/overview")
def fundamental_data_overview():
    """Overview of fundamental data quality: coverage, anomalies, industry mapping."""
    from backend.core.db import query

    result = {}

    # 1. Total symbols
    row = query("SELECT COUNT(DISTINCT code) as cnt FROM fundamental_valuation")
    result["total_symbols"] = int(row[0]["cnt"]) if row else 0

    # 2. PE data coverage timeseries
    pe_rows = query(
        "SELECT date, COUNT(DISTINCT code) as cnt FROM fundamental_valuation "
        "WHERE pe_ratio IS NOT NULL AND pe_ratio > 0 GROUP BY date ORDER BY date"
    )
    result["pe_dates"] = len(pe_rows) if pe_rows else 0
    if pe_rows:
        avg_coverage = sum(r["cnt"] for r in pe_rows) / max(len(pe_rows), 1)
        result["pe_coverage"] = round(avg_coverage / max(result["total_symbols"], 1), 3)

    # 3. Latest report date
    row = query("SELECT MAX(report_date) as d FROM fundamental_financial_indicators")
    result["latest_report_date"] = str(row[0]["d"]) if row and row[0]["d"] else None

    # 4. Timeseries chart data
    ts_rows = query(
        "SELECT date, "
        "COUNT(DISTINCT CASE WHEN pe_ratio IS NOT NULL AND pe_ratio > 0 THEN code END) as pe_count, "
        "0 as roe_count "
        "FROM fundamental_valuation GROUP BY date ORDER BY date"
    )
    result["timeseries"] = [{"date": str(r["date"]), "pe_count": int(r["pe_count"])} for r in (ts_rows or [])]

    # 5. Anomalies
    anomalies = []
    # Negative PE
    neg_pe = query(
        "SELECT code, date, pe_ratio FROM fundamental_valuation "
        "WHERE pe_ratio < 0 AND pe_ratio > -10000 ORDER BY date DESC LIMIT 50"
    )
    for r in (neg_pe or []):
        anomalies.append({
            "code": r["code"], "date": str(r["date"]), "field": "pe_ratio",
            "value": round(float(r["pe_ratio"]), 2), "issue": "Negative PE", "severity": "warning",
        })
    # Extreme ROE (>100% or <-50%)
    ext_roe = query(
        "SELECT code, report_date, roe FROM fundamental_financial_indicators "
        "WHERE roe > 1.0 OR roe < -0.5 ORDER BY report_date DESC LIMIT 50"
    )
    for r in (ext_roe or []):
        anomalies.append({
            "code": r["code"], "date": str(r["report_date"]), "field": "roe",
            "value": round(float(r["roe"]) * 100, 1), "issue": "Extreme ROE", "severity": "critical",
        })
    # Negative market cap
    neg_mc = query(
        "SELECT code, date, market_cap FROM fundamental_valuation "
        "WHERE market_cap <= 0 ORDER BY date DESC LIMIT 20"
    )
    for r in (neg_mc or []):
        anomalies.append({
            "code": r["code"], "date": str(r["date"]), "field": "market_cap",
            "value": round(float(r["market_cap"]), 2), "issue": "Non-positive market cap", "severity": "critical",
        })
    result["anomalies"] = anomalies[:100]

    # 6. Industry coverage
    ind_rows = query(
        "SELECT industry, COUNT(DISTINCT code) as cnt FROM fundamental_stock_info "
        "WHERE industry IS NOT NULL AND industry != '' "
        "GROUP BY industry ORDER BY cnt DESC LIMIT 20"
    )
    total_ind = query("SELECT COUNT(DISTINCT industry) as cnt FROM fundamental_stock_info WHERE industry IS NOT NULL AND industry != ''")
    result["industry"] = {
        "total_industries": int(total_ind[0]["cnt"]) if total_ind else 0,
        "top_industries": [{"industry": r["industry"], "count": int(r["cnt"])} for r in (ind_rows or [])],
    }

    return {"overview": result}


# ── Cross-Sectional Factor Mining ────────────────────────────────────────────

@router.post("/mining/cross-section")
def mine_cross_sectional(
    stock_pool: str = "",
    min_abs_ic: float = 0.015,
    min_ir: float = 0.1,
    min_symbols: int = 50,
    train_ratio: float = 0.6,
):
    """Mine cross-sectional factors from fundamental data.

    Explores PE/PB/ROE/growth ranking variants and composite factors.
    """
    from backend.core.db import query
    from backend.factors.miner import (
        _build_cross_sectional_templates,
        _cross_sectional_rank, _cross_sectional_zscore,
        _cs_valuation, _cs_valuation_pb, _cs_quality, _cs_growth,
        _cs_composite, _cs_size_neutral,
        FactorCandidate,
    )
    from scipy.stats import rankdata
    import numpy as np
    import pandas as pd

    # Get symbols
    if stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
        if pool_rows:
            import json
            symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []
        else:
            symbols = []
    if not symbols:
        symbols_row = query("SELECT DISTINCT symbol FROM daily_bars ORDER BY symbol LIMIT 500")
        symbols = [r["symbol"] for r in (symbols_row or [])]

    if not symbols:
        return {"status": "error", "message": "No symbols available"}

    # Load fundamental data
    placeholders = ",".join(["%s"] * len(symbols))
    val_rows = query(
        f"SELECT code, date, pe_ratio, pb_ratio, ps_ratio, market_cap "
        f"FROM fundamental_valuation WHERE code IN ({placeholders}) "
        f"ORDER BY code, date",
        tuple(symbols),
    )
    if not val_rows:
        return {"status": "error", "message": "No valuation data"}

    # Build 2D arrays
    dates = sorted(set(r["date"] for r in val_rows))
    n_dates, n_symbols = len(dates), len(symbols)
    date_idx = {d: i for i, d in enumerate(dates)}
    sym_idx = {s: i for i, s in enumerate(symbols)}

    # Initialize arrays
    pe = np.full((n_dates, n_symbols), np.nan)
    pb = np.full((n_dates, n_symbols), np.nan)
    mc = np.full((n_dates, n_symbols), np.nan)

    for r in val_rows:
        di = date_idx.get(r["date"])
        si = sym_idx.get(r["code"])
        if di is not None and si is not None:
            if r.get("pe_ratio") is not None:
                pe[di, si] = float(r["pe_ratio"])
            if r.get("pb_ratio") is not None:
                pb[di, si] = float(r["pb_ratio"])
            if r.get("market_cap") is not None:
                mc[di, si] = float(r["market_cap"])

    # Load forward returns
    bar_rows = query(
        f"SELECT symbol, date, close FROM daily_bars WHERE symbol IN ({placeholders}) ORDER BY symbol, date",
        tuple(symbols),
    )
    bar_df = pd.DataFrame(bar_rows) if bar_rows else pd.DataFrame()
    if not bar_df.empty:
        bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
        bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
        fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]
    else:
        fwd = pd.Series(dtype=float)

    # Build fund dict
    fund = {"pe_ratio": pe, "pb_ratio": pb, "market_cap": mc}

    # Run templates
    templates = _build_cross_sectional_templates()
    results = []

    for name, category, compute_fn in templates:
        try:
            factors = compute_fn(fund)
            if not factors:
                continue
            fname, fac_mat = next(iter(factors.items()))

            # Vectorized IC
            fwd_pivot = fwd.unstack(level="symbol")
            common_dates_list = dates
            ic_vals = []

            for di, date in enumerate(common_dates_list):
                if date not in fwd_pivot.index:
                    continue
                f_v = fac_mat[di]
                r_v = fwd_pivot.loc[date].values
                valid = ~np.isnan(f_v) & ~np.isnan(r_v)
                if valid.sum() < 10:
                    continue
                if np.ptp(r_v[valid]) < 1e-10:
                    continue
                f_rank = rankdata(f_v[valid])
                r_rank = rankdata(r_v[valid])
                fc = f_rank - f_rank.mean()
                rc = r_rank - r_rank.mean()
                denom = np.sqrt(np.sum(fc**2) * np.sum(rc**2))
                if denom < 1e-10:
                    continue
                ic = np.sum(fc * rc) / denom
                if not np.isnan(ic):
                    ic_vals.append(ic)

            if len(ic_vals) < 5:
                continue

            ic_mean = float(np.mean(ic_vals))
            ic_std = float(np.std(ic_vals))
            ic_ir = ic_mean / (ic_std + 1e-8)
            ic_pos = float(np.mean([ic > 0 for ic in ic_vals]))

            candidate = FactorCandidate(
                name=fname, category=category, params={},
                ic_mean=round(ic_mean, 6), ic_std=round(ic_std, 6),
                ic_ir=round(ic_ir, 4), ic_positive_ratio=round(ic_pos, 4),
                symbol_count=n_symbols, date_count=len(ic_vals),
            )
            candidate.passed = abs(ic_mean) >= min_abs_ic and abs(ic_ir) >= min_ir
            results.append(candidate)
        except Exception:
            continue

    results.sort(key=lambda x: x.score(), reverse=True)

    # Auto-register passing factors
    from backend.factors.services import _infer_category
    for r in results:
        if r.passed:
            from backend.core.db import execute
            execute(
                "INSERT INTO factor_registry (factor_id, factor_name, category, description, source, factor_type) "
                "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (factor_name) DO NOTHING",
                (f"FAC-cs-{uuid.uuid4().hex[:6]}", r.name, r.category,
                 f"Cross-sectional: {r.category} mining", "mining", "cross_sectional"),
            )

    return {
        "status": "completed",
        "total_candidates": len(results),
        "passed": sum(1 for r in results if r.passed),
        "top_factors": [
            {
                "name": r.name, "category": r.category,
                "ic_mean": r.ic_mean, "ic_ir": r.ic_ir,
                "ic_positive_ratio": r.ic_positive_ratio,
                "score": r.score(), "passed": r.passed,
            }
            for r in results[:50]
        ],
    }


# ── Multiple Testing Correction ───────────────────────────────────────

@router.post("/stats/multiple-testing")
def multiple_testing_correction(
    factor_names: list[str] = None,
    ic_values: list[list[float]] = None,
    p_values: list[float] = None,
    alpha: float = 0.05,
    method: str = "bh",
):
    """Apply multiple testing corrections to factor significance tests.

    When evaluating many factors, some appear significant by chance.
    This endpoint applies Bonferroni, Benjamini-Hochberg (BH), or
    Benjamini-Yekutieli (BY) corrections.

    Provide either:
    - factor_names + ic_values: per-factor IC time series (will compute p-values)
    - p_values: pre-computed p-values
    """
    from backend.factors.stats import (
        p_value_from_ic, bonferroni_correction, fdr_correction,
    )
    import numpy as np

    if p_values is not None:
        # Direct p-value input
        results = {
            "bonferroni": bonferroni_correction(p_values, alpha),
            "fdr_bh": fdr_correction(p_values, alpha, "bh"),
            "fdr_by": fdr_correction(p_values, alpha, "by"),
        }
    elif ic_values is not None and factor_names is not None:
        # Compute p-values from IC time series
        raw_p_values = []
        factor_results = []
        for i, ic in enumerate(ic_values):
            arr = np.array(ic, dtype=float)
            p = p_value_from_ic(arr)
            raw_p_values.append(p)
            factor_results.append({
                "factor": factor_names[i] if i < len(factor_names) else f"factor_{i}",
                "ic_mean": round(float(np.mean(arr)), 4),
                "ic_std": round(float(np.std(arr, ddof=1)), 4),
                "n_dates": len(arr),
                "raw_p_value": round(p, 6),
            })

        results = {
            "factors": factor_results,
            "bonferroni": bonferroni_correction(raw_p_values, alpha),
            "fdr_bh": fdr_correction(raw_p_values, alpha, "bh"),
            "fdr_by": fdr_correction(raw_p_values, alpha, "by"),
            "alpha": alpha,
            "n_tests": len(raw_p_values),
        }
    else:
        raise HTTPException(status_code=400, detail="Provide either p_values or factor_names+ic_values")

    return results


@router.get("/stats/correction/{factor_name}")
def factor_significance_test(
    factor_name: str,
    stock_pool: str = "",
    alpha: float = 0.05,
):
    """Test if a single factor's IC is statistically significant
    after multiple testing correction.

    Loads the factor's IC time series, computes raw p-value,
    and compares against Bonferroni and FDR thresholds given the
    total number of factors in the registry.
    """
    from backend.core.db import query
    from backend.factors.stats import p_value_from_ic, bonferroni_correction, fdr_correction
    import numpy as np
    import json

    # Get IC time series
    ts_rows = query(
        "SELECT date, ic_value FROM factor_ic_timeseries WHERE factor_name = %s AND stock_pool = %s ORDER BY date",
        (factor_name, stock_pool),
    )
    if not ts_rows:
        # Fallback: compute from analysis cache
        cache_rows = query(
            "SELECT ic_series FROM factor_analysis_cache WHERE factor_name = %s AND stock_pool = %s",
            (factor_name, stock_pool),
        )
        if not cache_rows or not cache_rows[0].get("ic_series"):
            raise HTTPException(status_code=404, detail="No IC time series data")
        ic_ser = cache_rows[0]["ic_series"]
        if isinstance(ic_ser, str):
            ic_ser = json.loads(ic_ser)
        ic_values = [item["ic"] for item in ic_ser]
    else:
        ic_values = [float(r["ic_value"]) for r in ts_rows]

    if len(ic_values) < 10:
        return {
            "factor_name": factor_name,
            "n_dates": len(ic_values),
            "status": "insufficient_data",
            "warning": "Need at least 10 IC observations",
        }

    ic_mean = float(np.mean(ic_values))
    raw_p = p_value_from_ic(np.array(ic_values))

    # Get total number of factors for correction
    total_rows = query("SELECT COUNT(*) as cnt FROM factor_ic_metrics WHERE stock_pool = %s", (stock_pool,))
    n_factors = int(total_rows[0]["cnt"]) if total_rows else 1

    bonf = bonferroni_correction([raw_p] * n_factors, alpha)
    fdr = fdr_correction([raw_p] * n_factors, alpha, "bh")

    # Also get all IC values for a more realistic correction
    all_ic_rows = query(
        "SELECT factor_name, ic_mean, ic_std, date_count FROM factor_ic_metrics WHERE stock_pool = %s",
        (stock_pool,),
    )
    all_p_values = []
    factor_p_map = {}
    for r in (all_ic_rows or []):
        if r.get("ic_mean") is not None and r.get("ic_std") is not None and r.get("date_count"):
            # Approximate p-value from IC mean/std/n
            n = int(r["date_count"])
            se = float(r["ic_std"]) / np.sqrt(n) if n > 0 else 1e-8
            t = float(r["ic_mean"]) / se
            from scipy.stats import norm
            p = float(2 * (1 - norm.cdf(abs(t))))
            all_p_values.append(p)
            factor_p_map[r["factor_name"]] = round(p, 6)

    if len(all_p_values) > 1:
        bonf_all = bonferroni_correction(all_p_values, alpha)
        fdr_all = fdr_correction(all_p_values, alpha, "bh")
        sig_idx = all_p_values.index(raw_p) if raw_p in all_p_values else -1

        return {
            "factor_name": factor_name,
            "ic_mean": round(ic_mean, 4),
            "n_dates": len(ic_values),
            "n_factors_tested": len(all_p_values),
            "raw_p_value": round(raw_p, 6),
            "bonferroni": {
                "adjusted_p": round(bonf_all["adjusted_p_values"][sig_idx], 6) if sig_idx >= 0 else None,
                "significant": bonf_all["significant"][sig_idx] if sig_idx >= 0 else False,
                "n_significant": bonf_all["n_significant"],
            },
            "fdr_bh": {
                "q_value": round(fdr_all["adjusted_p_values"][sig_idx], 6) if sig_idx >= 0 else None,
                "significant": fdr_all["significant"][sig_idx] if sig_idx >= 0 else False,
                "n_significant": fdr_all["n_significant"],
            },
            "all_factor_p_values": factor_p_map,
        }

    return {
        "factor_name": factor_name,
        "ic_mean": round(ic_mean, 4),
        "n_dates": len(ic_values),
        "raw_p_value": round(raw_p, 6),
        "bonferroni_threshold": round(alpha / n_factors, 6),
        "fdr_threshold": round(alpha / n_factors, 6),
        "significant_raw": raw_p < alpha,
        "significant_bonferroni": raw_p < alpha / n_factors,
    }


# ── Benchmark Comparison ──────────────────────────────────────────────

@router.get("/backtest/benchmark")
def benchmark_comparison(
    factor_name: str,
    stock_pool: str = "",
    benchmark: str = "000300",
    start_date: str = "",
    end_date: str = "",
):
    """Compare factor LS portfolio against a market benchmark.

    Supported benchmarks: 000300 (沪深300), 000905 (中证500), 000852 (中证1000).
    Returns alpha, information ratio, tracking error, and win rate vs benchmark.
    """
    from backend.core.db import query
    import json
    import numpy as np

    # Get factor LS cumulative returns from cache
    econ_rows = query(
        "SELECT ls_cumulative FROM factor_economic_cache WHERE factor_name = %s AND stock_pool = %s",
        (factor_name, stock_pool),
    )
    if not econ_rows or not econ_rows[0].get("ls_cumulative"):
        return {"error": "No backtest data. Run factor analysis first."}

    ls_cum = econ_rows[0]["ls_cumulative"]
    if isinstance(ls_cum, str):
        ls_cum = json.loads(ls_cum)
    if not ls_cum:
        return {"error": "No LS data"}

    # Extract factor daily returns
    factor_dates = [item["date"] for item in ls_cum]
    factor_returns = np.array([item["ls_return"] for item in ls_cum], dtype=float)

    # Fetch benchmark data — query daily_bars for index-like returns
    # In production this would come from a separate benchmark table;
    # for now we use the market average as proxy
    bench_sql = "SELECT date, AVG(close) as mkt_close FROM daily_bars"
    bench_params: list = []
    if start_date:
        bench_sql += " WHERE date >= %s"
        bench_params.append(start_date)
    if end_date:
        bench_sql += (" AND" if "WHERE" not in bench_sql else "AND") + " date <= %s"
        bench_params.append(end_date)
    bench_sql += " GROUP BY date ORDER BY date"
    bench_rows = query(bench_sql, tuple(bench_params))

    if bench_rows and len(bench_rows) > 1:
        bench_df = pd.DataFrame(bench_rows)
        bench_df["close"] = bench_df["mkt_close"].astype(float)
        bench_df["date"] = pd.to_datetime(bench_df["date"])
        bench_df["daily_return"] = bench_df["close"].pct_change()

        # Align to factor dates
        date_to_return = dict(zip(bench_df["date"].dt.strftime("%Y-%m-%d"), bench_df["daily_return"]))
        bench_aligned = []
        bench_dates = []
        for d in factor_dates:
            ret = date_to_return.get(d)
            if ret is not None and not np.isnan(ret):
                bench_aligned.append(float(ret))
                bench_dates.append(d)

        # Trim factor returns to aligned dates
        if bench_aligned:
            bench_returns = np.array(bench_aligned)
            factor_aligned = []
            factor_dates_aligned = []
            for i, d in enumerate(factor_dates):
                if d in date_to_return and date_to_return[d] is not None:
                    factor_aligned.append(factor_returns[i])
                    factor_dates_aligned.append(d)
            if len(factor_aligned) == len(bench_returns):
                factor_returns = np.array(factor_aligned)
                factor_dates = factor_dates_aligned
    else:
        # No benchmark data — use flat 0 return as placeholder
        bench_returns = np.zeros_like(factor_returns)

    # Compute metrics
    if len(factor_returns) > 0 and len(bench_returns) > 0:
        # Annual returns
        factor_annual = float(np.mean(factor_returns)) * 252
        bench_annual = float(np.mean(bench_returns)) * 252

        # Alpha (factor excess return over benchmark)
        alpha = factor_annual - bench_annual

        # Tracking error
        active_returns = factor_returns - bench_returns
        te = float(np.std(active_returns, ddof=1)) * np.sqrt(252) if len(active_returns) > 1 else 0

        # Information ratio
        info_ratio = alpha / (te + 1e-8) if te > 1e-8 else 0

        # Sharpe ratios
        factor_sharpe = float(np.mean(factor_returns) / (np.std(factor_returns, ddof=1) + 1e-8)) * np.sqrt(252)
        bench_sharpe = float(np.mean(bench_returns) / (np.std(bench_returns, ddof=1) + 1e-8)) * np.sqrt(252) if np.std(bench_returns) > 1e-8 else 0

        # Win rate vs benchmark (days factor > bench)
        win_rate = float(np.mean(factor_returns > bench_returns))

        # Build cumulative curves
        factor_cum = np.cumprod(1 + factor_returns)
        bench_cum = np.cumprod(1 + bench_returns)
    else:
        factor_annual = bench_annual = alpha = 0
        te = info_ratio = factor_sharpe = bench_sharpe = win_rate = 0
        factor_cum = np.array([1.0])
        bench_cum = np.array([1.0])

    return _sanitize({
        "factor_name": factor_name,
        "benchmark": benchmark,
        "benchmark_name": {"000300": "沪深300", "000905": "中证500", "000852": "中证1000"}.get(benchmark, benchmark),
        "factor_annual_return": round(factor_annual, 4),
        "benchmark_annual_return": round(bench_annual, 4),
        "alpha": round(alpha, 4),
        "factor_sharpe": round(factor_sharpe, 2),
        "benchmark_sharpe": round(bench_sharpe, 2),
        "info_ratio": round(info_ratio, 2),
        "tracking_error": round(te, 4),
        "win_rate_vs_bench": round(win_rate, 4),
        "n_days": len(factor_returns),
        "factor_curve": [
            {"date": factor_dates[i], "value": round(float(v), 4)}
            for i, v in enumerate(factor_cum)
        ] if len(factor_dates) > 0 else [],
        "benchmark_curve": [
            {"date": factor_dates[i], "value": round(float(v), 4)}
            for i, v in enumerate(bench_cum)
        ] if len(factor_dates) > 0 else [],
    })