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

import logging
import uuid
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from backend.auth_tokens import SCOPE_FACTOR_WRITE, SCOPE_INGEST, current_project, require_scope
from backend.factors.engine import analysis_cache
from backend.factors.engine.parser import compile_expression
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
    market: str = "cn_a"
    universe: str = "all"
    interval: str = "1d"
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


def _parse_timestamp(value: str | None) -> datetime | None:
    """Parse an optional ISO-8601 timestamp into a datetime for a timestamptz column."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=400, detail=f"invalid ISO-8601 timestamp: {value!r}") from None


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"invalid ISO date: {value!r}") from None


# ── Batch register ─────────────────────────────────────────────────────────


@router.post("/batch", response_model=BatchRegisterResponse)
def batch_register(body: BatchRegisterRequest, request: Request, _=Depends(require_scope(SCOPE_FACTOR_WRITE))):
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
        source_detail = {
            "source_type": item.source,
            "registered_at": datetime.now().isoformat(),
            "registered_by": registered_by,
            "batch_id": batch_id,
            "mined_by": item.mined_by,
            "miner_config_hash": item.miner_config_hash,
        }
        try:
            compile_expression(item.expression)
            execute(
                "INSERT INTO factor_registry ("
                "factor_id, factor_name, category, description, source, source_detail, "
                "batch_id, mined_by, mined_at, miner_config_hash, "
                "expression, processors, "
                "author, expected_direction, forward_period, submission_status, "
                "theoretical_basis, reference, tags, rebalance_frequency, "
                "computation_cost_hint, license"
                ") VALUES ("
                "%s, %s, %s, %s, %s, %s, "
                "%s, %s, %s, %s, "
                "%s, %s, "
                "%s, %s, %s, 'pending', "
                "%s, %s, %s, %s, %s, %s"
                ")",
                (
                    factor_id, item.factor_name, item.category, item.description,
                    item.source, source_detail,
                    batch_id, item.mined_by, _parse_timestamp(item.mined_at), item.miner_config_hash,
                    item.expression, [],
                    item.author or registered_by, item.expected_direction, item.forward_period,
                    item.theoretical_basis, item.reference, item.tags,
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
    """Push a pre-computed IC summary for one (factor, market, universe, interval).

    Replaces the factor_ic_metrics row. Optional ic_series populates
    factor_ic_timeseries. Idempotent on (factor_name, market, universe, interval, batch_id).
    """
    from backend.markets import spec as market_spec

    try:
        market = market_spec.get_market(body.market).key
        interval = market_spec.check_interval(market, body.interval or "1d")
    except market_spec.MarketError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    universe = body.universe
    from backend.core.db import execute, execute_one, execute_values, transaction

    batch_id = _validate_batch_id(body.batch_id)

    factor = execute_one(
        "SELECT factor_id, expression, processors, current_version FROM factor_registry "
        "WHERE factor_name = %s AND deleted_at IS NULL",
        (factor_name,),
    )
    if not factor:
        raise HTTPException(
            status_code=404,
            detail=f"Factor '{factor_name}' not found. Register it via POST /batch first.",
        )

    expression = str(factor.get("expression") or "").strip()
    processors = factor.get("processors") or []
    if isinstance(processors, str):
        import json

        try:
            processors = json.loads(processors)
        except ValueError:
            processors = []
    expression_hash = analysis_cache.hash_parts(expression)
    processors_hash = analysis_cache.hash_parts(",".join(str(v) for v in processors))
    definition_version = int(factor.get("current_version") or 1)

    # Idempotency: if the (factor, market, batch_id) tuple was already ingested,
    # return the existing row without rewriting.
    existing = execute_one(
        "SELECT ic_mean, ic_std, ic_ir, ic_positive_ratio, symbol_count, date_count, total_values, computed_at "
        "FROM factor_ic_metrics WHERE factor_name = %s AND market = %s AND universe = %s "
        "AND interval = %s AND ingest_batch_id = %s",
        (factor_name, market, universe, interval, batch_id),
    )
    if existing:
        return {
            "factor_name": factor_name,
            "market": market,
            "universe": universe,
            "interval": interval,
            "batch_id": batch_id,
            "status": "exists",
            "metrics": existing,
        }

    execute(
        "INSERT INTO factor_ic_metrics ("
        "factor_name, market, universe, interval, version, expression_hash, processors_hash, "
        "ic_mean, ic_std, ic_ir, ic_positive_ratio, "
        "symbol_count, date_count, total_values, ingest_batch_id, computed_at"
        ") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, COALESCE(%s, NOW())) "
        "ON CONFLICT (factor_name, market, universe, interval) DO UPDATE SET "
        "version=EXCLUDED.version, expression_hash=EXCLUDED.expression_hash, "
        "processors_hash=EXCLUDED.processors_hash, "
        "ic_mean=EXCLUDED.ic_mean, ic_std=EXCLUDED.ic_std, ic_ir=EXCLUDED.ic_ir, "
        "ic_positive_ratio=EXCLUDED.ic_positive_ratio, "
        "symbol_count=EXCLUDED.symbol_count, date_count=EXCLUDED.date_count, "
        "total_values=EXCLUDED.total_values, ingest_batch_id=EXCLUDED.ingest_batch_id, "
        "computed_at=EXCLUDED.computed_at",
        (
            factor_name, market, universe, interval, definition_version,
            expression_hash, processors_hash,
            body.ic_mean, body.ic_std, body.ic_ir,
            body.ic_positive_ratio, body.symbol_count, body.date_count, body.total_values,
            batch_id, _parse_timestamp(body.computed_at),
        ),
    )

    series_written = 0
    if body.ic_series:
        rows = [
            (
                factor_name,
                market,
                universe,
                interval,
                definition_version,
                expression_hash,
                _parse_date(p.date),
                float(p.ic_value),
            )
            for p in body.ic_series
        ]
        with transaction() as conn:
            execute_values(
                conn.cursor(),
                "INSERT INTO factor_ic_timeseries "
                "(factor_name, market, universe, interval, version, expression_hash, date, ic_value) "
                "VALUES %s ON CONFLICT (factor_name, market, universe, interval, date) "
                "DO UPDATE SET ic_value=EXCLUDED.ic_value, version=EXCLUDED.version, "
                "expression_hash=EXCLUDED.expression_hash",
                rows,
                page_size=5000,
            )
        series_written = len(rows)

    logger.info(
        "ingest_ic factor=%s market=%s universe=%s interval=%s batch_id=%s series=%d by=%s",
        factor_name, market, universe, interval, batch_id, series_written,
        current_project(request) or current_user(),
    )

    return {
        "factor_name": factor_name,
        "market": market,
        "universe": universe,
        "interval": interval,
        "batch_id": batch_id,
        "status": "ingested",
        "series_written": series_written,
    }
