"""Factor core routes — list, register, detail, delete, status."""

import contextlib
import json
import logging
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from backend.auth_tokens import SCOPE_FACTOR_WRITE, SCOPE_READ, current_project, require_scope
from backend.factors import versions
from backend.factors.engine import analysis_cache
from backend.factors.engine.errors import ExpressionError
from backend.factors.engine.parser import compile_expression
from backend.factors.engine.processors import SUPPORTED_PROCESSORS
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


def _json_list(value) -> list:
    """Normalise a JSONB list column that may still arrive as a string."""
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return []
        return parsed if isinstance(parsed, list) else []
    return value or []


def _ic_is_stale(expression: str, stored_hash: str | None) -> bool:
    """True when a stored IC row was produced by a different definition.

    Legacy rows carry no hash; they are reported as not stale rather than
    guessing, and the next compute fills it in.
    """
    if not stored_hash:
        return False
    return analysis_cache.hash_parts(str(expression or "").strip()) != stored_hash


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
    batch_id: str = "",
    source: str = "",
    market: str = "",
    universe: str = "",
    interval: str = "1d",
    sort_by: str = "factor_name",
    sort_dir: str = "asc",
    include_deleted: bool = False,
):
    """List factors from factor_registry with filter, search, sort, and pagination.

    All filter params are exact-match (CSV = OR). `q` does a substring search
    across factor_name, description, tags, theoretical_basis, reference, author.
    `sort_by` accepts: factor_name, author, category, status, tier, submission_status,
    computation_cost_hint, license, created_at, ic_mean, ic_ir, ic_positive_ratio.
    The IC columns are aggregated for the requested market/universe/interval in
    the same query, so a page can be sorted server-side without loading every
    factor. `interval=""` means every stored interval; the default is `1d`.
    `sort_dir` is asc or desc.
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
        "ic_mean": "m.ic_mean",
        "ic_ir": "m.ic_ir",
        "ic_positive_ratio": "m.ic_positive_ratio",
    }
    sort_col = sort_cols.get(sort_by, "factor_name")
    sort_direction = "DESC" if sort_dir.lower() == "desc" else "ASC"
    nulls = "NULLS LAST" if sort_by in {"ic_mean", "ic_ir", "ic_positive_ratio"} else ""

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

    if batch_id.strip():
        conds.append("factor_registry.batch_id = %s")
        params.append(batch_id.strip())
    if source.strip():
        conds.append("factor_registry.source = %s")
        params.append(source.strip())

    if q.strip():
        like = f"%{q.strip()}%"
        conds.append(
            "(factor_registry.factor_name ILIKE %s OR factor_registry.description ILIKE %s "
            "OR factor_registry.tags::text ILIKE %s OR factor_registry.theoretical_basis ILIKE %s "
            "OR factor_registry.reference ILIKE %s OR factor_registry.author ILIKE %s)"
        )
        params.extend([like] * 6)

    where = "WHERE " + " AND ".join(conds)

    total_row = query(f"SELECT COUNT(*) AS n FROM factor_registry {where}", tuple(params))
    total = int((total_row[0] if total_row else {}).get("n") or 0)

    metric_params = [market, market, universe, universe, interval, interval]
    sql_params = metric_params + list(params) + [limit, offset]
    rows = query(
        f"SELECT factor_registry.factor_id, factor_registry.factor_name, factor_registry.category, "
        f"factor_registry.description, factor_registry.status, factor_registry.tier, "
        f"factor_registry.source, factor_registry.factor_type, factor_registry.expression, "
        f"factor_registry.mined_by, factor_registry.mined_at, "
        f"factor_registry.miner_config_hash, factor_registry.batch_id, "
        f"factor_registry.author, factor_registry.expected_direction, factor_registry.forward_period, "
        f"factor_registry.submission_status, factor_registry.tags, factor_registry.rebalance_frequency, "
        f"factor_registry.computation_cost_hint, factor_registry.license, factor_registry.created_at, "
        f"factor_registry.deleted_at, factor_registry.current_version, "
        f"m.ic_mean, m.ic_std, m.ic_ir, "
        f"m.ic_positive_ratio, m.date_count, m.symbol_count, m.computed_at, "
        f"m.version AS ic_version, m.expression_hash AS ic_expression_hash "
        f"FROM factor_registry "
        f"LEFT JOIN ("
        f" SELECT factor_name, "
        f" SUM(ic_mean * symbol_count) / NULLIF(SUM(symbol_count), 0) AS ic_mean, "
        f" SUM(ic_std * symbol_count) / NULLIF(SUM(symbol_count), 0) AS ic_std, "
        f" AVG(ic_ir) FILTER (WHERE symbol_count > 0) AS ic_ir, "
        f" AVG(ic_positive_ratio) FILTER (WHERE symbol_count > 0) AS ic_positive_ratio, "
        f" MAX(date_count) AS date_count, MAX(symbol_count) AS symbol_count, "
        f" MAX(computed_at) AS computed_at, MAX(version) AS version, "
        f" MAX(expression_hash) AS expression_hash "
        f" FROM factor_ic_metrics "
        f" WHERE (%s = '' OR market = %s) AND (%s = '' OR universe = %s) "
        f"   AND (%s = '' OR interval = %s) "
        f" GROUP BY factor_name"
        f") m ON m.factor_name = factor_registry.factor_name "
        f"{where} ORDER BY {sort_col} {sort_direction} {nulls}, factor_registry.factor_name ASC "
        f"LIMIT %s OFFSET %s",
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
            "mined_at": str(r["mined_at"]) if r.get("mined_at") else None,
            "miner_config_hash": r.get("miner_config_hash") or "",
            "batch_id": r.get("batch_id") or "",
            "author": r.get("author") or "",
            "expected_direction": r.get("expected_direction") or "higher_is_long",
            "forward_period": int(r.get("forward_period") or 1),
            "submission_status": r.get("submission_status") or "pending",
            "tags": _json_list(r.get("tags")),
            "rebalance_frequency": r.get("rebalance_frequency") or "daily",
            "computation_cost_hint": r.get("computation_cost_hint") or "low",
            "license": r.get("license") or "internal",
            "created_at": str(r["created_at"]) if r["created_at"] else None,
            "deleted_at": str(r["deleted_at"]) if r.get("deleted_at") else None,
            "ic_mean": round(float(r["ic_mean"]), 4) if r.get("ic_mean") is not None else None,
            "ic_std": round(float(r["ic_std"]), 4) if r.get("ic_std") is not None else None,
            "ic_ir": round(float(r["ic_ir"]), 2) if r.get("ic_ir") is not None else None,
            "ic_positive_ratio": round(float(r["ic_positive_ratio"]), 4)
            if r.get("ic_positive_ratio") is not None
            else None,
            "date_count": int(r["date_count"]) if r.get("date_count") is not None else None,
            "symbol_count": int(r["symbol_count"]) if r.get("symbol_count") is not None else None,
            "computed_at": str(r["computed_at"]) if r.get("computed_at") else None,
            "current_version": int(r.get("current_version") or 1),
            "ic_version": int(r["ic_version"]) if r.get("ic_version") is not None else None,
            "ic_stale": _ic_is_stale(r.get("expression") or "", r.get("ic_expression_hash")),
        } for r in rows],
        "authors": [
            row["author"]
            for row in query(
                "SELECT DISTINCT author FROM factor_registry "
                "WHERE deleted_at IS NULL AND author <> '' ORDER BY author"
            )
        ],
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
    _=Depends(require_scope(SCOPE_FACTOR_WRITE)),
):
    """Register a new factor with its expression and submission metadata.

    The expression is parsed with the same engine the compute path uses, so an
    unknown operator, function or field is rejected here instead of becoming a
    factor that can never be computed. Market-specific field availability is
    still resolved at compute time.
    """
    from backend.core.db import execute, execute_one

    expression = expression.strip()
    if not expression:
        raise HTTPException(status_code=400, detail="expression must not be empty")
    try:
        compile_expression(expression)
    except ExpressionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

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

    existing = execute_one(
        "SELECT factor_id, deleted_at FROM factor_registry WHERE factor_name = %s", (factor_name,)
    )
    if existing and not existing.get("deleted_at"):
        return {"status": "exists", "factor_name": factor_name, "id": existing["factor_id"]}

    proc_list = [p.strip() for p in processors.split(",") if p.strip()]
    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    unknown = [p for p in proc_list if p not in SUPPORTED_PROCESSORS]
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"unknown processor(s): {unknown}; supported: {list(SUPPORTED_PROCESSORS)}",
        )

    registered_by = current_project(request) or current_user()
    source_detail = {
        "source_type": source,
        "registered_at": datetime.now().isoformat(),
        "registered_by": registered_by,
    }

    if existing:
        # Re-registering a soft-deleted factor restores it and applies the new
        # definition, instead of looking like a collision the operator cannot clear.
        execute(
            "UPDATE factor_registry SET expression = %s, processors = %s, category = %s, "
            "description = %s, source = %s, source_detail = %s, author = %s, "
            "expected_direction = %s, forward_period = %s, submission_status = 'pending', "
            "theoretical_basis = %s, reference = %s, tags = %s, rebalance_frequency = %s, "
            "computation_cost_hint = %s, license = %s, deleted_at = NULL, status = 'active', "
            "reviewer = NULL, review_notes = NULL, updated_at = NOW() "
            "WHERE factor_name = %s",
            (expression, proc_list, category, description, source, source_detail, registered_by,
             expected_direction, forward_period, theoretical_basis, reference, tag_list,
             rebalance_frequency, computation_cost_hint, license, factor_name),
        )
        definition_version = versions.record_definition(
            factor_name,
            expression,
            proc_list,
            forward_period,
            note="re-registered",
            actor=registered_by,
        )
        return {
            "status": "restored",
            "factor_name": factor_name,
            "id": existing["factor_id"],
            "expression": expression,
            "version": definition_version,
        }

    factor_id = f"FAC-{uuid.uuid4().hex[:8].upper()}"
    execute(
        "INSERT INTO factor_registry (factor_id, factor_name, category, description, source, source_detail, "
        "expression, processors, "
        "author, expected_direction, forward_period, submission_status, "
        "theoretical_basis, reference, tags, rebalance_frequency, "
        "computation_cost_hint, license) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, "
        "%s, %s, %s, 'pending', "
        "%s, %s, %s, %s, %s, %s)",
        (factor_id, factor_name, category, description, source, source_detail,
         expression, proc_list,
         registered_by, expected_direction, forward_period,
         theoretical_basis, reference, tag_list, rebalance_frequency,
         computation_cost_hint, license),
    )
    definition_version = versions.record_definition(
        factor_name,
        expression,
        proc_list,
        forward_period,
        note="initial",
        actor=registered_by,
    )
    return {
        "status": "created",
        "factor_name": factor_name,
        "id": factor_id,
        "expression": expression,
        "version": definition_version,
    }


@router.patch("/status/{factor_name}")
def update_factor_status(
    factor_name: str,
    status: str,
    _=Depends(require_scope(SCOPE_FACTOR_WRITE)),
):
    """Toggle factor status between active/inactive."""
    from backend.core.db import execute, query

    if status not in ("active", "inactive"):
        raise HTTPException(status_code=400, detail="status must be 'active' or 'inactive'")

    # Get old value for change log
    old = query("SELECT status FROM factor_registry WHERE factor_name = %s", (factor_name,))
    old_status = old[0]["status"] if old else None

    execute("UPDATE factor_registry SET status = %s, updated_at = NOW() WHERE factor_name = %s", (status, factor_name))

    # Log change
    with contextlib.suppress(Exception):
        execute(
            "INSERT INTO factor_change_log (factor_name, change_type, old_value, new_value) "
            "VALUES (%s, 'status', %s, %s)",
            (factor_name, {"status": old_status}, {"status": status}),
        )

    return {"factor_name": factor_name, "status": status}


class ExpressionBody(BaseModel):
    expression: str


@router.patch("/{factor_name}/expression")
def update_factor_expression(
    factor_name: str,
    body: ExpressionBody,
    _=Depends(require_scope(SCOPE_FACTOR_WRITE)),
):
    """Replace a factor's expression after validating it with the engine parser."""
    from backend.core.db import execute, query

    expression = body.expression.strip()
    if not expression:
        raise HTTPException(status_code=400, detail="expression must not be empty")
    try:
        compile_expression(expression)
    except ExpressionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    rows = query(
        "SELECT expression, processors, forward_period FROM factor_registry "
        "WHERE factor_name = %s AND deleted_at IS NULL",
        (factor_name,),
    )
    if not rows:
        raise HTTPException(status_code=404, detail=f"Factor '{factor_name}' not found")
    previous = rows[0].get("expression") or ""
    processors = _json_list(rows[0].get("processors"))
    forward_period = int(rows[0].get("forward_period") or 1)
    execute(
        "UPDATE factor_registry SET expression = %s, updated_at = NOW() WHERE factor_name = %s",
        (expression, factor_name),
    )
    definition_version = versions.record_definition(
        factor_name,
        expression,
        processors,
        forward_period,
        note="expression updated",
        actor=current_user(),
    )
    with contextlib.suppress(Exception):
        execute(
            "INSERT INTO factor_change_log (factor_name, change_type, old_value, new_value) "
            "VALUES (%s, 'expression', %s, %s)",
            (factor_name, {"expression": previous}, {"expression": expression}),
        )
    return {
        "factor_name": factor_name,
        "expression": expression,
        "status": "updated",
        "version": definition_version,
    }


@router.delete("/{factor_name}")
def delete_factor(
    factor_name: str,
    hard: bool = False,
    _=Depends(require_scope(SCOPE_FACTOR_WRITE)),
):
    """Soft-delete a factor (set deleted_at). Pass hard=true for permanent deletion."""

    from backend.core.db import execute, query

    rows = query("SELECT factor_id FROM factor_registry WHERE factor_name = %s AND deleted_at IS NULL", (factor_name,))
    if not rows:
        raise HTTPException(status_code=404, detail=f"Factor '{factor_name}' not found")

    if hard:
        # Permanent deletion — wrapped in transaction for atomicity
        from backend.core.db import transaction
        with transaction() as conn:
            for table in [
                'factor_analysis_cache',
                'factor_ic_timeseries',
                'factor_ic_metrics',
                'factor_versions',
                'factor_registry',
            ]:
                conn.execute(f"DELETE FROM {table} WHERE factor_name = %s", (factor_name,))
        return {"deleted": factor_name, "status": "ok", "hard": True}
    else:
        # Soft delete
        execute("UPDATE factor_registry SET deleted_at = NOW(), status = 'inactive' WHERE factor_name = %s", (factor_name,))
        return {"deleted": factor_name, "status": "ok", "hard": False, "note": "Factor soft-deleted. Use undo-delete to restore."}


@router.post("/{factor_name}/undo-delete")
def undo_delete_factor(
    factor_name: str,
    _=Depends(require_scope(SCOPE_FACTOR_WRITE)),
):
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
def set_factor_tier(
    factor_name: str,
    tier: str = Query(...),
    _=Depends(require_scope(SCOPE_FACTOR_WRITE)),
):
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
        (factor_name, {"tier": current}, {"tier": tier}),
    )
    return {"ok": True, "factor_name": factor_name, "from": current, "to": tier, "changed": True}


@router.post("/{factor_name}/submit")
def submit_factor(
    factor_name: str,
    _=Depends(require_scope(SCOPE_FACTOR_WRITE)),
):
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
        (factor_name, {"submission_status": current},
         {"submission_status": "pending", "submitted_by": current_user()},
         current_user()),
    )
    return {"factor_name": factor_name, "submission_status": "pending"}


@router.post("/{factor_name}/review")
def review_factor(
    factor_name: str,
    decision: str = Query(...),
    notes: str = "",
    _=Depends(require_scope(SCOPE_FACTOR_WRITE)),
):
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
         {"submission_status": current},
         {"submission_status": new_status, "reviewer": reviewer, "notes": notes},
         reviewer),
    )
    return {"factor_name": factor_name, "submission_status": new_status, "reviewer": reviewer}


@router.get("/metrics/summary")
def metrics_summary(market: str = "", universe: str = "", interval: str = ""):
    """IC summary for every factor at once.

    The list page needs a metric per row; asking for the detail endpoint once
    per factor turned a 158-row page into 158 round trips. The numbers mirror
    what the detail endpoint aggregates (symbol-count weighted IC, mean ICIR
    and hit rate over the stored libraries). ``interval=""`` means every stored
    interval; the list passes ``1d`` explicitly.
    """
    from backend.core.db import query

    rows = query(
        "SELECT factor_name, "
        "SUM(ic_mean * symbol_count) / NULLIF(SUM(symbol_count), 0) AS ic_mean, "
        "AVG(ic_ir) FILTER (WHERE symbol_count > 0) AS ic_ir, "
        "AVG(ic_positive_ratio) FILTER (WHERE symbol_count > 0) AS hit_rate, "
        "COUNT(*) AS n_libraries, "
        "(ARRAY_AGG(ic_mean ORDER BY ABS(ic_mean) DESC))[1] AS best_ic "
        "FROM factor_ic_metrics "
        "WHERE (%s = '' OR market = %s) AND (%s = '' OR universe = %s) "
        "  AND (%s = '' OR interval = %s) "
        "GROUP BY factor_name",
        (market, market, universe, universe, interval, interval),
    )
    out = {}
    for row in rows:
        out[row["factor_name"]] = {
            "ic_mean": round(float(row["ic_mean"]), 4) if row["ic_mean"] is not None else None,
            "ic_ir": round(float(row["ic_ir"]), 2) if row["ic_ir"] is not None else 0.0,
            "ic_positive_ratio": round(float(row["hit_rate"]), 4) if row["hit_rate"] is not None else None,
            "best_ic": round(float(row["best_ic"]), 4) if row["best_ic"] is not None else None,
            "n_libraries": int(row["n_libraries"] or 0),
        }
    return {"metrics": out, "market": market, "universe": universe, "interval": interval}


@router.get("/{factor_name}/versions")
def list_factor_versions(factor_name: str, _=Depends(require_scope(SCOPE_READ))):
    """Definition history for one factor, newest first."""
    from backend.core.db import execute_one

    row = execute_one(
        "SELECT current_version FROM factor_registry "
        "WHERE factor_name = %s AND deleted_at IS NULL",
        (factor_name,),
    )
    if not row:
        raise HTTPException(status_code=404, detail=f"Factor '{factor_name}' not found")
    return {
        "factor_name": factor_name,
        "current_version": int(row.get("current_version") or 1),
        "versions": versions.list_versions(factor_name),
    }


@router.post("/{factor_name}/versions/{version}/restore")
def restore_factor_version(
    factor_name: str,
    version: int,
    _=Depends(require_scope(SCOPE_FACTOR_WRITE)),
):
    """Restore an older definition; the restore itself becomes a new version."""
    from backend.core.db import execute

    try:
        result = versions.restore_version(factor_name, version, current_user())
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    with contextlib.suppress(Exception):
        execute(
            "INSERT INTO factor_change_log (factor_name, change_type, old_value, new_value, changed_by) "
            "VALUES (%s, 'version_restore', %s, %s, %s)",
            (
                factor_name,
                {"version": int(version)},
                {"version": result["version"], "changed": result["changed"]},
                current_user(),
            ),
        )
    return result


@router.get("/{factor_name}")
def get_factor_detail(factor_name: str, interval: str = ""):
    """Get factor metadata + per-market IC results. Must be last — catch-all.

    ``interval=""`` returns every stored interval; the list passes the interval
    it is showing so the detail does not mix 1d and 1H rows.
    """
    from backend.core.db import query

    rows = query(
        "SELECT factor_id, factor_name, category, description, status, tier, source, factor_type, expression, "
        "mined_by, mined_at, miner_config_hash, batch_id, "
        "author, expected_direction, forward_period, submission_status, reviewer, review_notes, "
        "theoretical_basis, reference, tags, rebalance_frequency, computation_cost_hint, license, "
        "current_version, created_at, deleted_at "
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
        "tags": _json_list(r.get("tags")),
        "rebalance_frequency": r.get("rebalance_frequency") or "daily",
        "computation_cost_hint": r.get("computation_cost_hint") or "low",
        "license": r.get("license") or "internal",
        "current_version": int(r.get("current_version") or 1),
        "created_at": str(r["created_at"]) if r.get("created_at") else None,
        "deleted_at": str(r.get("deleted_at")) if r.get("deleted_at") else None,
        "computed_at": None,
    }

    lib_rows = query(
        "SELECT market, universe, interval, version, expression_hash, "
        "ic_mean, ic_ir, ic_positive_ratio, "
        "symbol_count, date_count, computed_at "
        "FROM factor_ic_metrics "
        "WHERE factor_name = %s AND (%s = '' OR interval = %s) "
        "ORDER BY ABS(ic_mean) DESC NULLS LAST",
        (factor_name, interval, interval),
    )

    fid_row = query("SELECT factor_id FROM factor_registry WHERE factor_name = %s", (factor_name,))
    fid_value = (fid_row[0]["factor_id"] if fid_row else None) or f"FAC-{factor_name}"
    name_to_id = {factor_name: fid_value}  # Only need current factor's ID

    libraries: list[dict[str, Any]] = []
    total_ic_sum = 0.0
    total_weight = 0
    for lr in (lib_rows or []):
        ic_mean = float(lr["ic_mean"])
        n = int(lr["symbol_count"])
        pool_name = lr["universe"] or ""
        library_interval = lr.get("interval") or "1d"
        libraries.append({
            "library_id": "",
            "factor_id": name_to_id.get(factor_name, f"FAC-{factor_name}"),
            "analysis_id": f"IC-{lr['market']}-{pool_name}-{library_interval}-{factor_name}",
            "name": f"{lr['market']} / {pool_name or 'all'} / {library_interval}",
            "market": lr["market"],
            "universe": pool_name,
            "interval": library_interval,
            "version": int(lr.get("version") or 1),
            "ic_stale": _ic_is_stale(expression, lr.get("expression_hash")),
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
        all_ics = [float(lr["ic_mean"]) for lr in libraries if lr["symbol_count"] > 0]
        all_irs = [float(lr["ic_ir"]) for lr in libraries if lr["symbol_count"] > 0]
        all_hits = [float(lr["ic_positive_ratio"]) for lr in libraries if lr["symbol_count"] > 0]
        ic_summary = {
            "ic_mean": weighted_ic,
            "ic_ir": round(sum(all_irs) / len(all_irs) if all_irs else 0, 2),
            "hit_rate": round(sum(all_hits) / len(all_hits) if all_hits else 0, 4),
            "n_libraries": len(libraries),
            "best_ic": round(max(all_ics, key=abs) if all_ics else 0, 4),
        }

    rank = None
    all_factors_ic = query(
        "SELECT factor_name, MAX(ABS(ic_mean)) as abs_ic "
        "FROM factor_ic_metrics WHERE (%s = '' OR interval = %s) "
        "GROUP BY factor_name",
        (interval, interval),
    )
    if all_factors_ic:
        ranked = sorted(all_factors_ic, key=lambda r: float(r["abs_ic"]), reverse=True)
        for idx, row in enumerate(ranked):
            if row["factor_name"] == factor_name:
                rank = idx + 1
                break

    # Coverage counts come from the IC summary recorded at compute time; the factor's
    # values are no longer stored. Universes nest (csi300 ⊂ all), so report the widest
    # one rather than summing overlapping universes. Market is part of the row, so
    # asset classes never mix.
    coverage = None
    cv_rows = query(
        "SELECT symbol_count, date_count, total_values FROM factor_ic_metrics "
        "WHERE factor_name = %s AND total_values > 0 AND (%s = '' OR interval = %s) "
        "ORDER BY symbol_count DESC LIMIT 1",
        (factor_name, interval, interval),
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

    return {
        "factor": detail,
        "libraries": libraries,
        "ic_summary": ic_summary,
        "rank": rank,
        "coverage": coverage,
    }
