"""Factor management routes — combinations, presets, pools, strategies, notes, favorites, status."""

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
        ("factor_combinations", """
            CREATE TABLE IF NOT EXISTS factor_combinations (
                id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '',
                factors JSONB NOT NULL DEFAULT '[]', method TEXT NOT NULL DEFAULT 'equal_weight',
                top_n INTEGER DEFAULT 30, stock_pool TEXT DEFAULT '',
                metrics JSONB NOT NULL DEFAULT '{}', created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )"""),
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
        ("factor_pools", """
            CREATE TABLE IF NOT EXISTS factor_pools (
                id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '', factor_names JSONB NOT NULL DEFAULT '[]',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )"""),
        ("factor_strategies", """
            CREATE TABLE IF NOT EXISTS factor_strategies (
                id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', code TEXT NOT NULL DEFAULT '',
                config JSONB NOT NULL DEFAULT '{}', backtest_metrics JSONB NOT NULL DEFAULT '{}',
                source_session_id TEXT DEFAULT '', created_by TEXT DEFAULT '',
                status TEXT DEFAULT 'draft', created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )"""),
        ("factor_research_notes", """
            CREATE TABLE IF NOT EXISTS factor_research_notes (
                note_id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '',
                factors JSONB NOT NULL DEFAULT '[]', notes TEXT DEFAULT '',
                tags JSONB NOT NULL DEFAULT '[]', method TEXT DEFAULT '',
                top_n INTEGER, stock_pool TEXT DEFAULT '',
                sharpe FLOAT, annual_return FLOAT, max_drawdown FLOAT, win_rate FLOAT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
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

@router.post("/notes")
def create_research_note(
    factors: list[str], notes: str = "", tags: list[str] = None,
    title: str = "", sharpe: float = None, annual_return: float = None,
    max_drawdown: float = None, win_rate: float = None,
    method: str = "", top_n: int = None, stock_pool: str = "",
):
    """Create a research note."""
    from backend.core.db import execute_returning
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
    rows = query("SELECT * FROM factor_research_notes ORDER BY created_at DESC LIMIT %s", (limit,))
    notes = []
    for r in (rows or []):
        note = {
            "id": r["note_id"], "title": r["title"],
            "factors": json.loads(r["factors"]) if isinstance(r["factors"], str) else r["factors"],
            "notes": r["notes"],
            "tags": json.loads(r["tags"]) if isinstance(r["tags"], str) else r["tags"],
            "method": r.get("method"), "top_n": r.get("top_n"), "stock_pool": r.get("stock_pool"),
            "sharpe": float(r["sharpe"]) if r.get("sharpe") else None,
            "annual_return": float(r["annual_return"]) if r.get("annual_return") else None,
            "max_drawdown": float(r["max_drawdown"]) if r.get("max_drawdown") else None,
            "win_rate": float(r["win_rate"]) if r.get("win_rate") else None,
            "created_at": str(r["created_at"]) if r["created_at"] else None,
        }
        if tag and tag not in note["tags"]:
            continue
        if search:
            sl = search.lower()
            if not (sl in note["title"].lower() or sl in note["notes"].lower()
                    or any(sl in f.lower() for f in note["factors"])):
                continue
        notes.append(note)
    return {"notes": notes, "total": len(notes)}


@router.put("/notes/{note_id}")
def update_research_note(note_id: str, title: str = None, notes: str = None, tags: list[str] = None):
    """Update a research note."""
    from backend.core.db import execute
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
            "id": r["id"], "name": r["name"],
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
        "id": row["id"], "name": row["name"],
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


# ── Factor Strategies ───────────────────────────────────────────────

@router.post("/strategies")
def create_factor_strategy(
    name: str, factors: str = "[]", method: str = "equal_weight",
    top_n: int = 3, stock_pool: str = "", initial_capital: float = 1_000_000.0,
    code: str = "", backtest_metrics: str = "{}", source_session_id: str = "",
):
    """Create a factor portfolio strategy in PostgreSQL."""
    from backend.core.db import execute_returning
    from backend.strategies.factor_strategy_generator import generate_strategy_code, save_strategy

    if not code:
        factors_list = json.loads(factors) if isinstance(factors, str) else factors
        strategy_id, code = generate_strategy_code(
            name=name, factors=factors_list, method=method,
            top_n=top_n, stock_pool=stock_pool, initial_capital=initial_capital,
        )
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
            "id": r["id"], "name": r.get("name", ""),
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
            "code": row.get("code", ""), "config": config, "backtest_metrics": metrics,
            "source_session_id": row.get("source_session_id", ""),
            "status": row.get("status", "draft"),
            "created_at": str(row["created_at"]) if row.get("created_at") else None,
        }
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
        if code:
            from backend.strategies.factor_strategy_generator import save_strategy
            save_strategy(strategy_id, code, {})
        return {"id": strategy_id, "status": "updated"}
    except Exception:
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
