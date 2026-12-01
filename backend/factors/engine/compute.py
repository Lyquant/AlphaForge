"""Background factor computation, job state and IC persistence.

Job mechanics (claim, fencing, heartbeat, reaper, cancel) live in
``backend/core/jobs.py`` so the data-sync jobs use exactly the same rules.
"""

from __future__ import annotations

import logging
import os
from datetime import date

from backend.core import jobs, worker
from backend.core.db import execute_values, query, transaction
from backend.factors.engine import analysis_cache
from backend.factors.engine.ast import fields, forward_lookahead, lookback
from backend.factors.engine.errors import ComputeCancelled
from backend.factors.engine.evaluation import ic_series, report, summarize_ic
from backend.factors.engine.evaluator import evaluate_frame
from backend.factors.engine.panel import load_panel
from backend.factors.engine.parser import compile_expression
from backend.factors.engine.processors import apply_processors
from backend.markets import spec as market_spec

logger = logging.getLogger(__name__)

_STALE_SECONDS = int(os.getenv("COMPUTE_STALE_SECONDS", "120"))
_JOB_TIMEOUT_SECONDS = int(os.getenv("COMPUTE_JOB_TIMEOUT_SECONDS", "7200"))
_REAP_INTERVAL = 10.0
_JOB_TYPES = ("all", "single", "missing")

# Kept for the routes' import; the shared implementation raises this.
ComputeConflict = jobs.JobConflict


def active_job() -> dict | None:
    rows = jobs.job_rows(status="active", types=_JOB_TYPES, limit=1)
    return rows[0] if rows else None


def reclaim_stale() -> int:
    """Fail or requeue factor jobs whose worker stopped heartbeating."""
    return jobs.reclaim_stale_jobs(
        _STALE_SECONDS, _JOB_TIMEOUT_SECONDS, job_types=_JOB_TYPES
    )


def enqueue(
    job_type: str,
    market: str,
    universe: str = "all",
    interval: str = "1d",
    factor_name: str = "",
    start_date: date | None = None,
    end_date: date | None = None,
    with_analysis: bool = False,
) -> dict:
    """Insert a queued job; a worker picks it up (or runs it inline in dev)."""
    reclaim_stale()
    job_id = jobs.new_job_id(f"cj-{job_type}")
    result = jobs.enqueue_job(
        job_id,
        job_type,
        factor_name=factor_name,
        market=market,
        start_date=start_date,
        end_date=end_date,
        with_analysis=with_analysis,
        params={"universe": universe, "interval": interval},
        priority=100,
    )
    worker.submit(job_id)
    return result


def cancel_active() -> dict | None:
    job = active_job()
    return jobs.cancel_job(str(job["id"])) if job else None


def _log(job_id: str, message: str, level: str = "info") -> None:
    jobs.log_job(job_id, message, level)


def _cancel_checker(job_id: str):
    def _check() -> bool:
        if jobs.throttle(f"cancel:{job_id}", 2.0):
            return jobs.cancel_requested(job_id)
        return False

    return _check


def _universe(job: dict) -> str:
    params = job.get("params") or {}
    return str(params.get("universe") or job.get("universe") or "all")


def _interval(job: dict) -> str:
    params = job.get("params") or {}
    return str(params.get("interval") or job.get("interval") or "1d")


def _processor_names(row: dict) -> list[str]:
    value = row.get("processors") or []
    if isinstance(value, str):
        import json

        try:
            value = json.loads(value)
        except ValueError:
            return []
    return [str(v) for v in value] if isinstance(value, list) else []


def _store_analysis(
    row: dict,
    name: str,
    job: dict,
    panel,
    values,
    period: int,
) -> None:
    """Persist the full analysis report so the detail view never recomputes it."""
    try:
        report_payload = report(
            factor=values,
            close=panel.close(),
            forward_period=period,
            bars_per_year=market_spec.periods_per_year(job["market"], _interval(job)),
        )
        payload = analysis_cache.build_payload(
            name,
            job["market"],
            _universe(job),
            period,
            row,
            row["expression"].strip(),
            report_payload,
            len(panel.columns),
            interval=_interval(job),
        )
        start, end = analysis_cache.resolve_window(
            job["market"], _interval(job), job.get("start_date"), job.get("end_date")
        )
        analysis_cache.store_report(
            name,
            job["market"],
            _universe(job),
            _interval(job),
            period,
            start,
            end,
            analysis_cache.hash_parts(row["expression"].strip()),
            analysis_cache.hash_parts(",".join(_processor_names(row))),
            payload,
        )
    except Exception as exc:  # pragma: no cover - caching must not fail a job
        logger.debug("could not cache analysis for %s: %s", name, exc)


def _persist_ic(
    factor_name: str,
    market: str,
    universe: str,
    interval: str,
    version: int,
    expression_hash: str,
    processors_hash: str,
    ic,
    summary: dict,
    coverage: dict,
) -> None:
    with transaction() as conn:
        conn.execute(
            "INSERT INTO factor_ic_metrics "
            "(factor_name, market, universe, interval, version, expression_hash, processors_hash, "
            " ic_mean, ic_std, ic_ir, ic_positive_ratio, "
            " symbol_count, date_count, total_values, ingest_batch_id, computed_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, '', NOW()) "
            "ON CONFLICT (factor_name, market, universe, interval) DO UPDATE SET "
            "version=EXCLUDED.version, expression_hash=EXCLUDED.expression_hash, "
            "processors_hash=EXCLUDED.processors_hash, "
            "ic_mean=EXCLUDED.ic_mean, ic_std=EXCLUDED.ic_std, ic_ir=EXCLUDED.ic_ir, "
            "ic_positive_ratio=EXCLUDED.ic_positive_ratio, "
            "symbol_count=EXCLUDED.symbol_count, date_count=EXCLUDED.date_count, "
            "total_values=EXCLUDED.total_values, ingest_batch_id='', "
            "computed_at=EXCLUDED.computed_at",
            (
                factor_name,
                market,
                universe,
                interval,
                int(version),
                expression_hash,
                processors_hash,
                summary.get("ic_mean") or 0.0,
                summary.get("ic_std") or 0.0,
                summary.get("icir") or 0.0,
                summary.get("ic_positive_ratio") or 0.0,
                coverage["symbol_count"],
                coverage["date_count"],
                coverage["total_values"],
            ),
        )
        conn.execute(
            "DELETE FROM factor_ic_timeseries "
            "WHERE factor_name=%s AND market=%s AND universe=%s AND interval=%s",
            (factor_name, market, universe, interval),
        )
        rows = [
            (
                factor_name,
                market,
                universe,
                interval,
                int(version),
                expression_hash,
                ts.date(),
                float(value),
            )
            for ts, value in ic.items()
            if value is not None and value == value and abs(value) != float("inf")
        ]
        if rows:
            execute_values(
                conn.cursor(),
                "INSERT INTO factor_ic_timeseries "
                "(factor_name, market, universe, interval, version, expression_hash, date, ic_value) "
                "VALUES %s "
                "ON CONFLICT (factor_name, market, universe, interval, date) DO UPDATE "
                "SET ic_value=EXCLUDED.ic_value, version=EXCLUDED.version, "
                "expression_hash=EXCLUDED.expression_hash",
                rows,
                page_size=5000,
            )


def _run_job(job_id: str) -> None:
    """Claim and run one factor job (tests and legacy callers)."""
    worker.execute_job(job_id)


def run_claimed(job: dict, ctx: jobs.JobContext) -> None:
    """Handler entry point: ``job`` is already claimed by the worker."""
    job_id = ctx.job_id
    cancel = _cancel_checker(job_id)
    status = "completed"
    error = None
    try:
        factors = _load_factors(
            job["job_type"],
            job["market"],
            _universe(job),
            _interval(job),
            job["factor_name"],
        )
        if not factors:
            ctx.log("No factors matched the job", "warning")
            ctx.update(progress=100, total=0, computed=0, skipped=0, current="")
            return

        compiled = []
        field_union: set[str] = {"close"}
        warmup = 0
        lookahead = 0
        max_forward_period = 1
        for row in factors:
            try:
                ast = compile_expression(row["expression"])
                compiled.append((row, ast))
                field_union.update(fields(ast))
                warmup = max(warmup, lookback(ast))
                lookahead = max(lookahead, forward_lookahead(ast))
                max_forward_period = max(max_forward_period, int(row.get("forward_period") or 1))
            except Exception as exc:
                ctx.log(f"{row['factor_name']}: {exc}", "error")

        ctx.log(f"Loading panel market={job['market']} fields={sorted(field_union)}")
        panel = load_panel(
            job["market"],
            _universe(job),
            _interval(job),
            start=job.get("start_date"),
            end=job.get("end_date"),
            fields=field_union,
            lookback=warmup,
            forward=max(lookahead, max_forward_period, 1),
        )
        label_cache: dict[int, object] = {}

        def _label(period: int):
            if period not in label_cache:
                label_cache[period] = (
                    panel.slice(panel.close().shift(-period) / panel.close() - 1.0)
                )
            return label_cache[period]

        if not ctx.update(
            progress=10, total=len(compiled), computed=0, skipped=0, current=""
        ):
            raise ComputeCancelled("job is no longer owned by this worker")

        computed = 0
        skipped = 0
        total = len(compiled)
        for index, (row, ast) in enumerate(compiled):
            if cancel() or not ctx.alive():
                raise ComputeCancelled("cancelled by request or job lost")
            name = row["factor_name"]
            try:
                values = evaluate_frame(ast, panel, cancel)
                values = panel.slice(values)
                values = apply_processors(values, _processor_names(row))
                period = max(1, int(row.get("forward_period") or 1))
                label = _label(period)
                ic, rank_ic = ic_series(values, label)
                summary = summarize_ic(ic, rank_ic)
                coverage = {
                    "symbol_count": int(values.notna().any(axis=0).sum()),
                    "date_count": int(values.notna().any(axis=1).sum()),
                    "total_values": int(values.notna().sum().sum()),
                }
                if summary["n_dates"] and ctx.alive():
                    definition_version = int(row.get("current_version") or 1)
                    processors = _processor_names(row)
                    _persist_ic(
                        name,
                        job["market"],
                        _universe(job),
                        _interval(job),
                        definition_version,
                        analysis_cache.hash_parts(row["expression"].strip()),
                        analysis_cache.hash_parts(",".join(processors)),
                        ic,
                        summary,
                        coverage,
                    )
                    computed += 1
                    if job.get("with_analysis"):
                        _store_analysis(row, name, job, panel, values, period)
                else:
                    skipped += 1
                    ctx.log(f"{name}: no valid IC dates", "warning")
            except ComputeCancelled:
                raise
            except Exception as exc:
                skipped += 1
                ctx.log(f"{name}: {exc}", "error")
                logger.warning("factor compute failed: %s: %s", name, exc)

            progress = 10 + int(85 * (index + 1) / max(total, 1))
            if not ctx.update(
                progress=progress,
                total=total,
                computed=computed,
                skipped=skipped,
                current=name,
            ):
                raise ComputeCancelled("job is no longer owned by this worker")

        ctx.update(
            progress=100, total=total, computed=computed, skipped=skipped, current=""
        )
        ctx.log(f"Completed: {computed} computed, {skipped} skipped")
    except ComputeCancelled:
        status = "cancelled"
        ctx.log("Cancelled", "warning")
    except Exception as exc:
        status = "failed"
        error = str(exc)
        ctx.log(f"Job failed: {exc}", "error")
        logger.exception("compute job failed")
    finally:
        ctx.finish(status, error)


def _load_factors(
    job_type: str, market: str, universe: str, interval: str, factor_name: str
) -> list[dict]:
    columns = (
        "factor_name, expression, processors, forward_period, current_version, "
        "category, description, factor_type"
    )
    if job_type == "single":
        rows = query(
            f"SELECT {columns} FROM factor_registry "
            "WHERE factor_name=%s AND deleted_at IS NULL",
            (factor_name,),
        )
    else:
        rows = query(
            f"SELECT {columns} FROM factor_registry "
            "WHERE deleted_at IS NULL AND expression <> '' ORDER BY factor_name"
        )
    if job_type == "missing":
        done = {
            row["factor_name"]
            for row in query(
                "SELECT factor_name FROM factor_ic_metrics "
                "WHERE market=%s AND universe=%s AND interval=%s",
                (market, universe, interval),
            )
        }
        rows = [row for row in rows if row["factor_name"] not in done]
    return rows


def _phases(progress: int) -> dict:
    return {
        "0. Registry": {"start": 0, "end": 10, "current": min(progress, 10), "done": progress >= 10},
        "1. Expression Evaluation": {
            "start": 10,
            "end": 85,
            "current": max(0, min(progress, 85) - 10),
            "done": progress >= 85,
        },
        "2. IC Evaluation": {
            "start": 85,
            "end": 95,
            "current": max(0, min(progress, 95) - 85),
            "done": progress >= 95,
        },
        "3. Finalizing": {
            "start": 95,
            "end": 100,
            "current": max(0, progress - 95),
            "done": progress >= 100,
        },
    }


def progress_payload() -> dict:
    if jobs.throttle("reap", _REAP_INTERVAL):
        reclaim_stale()
    job = active_job()
    if job is None:
        rows = jobs.job_rows(types=_JOB_TYPES, limit=1)
        job = rows[0] if rows else None
    last = jobs.query("SELECT max(computed_at) AS ts FROM factor_ic_metrics")
    if not job:
        return {
            "status": "idle",
            "progress": 0,
            "total": 0,
            "computed": 0,
            "error": None,
            "logs": [],
            "task_id": "",
            "last_computed_at": str(last[0]["ts"]) if last and last[0]["ts"] else None,
            "phases": _phases(0),
        }

    logs = [
        {"ts": row["ts"].strftime("%H:%M:%S"), "msg": row["message"]}
        for row in jobs.job_logs(job["id"], limit=50)
    ]
    return {
        "status": job["status"],
        "progress": int(job["progress"] or 0),
        "total": int(job["total"] or 0),
        "computed": int(job["computed"] or 0),
        "skipped": int(job["skipped"] or 0),
        "error": job["error"],
        "logs": logs,
        "task_id": job["id"],
        "job_id": job["id"],
        "market": job["market"],
        "universe": _universe(job),
        "interval": _interval(job),
        "current_factor": job["current_factor"],
        "last_computed_at": str(last[0]["ts"]) if last and last[0]["ts"] else None,
        "phases": _phases(int(job["progress"] or 0)),
    }


__all__ = [
    "ComputeConflict",
    "active_job",
    "cancel_active",
    "enqueue",
    "progress_payload",
    "reclaim_stale",
    "run_claimed",
]
