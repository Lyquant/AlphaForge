"""Cross-project ingest — batch register and IC summary push.

These endpoints are how AlphaGPT / AlphaGen / external compute runs register
factors and push IC summaries into the registry. They are mounted on both
local and cloud deployments (compute_enabled does not gate them).

Idempotency: every request carries a `batch_id`. A repeated batch_id with the
same factor_name is a no-op (returns the prior result). A repeated batch_id
that targets a different factor_name is rejected, so a batch cannot silently
overwrite an existing factor.

Order protocol: callers should call /batch before /{factor_name}/ic, because
ingest needs the factor row to exist.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from backend.auth_tokens import SCOPE_INGEST, SCOPE_REGISTER, current_project, require_scope
from backend.factors.services import current_user

logger = logging.getLogger(__name__)
router = APIRouter()


# ── Pydantic models ────────────────────────────────────────────────────────


class BatchFactorItem(BaseModel):
    factor_name: str = Field(min_length=1, max_length=128)
    expression: str = Field(min_length=1)
    category: str = "other"
    description: str = ""
    source: str = "manual"
    mined_by: str = ""
    mined_at: str = ""
    miner_config_hash: str = ""
    author: str = ""
    expected_direction: str = "higher_is_long"
    forward_period: int = Field(default=1, ge=1)
    theoretical_basis: str = ""
    reference: str = ""
    tags: list[str] = Field(default_factory=list)
    rebalance_frequency: str = "daily"
    computation_cost_hint: str = "low"
    license: str = "internal"


class BatchRegisterRequest(BaseModel):
    batch_id: str = Field(default_factory=lambda: str(uuid.uuid4()), min_length=1, max_length=64)
    factors: list[BatchFactorItem] = Field(min_length=1, max_length=500)


class BatchRegisterResult(BaseModel):
    factor_name: str
    status: str  # created | exists | rejected
    reason: str = ""
    id: str = ""


class BatchRegisterResponse(BaseModel):
    batch_id: str
    total: int
    created: int
    skipped: int
    rejected: int
    results: list[BatchRegisterResult]


class IcSeriesPoint(BaseModel):
    date: str
    ic_value: float


class IcIngestRequest(BaseModel):
    batch_id: str = Field(min_length=1, max_length=64)
    stock_pool: str = "all"
    ic_mean: float
    ic_std: float = 0.0
    ic_ir: float = 0.0
    ic_positive_ratio: float = 0.0
    symbol_count: int = 0
    date_count: int = 0
    total_values: int = 0
    computed_at: str = ""
    ic_series: list[IcSeriesPoint] = Field(default_factory=list)


# ── Helpers ────────────────────────────────────────────────────────────────


def _validate_batch_id(batch_id: str) -> str:
    """Loose batch_id check — accept any non-empty string up to 64 chars.
    Reject obvious injection attempts (whitespace, control chars, semicolons)."""
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 or c == ";" for c in batch_id):
        raise HTTPException(status_code=400, detail="batch_id contains illegal characters")
    return batch_id


def _resolve_eval_env() -> tuple[str, str, list[str]]:
    """Resolve provider uri / qlib version / known fields for the registration row.

    On cloud these are empty (no Qlib); on local they reflect the local store.
    """
    from backend.factors import market_data

    try:
        provider = market_data.provider_uri()
    except market_data.QlibStoreUnavailable:
        provider = ""
    try:
        qlib_ver = market_data.qlib_version()
    except Exception:
        qlib_ver = ""
    return provider, qlib_ver, market_data.store_fields()


# ── Batch register ─────────────────────────────────────────────────────────


@router.post("/batch", response_model=BatchRegisterResponse)
def batch_register(body: BatchRegisterRequest, request: Request, _=Depends(require_scope(SCOPE_REGISTER))):
    """Register a batch of factors in one call. Idempotent on batch_id."""
    from backend.core.db import execute, execute_one, query

    batch_id = _validate_batch_id(body.batch_id)
    results: list[dict] = []
    created = skipped = rejected = 0

    # Idempotency: find any prior results for this batch_id before doing writes.
    prior = query(
        "SELECT factor_name, factor_id FROM factor_registry WHERE batch_id = %s",
        (batch_id,),
    )
    prior_names = {r["factor_name"]: r["factor_id"] for r in (prior or [])}

    if prior_names:
        prior_set = set(prior_names)
        new_set = {item.factor_name for item in body.factors}
        if prior_set != new_set:
            # Same batch_id used for a different factor set — reject to avoid
            # silent overwrites. The client must mint a fresh batch_id for new
            # work.
            only_prior = prior_set - new_set
            only_new = new_set - prior_set
            raise HTTPException(
                status_code=409,
                detail=(
                    f"batch_id '{batch_id}' reused with a different factor set. "
                    f"Prior factors: {sorted(only_prior)[:5]}{'...' if len(only_prior) > 5 else ''}; "
                    f"new factors: {sorted(only_new)[:5]}{'...' if len(only_new) > 5 else ''}. "
                    f"Use a new batch_id."
                ),
            )

    eval_provider, eval_qlib_version, eval_fields = _resolve_eval_env()
    registered_by = current_project(request) or current_user()

    for item in body.factors:
        if item.factor_name in prior_names:
            results.append({
                "factor_name": item.factor_name,
                "status": "exists",
                "id": prior_names[item.factor_name],
            })
            skipped += 1
            continue

        existing = execute_one(
            "SELECT factor_id FROM factor_registry WHERE factor_name = %s",
            (item.factor_name,),
        )
        if existing:
            results.append({
                "factor_name": item.factor_name,
                "status": "exists",
                "reason": "registered in a prior batch or via single register",
                "id": existing["factor_id"],
            })
            skipped += 1
            continue

        factor_id = f"FAC-{uuid.uuid4().hex[:8].upper()}"
        source_detail = json.dumps({
            "source_type": item.source,
            "registered_at": datetime.now().isoformat(),
            "registered_by": registered_by,
            "batch_id": batch_id,
            "mined_by": item.mined_by,
            "miner_config_hash": item.miner_config_hash,
        })
        try:
            execute(
                "INSERT INTO factor_registry ("
                "factor_id, factor_name, category, description, source, source_detail, "
                "batch_id, mined_by, mined_at, miner_config_hash, "
                "expression, processors, eval_provider, eval_qlib_version, eval_fields, "
                "author, expected_direction, forward_period, submission_status, "
                "theoretical_basis, reference, tags, rebalance_frequency, "
                "computation_cost_hint, license"
                ") VALUES ("
                "%s, %s, %s, %s, %s, %s, "
                "%s, %s, %s, %s, "
                "%s, %s, %s, %s, %s, "
                "%s, %s, %s, 'pending', "
                "%s, %s, %s, %s, %s, %s"
                ")",
                (
                    factor_id, item.factor_name, item.category, item.description,
                    item.source, source_detail,
                    batch_id, item.mined_by, item.mined_at or None, item.miner_config_hash,
                    item.expression, json.dumps([]), eval_provider, eval_qlib_version,
                    json.dumps(eval_fields),
                    item.author or registered_by, item.expected_direction, item.forward_period,
                    item.theoretical_basis, item.reference, json.dumps(item.tags),
                    item.rebalance_frequency, item.computation_cost_hint, item.license,
                ),
            )
            results.append({
                "factor_name": item.factor_name,
                "status": "created",
                "id": factor_id,
            })
            created += 1
        except Exception as e:
            logger.warning("batch_register insert failed for %s: %s", item.factor_name, e)
            results.append({
                "factor_name": item.factor_name,
                "status": "rejected",
                "reason": str(e),
            })
            rejected += 1

    logger.info(
        "batch_register batch_id=%s created=%d skipped=%d rejected=%d by=%s",
        batch_id, created, skipped, rejected, registered_by,
    )

    return BatchRegisterResponse(
        batch_id=batch_id,
        total=len(body.factors),
        created=created,
        skipped=skipped,
        rejected=rejected,
        results=[BatchRegisterResult(**r) for r in results],
    )


# ── IC summary ingest ──────────────────────────────────────────────────────


@router.put("/{factor_name}/ic")
def ingest_ic(factor_name: str, body: IcIngestRequest, request: Request, _=Depends(require_scope(SCOPE_INGEST))):
    """Push a pre-computed IC summary for one (factor, market) pair.

    Replaces the factor_ic_metrics row. Optional ic_series populates
    factor_ic_timeseries. Idempotent on (factor_name, stock_pool, batch_id).
    """
    from backend.core.db import _connection, execute, execute_one, execute_values

    batch_id = _validate_batch_id(body.batch_id)

    factor = execute_one(
        "SELECT factor_id FROM factor_registry WHERE factor_name = %s AND deleted_at IS NULL",
        (factor_name,),
    )
    if not factor:
        raise HTTPException(
            status_code=404,
            detail=f"Factor '{factor_name}' not found. Register it via POST /batch first.",
        )

    # Idempotency: if the (factor, market, batch_id) tuple was already ingested,
    # return the existing row without rewriting.
    existing = execute_one(
        "SELECT ic_mean, ic_std, ic_ir, ic_positive_ratio, symbol_count, date_count, total_values, computed_at "
        "FROM factor_ic_metrics WHERE factor_name = %s AND stock_pool = %s AND ingest_batch_id = %s",
        (factor_name, body.stock_pool, batch_id),
    )
    if existing:
        return {
            "factor_name": factor_name,
            "stock_pool": body.stock_pool,
            "batch_id": batch_id,
            "status": "exists",
            "metrics": existing,
        }

    execute(
        "INSERT INTO factor_ic_metrics ("
        "factor_name, stock_pool, ic_mean, ic_std, ic_ir, ic_positive_ratio, "
        "symbol_count, date_count, total_values, ingest_batch_id, computed_at"
        ") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, COALESCE(NULLIF(%s, ''), datetime('now'))) "
        "ON CONFLICT (factor_name, stock_pool) DO UPDATE SET "
        "ic_mean=EXCLUDED.ic_mean, ic_std=EXCLUDED.ic_std, ic_ir=EXCLUDED.ic_ir, "
        "ic_positive_ratio=EXCLUDED.ic_positive_ratio, "
        "symbol_count=EXCLUDED.symbol_count, date_count=EXCLUDED.date_count, "
        "total_values=EXCLUDED.total_values, ingest_batch_id=EXCLUDED.ingest_batch_id, "
        "computed_at=EXCLUDED.computed_at",
        (
            factor_name, body.stock_pool, body.ic_mean, body.ic_std, body.ic_ir,
            body.ic_positive_ratio, body.symbol_count, body.date_count, body.total_values,
            batch_id, body.computed_at,
        ),
    )

    series_written = 0
    if body.ic_series:
        rows = [
            (factor_name, body.stock_pool, p.date, float(p.ic_value))
            for p in body.ic_series
        ]
        with _connection() as conn:
            with conn.cursor() as cur:
                execute_values(
                    cur,
                    "INSERT INTO factor_ic_timeseries (factor_name, stock_pool, date, ic_value) "
                    "VALUES %s ON CONFLICT (factor_name, stock_pool, date) DO UPDATE SET ic_value=EXCLUDED.ic_value",
                    rows,
                    page_size=5000,
                )
            conn.commit()
        series_written = len(rows)

    logger.info(
        "ingest_ic factor=%s market=%s batch_id=%s series=%d by=%s",
        factor_name, body.stock_pool, batch_id, series_written,
        current_project(request) or current_user(),
    )

    return {
        "factor_name": factor_name,
        "stock_pool": body.stock_pool,
        "batch_id": batch_id,
        "status": "ingested",
        "series_written": series_written,
    }
