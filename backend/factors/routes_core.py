"""Factor core routes — list, register, detail, delete, status."""

import json
import logging
import uuid
from datetime import datetime

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query, Request

from backend.auth_tokens import SCOPE_REGISTER, current_project, require_scope
from backend.factors.services import (
    COMPUTATION_COSTS,
    EXPECTED_DIRECTIONS,
    LICENSES,
    REBALANCE_FREQUENCIES,
    _describe_factor,
    _infer_category,
    _resolve_factor_formula,
    current_user,
)

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/")
def list_factors(
    limit: int = 200,
    offset: int = 0,
    factor_type: str = "",
    status: str = "",
    tier: str = "",
    submission_status: str = "",
    author: str = "",
    computation_cost_hint: str = "",
    license: str = "",
    q: str = "",
    sort_by: str = "factor_name",
    sort_dir: str = "asc",
    include_deleted: bool = False,
):
    """List factors from factor_registry with filter, search, sort, and pagination.

    All filter params are exact-match (CSV = OR). `q` does a substring search
    across factor_name, description, tags, theoretical_basis, reference, author.
    `sort_by` accepts: factor_name, author, category, status, tier, submission_status,
    computation_cost_hint, license, created_at. `sort_dir` is asc or desc.
    """
    from backend.core.db import query

    sort_cols = {
        "factor_name": "factor_name",
        "author": "author",
        "category": "category",
        "status": "status",
        "tier": "tier",
        "submission_status": "submission_status",
        "computation_cost_hint": "computation_cost_hint",
        "license": "license",
        "created_at": "created_at",
    }
    sort_col = sort_cols.get(sort_by, "factor_name")
    sort_direction = "DESC" if sort_dir.lower() == "desc" else "ASC"

    conds = ["1=1"] if include_deleted else ["deleted_at IS NULL"]
    params: list = []

    def _csv_eq(col: str, value: str) -> None:
        items = [v.strip() for v in value.split(",") if v.strip()]
        if not items:
            return
        placeholders = ",".join(["%s"] * len(items))
        conds.append(f"{col} IN ({placeholders})")
        params.extend(items)

    if factor_type:
        _csv_eq("factor_type", factor_type)
    _csv_eq("status", status)
    _csv_eq("tier", tier)
    _csv_eq("submission_status", submission_status)
    _csv_eq("author", author)
    _csv_eq("computation_cost_hint", computation_cost_hint)
    _csv_eq("license", license)

    if q.strip():
        like = f"%{q.strip()}%"
        conds.append(
            "(factor_name LIKE %s OR description LIKE %s OR tags LIKE %s "
            "OR theoretical_basis LIKE %s OR reference LIKE %s OR author LIKE %s)"
        )
        params.extend([like] * 6)

    where = "WHERE " + " AND ".join(conds)

    total_row = query(f"SELECT COUNT(*) AS n FROM factor_registry {where}", tuple(params))
    total = int((total_row[0] if total_row else {}).get("n") or 0)

    sql_params = list(params) + [limit, offset]
    rows = query(
        f"SELECT factor_id, factor_name, category, description, status, tier, source, factor_type, expression, "
        f"mined_by, miner_config_hash, batch_id, "
        f"author, expected_direction, forward_period, submission_status, "
        f"tags, rebalance_frequency, computation_cost_hint, license, created_at "
        f"FROM factor_registry {where} ORDER BY {sort_col} {sort_direction}, factor_name ASC LIMIT %s OFFSET %s",
        tuple(sql_params),
    )

    return {
        "factors": [{
            "id": r["factor_id"],
            "factor": r["factor_name"],
            "category": r["category"],
            "description": r["description"],
            "status": r["status"],
            "tier": r.get("tier") or "inventory",
            "source": r["source"],
            "factor_type": r.get("factor_type", "time_series"),
            "expression": r.get("expression") or "",
            "mined_by": r.get("mined_by") or "",
            "miner_config_hash": r.get("miner_config_hash") or "",
            "batch_id": r.get("batch_id") or "",
            "author": r.get("author") or "",
            "expected_direction": r.get("expected_direction") or "higher_is_long",
            "forward_period": int(r.get("forward_period") or 1),
            "submission_status": r.get("submission_status") or "pending",
            "tags": json.loads(r.get("tags") or "[]"),
            "rebalance_frequency": r.get("rebalance_frequency") or "daily",
            "computation_cost_hint": r.get("computation_cost_hint") or "low",
            "license": r.get("license") or "internal",
            "created_at": str(r["created_at"]) if r["created_at"] else None,
        } for r in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.post("/")
def register_factor(
    request: Request,
    factor_name: str,
    expression: str,
    category: str = "other",
    description: str = "",
    source: str = "manual",
    processors: str = "",
    expected_direction: str = "higher_is_long",
    forward_period: int = 1,
    theoretical_basis: str = "",
    reference: str = "",
    tags: str = "",
    rebalance_frequency: str = "daily",
    computation_cost_hint: str = "low",
    license: str = "internal",
    _=Depends(require_scope(SCOPE_REGISTER)),
):
    """Register a new factor with its Qlib expression and submission metadata.

    An expression is only meaningful against a field set, so it is checked here
    against what this store can serve. A factor authored elsewhere then fails at
    registration with the offending field named, instead of returning no data at
    compute time.
    """
    from backend.core.db import execute, execute_one
    from backend.factors import market_data

    if not expression.strip():
        raise HTTPException(status_code=400, detail="expression must not be empty")

    if expected_direction not in EXPECTED_DIRECTIONS:
        raise HTTPException(status_code=400, detail=f"expected_direction must be one of {EXPECTED_DIRECTIONS}")
    if forward_period < 1:
        raise HTTPException(status_code=400, detail="forward_period must be >= 1")
    if rebalance_frequency not in REBALANCE_FREQUENCIES:
        raise HTTPException(status_code=400, detail=f"rebalance_frequency must be one of {REBALANCE_FREQUENCIES}")
    if computation_cost_hint not in COMPUTATION_COSTS:
        raise HTTPException(status_code=400, detail=f"computation_cost_hint must be one of {COMPUTATION_COSTS}")
    if license not in LICENSES:
        raise HTTPException(status_code=400, detail=f"license must be one of {LICENSES}")

    # Field validation: on cloud (no Qlib store) store_fields() returns [] and
    # unknown_fields() short-circuits to []. Local dev with Qlib configured
    # will reject expressions referencing fields the store cannot serve.
    missing = market_data.unknown_fields(expression)
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"expression reads fields this store does not have: "
                   f"{', '.join('$' + f for f in missing)}. "
                   f"Available: {', '.join('$' + f for f in market_data.store_fields())}",
        )

    existing = execute_one("SELECT factor_id FROM factor_registry WHERE factor_name = %s", (factor_name,))
    if existing:
        return {"status": "exists", "factor_name": factor_name, "id": existing["factor_id"]}

    proc_list = [p.strip() for p in processors.split(",") if p.strip()]
    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    factor_id = f"FAC-{uuid.uuid4().hex[:8].upper()}"
    registered_by = current_project(request) or current_user()
    source_detail = json.dumps({
        "source_type": source,
        "registered_at": datetime.now().isoformat(),
        "registered_by": registered_by,
    })
    # eval_provider / eval_qlib_version capture the environment the expression
    # was validated against. On cloud there is no Qlib store; record "" so
    # later compute runs in a local environment can detect the mismatch.
    try:
        eval_provider = market_data.provider_uri()
    except market_data.QlibStoreUnavailable:
        eval_provider = ""
    execute(
        "INSERT INTO factor_registry (factor_id, factor_name, category, description, source, source_detail, "
        "expression, processors, eval_provider, eval_qlib_version, eval_fields, "
        "author, expected_direction, forward_period, submission_status, "
        "theoretical_basis, reference, tags, rebalance_frequency, "
        "computation_cost_hint, license) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
        "%s, %s, %s, 'pending', "
        "%s, %s, %s, %s, %s, %s)",
        (factor_id, factor_name, category, description, source, source_detail,
         expression, json.dumps(proc_list), eval_provider, market_data.qlib_version(),
         json.dumps(market_data.store_fields()),
         registered_by, expected_direction, forward_period,
         theoretical_basis, reference, json.dumps(tag_list), rebalance_frequency,
         computation_cost_hint, license),
    )
    return {"status": "created", "factor_name": factor_name, "id": factor_id, "expression": expression}


@router.patch("/status/{factor_name}")
def update_factor_status(factor_name: str, status: str):
    """Toggle factor status between active/inactive."""
    from backend.core.db import execute, query

    if status not in ("active", "inactive"):
        raise HTTPException(status_code=400, detail="status must be 'active' or 'inactive'")

    # Get old value for change log
    old = query("SELECT status FROM factor_registry WHERE factor_name = %s", (factor_name,))
    old_status = old[0]["status"] if old else None

    execute("UPDATE factor_registry SET status = %s, updated_at = NOW() WHERE factor_name = %s", (status, factor_name))

    # Log change
    try:
        execute(
            "INSERT INTO factor_change_log (factor_name, change_type, old_value, new_value) "
            "VALUES (%s, 'status', %s, %s)",
            (factor_name, f'{{"status": "{old_status}"}}', f'{{"status": "{status}"}}'),
        )
    except Exception:
        pass

    return {"factor_name": factor_name, "status": status}


@router.delete("/{factor_name}")
def delete_factor(factor_name: str, hard: bool = False):
    """Soft-delete a factor (set deleted_at). Pass hard=true for permanent deletion."""

    from backend.core.db import execute, query

    rows = query("SELECT factor_id FROM factor_registry WHERE factor_name = %s AND deleted_at IS NULL", (factor_name,))
    if not rows:
        raise HTTPException(status_code=404, detail=f"Factor '{factor_name}' not found")

    if hard:
        # Permanent deletion — wrapped in transaction for atomicity
        from backend.core.db import transaction
        with transaction() as conn:
            cur = conn.cursor()
            for table in ['factor_peer_correlation', 'factor_economic_cache',
                          'factor_ic_timeseries', 'factor_ic_metrics',
                          'factor_registry']:
                cur.execute(f"DELETE FROM {table} WHERE factor_name = %s", (factor_name,))
            conn.commit()
            cur.close()
        return {"deleted": factor_name, "status": "ok", "hard": True}
    else:
        # Soft delete
        execute("UPDATE factor_registry SET deleted_at = NOW(), status = 'inactive' WHERE factor_name = %s", (factor_name,))
        return {"deleted": factor_name, "status": "ok", "hard": False, "note": "Factor soft-deleted. Use undo-delete to restore."}


@router.post("/{factor_name}/undo-delete")
def undo_delete_factor(factor_name: str):
    """Restore a soft-deleted factor."""
    from backend.core.db import execute, query

    rows = query("SELECT factor_id FROM factor_registry WHERE factor_name = %s AND deleted_at IS NOT NULL", (factor_name,))
    if not rows:
        raise HTTPException(status_code=404, detail=f"Factor '{factor_name}' not found or not deleted")

    execute("UPDATE factor_registry SET deleted_at = NULL, status = 'active' WHERE factor_name = %s", (factor_name,))
    return {"factor_name": factor_name, "status": "restored"}


# ── Adoption tier ─────────────────────────────────────────────────
#
# Where a factor stands for live trading, set by hand. It replaced a five-stage
# research workflow whose transitions nothing used, and whose middle stages
# (evaluation, backtest) named work this project deliberately does not run. There are
# no transition rules: moving a factor back to inventory is a judgement call, and the
# old table rejected exactly that by only allowing forward moves.


@router.patch("/tier/{factor_name}")
def set_factor_tier(factor_name: str, tier: str = Query(...)):
    """Move a factor between inventory / candidate / live."""
    from backend.core.db import TIERS, execute, query

    if tier not in TIERS:
        raise HTTPException(status_code=400, detail=f"Invalid tier: {tier}. Valid: {list(TIERS)}")

    rows = query(
        "SELECT tier FROM factor_registry WHERE factor_name = %s AND deleted_at IS NULL",
        (factor_name,),
    )
    if not rows:
        raise HTTPException(status_code=404, detail=f"Factor {factor_name} not found")

    current = rows[0].get("tier") or "inventory"
    if current == tier:
        return {"ok": True, "factor_name": factor_name, "tier": tier, "changed": False}

    execute(
        "UPDATE factor_registry SET tier = %s, updated_at = NOW() WHERE factor_name = %s",
        (tier, factor_name),
    )
    execute(
        "INSERT INTO factor_change_log (factor_name, change_type, old_value, new_value) VALUES (%s, 'tier', %s, %s)",
        (factor_name, json.dumps({"tier": current}), json.dumps({"tier": tier})),
    )
    return {"ok": True, "factor_name": factor_name, "from": current, "to": tier, "changed": True}


@router.post("/{factor_name}/submit")
def submit_factor(factor_name: str):
    """Move a factor from draft to pending, requesting review."""
    from backend.core.db import execute, query

    rows = query(
        "SELECT submission_status FROM factor_registry WHERE factor_name = %s AND deleted_at IS NULL",
        (factor_name,),
    )
    if not rows:
        raise HTTPException(status_code=404, detail=f"Factor '{factor_name}' not found")
    current = rows[0].get("submission_status") or "pending"
    if current not in ("draft", "rejected"):
        raise HTTPException(
            status_code=400,
            detail=f"Factor '{factor_name}' is in '{current}'; only draft or rejected factors can be submitted",
        )
    execute(
        "UPDATE factor_registry SET submission_status = 'pending', updated_at = NOW() WHERE factor_name = %s",
        (factor_name,),
    )
    execute(
        "INSERT INTO factor_change_log (factor_name, change_type, old_value, new_value, changed_by) "
        "VALUES (%s, 'submission_submit', %s, %s, %s)",
        (factor_name, json.dumps({"submission_status": current}),
         json.dumps({"submission_status": "pending", "submitted_by": current_user()}),
         current_user()),
    )
    return {"factor_name": factor_name, "submission_status": "pending"}


@router.post("/{factor_name}/review")
def review_factor(factor_name: str, decision: str = Query(...), notes: str = ""):
    """Approve or reject a pending factor."""
    from backend.core.db import execute, query

    if decision not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="decision must be 'approve' or 'reject'")
    new_status = "approved" if decision == "approve" else "rejected"
    reviewer = current_user()

    rows = query(
        "SELECT submission_status FROM factor_registry WHERE factor_name = %s AND deleted_at IS NULL",
        (factor_name,),
    )
    if not rows:
        raise HTTPException(status_code=404, detail=f"Factor '{factor_name}' not found")
    current = rows[0].get("submission_status") or "pending"
    if current != "pending":
        raise HTTPException(
            status_code=400,
            detail=f"Factor '{factor_name}' is '{current}'; only pending factors can be reviewed",
        )
    execute(
        "UPDATE factor_registry SET submission_status = %s, reviewer = %s, review_notes = %s, "
        "updated_at = NOW() WHERE factor_name = %s",
        (new_status, reviewer, notes, factor_name),
    )
    execute(
        "INSERT INTO factor_change_log (factor_name, change_type, old_value, new_value, changed_by) "
        "VALUES (%s, %s, %s, %s, %s)",
        (factor_name,
         f"submission_{decision}",
         json.dumps({"submission_status": current}),
         json.dumps({"submission_status": new_status, "reviewer": reviewer, "notes": notes}),
         reviewer),
    )
    return {"factor_name": factor_name, "submission_status": new_status, "reviewer": reviewer}


@router.get("/{factor_name}")
def get_factor_detail(factor_name: str):
    """Get factor metadata + per-market IC results. Must be last — catch-all."""
    from backend.core.db import query

    rows = query(
        "SELECT factor_id, factor_name, category, description, status, tier, source, factor_type, expression, "
        "mined_by, mined_at, miner_config_hash, batch_id, "
        "author, expected_direction, forward_period, submission_status, reviewer, review_notes, "
        "theoretical_basis, reference, tags, rebalance_frequency, computation_cost_hint, license, "
        "created_at "
        "FROM factor_registry WHERE factor_name = %s",
        (factor_name,),
    )
    if not rows:
        raise HTTPException(status_code=404, detail=f"Factor '{factor_name}' not found")

    r = rows[0]
    factor_type = r.get("factor_type", "time_series")
    expression = (r.get("expression") or "").strip()
    detail = {
        "id": r.get("factor_id") or f"FAC-{r['factor_name']}",
        "factor": r["factor_name"],
        "category": r.get("category") or _infer_category(factor_name),
        "description": r.get("description") or _describe_factor(factor_name),
        "formula": expression or _resolve_factor_formula(factor_name),
        "expression": expression,
        "status": r.get("status", "active"),
        "tier": r.get("tier") or "inventory",
        "source": r.get("source", "manual"),
        "factor_type": factor_type,
        "mined_by": r.get("mined_by") or "",
        "mined_at": str(r.get("mined_at")) if r.get("mined_at") else None,
        "miner_config_hash": r.get("miner_config_hash") or "",
        "batch_id": r.get("batch_id") or "",
        "author": r.get("author") or "",
        "expected_direction": r.get("expected_direction") or "higher_is_long",
        "forward_period": int(r.get("forward_period") or 1),
        "submission_status": r.get("submission_status") or "pending",
        "reviewer": r.get("reviewer") or "",
        "review_notes": r.get("review_notes") or "",
        "theoretical_basis": r.get("theoretical_basis") or "",
        "reference": r.get("reference") or "",
        "tags": json.loads(r.get("tags") or "[]"),
        "rebalance_frequency": r.get("rebalance_frequency") or "daily",
        "computation_cost_hint": r.get("computation_cost_hint") or "low",
        "license": r.get("license") or "internal",
        "created_at": str(r["created_at"]) if r.get("created_at") else None,
        "computed_at": None,
    }

    lib_rows = query(
        "SELECT stock_pool, ic_mean, ic_ir, ic_positive_ratio, "
        "symbol_count, date_count, computed_at "
        "FROM factor_ic_metrics "
        "WHERE factor_name = %s "
        "ORDER BY ABS(ic_mean) DESC",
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
    all_factors_ic = query(
        "SELECT factor_name, MAX(ABS(ic_mean)) as abs_ic "
        "FROM factor_ic_metrics GROUP BY factor_name"
    )
    if all_factors_ic:
        ranked = sorted(all_factors_ic, key=lambda r: float(r["abs_ic"]), reverse=True)
        for idx, row in enumerate(ranked):
            if row["factor_name"] == factor_name:
                rank = idx + 1
                break

    # Coverage counts come from the IC summary recorded at compute time; the factor's
    # values are no longer stored. Markets nest (csi300 ⊂ all), so report the widest
    # one rather than summing overlapping universes.
    coverage = None
    cv_rows = query(
        "SELECT symbol_count, date_count, total_values FROM factor_ic_metrics "
        "WHERE factor_name = %s AND total_values > 0 "
        "ORDER BY symbol_count DESC LIMIT 1",
        (factor_name,),
    )
    if cv_rows:
        cv = cv_rows[0]
        n_inst = int(cv["symbol_count"])
        n_dates = int(cv["date_count"])
        total_cells = int(cv["total_values"])
        full_grid = n_inst * n_dates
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
        "coverage": coverage,
        "peer_correlation": peer_corr,
        "ls_summary": ls_summary,
    }
