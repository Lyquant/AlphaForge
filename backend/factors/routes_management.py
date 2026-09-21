"""Factor management routes — filter presets, favorites, workflow stage, change log, custom factors."""

import json
import logging
import uuid
from datetime import datetime

from fastapi import APIRouter, HTTPException

logger = logging.getLogger(__name__)
router = APIRouter()


# ── Migrations ─────────────────────────────────────────────────────────

def _run_migrations():
    """Create tables used by management routes if they don't exist."""
    from backend.core.db import query, transaction

    for name, sql in [
        ("factor_filter_presets", """
            CREATE TABLE IF NOT EXISTS factor_filter_presets (
                id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '',
                filters JSONB NOT NULL DEFAULT '{}', created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )"""),
        ("factor_favorites", """
            CREATE TABLE IF NOT EXISTS factor_favorites (
                factor_name TEXT NOT NULL, user_id TEXT NOT NULL DEFAULT 'default',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (factor_name, user_id)
            )"""),
    ]:
        try:
            query(f"SELECT 1 FROM {name} LIMIT 1")
        except Exception:
            try:
                with transaction() as conn:
                    cur = conn.cursor()
                    cur.execute(sql)
                    conn.commit()
                    cur.close()
            except Exception as e:
                logging.getLogger(__name__).warning(f"Migration failed for {name}: {e}")


_run_migrations()


# ── Research Notes ─────────────────────────────────────────────────

# ── Factor Combinations ─────────────────────────────────────────────

# ── Filter Presets ──────────────────────────────────────────────────

@router.post("/filter-presets")
def create_filter_preset(name: str, filters: dict):
    from backend.core.db import execute
    pid = str(uuid.uuid4())[:8]
    execute("INSERT INTO factor_filter_presets (id, name, filters) VALUES (%s, %s, %s)", (pid, name, json.dumps(filters)))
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


# ── Factor Status & Workflow ────────────────────────────────────────

@router.patch("/workflow-stage/{factor_name}")
def update_factor_workflow_stage(factor_name: str, stage: str):
    """Update factor workflow stage for kanban dashboard."""
    from backend.core.db import execute, query

    valid_stages = ("discovery", "evaluation", "backtest", "deployed", "monitoring")
    if stage not in valid_stages:
        raise HTTPException(status_code=400, detail=f"stage must be one of {valid_stages}")

    # Get old value for change log
    old = query("SELECT workflow_stage FROM factor_registry WHERE factor_name = %s", (factor_name,))
    old_stage = old[0]["workflow_stage"] if old else None

    try:
        execute("ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS workflow_stage TEXT DEFAULT 'discovery'")
    except Exception:
        pass
    execute("UPDATE factor_registry SET workflow_stage = %s, updated_at = NOW() WHERE factor_name = %s", (stage, factor_name))

    # Log change
    try:
        execute(
            "INSERT INTO factor_change_log (factor_name, change_type, old_value, new_value) "
            "VALUES (%s, 'workflow_stage', %s, %s)",
            (factor_name, f'{{"stage": "{old_stage}"}}', f'{{"stage": "{stage}"}}'),
        )
    except Exception:
        pass

    return {"factor_name": factor_name, "workflow_stage": stage}


@router.get("/{factor_name}/change-log")
def get_factor_change_log(factor_name: str, limit: int = 50):
    """Get change history for a factor."""
    from backend.core.db import query

    rows = query(
        "SELECT id, factor_name, change_type, old_value, new_value, changed_by, created_at "
        "FROM factor_change_log WHERE factor_name = %s "
        "ORDER BY created_at DESC LIMIT %s",
        (factor_name, limit),
    )
    changes = []
    for r in (rows or []):
        changes.append({
            "id": r["id"],
            "change_type": r["change_type"],
            "old_value": r["old_value"] if isinstance(r["old_value"], dict) else {},
            "new_value": r["new_value"] if isinstance(r["new_value"], dict) else {},
            "changed_by": r.get("changed_by", "system"),
            "created_at": str(r["created_at"]) if r.get("created_at") else None,
        })
    return {"factor_name": factor_name, "changes": changes, "total": len(changes)}


# ── Factor Favorites ────────────────────────────────────────────────

@router.post("/favorites/{factor_name}")
def add_favorite(factor_name: str, user_id: str = "default"):
    from backend.core.db import execute
    try:
        execute("INSERT INTO factor_favorites (factor_name, user_id) VALUES (%s, %s)", (factor_name, user_id))
    except Exception:
        pass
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


# ── Factor Pools ────────────────────────────────────────────────────

# ── Factor Strategies ───────────────────────────────────────────────

# ── Custom Factor Expression ────────────────────────────────────────

from pydantic import BaseModel


class CustomFactorRequest(BaseModel):
    expression: str
    factor_name: str
    symbols: list[str] = []
    start_date: str = ""
    end_date: str = ""


@router.post("/custom/evaluate")
def evaluate_custom_factor(req: CustomFactorRequest):
    """Evaluate a custom factor expression and preview results."""
    from backend.factors.custom import compute_custom_factor
    from backend.core.db import query
    if not req.symbols:
        rows = query("SELECT DISTINCT symbol FROM daily_bars ORDER BY symbol LIMIT 50")
        req.symbols = [r["symbol"] for r in rows] if rows else []
    result_df = compute_custom_factor(
        expression=req.expression, symbols=req.symbols,
        start_date=req.start_date, end_date=req.end_date, factor_name=req.factor_name,
    )
    if result_df.empty:
        return {"status": "empty", "rows": [], "factor_name": req.factor_name}
    return {
        "status": "ok", "factor_name": req.factor_name,
        "row_count": len(result_df),
        "symbol_count": int(result_df["instrument"].nunique()),
        "date_count": int(result_df["date"].nunique()),
        "preview": result_df.head(20).to_dict(orient="records"),
    }


@router.post("/custom/save")
def save_custom_factor(req: CustomFactorRequest):
    """Save a custom factor expression to the factor library."""
    from backend.factors.custom import compute_custom_factor
    from backend.core.db import query, execute, _connection
    from psycopg2.extras import execute_values
    from backend.factors.services import _infer_category, _describe_factor
    if not req.symbols:
        rows = query("SELECT DISTINCT symbol FROM daily_bars ORDER BY symbol")
        req.symbols = [r["symbol"] for r in rows] if rows else []
    result_df = compute_custom_factor(
        expression=req.expression, symbols=req.symbols,
        start_date=req.start_date, end_date=req.end_date, factor_name=req.factor_name,
    )
    if result_df.empty:
        raise HTTPException(status_code=400, detail="Expression produced no factor values")
    factor_id = f"FAC-custom-{uuid.uuid4().hex[:6].upper()}"
    execute(
        "INSERT INTO factor_registry (factor_id, factor_name, category, description, source, factor_type) "
        "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (factor_name) DO UPDATE SET "
        "category=EXCLUDED.category, description=EXCLUDED.description",
        (factor_id, req.factor_name, _infer_category(req.factor_name),
         f"Custom: {req.expression[:100]}", "custom_expression", "time_series"),
    )
    values = result_df[["instrument", "date", "factor_name", "factor_value"]].values.tolist()
    with _connection() as conn:
        cur = conn.cursor()
        execute_values(
            cur,
            "INSERT INTO factor_values (instrument, date, factor_name, factor_value) "
            "VALUES %s ON CONFLICT (instrument, date, factor_name) DO UPDATE SET factor_value=EXCLUDED.factor_value",
            values, page_size=10000,
        )
        conn.commit()
        cur.close()
    return {"status": "saved", "factor_id": factor_id, "factor_name": req.factor_name, "row_count": len(result_df)}


# (factor delete moved to routes_core.py)
