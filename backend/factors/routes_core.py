"""Factor core routes — list, register, detail, delete, status."""

import logging
import uuid

import numpy as np
from fastapi import APIRouter, HTTPException

from backend.factors.services import (
    _infer_category, _describe_factor, _resolve_factor_formula,
)

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/")
def list_factors(limit: int = 200, factor_type: str = ""):
    """List factors from factor_registry."""
    from backend.core.db import query

    where = "WHERE 1=1"
    params: list = [limit]
    if factor_type:
        where += " AND factor_type = %s"
        params.insert(0, factor_type)
        params.append(limit)

    rows = query(
        f"SELECT factor_id, factor_name, category, description, status, source, factor_type, created_at "
        f"FROM factor_registry {where} ORDER BY factor_name LIMIT %s",
        tuple(params),
    )
    if not rows:
        return {"factors": [], "total": 0, "note": "No factors registered yet."}

    return {"factors": [{
        "id": r["factor_id"],
        "factor": r["factor_name"],
        "category": r["category"],
        "description": r["description"],
        "status": r["status"],
        "source": r["source"],
        "factor_type": r.get("factor_type", "time_series"),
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
    from backend.core.db import execute_one, execute

    existing = execute_one("SELECT factor_id FROM factor_registry WHERE factor_name = %s", (factor_name,))
    if existing:
        return {"status": "exists", "factor_name": factor_name, "id": existing["factor_id"]}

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


@router.delete("/{factor_name}")
def delete_factor(factor_name: str):
    """Delete a factor from registry and all associated data."""
    from backend.core.db import execute, query

    rows = query("SELECT factor_id FROM factor_registry WHERE factor_name = %s", (factor_name,))
    if not rows:
        raise HTTPException(status_code=404, detail=f"Factor '{factor_name}' not found")

    execute("DELETE FROM factor_peer_correlation WHERE factor_name = %s", (factor_name,))
    execute("DELETE FROM factor_economic_cache WHERE factor_name = %s", (factor_name,))
    execute("DELETE FROM factor_analysis_cache WHERE factor_name = %s", (factor_name,))
    execute("DELETE FROM factor_backtest_cache WHERE factor_name = %s", (factor_name,))
    execute("DELETE FROM factor_ic_timeseries WHERE factor_name = %s", (factor_name,))
    execute("DELETE FROM factor_ic_metrics WHERE factor_name = %s", (factor_name,))
    execute("DELETE FROM factor_values WHERE factor_name = %s", (factor_name,))
    execute("DELETE FROM factor_registry WHERE factor_name = %s", (factor_name,))

    return {"deleted": factor_name, "status": "ok"}


@router.get("/{factor_name}")
def get_factor_detail(factor_name: str):
    """Get factor metadata + per-stock-pool IC results. Must be last — catch-all."""
    from backend.core.db import query

    rows = query(
        "SELECT factor_id, factor_name, category, description, status, source, factor_type, created_at "
        "FROM factor_registry WHERE factor_name = %s",
        (factor_name,),
    )
    if not rows:
        raise HTTPException(status_code=404, detail=f"Factor '{factor_name}' not found")

    r = rows[0]
    factor_type = r.get("factor_type", "time_series")
    detail = {
        "id": r.get("factor_id") or f"FAC-{r['factor_name']}",
        "factor": r["factor_name"],
        "category": r.get("category") or _infer_category(factor_name),
        "description": r.get("description") or _describe_factor(factor_name),
        "formula": _resolve_factor_formula(factor_name),
        "status": r.get("status", "active"),
        "source": r.get("source", "manual"),
        "factor_type": factor_type,
        "created_at": str(r["created_at"]) if r.get("created_at") else None,
        "computed_at": None,
    }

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

    fid_row = query("SELECT factor_id FROM factor_registry WHERE factor_name = %s", (factor_name,))
    fid_value = (fid_row[0]["factor_id"] if fid_row else None) or f"FAC-{factor_name}"
    name_to_id = {factor_name: fid_value}  # Only need current factor's ID

    libraries = []
    total_ic_sum = 0.0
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
        total_ic_sum += ic_mean * n
        total_weight += n

    ic_summary = None
    if libraries:
        weighted_ic = round(total_ic_sum / (total_weight + 1e-8), 4)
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

    rank = None
    # Use DISTINCT ON for efficient deduplication at SQL level
    all_factors_ic = query(
        "SELECT DISTINCT ON (factor_name) factor_name, ABS(ic_mean) as abs_ic "
        "FROM factor_ic_metrics ORDER BY factor_name, ABS(ic_mean) DESC"
    )
    if all_factors_ic:
        ranked = sorted(all_factors_ic, key=lambda r: float(r["abs_ic"]), reverse=True)
        for idx, row in enumerate(ranked):
            if row["factor_name"] == factor_name:
                rank = idx + 1
                break

    coverage = None
    cv_rows = query(
        "SELECT COUNT(*) as total, COUNT(DISTINCT instrument) as instruments, "
        "COUNT(DISTINCT date) as dates FROM factor_values WHERE factor_name = %s",
        (factor_name,),
    )
    if cv_rows and int(cv_rows[0]["total"]) > 0:
        cv = cv_rows[0]
        n_inst = int(cv["instruments"])
        n_dates = int(cv["dates"])
        max_dates_row = query("SELECT COUNT(DISTINCT date) as cnt FROM daily_bars")
        max_dates = int(max_dates_row[0]["cnt"]) if max_dates_row else n_dates
        full_grid = n_inst * n_dates
        total_cells = int(cv["total"])
        coverage = {
            "instruments": n_inst,
            "dates": n_dates,
            "total_values": total_cells,
            "completeness": round(float(total_cells) / (full_grid + 1e-8), 4),
            "sparsity": round(1.0 - float(total_cells) / (full_grid + 1e-8), 4),
        }

    peer_corr = []
    corr_rows = query(
        "SELECT peer_factor, correlation FROM factor_peer_correlation "
        "WHERE factor_name = %s AND stock_pool = '' ORDER BY ABS(correlation) DESC LIMIT 5",
        (factor_name,),
    )
    if corr_rows:
        peer_corr = [{"factor": r["peer_factor"], "correlation": round(float(r["correlation"]), 3)} for r in corr_rows]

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
        "total_factors": len(seen) if 'seen' in dir() else 0,
        "coverage": coverage,
        "peer_correlation": peer_corr,
        "ls_summary": ls_summary,
    }
