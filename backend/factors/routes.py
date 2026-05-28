"""Factor mining and testing API endpoints."""

import logging
import uuid
from datetime import datetime
from typing import Optional

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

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
                cur.execute("SELECT factor_name, category, description, status, source, computed_at FROM factor_metrics")
                for i, r in enumerate(cur.fetchall(), 1):
                    fid = f"FAC-{i:06d}"
                    cur.execute(
                        "INSERT INTO factor_registry (factor_id, factor_name, category, description, status, source, created_at) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                        (fid, r["factor_name"], r.get("category") or _infer_category(r["factor_name"]),
                         r.get("description") or _describe_factor(r["factor_name"]),
                         r.get("status") or "active", r.get("source") or "manual", r.get("computed_at"))
                    )
            conn.commit()
            cur.close()
    except Exception as e:
        logger.warning(f"factor_registry migration failed: {e}")

# ── Models ──────────────────────────────────────────────────────────

class MiningJobCreate(BaseModel):
    name: str
    template: str  # technical, volume, price, fundamental, time_series, cross_sectional
    symbols: list[str] = []
    start_date: str = ""
    end_date: str = ""
    params: dict = {}


class TestJobCreate(BaseModel):
    factors: list[str]
    stock_pool: str = ""
    start_date: str = ""
    end_date: str = ""
    benchmark: str = "000300"


class LibraryCreate(BaseModel):
    name: str
    description: str = ""
    stock_pool: str = ""
    factor_pool: str = ""


class LibraryUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    stock_pool: str | None = None
    factor_pool: str | None = None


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
        return {"factors": [], "total": 0, "note": "No factors registered yet. Use POST /api/factor/ to add one, or run compute-metrics."}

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



# ── In-memory state ──
_compute_metrics_state: dict = {"status": "idle", "progress": 0, "total": 0, "computed": 0, "error": None, "last_computed_at": None}

# Per-pool compute state: keyed by pool name
_compute_pool_state: dict[str, dict] = {}


@router.post("/compute-metrics/pool")
def compute_factor_metrics_pool(stock_pool: str = ""):
    """Compute IC metrics for all factors, filtered by stock pool."""
    state_key = stock_pool or "__all__"
    state = _compute_pool_state.setdefault(state_key, {"status": "idle", "progress": 0, "total": 0, "computed": 0, "error": None, "last_computed_at": None, "pool": stock_pool})

    if state["status"] == "running":
        return {"status": "already_running", "progress": state["progress"], "pool": stock_pool}

    state.update(status="running", progress=0, computed=0, total=0, error=None)

    import threading
    def _run():
        from backend.core.db import query, execute
        from backend.factors.evaluator import FactorEvaluator
        from backend.factors.pipeline import FactorPipeline
        import json
        import pandas as pd

        # Resolve stock pool — limit to 200 symbols for tractable computation
        pool_symbols: list[str] = []
        if stock_pool:
            pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
            if pool_rows:
                all_syms = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []
                pool_symbols = all_syms[:200] if len(all_syms) > 200 else all_syms

        try:
            state["progress"] = 5
            # Only compute new factors if DB has insufficient data
            existing = query("SELECT COUNT(*) as cnt FROM factor_values LIMIT 1")
            has_data = existing and existing[0]["cnt"] > 0 if existing else False
            if not has_data:
                pipeline = FactorPipeline()
                try:
                    pipeline.compute_universe_factors(save=True)
                except Exception as e:
                    logger.warning(f"compute_universe_factors failed: {e}")
            state["progress"] = 30

            # Load factor values, filtered by pool
            factor_sql = "SELECT instrument, date, factor_name, factor_value FROM factor_values"
            factor_params: list = []
            if pool_symbols:
                factor_sql += " WHERE instrument = ANY(%s)"
                factor_params.append(pool_symbols)
            all_rows = query(factor_sql, tuple(factor_params))
            if not all_rows:
                state.update(status="completed", progress=100)
                return

            all_df = pd.DataFrame(all_rows)
            all_names = sorted(all_df["factor_name"].unique().tolist())
            state["total"] = len(all_names)

            # Load bar data, filtered by pool
            bar_sql = "SELECT symbol, date, close FROM daily_bars"
            bar_params: list = []
            if pool_symbols:
                bar_sql += " WHERE symbol = ANY(%s)"
                bar_params.append(pool_symbols)
            bar_sql += " ORDER BY symbol, date"
            bar_rows = query(bar_sql, tuple(bar_params))
            bar_df = pd.DataFrame(bar_rows) if bar_rows else pd.DataFrame()
            fwd = pd.Series(dtype=float)
            if not bar_df.empty:
                bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
                bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
                fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

            pivot = all_df.pivot_table(
                index=["date", "instrument"], columns="factor_name", values="factor_value"
            )

            evaluator = FactorEvaluator()
            import warnings
            warnings.filterwarnings("ignore", category=UserWarning, module="pandas")

            ic_ts_dict = evaluator.compute_ic(pivot, fwd.to_frame())

            state["progress"] = 60
            for i, fname in enumerate(all_names):
                coverage = int(len(all_df[all_df["factor_name"] == fname]))
                symbols = int(all_df.loc[all_df["factor_name"] == fname, "instrument"].nunique())
                dates = int(all_df.loc[all_df["factor_name"] == fname, "date"].nunique())
                ic_mean = ic_std = ic_ir = ic_positive = t_stat = 0.0

                if fname in ic_ts_dict and len(ic_ts_dict[fname]) > 0:
                    ic = ic_ts_dict[fname].dropna()
                    if len(ic) > 0:
                        ic_mean = float(ic.mean())
                        ic_std = float(ic.std())
                        ic_ir = ic_mean / (ic_std + 1e-8) if ic_std > 0 else 0.0
                        ic_positive = float((ic > 0).mean())
                        t_stat = ic_mean / (ic_std / (len(ic) ** 0.5) + 1e-8)

                category = _infer_category(fname)
                desc = _describe_factor(fname)
                factor_id = f"FAC-{i+1:06d}"
                execute(
                    "INSERT INTO factor_registry (factor_id, factor_name, category, description, source) "
                    "VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                    (factor_id, fname, category, desc, 'pipeline'),
                )
                execute(
                    "INSERT INTO factor_metrics (factor_id, factor_name, ic_mean, ic_std, ic_ir, ic_positive_ratio, "
                    "t_stat, status, symbol_count, date_count, category, description, source, computed_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, 'active', %s, %s, %s, %s, 'pipeline', NOW()) "
                    "ON CONFLICT (factor_name) DO UPDATE SET "
                    "factor_id=EXCLUDED.factor_id, "
                    "ic_mean=EXCLUDED.ic_mean, ic_std=EXCLUDED.ic_std, ic_ir=EXCLUDED.ic_ir, "
                    "ic_positive_ratio=EXCLUDED.ic_positive_ratio, t_stat=EXCLUDED.t_stat, "
                    "symbol_count=EXCLUDED.symbol_count, date_count=EXCLUDED.date_count, computed_at=NOW()",
                    (factor_id, fname, ic_mean, ic_std, ic_ir, ic_positive, t_stat, symbols, dates, category, desc),
                )

                # Also write IC timeseries and basic stats to analysis cache
                if fname in ic_ts_dict and len(ic_ts_dict[fname]) > 0:
                    ic = ic_ts_dict[fname].dropna()
                    if len(ic) > 0:
                        _write_ic_cache(fname, stock_pool, {
                            "symbol_count": symbols,
                            "date_count": dates,
                            "ic_stats": {
                                "ic_mean": round(ic_mean, 4), "ic_ir": round(ic_ir, 2),
                                "ic_std": round(ic_std, 4), "ic_positive_ratio": round(ic_positive, 4),
                                "ic_abs_mean": round(abs(ic_mean), 4), "t_stat": round(t_stat, 2),
                                "monotonicity": 0, "quality_score": 0,
                                "ic_min": round(float(ic.min()), 4), "ic_max": round(float(ic.max()), 4),
                            },
                            "ic_series": [{"date": str(d), "ic": round(float(v), 4)} for d, v in ic.items()],
                            "ic_histogram": [],
                            "decay": [],
                            "period_stats": [],
                            "n_groups": 10,
                            "group_summary": [],
                            "ls_cumulative": [],
                            "signal_stability": {},
                        })

                prog = 60 + int((i + 1) / len(all_names) * 40)
                state.update(progress=prog, computed=i + 1)

            state.update(status="completed", progress=100, last_computed_at=datetime.now().isoformat())

        except Exception as e:
            state.update(status="failed", error=str(e))
            logger.exception("Compute metrics pool failed")

    threading.Thread(target=_run, daemon=True).start()
    return {"status": "started", "pool": stock_pool}


@router.get("/compute-metrics/pool/progress")
def compute_metrics_pool_progress(stock_pool: str = ""):
    state_key = stock_pool or "__all__"
    return dict(_compute_pool_state.get(state_key, {"status": "idle", "progress": 0}))


@router.post("/compute-metrics")
def compute_factor_metrics():
    """Compute IC metrics for all factors — async with progress."""
    if _compute_metrics_state["status"] == "running":
        return {"status": "already_running", "progress": _compute_metrics_state["progress"]}

    _compute_metrics_state.update(status="running", progress=0, computed=0, total=0, error=None)

    import threading
    def _run():
        from backend.core.db import query, execute
        from backend.factors.evaluator import FactorEvaluator
        from backend.factors.pipeline import FactorPipeline
        import pandas as pd

        try:
            _compute_metrics_state["progress"] = 5

            # Only compute new factors if DB has insufficient data
            existing = query("SELECT COUNT(*) as cnt FROM factor_values LIMIT 1")
            has_data = existing and existing[0]["cnt"] > 0 if existing else False
            if not has_data:
                pipeline = FactorPipeline()
                try:
                    pipeline.compute_universe_factors(save=True)
                except Exception as e:
                    logger.warning(f"compute_universe_factors failed: {e}")
            _compute_metrics_state["progress"] = 30

            # Limit instruments to 200 for tractable computation
            inst_rows = query("SELECT DISTINCT instrument FROM factor_values ORDER BY instrument LIMIT 200")
            inst_limit = [r["instrument"] for r in inst_rows] if inst_rows else []
            if inst_limit:
                all_rows = query(
                    "SELECT instrument, date, factor_name, factor_value FROM factor_values WHERE instrument = ANY(%s)",
                    (inst_limit,),
                )
            else:
                all_rows = query(
                    "SELECT instrument, date, factor_name, factor_value FROM factor_values"
                )
            if not all_rows:
                _compute_metrics_state.update(status="completed", progress=100)
                return

            all_df = pd.DataFrame(all_rows)
            all_names = sorted(all_df["factor_name"].unique().tolist())
            _compute_metrics_state["total"] = len(all_names)

            bar_rows = query("SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s) ORDER BY symbol, date", (inst_limit,)) if inst_limit else query("SELECT symbol, date, close FROM daily_bars ORDER BY symbol, date")
            bar_df = pd.DataFrame(bar_rows) if bar_rows else pd.DataFrame()
            fwd = pd.Series(dtype=float)
            if not bar_df.empty:
                bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
                bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
                fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

            pivot = all_df.pivot_table(
                index=["date", "instrument"], columns="factor_name", values="factor_value"
            )

            evaluator = FactorEvaluator()
            import warnings
            warnings.filterwarnings("ignore", category=UserWarning, module="pandas")

            ic_ts_dict = evaluator.compute_ic(pivot, fwd.to_frame())

            _compute_metrics_state["progress"] = 60
            for i, fname in enumerate(all_names):
                coverage = int(len(all_df[all_df["factor_name"] == fname]))
                symbols = int(all_df.loc[all_df["factor_name"] == fname, "instrument"].nunique())
                dates = int(all_df.loc[all_df["factor_name"] == fname, "date"].nunique())
                ic_mean = ic_std = ic_ir = ic_positive = t_stat = 0.0

                if fname in ic_ts_dict and len(ic_ts_dict[fname]) > 0:
                    ic = ic_ts_dict[fname].dropna()
                    if len(ic) > 0:
                        ic_mean = float(ic.mean())
                        ic_std = float(ic.std())
                        ic_ir = ic_mean / (ic_std + 1e-8) if ic_std > 0 else 0.0
                        ic_positive = float((ic > 0).mean())
                        t_stat = ic_mean / (ic_std / (len(ic) ** 0.5) + 1e-8)

                category = _infer_category(fname)
                desc = _describe_factor(fname)
                factor_id = f"FAC-{i+1:06d}"
                execute(
                    "INSERT INTO factor_registry (factor_id, factor_name, category, description, source) "
                    "VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                    (factor_id, fname, category, desc, 'pipeline'),
                )
                execute(
                    "INSERT INTO factor_metrics (factor_id, factor_name, ic_mean, ic_std, ic_ir, ic_positive_ratio, "
                    "t_stat, status, symbol_count, date_count, category, description, source, computed_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, 'active', %s, %s, %s, %s, 'pipeline', NOW()) "
                    "ON CONFLICT (factor_name) DO UPDATE SET "
                    "factor_id=EXCLUDED.factor_id, "
                    "ic_mean=EXCLUDED.ic_mean, ic_std=EXCLUDED.ic_std, ic_ir=EXCLUDED.ic_ir, "
                    "ic_positive_ratio=EXCLUDED.ic_positive_ratio, t_stat=EXCLUDED.t_stat, "
                    "symbol_count=EXCLUDED.symbol_count, date_count=EXCLUDED.date_count, computed_at=NOW()",
                    (factor_id, fname, ic_mean, ic_std, ic_ir, ic_positive, t_stat, symbols, dates, category, desc),
                )

                # Also write IC timeseries and basic stats to analysis cache
                if fname in ic_ts_dict and len(ic_ts_dict[fname]) > 0:
                    ic = ic_ts_dict[fname].dropna()
                    if len(ic) > 0:
                        _write_ic_cache(fname, "", {
                            "symbol_count": symbols,
                            "date_count": dates,
                            "ic_stats": {
                                "ic_mean": round(ic_mean, 4), "ic_ir": round(ic_ir, 2),
                                "ic_std": round(ic_std, 4), "ic_positive_ratio": round(ic_positive, 4),
                                "ic_abs_mean": round(abs(ic_mean), 4), "t_stat": round(t_stat, 2),
                                "monotonicity": 0, "quality_score": 0,
                                "ic_min": round(float(ic.min()), 4), "ic_max": round(float(ic.max()), 4),
                            },
                            "ic_series": [{"date": str(d), "ic": round(float(v), 4)} for d, v in ic.items()],
                            "ic_histogram": [],
                            "decay": [],
                            "period_stats": [],
                            "n_groups": 10,
                            "group_summary": [],
                            "ls_cumulative": [],
                            "signal_stability": {},
                        })

                prog = 60 + int((i + 1) / len(all_names) * 40)
                _compute_metrics_state.update(progress=prog, computed=i + 1)

            _compute_metrics_state.update(status="completed", progress=100, last_computed_at=datetime.now().isoformat())

        except Exception as e:
            _compute_metrics_state.update(status="failed", error=str(e))
            logger.exception("Compute metrics failed")

    threading.Thread(target=_run, daemon=True).start()
    return {"status": "started"}


@router.get("/compute-metrics/progress")
def compute_metrics_progress():
    return dict(_compute_metrics_state)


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
    id_rows = query("SELECT factor_name, factor_id FROM factor_metrics")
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



# ── Factor Libraries CRUD + Compute ──────────────────────────────────

@router.get("/libraries")
def list_libraries():
    """List all factor libraries with compute stats."""
    import json
    from backend.core.db import query
    rows = query("SELECT id, name, description, stock_pool, factor_pool, created_at FROM factor_libraries ORDER BY created_at")
    results = []
    for r in (rows or []):
        ic_rows = query(
            "SELECT MAX(computed_at) as last_computed, COUNT(*) as factor_count, "
            "MAX(symbol_count) as stock_count "
            "FROM factor_library_ic WHERE library_id = %s",
            (r["id"],),
        )
        last_computed = str(ic_rows[0]["last_computed"]) if ic_rows and ic_rows[0]["last_computed"] else None
        factor_count = int(ic_rows[0]["factor_count"]) if ic_rows else 0
        stock_count = int(ic_rows[0]["stock_count"]) if ic_rows and ic_rows[0]["stock_count"] else 0

        # Resolve stock pool → symbol count (always prefer pool size when set)
        pool_name = r["stock_pool"] or ""
        if pool_name:
            pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (pool_name, pool_name))
            if pool_rows:
                syms = pool_rows[0]["symbols"]
                if isinstance(syms, str):
                    syms = json.loads(syms)
                stock_count = len(syms) if isinstance(syms, list) else 0
        if stock_count == 0:
            stock_count = int(ic_rows[0]["stock_count"]) if ic_rows and ic_rows[0]["stock_count"] else 0
        results.append({
            "id": r["id"], "name": r["name"],
            "description": r["description"] or "",
            "stock_pool": pool_name,
            "factor_pool": r["factor_pool"] or "",
            "created_at": str(r["created_at"]) if r["created_at"] else None,
            "computed_at": last_computed,
            "factor_count": factor_count,
            "stock_count": stock_count,
        })
    return {"libraries": results}


@router.post("/libraries")
def create_library(req: LibraryCreate):
    """Create a new factor library."""
    from backend.core.db import execute
    lib_id = f"lib-{uuid.uuid4().hex[:6]}"
    execute(
        "INSERT INTO factor_libraries (id, name, description, stock_pool, factor_pool) VALUES (%s, %s, %s, %s, %s)",
        (lib_id, req.name, req.description, req.stock_pool, req.factor_pool),
    )
    return {"id": lib_id, "name": req.name, "description": req.description, "stock_pool": req.stock_pool, "factor_pool": req.factor_pool}


@router.put("/libraries/{lib_id}")
def update_library(lib_id: str, req: LibraryUpdate):
    """Update a factor library."""
    import json
    from backend.core.db import query, execute
    existing = query("SELECT name, description, stock_pool, factor_pool FROM factor_libraries WHERE id = %s", (lib_id,))
    if not existing:
        raise HTTPException(status_code=404, detail="Library not found")
    row = existing[0]
    name = req.name if req.name is not None else row["name"]
    desc_val = req.description if req.description is not None else row.get("description", "")
    stock = req.stock_pool if req.stock_pool is not None else row["stock_pool"]
    fpool = req.factor_pool if req.factor_pool is not None else row["factor_pool"]
    execute(
        "UPDATE factor_libraries SET name=%s, description=%s, stock_pool=%s, factor_pool=%s WHERE id=%s",
        (name, desc_val, stock, fpool, lib_id),
    )
    return {"id": lib_id, "name": name, "description": desc_val, "stock_pool": stock, "factor_pool": fpool}


@router.delete("/libraries/{lib_id}")
def delete_library(lib_id: str):
    """Delete a factor library and its IC metrics."""
    from backend.core.db import execute
    execute("DELETE FROM factor_libraries WHERE id = %s", (lib_id,))
    execute("DELETE FROM factor_library_ic WHERE library_id = %s", (lib_id,))
    return {"deleted": lib_id}


# ── Per-library compute state ──
_lib_compute_state: dict[str, dict] = {}


@router.post("/compute")
def compute_all_factors():
    """Compute all factors for all stocks — find/create system library and run."""
    from backend.core.db import query, execute

    # Find or create "System: All Stocks" library
    sys_libs = query("SELECT id FROM factor_libraries WHERE name = 'System: All Stocks' LIMIT 1")
    if sys_libs:
        lib_id = sys_libs[0]["id"]
    else:
        lib_id = f"lib-{uuid.uuid4().hex[:6]}"
        execute(
            "INSERT INTO factor_libraries (id, name, description, stock_pool, factor_pool) "
            "VALUES (%s, %s, %s, %s, %s)",
            (lib_id, "System: All Stocks", "Auto-created for full compute", "", ""),
        )
    return compute_library(lib_id)


@router.post("/libraries/{lib_id}/compute")
def compute_library(lib_id: str):
    """Compute IC metrics for a library (stock_pool × factor_pool)."""
    import json
    from backend.core.db import query

    libs = query("SELECT name, stock_pool, factor_pool FROM factor_libraries WHERE id = %s", (lib_id,))
    if not libs:
        raise HTTPException(status_code=404, detail="Library not found")

    lib = libs[0]
    lib_name = lib["name"]
    pool_name = lib["stock_pool"] or ""
    factor_pool_name = lib["factor_pool"] or ""

    # Resolve factor pool → factor names
    factor_filter: list[str] = []
    if factor_pool_name:
        fp_rows = query("SELECT factor_names FROM factor_pools WHERE id = %s OR name = %s", (factor_pool_name, factor_pool_name))
        if fp_rows:
            fn = fp_rows[0]["factor_names"]
            factor_filter = fn if isinstance(fn, list) else (json.loads(fn) if fn else [])

    state = _lib_compute_state.setdefault(lib_id, {"status": "idle", "progress": 0, "total": 0, "computed": 0, "error": None, "last_computed_at": None, "logs": []})

    if state["status"] == "running":
        return {"status": "already_running", "progress": state["progress"]}

    state.update(status="running", progress=0, computed=0, total=0, error=None, logs=[])

    # Resolve stock pool symbols BEFORE starting the thread
    pool_symbols: list[str] = []
    if pool_name:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (pool_name, pool_name))
        if pool_rows:
            pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

    import threading
    import time

    def _log(msg: str):
        """Append timestamped log entry and update status_msg."""
        from datetime import datetime as _dt
        ts = _dt.now().strftime("%H:%M:%S")
        state.setdefault("logs", []).append({"ts": ts, "msg": msg})
        state["status_msg"] = msg

    def _elapsed(start: float) -> str:
        elapsed = time.time() - start
        if elapsed < 60:
            return f"{elapsed:.1f}s"
        return f"{elapsed/60:.1f}m"

    def _run():
        start_time = time.time()
        from backend.core.db import execute as _exec
        from backend.factors.pipeline import FactorPipeline
        import pandas as pd

        try:
            _log(f"Starting compute... [{lib_name}]")
            state["progress"] = 5

            # Resolve stock pool details
            pool_detail = ""
            if pool_symbols:
                pool_detail = f"Stock pool '{pool_name}' has {len(pool_symbols)} stocks"
            else:
                _log("Using all stocks (no pool filter)")
            if pool_detail:
                _log(pool_detail)

            _log(f"Computing factors for {len(pool_symbols) if pool_symbols else 'all'} stocks...")
            phase_start = time.time()

            # Compute factors from daily_bars via pipeline
            import warnings
            warnings.filterwarnings("ignore", category=UserWarning, module="pandas")
            warnings.filterwarnings("ignore", category=RuntimeWarning)

            pipeline = FactorPipeline()
            pipeline_progress = {"last_pct": 0, "last_log_at": 0}

            def _pipeline_progress(computed, total, symbol):
                pct = int(computed / total * 25)  # 0-25% range for pipeline phase
                if pct > pipeline_progress["last_pct"]:
                    pipeline_progress["last_pct"] = pct
                    state["progress"] = 10 + pct
                    now = time.time()
                    if computed % 100 == 0 or pct % 5 == 0 or now - pipeline_progress["last_log_at"] > 5:
                        pipeline_progress["last_log_at"] = now
                        _log(f"  Factors computed: {computed}/{total} stocks ({pct}%)")

            # Factor-chunked computation: groups factors into batches, each batch
            # computes ALL stocks × N factors → saves to DB → releases memory.
            # factor_batch_size=None auto-detects based on available system memory.
            summary = pipeline.compute_universe_factors(
                symbols=pool_symbols if pool_symbols else None,
                save=True,
                progress_callback=_pipeline_progress,
                factor_batch_size=None,
            )
            if not summary or not summary.get("factor_names"):
                _log("No factor data computed, stopping early")
                return

            _log(f"Factor computation done ({_elapsed(phase_start)}): {len(summary['factor_names'])} factors × {summary['instrument_count']} instruments × {summary['date_count']} dates")

            state["progress"] = 30
            # Load bar data for forward returns — use symbols from summary
            actual_instruments = summary["symbols"]
            _log(f"Loading bar data for {len(actual_instruments)} instruments")
            bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s) ORDER BY symbol, date"
            bar_rows = query(bar_sql, (actual_instruments,))
            bar_df = pd.DataFrame(bar_rows) if bar_rows else pd.DataFrame()

            state["progress"] = 35
            phase_start = time.time()
            _log("Computing forward returns...")

            # Compute forward returns
            if not bar_df.empty:
                bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
                bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
                fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]
                _log(f"  Forward returns: {len(fwd):,} data points, date range {fwd.index.get_level_values(0).min()} ~ {fwd.index.get_level_values(0).max()}")
            else:
                _log("  Warning: No bar data available")

            state["progress"] = 40
            phase_start = time.time()
            _log("Computing IC metrics...")

            # Filter to factor_pool if specified
            all_names = sorted(summary["factor_names"])
            if factor_filter:
                all_names = [c for c in all_names if c in factor_filter]
                if not all_names:
                    _log("No matching factors in pool")
                    return

            state["total"] = len(all_names)

            # Incremental IC computation: load one factor at a time from DB,
            # compute IC, persist to factor_ic_timeseries, release memory.
            # Peak memory stays under ~1GB even for 5000 stocks.
            _log(f"Evaluating IC metrics for {len(all_names)} factors (incremental, one at a time)...")

            ic_progress = {"last_log_at": 0}

            def _ic_progress(computed, total, fname):
                prog = 50 + int(computed / total * 50)
                state.update(progress=prog, computed=computed)
                now = time.time()
                if computed % max(1, total // 20) == 0 or now - ic_progress["last_log_at"] > 5:
                    ic_progress["last_log_at"] = now

            ic_results = pipeline.compute_factor_ic_incremental(
                factor_names=all_names,
                symbols=actual_instruments,
                fwd=fwd,
                stock_pool=pool_name,
                progress_callback=_ic_progress,
            )

            phase_start = time.time()
            ic_summary = []  # Collect for top factors summary
            for i, fname in enumerate(all_names):
                result = ic_results.get(fname)
                if result is None:
                    continue

                ic_mean = result["ic_mean"]
                ic_std = result["ic_std"]
                ic_ir = result["ic_ir"]
                ic_positive = result["ic_positive_ratio"]
                n_ic_dates = result["n_ic_dates"]
                symbols = result["symbol_count"]
                dates = result["date_count"]
                ic_ts = result["ic_series"]

                ic_summary.append({"name": fname, "ic": ic_mean, "ir": ic_ir, "hit": ic_positive})

                # Generate sequential LIC-NNNNNN IDs
                existing_count = query("SELECT COUNT(*) as cnt FROM factor_library_ic")
                base_num = int(existing_count[0]["cnt"]) if existing_count else 0

                _exec(
                    "INSERT INTO factor_library_ic (id, library_id, factor_name, ic_mean, ic_std, ic_ir, ic_positive_ratio, symbol_count, date_count, computed_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW()) "
                    "ON CONFLICT (library_id, factor_name) DO UPDATE SET "
                    "id=EXCLUDED.id, "
                    "ic_mean=EXCLUDED.ic_mean, ic_std=EXCLUDED.ic_std, ic_ir=EXCLUDED.ic_ir, "
                    "ic_positive_ratio=EXCLUDED.ic_positive_ratio, "
                    "symbol_count=EXCLUDED.symbol_count, date_count=EXCLUDED.date_count, computed_at=NOW()",
                    (f"LIC-{base_num + i + 1:06d}", lib_id, fname, ic_mean, ic_std, ic_ir, ic_positive, symbols, dates),
                )

                # Write full analysis cache so analyze_factor serves from cache immediately
                try:
                    ic_series_list = [{"date": str(d), "ic": round(float(v), 4)} for d, v in ic_ts.dropna().items()]
                    ic_vals = ic_ts.dropna().values
                    ic_min = float(ic_vals.min()) if len(ic_vals) > 0 else 0.0
                    ic_max = float(ic_vals.max()) if len(ic_vals) > 0 else 0.0
                    ic_abs_mean = float(ic_vals.abs().mean()) if len(ic_vals) > 0 else 0.0
                    t_stat = ic_mean / (ic_std / np.sqrt(len(ic_ts)) + 1e-8) if ic_std > 0 else 0.0

                    # Simple histogram
                    hist_bins = np.linspace(-0.1, 0.1, 12)
                    hist_counts, hist_edges = np.histogram(ic_vals, bins=hist_bins)
                    ic_histogram = [
                        {"bin": f"{round(float(hist_edges[j]), 3)}", "count": int(hist_counts[j])}
                        for j in range(len(hist_counts)) if hist_counts[j] > 0
                    ]

                    # Period stats (lightweight — uses IC time series already in memory)
                    decay = []  # Deferred to analyze_factor on-demand
                    period_stats = []
                    for period, months in [("1M", 1), ("3M", 3), ("6M", 6), ("1Y", 12)]:
                        cutoff = pd.Timestamp.now() - pd.DateOffset(months=months)
                        ic_sub = ic_ts[ic_ts.index >= cutoff]
                        if len(ic_sub) >= 5:
                            pm = float(ic_sub.mean())
                            ps = float(ic_sub.std())
                            period_stats.append({"period": period, "ic": round(pm, 4), "ir": round(pm / (ps + 1e-8), 2), "rankIC": round(pm, 4)})

                    # Write IC cache (fast)
                    _write_ic_cache(fname, pool_name, {
                        "factor_name": fname,
                        "symbol_count": symbols,
                        "date_count": dates,
                        "ic_stats": {
                            "ic_mean": round(ic_mean, 4), "ic_ir": round(ic_ir, 2), "ic_std": round(ic_std, 4),
                            "ic_positive_ratio": round(ic_positive, 4), "ic_abs_mean": round(ic_abs_mean, 4),
                            "t_stat": round(t_stat, 2), "monotonicity": 0, "quality_score": 0,
                            "ic_min": round(ic_min, 4), "ic_max": round(ic_max, 4),
                        },
                        "ic_series": ic_series_list,
                        "ic_histogram": ic_histogram,
                        "decay": decay,
                        "period_stats": period_stats,
                    })

                    # Compute Economic Value — load factor from DB, compute group returns
                    try:
                        fac_rows = query(
                            "SELECT instrument, date, factor_value FROM factor_values "
                            "WHERE factor_name = %s AND instrument = ANY(%s)",
                            (fname, actual_instruments),
                        )
                        if fac_rows:
                            fac_df = pd.DataFrame(fac_rows)
                            fac_df["date"] = pd.to_datetime(fac_df["date"])
                            fac_pivot = fac_df.set_index(["date", "instrument"])[["factor_value"]].rename(columns={"factor_value": fname})
                            grp = _compute_group_returns(fac_pivot, fwd, fname)
                            del fac_df, fac_pivot
                        else:
                            grp = {"group_summary": [], "ls_cumulative": [], "nav": [], "n_groups": 5, "signal_stability": {}}

                        stats = {
                            "total_dates": dates,
                            "n_groups": grp.get("n_groups", 5),
                            "ls_annualized": float(grp.get("stats", {}).get("ls_annualized", 0)),
                            "ls_sharpe": float(grp.get("stats", {}).get("ls_sharpe", 0)),
                            "max_drawdown": float(grp.get("stats", {}).get("max_drawdown", 0)),
                            "mean_ls_return": float(grp.get("stats", {}).get("mean_ls_return", 0)),
                            "hit_rate": float(grp.get("stats", {}).get("hit_rate", 0)),
                        }
                        _write_economic_cache(fname, pool_name, {
                            "group_summary": grp.get("group_summary", []),
                            "ls_cumulative": grp.get("ls_cumulative", []),
                            "nav": grp.get("nav", []),
                            "signal_stability": grp.get("signal_stability", {}),
                            "n_groups": grp.get("n_groups", 5),
                            "stats": stats,
                        })
                    except Exception:
                        logger.warning(f"Failed to write economic cache for {fname}/{pool_name}")

                    # Compute peer correlation (top 10 peers by |IC|)
                    try:
                        peer_corr = _compute_peer_correlation(factor_name=fname, stock_pool=pool_name,
                                                               symbols=actual_instruments)
                        _write_peer_correlation(fname, pool_name, peer_corr)
                    except Exception:
                        logger.warning(f"Failed to write peer correlation for {fname}/{pool_name}")
                except Exception:
                    logger.warning(f"Failed to write analysis cache for {fname}/{pool_name}")

                state.update(progress=50 + int((i + 1) / len(all_names) * 50), computed=i + 1)
                state["status_msg"] = f"[{i+1}/{len(all_names)}] {fname}  IC={ic_mean:.4f}  IR={ic_ir:.2f}"

                # Log milestone factors (IC eval + cache write)
                if i == 0 or i == len(all_names) - 1 or (i + 1) % max(1, len(all_names) // 20) == 0:
                    _log(f"  [{i+1}/{len(all_names)}] {fname}  |IC|={abs(ic_mean):.4f}  IR={ic_ir:.2f}  Hit={ic_positive:.1%}  {symbols}x{dates}")

            total_elapsed = _elapsed(start_time)
            _log(f"IC eval + cache writing done ({_elapsed(phase_start)})")

            # Summary statistics
            pos_count = sum(1 for s in ic_summary if s["ic"] > 0)
            neg_count = sum(1 for s in ic_summary if s["ic"] < 0)
            avg_ic = sum(abs(s["ic"]) for s in ic_summary) / len(ic_summary) if ic_summary else 0
            avg_ir = sum(abs(s["ir"]) for s in ic_summary) / len(ic_summary) if ic_summary else 0
            top5 = sorted(ic_summary, key=lambda x: abs(x["ic"]), reverse=True)[:5]

            _log(f"-- IC Summary --")
            _log(f"  Total: {len(ic_summary)} | Positive: {pos_count} | Negative: {neg_count}")
            _log(f"  Avg |IC|: {avg_ic:.4f}  Avg |IR|: {avg_ir:.2f}")
            _log(f"  Top factors by |IC|:")
            for t in top5:
                _log(f"    {t['name']}: IC={t['ic']:.4f}  IR={t['ir']:.2f}")

            _log(f"Compute completed in {total_elapsed}: {state['computed']}/{state['total']} factors")
            state.update(status="completed", progress=100, last_computed_at=datetime.now().isoformat())

        except Exception as e:
            _log(f"Error: {e}")
            state.update(status="failed", error=str(e), last_computed_at=datetime.now().isoformat())
            logger.exception("Compute library failed")

    threading.Thread(target=_run, daemon=True).start()
    return {"status": "started", "library_id": lib_id}


@router.get("/libraries/{lib_id}/compute/progress")
def compute_library_progress(lib_id: str):
    return dict(_lib_compute_state.get(lib_id, {"status": "idle", "progress": 0, "status_msg": ""}))


@router.get("/compute/progress")
def list_compute_progress():
    """List all active compute jobs with library names."""
    from backend.core.db import query
    result = []
    for lib_id, state in _lib_compute_state.items():
        if state.get("status") in ("running", "failed"):
            lib_rows = query("SELECT name FROM factor_libraries WHERE id = %s", (lib_id,))
            lib_name = lib_rows[0]["name"] if lib_rows else lib_id
            result.append({
                "lib_id": lib_id,
                "lib_name": lib_name,
                "status": state["status"],
                "progress": state.get("progress", 0),
                "computed": state.get("computed", 0),
                "total": state.get("total", 0),
                "status_msg": state.get("status_msg", ""),
                "error": state.get("error"),
                "logs": state.get("logs", []),
            })
    return {"jobs": result}


@router.get("/libraries/{lib_id}/factors")
def list_library_factors(lib_id: str):
    """List factors for a library with per-library IC metrics."""
    import json
    from backend.core.db import query

    libs = query("SELECT name, stock_pool, factor_pool FROM factor_libraries WHERE id = %s", (lib_id,))
    if not libs:
        raise HTTPException(status_code=404, detail="Library not found")

    lib = libs[0]
    pool_name = lib["stock_pool"] or ""
    factor_pool_name = lib["factor_pool"] or ""

    # Resolve factor pool → factor names
    factor_filter: list[str] = []
    if factor_pool_name:
        fp_rows = query("SELECT factor_names FROM factor_pools WHERE id = %s OR name = %s", (factor_pool_name, factor_pool_name))
        if fp_rows:
            fn = fp_rows[0]["factor_names"]
            factor_filter = fn if isinstance(fn, list) else (json.loads(fn) if fn else [])

    # Get factor names
    factor_sql = "SELECT DISTINCT factor_name FROM factor_values"
    factor_params: list = []
    if factor_filter:
        factor_sql += " WHERE factor_name = ANY(%s)"
        factor_params.append(factor_filter)

    factor_names = [r["factor_name"] for r in query(factor_sql, tuple(factor_params))]

    # Get per-library IC metrics
    ic_rows = query(
        "SELECT id, factor_name, ic_mean, ic_std, ic_ir, ic_positive_ratio, symbol_count, date_count, computed_at "
        "FROM factor_library_ic WHERE library_id = %s",
        (lib_id,),
    )
    ic_map = {}
    for r in (ic_rows or []):
        ic_map[r["factor_name"]] = {
            "id": r.get("id") or f"LIC-{factor_name}",
            "ic_mean": round(float(r["ic_mean"]), 4),
            "ic_ir": round(float(r["ic_ir"]), 2),
            "ic_positive_ratio": round(float(r["ic_positive_ratio"]), 4),
            "symbol_count": int(r["symbol_count"]),
            "date_count": int(r["date_count"]),
            "computed_at": str(r["computed_at"]) if r["computed_at"] else None,
        }

    # Get factor_id mapping
    id_rows = query("SELECT factor_name, factor_id FROM factor_metrics")
    id_map = {r["factor_name"]: r["factor_id"] for r in id_rows if r.get("factor_id")}

    results = []
    for fname in sorted(factor_names):
        ic = ic_map.get(fname, {})
        results.append({
            "id": id_map.get(fname, f"FAC-{fname}"),
            "factor": fname,
            "category": _infer_category(fname),
            "description": _describe_factor(fname),
            "formula": _resolve_factor_formula(fname),
            "ic_mean": ic.get("ic_mean", 0),
            "ic_ir": ic.get("ic_ir", 0),
            "ic_positive_ratio": ic.get("ic_positive_ratio", 0),
            "status": "active",
            "symbol_count": ic.get("symbol_count", 0),
            "date_count": ic.get("date_count", 0),
            "computed_at": ic.get("computed_at", None),
            "analysis_id": ic.get("id", None),
        })

    return {
        "library_id": lib_id,
        "library_name": lib["name"],
        "stock_pool": pool_name,
        "factor_pool": factor_pool_name,
        "factors": results,
        "total": len(results),
    }


# ── Factor Library (global metrics) ──────────────────────────────────
_FACTOR_META: dict[str, tuple[str, str]] = {
    # Momentum / Reversal
    "roc_": ("Momentum", "Rate of Change momentum"),
    "reversal_": ("Reversal", "Short-term reversal"),
    # Volatility
    "volatility_": ("Volatility", "Realized volatility"),
    "atr_": ("Volatility", "Average True Range"),
    # Volume
    "vol_ma_ratio_": ("Volume", "Volume MA ratio"),
    "vol_trend_": ("Volume", "Volume trend"),
    "obv_slope_": ("Volume", "OBV slope"),
    "vol_ret_corr_": ("Volume", "Volume-return correlation"),
    "avg_price_ratio": ("Volume", "Average price ratio"),
    "vwap_deviation": ("Volume", "VWAP deviation"),
    # Moving Average
    "ma_": ("Trend", "Moving average ratio/slope"),
    "ma_bullish": ("Trend", "MA bullish alignment"),
    "ma_bearish": ("Trend", "MA bearish alignment"),
    # MACD
    "macd_": ("MACD", "MACD components"),
    # RSI
    "rsi_": ("RSI", "Relative Strength Index"),
    # Bollinger
    "bb_": ("Bollinger", "Bollinger Band metrics"),
    # KDJ
    "kdj_": ("KDJ", "KDJ indicator"),
    # Shadow
    "upper_shadow": ("Price Pattern", "Upper shadow ratio"),
    "lower_shadow": ("Price Pattern", "Lower shadow ratio"),
}


# Detailed factor formulas for the Analysis page
_FACTOR_FORMULAS: dict[str, str] = {
    # Momentum
    "roc_{w}": "ROC({w}) = (Close_t - Close_t-{w}) / Close_t-{w}",
    # Reversal
    "reversal_{w}": "Reversal({w}) = -(Close_t - Close_t-{w}) / Close_t-{w}",
    "upper_shadow": "UpperShadow / |Close - Open|, where UpperShadow = High - max(Open, Close)",
    "lower_shadow": "LowerShadow / |Close - Open|, where LowerShadow = min(Open, Close) - Low",
    # Volatility
    "volatility_{w}": "Std(Returns, {w}), where Returns = Close_t / Close_t-1 - 1",
    "atr_{w}": "Mean(TrueRange, {w}) / Close, TrueRange = max(H-L, |H-C_prev|, |L-C_prev|)",
    # Volume
    "vol_ma_ratio_{w}": "Volume / MA(Volume, {w})",
    "vol_trend_20": "MA(Volume, 20) / MA(Volume, 60)",
    "obv_slope_20": "(OBV_t - OBV_t-20) / Std(OBV, 20), OBV = Σ(Volume × sign(Close_t - Close_t-1))",
    "vol_ret_corr_{w}": "Corr(Returns, VolumeChange, {w})",
    "avg_price_ratio": "(Amount / Volume) / Close, average price proxy vs actual close",
    "vwap_deviation": "(Close - VWAP) / VWAP, where VWAP = Amount / Volume",
    # MA
    "ma_{w}_ratio": "Close / MA(Close, {w}) - 1",
    "ma_slope_{w}": "(MA(Close, {w})_t - MA(Close, {w})_t-5) / MA(Close, {w})_t-5",
    "ma_bullish": "1 if MA5 > MA10 > MA20, else 0",
    "ma_bearish": "1 if MA5 < MA10 < MA20, else 0",
    # MACD
    "macd_dif": "(EMA(Close, 12) - EMA(Close, 26)) / Close",
    "macd_dea": "EMA(DIF, 9) / Close",
    "macd_hist": "2 × (DIF - DEA) / Close",
    "macd_cross": "sign(MACD_hist_t - MACD_hist_t-1)",
    # RSI
    "rsi_{w}": "100 - 100/(1 + RS), RS = AvgGain({w}) / AvgLoss({w}), normalized to [0,1]",
    # Bollinger
    "bb_pct_b": "(Close - LowerBand) / (UpperBand - LowerBand), position within bands",
    "bb_width": "(UpperBand - LowerBand) / MA(Close, 20), band width as % of mean",
    "bb_squeeze": "1 if BandWidth / MA(BandWidth, 20) < 0.8, else 0",
    # KDJ
    "kdj_k": "EMA(RSV, 3), RSV = (Close - LowestLow(9)) / (HighestHigh(9) - LowestLow(9))",
    "kdj_d": "EMA(K, 3)",
    "kdj_j": "clamp(3K - 2D, 0, 100) / 100",
}


def _resolve_factor_formula(name: str) -> str:
    """Resolve a factor name to its formula string."""
    # Exact match
    if name in _FACTOR_FORMULAS:
        return _FACTOR_FORMULAS[name]
    # Pattern match with parameter extraction
    for pattern, formula in _FACTOR_FORMULAS.items():
        if "{w}" in pattern:
            prefix = pattern.split("{w}")[0]
            suffix = pattern.split("{w}")[1]
            if name.startswith(prefix) and name.endswith(suffix):
                param = name[len(prefix):-len(suffix)] if suffix else name[len(prefix):]
                return formula.format(w=param)
        elif name.startswith(pattern.replace("{w}", "")):
            pass
    return ""


def _infer_category(name: str) -> str:
    for prefix, (cat, _) in _FACTOR_META.items():
        if name.startswith(prefix):
            return cat
    return "Other"


def _describe_factor(name: str) -> str:
    for prefix, (_, desc) in _FACTOR_META.items():
        if name.startswith(prefix):
            return desc
    return ""


def _safe_float(v):
    """Replace NaN/Inf with 0.0 for JSON serialization."""
    if v is None:
        return 0.0
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0.0
    if not np.isfinite(f):
        return 0.0
    return f


def _sanitize(obj):
    """Recursively sanitize NaN/Inf floats in a dict/list for JSON."""
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize(v) for v in obj]
    if isinstance(obj, float):
        return _safe_float(obj)
    if isinstance(obj, (np.floating, np.integer)):
        fv = float(obj)
        return fv if np.isfinite(fv) else 0.0
    return obj


def _compute_factor_quality_score(ic_abs: float, ir: float, mono: float, t_stat: float, ic_pos: float) -> float:
    """Compute composite factor quality score (0-100)."""
    ic_score = min(ic_abs / 0.05, 1.0) * 30
    ir_score = min(abs(ir) / 0.5, 1.0) * 25
    mono_score = mono * 20
    t_score = min(abs(t_stat) / 5.0, 1.0) * 15
    pos_score = ic_pos * 10
    return round(ic_score + ir_score + mono_score + t_score + pos_score, 1)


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
    ls_cumulative = econ_data.get("ls_cumulative", []) if econ_data else []
    nav = econ_data.get("nav", []) if econ_data else []
    signal_stability = econ_data.get("signal_stability", {}) if econ_data else {}
    n_groups = int(econ_data["n_groups"]) if econ_data else int(r.get("date_count", 0) or 0) // 50 + 1
    econ_stats = econ_data.get("stats", {}) if econ_data else {}

    # Peer correlation (optional)
    peer_corr = _load_cached_peer_correlation(factor_name, stock_pool) or []

    # Get factor info
    fid_rows = query("SELECT factor_id FROM factor_metrics WHERE factor_name = %s", (factor_name,))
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

    # Load this factor's values
    if symbols:
        target_rows = query(
            "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s AND instrument = ANY(%s)",
            (factor_name, symbols),
        )
    else:
        target_rows = query(
            "SELECT fv.instrument, fv.date, fv.factor_value FROM factor_values fv "
            "WHERE fv.factor_name = %s AND fv.instrument IN ("
            "  SELECT DISTINCT instrument FROM factor_values WHERE factor_name = %s ORDER BY instrument LIMIT 100"
            ")",
            (factor_name, factor_name),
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
                    "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s AND instrument = ANY(%s)",
                    (other, symbols),
                )
            else:
                other_rows = query(
                    "SELECT fv.instrument, fv.date, fv.factor_value FROM factor_values fv "
                    "WHERE fv.factor_name = %s AND fv.instrument IN ("
                    "  SELECT DISTINCT instrument FROM factor_values WHERE factor_name = %s ORDER BY instrument LIMIT 100"
                    ")",
                    (other, other),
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

    # Resolve library context if provided
    lib_info: dict | None = None
    analysis_id: str | None = None
    if library_id:
        lib_rows = query("SELECT name, stock_pool, factor_pool FROM factor_libraries WHERE id = %s", (library_id,))
        if lib_rows:
            lib_info = lib_rows[0]
            # Get analysis ID from factor_library_ic
            ic_rows = query("SELECT id FROM factor_library_ic WHERE library_id = %s AND factor_name = %s", (library_id, factor_name))
            if ic_rows:
                analysis_id = ic_rows[0]["id"]

    # Resolve stock pool (prefer library's if not explicitly provided)
    effective_pool = stock_pool or (lib_info["stock_pool"] if lib_info else "")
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
            if library_id:
                cached["library_id"] = library_id
                cached["library_name"] = lib_info["name"] if lib_info else cached.get("library_name")
                cached["stock_pool"] = lib_info["stock_pool"] if lib_info else cached.get("stock_pool")
                cached["factor_pool"] = lib_info["factor_pool"] if lib_info else cached.get("factor_pool")
                # Resolve analysis_id
                ic_rows = query("SELECT id FROM factor_library_ic WHERE library_id = %s AND factor_name = %s", (library_id, factor_name))
                if ic_rows:
                    cached["analysis_id"] = ic_rows[0]["id"]
            return cached

    # Load factor values — if no pool specified, limit to a reasonable number of instruments
    factor_sql = "SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s"
    factor_params: list = [factor_name]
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
        raise HTTPException(status_code=404, detail=f"No factor data for '{factor_name}'")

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
    max_avail = max(
        len(fac_col.loc[date].dropna().index.intersection(fwd.loc[date].dropna().index))
        for date in pivot.index.get_level_values(0).unique()[:50]
    ) if len(pivot) else 0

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
                group_quintile.append({
                    "group": q_name,
                    "mean_return": round(float(np.mean(vals)), 6),
                    "annualized": round(float(np.mean(vals) * 252), 4),
                })
        if ls_returns:
            ls_vals = [v for v in ls_returns if not np.isnan(v)]
            if ls_vals:
                group_quintile.append({
                    "group": "Long-Short",
                    "mean_return": round(float(np.mean(ls_vals)), 6),
                    "annualized": round(float(np.mean(ls_vals) * 252), 4),
                })
                group_quintile.append({
                    "group": "LS Sharpe",
                    "mean_return": round(float(np.mean(ls_vals) / (np.std(ls_vals) + 1e-8)), 4),
                    "annualized": 0,
                })

    # ── Factor correlation (with peer factors) — limit to actual_instruments ──
    peer_corr = []
    try:
        if actual_instruments:
            all_factor_rows = query(
                "SELECT factor_name FROM factor_metrics WHERE factor_name != %s ORDER BY date_count DESC LIMIT 20",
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
    fid_rows = query("SELECT factor_id FROM factor_metrics WHERE factor_name = %s", (factor_name,))
    fid = (fid_rows[0]["factor_id"] or f"FAC-{factor_name}") if fid_rows else f"FAC-{factor_name}"

    result = {
        "id": fid,
        "analysis_id": analysis_id,
        "library_id": library_id or None,
        "library_name": lib_info["name"] if lib_info else None,
        "stock_pool": lib_info["stock_pool"] if lib_info else effective_pool,
        "factor_pool": lib_info["factor_pool"] if lib_info else None,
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
    factor_rows = query(factor_sql, tuple(factor_params))
    if not factor_rows:
        raise HTTPException(status_code=404, detail=f"No factor data for '{factor_name}'")

    factor_df = pd.DataFrame(factor_rows)
    factor_df["factor_name"] = factor_name
    pivot = factor_df.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")

    bar_sql = "SELECT symbol, date, close FROM daily_bars"
    bar_params: list = []
    if pool_symbols:
        bar_sql += " WHERE symbol = ANY(%s)"
        bar_params.append(pool_symbols)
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
    factor_names = [r["factor_name"] for r in query(factor_sql, tuple(factor_params))]
    if not factor_names:
        raise HTTPException(status_code=404, detail="No factors found")

    # Load bar data once (shared across all factors)
    bar_sql = "SELECT symbol, date, close FROM daily_bars"
    bar_params: list = []
    if pool_symbols:
        bar_sql += " WHERE symbol = ANY(%s)"
        bar_params.append(pool_symbols)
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
    """List factor mining jobs."""
    jobs = list(_jobs.values())
    if status:
        jobs = [j for j in jobs if j["status"] == status]
    jobs.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return {"jobs": jobs, "total": len(jobs)}


@router.get("/mining/jobs/{job_id}")
def get_mining_job(job_id: str):
    if job_id not in _jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    return _jobs[job_id]


@router.post("/mining/jobs")
def create_mining_job(req: MiningJobCreate):
    """Start a new factor mining job — runs actual factor computation."""
    job_id = f"M-{uuid.uuid4().hex[:6]}"
    job = {
        "id": job_id,
        "name": req.name,
        "template": req.template,
        "symbols": req.symbols,
        "start_date": req.start_date,
        "end_date": req.end_date,
        "params": req.params,
        "status": "running",
        "progress": 0,
        "created_at": datetime.now().isoformat(),
        "started_at": datetime.now().isoformat(),
        "completed_at": None,
        "results": [],
        "error": None,
    }
    _jobs[job_id] = job

    import threading
    def _run_mining():
        try:
            from backend.factors.pipeline import FactorPipeline

            pipeline = FactorPipeline()
            if req.symbols:
                # Compute for specific symbols
                all_results = []
                for symbol in req.symbols:
                    result = pipeline.compute_stock_factors(symbol)
                    if result is not None:
                        all_results.append(result)
                factor_count = len(all_results)
            else:
                # Compute for full universe
                result = pipeline.compute_universe_factors(save=True)
                factor_count = len(result.get("factor_names", [])) if isinstance(result, dict) else (len(result.columns) if result is not None else 0)

            job["progress"] = 100
            job["status"] = "completed"
            job["completed_at"] = datetime.now().isoformat()
            job["results"] = [{"factor_count": factor_count, "symbols_processed": len(req.symbols) if req.symbols else "all"}]
        except Exception as e:
            job["status"] = "failed"
            job["error"] = str(e)
            job["completed_at"] = datetime.now().isoformat()
            logger.exception(f"Factor mining job {job_id} failed")

    threading.Thread(target=_run_mining, daemon=True).start()
    return {"status": "started", "job_id": job_id}


@router.post("/mining/jobs/{job_id}/cancel")
def cancel_mining_job(job_id: str):
    if job_id not in _jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    _jobs[job_id]["status"] = "cancelled"
    _jobs[job_id]["completed_at"] = datetime.now().isoformat()
    return {"status": "cancelled"}


@router.get("/mining/templates")
def list_mining_templates():
    """List available factor mining templates."""
    return {
        "templates": [
            {"id": "technical", "name": "技术指标", "description": "MACD, RSI, KDJ, Bollinger等", "factor_count": 28},
            {"id": "volume", "name": "量价模式", "description": "OBV, VWAP, 量比等", "factor_count": 15},
            {"id": "price", "name": "价格模式", "description": "动量, 反转, 波动率等", "factor_count": 20},
            {"id": "fundamental", "name": "基本面因子", "description": "PE, PB, ROE, 营收增长等", "factor_count": 35},
            {"id": "time_series", "name": "时间序列特征", "description": "自相关, 趋势强度等", "factor_count": 12},
            {"id": "cross_sectional", "name": "截面因子", "description": "排名, 分位数, 截面统计量", "factor_count": 18},
        ]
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

            # Build forward returns from daily_bars — filtered by stock pool
            bar_sql = "SELECT symbol, date, close FROM daily_bars"
            bar_params: list = []
            if pool_symbols:
                bar_sql += " WHERE symbol = ANY(%s)"
                bar_params.append(pool_symbols)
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
        id_rows = query("SELECT factor_name, factor_id FROM factor_metrics")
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
        result = {"comparison": all_metrics[:20], "stock_pool": stock_pool, "universe_size": len(pool_symbols) if pool_symbols else "all", "cached": True}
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

    # Build forward returns
    bar_sql = "SELECT symbol, date, close FROM daily_bars"
    bar_params: list = []
    if pool_symbols:
        bar_sql += " WHERE symbol = ANY(%s)"
        bar_params.append(pool_symbols)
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
    id_rows = query("SELECT factor_name, factor_id FROM factor_metrics")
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

    # 1. Load factor values — filtered by stock pool
    placeholders = ",".join(["%s"] * len(req.factors))
    pool_filter = ""
    params: list = list(req.factors)
    if pool_symbols:
        sym_ph = ",".join(["%s"] * len(pool_symbols))
        pool_filter = f" AND instrument IN ({sym_ph})"
        params.extend(pool_symbols)

    factor_rows = query(
        f"SELECT instrument, date, factor_name, factor_value FROM factor_values "
        f"WHERE factor_name IN ({placeholders}){pool_filter} ORDER BY date, instrument",
        tuple(params),
    )
    if not factor_rows:
        raise HTTPException(status_code=404, detail="No factor data found")

    factor_df = pd.DataFrame(factor_rows)
    pivot = factor_df.pivot_table(
        index=["date", "instrument"], columns="factor_name", values="factor_value"
    )

    # 2. Load forward returns for IC weighting
    bar_rows = query("SELECT symbol, date, close FROM daily_bars ORDER BY symbol, date")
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

    # 1. Try factor_metrics (has IC results)
    rows = query(
        "SELECT factor_name, factor_id, category, description, status, source, created_at, computed_at "
        "FROM factor_metrics WHERE factor_name = %s",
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
            "computed_at": str(r["computed_at"]) if r.get("computed_at") else None,
        }
    else:
        # 2. Fallback to factor_registry (metadata only, no IC results yet)
        reg_rows = query(
            "SELECT factor_id, category, description, status, source, created_at "
            "FROM factor_registry WHERE factor_name = %s",
            (factor_name,),
        )
        if reg_rows:
            r = reg_rows[0]
            detail = {
                "id": r.get("factor_id") or f"FAC-{factor_name}",
                "factor": factor_name,
                "category": r.get("category") or _infer_category(factor_name),
                "description": r.get("description") or _describe_factor(factor_name),
                "formula": _resolve_factor_formula(factor_name),
                "status": r.get("status", "active"),
                "source": r.get("source", "pipeline"),
                "created_at": str(r["created_at"]) if r.get("created_at") else None,
                "computed_at": None,
            }
        else:
            raise HTTPException(status_code=404, detail=f"Factor '{factor_name}' not found")

    lib_rows = query(
        "SELECT fl.id, fl.name, fl.stock_pool, fl.factor_pool, "
        "fli.id as ic_id, "
        "fli.ic_mean, fli.ic_ir, fli.ic_positive_ratio, "
        "fli.symbol_count, fli.date_count, fli.computed_at "
        "FROM factor_libraries fl "
        "JOIN factor_library_ic fli ON fl.id = fli.library_id "
        "WHERE fli.factor_name = %s "
        "ORDER BY ABS(fli.ic_mean) DESC",
        (factor_name,),
    )
    # Get factor_id mapping for this factor in each library
    all_id_rows = query("SELECT factor_name, factor_id FROM factor_metrics")
    id_map = {r["factor_name"]: r["factor_id"] for r in all_id_rows if r.get("factor_id")}

    libraries = []
    total_ic_symbols = 0
    total_ic_sum = 0
    total_weight = 0
    for lr in (lib_rows or []):
        ic_mean = float(lr["ic_mean"])
        n = int(lr["symbol_count"])
        libraries.append({
            "library_id": lr["id"],
            "factor_id": id_map.get(factor_name, f"FAC-{factor_name}"),
            "analysis_id": lr.get("ic_id") or f"LIC-{lr['id']}-{factor_name}",
            "name": lr["name"],
            "stock_pool": lr["stock_pool"] or "",
            "factor_pool": lr["factor_pool"] or "",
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
        # Fallback: rank from factor_library_ic
        lib_rank_rows = query(
            "SELECT DISTINCT ON (factor_name) factor_name, ABS(ic_mean) as abs_ic "
            "FROM factor_library_ic ORDER BY factor_name, abs_ic DESC"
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
