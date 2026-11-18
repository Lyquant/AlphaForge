"""Background factor computation, job state and IC persistence.

Job mechanics (claim, fencing, heartbeat, reaper, cancel) live in
``backend/core/jobs.py`` so the data-sync jobs use exactly the same rules.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from backend.core import jobs
from backend.core.db import execute_values, query, transaction
from backend.factors.engine import analysis_cache
from backend.factors.engine.ast import fields, forward_lookahead, lookback
from backend.factors.engine.errors import ComputeCancelled
from backend.factors.engine.evaluation import ic_series, report, summarize_ic
from backend.factors.engine.evaluator import evaluate_frame
from backend.factors.engine.panel import load_panel
from backend.factors.engine.parser import compile_expression
from backend.factors.engine.processors import apply_processors

logger = logging.getLogger(__name__)

_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="factor-compute")
_STALE_SECONDS = int(os.getenv("COMPUTE_STALE_SECONDS", "120"))
_JOB_TIMEOUT_SECONDS = int(os.getenv("COMPUTE_JOB_TIMEOUT_SECONDS", "7200"))
_ADVISORY_LOCK = 847300
_SLOT = 1
_REAP_INTERVAL = 10.0

# Kept for the routes' import; the shared implementation raises this.
ComputeConflict = jobs.JobConflict


def active_job() -> dict | None:
    return jobs.active_job()


def reclaim_stale() -> int:
    """Fail jobs whose worker stopped heartbeating or queued too long."""
    return jobs.reclaim_stale_jobs(_STALE_SECONDS, _JOB_TIMEOUT_SECONDS)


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
    """Insert a queued job, enforcing a single active job across workers."""
    reclaim_stale()
    job_id = jobs.new_job_id(f"cj-{job_type}")
    result = jobs.enqueue_job(
        job_id,
        job_type,
        advisory_lock=_ADVISORY_LOCK,
        factor_name=factor_name,
        market=market,
        start_date=start_date,
        end_date=end_date,
        with_analysis=with_analysis,
        params={"universe": universe, "interval": interval},
    )
    _EXECUTOR.submit(_run_job, job_id)
    return result


def cancel_active() -> dict | None:
    return jobs.cancel_active_job(slot=_SLOT)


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
        report_payload = report(factor=values, close=panel.close(), forward_period=period)
        payload = analysis_cache.build_payload(
            name,
            job["market"],
            _universe(job),
            period,
            row,
            row["expression"].strip(),
            report_payload,
            len(panel.columns),
        )
        start, end = analysis_cache.resolve_window(
            job["market"], _interval(job), job.get("start_date"), job.get("end_date")
        )
        analysis_cache.store_report(
            name,
            job["market"],
            _universe(job),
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
    factor_name: str, market: str, universe: str, ic, summary: dict, coverage: dict
) -> None:
    with transaction() as conn:
        conn.execute(
            "INSERT INTO factor_ic_metrics "
            "(factor_name, market, universe, ic_mean, ic_std, ic_ir, ic_positive_ratio, "
            " symbol_count, date_count, total_values, ingest_batch_id, computed_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, '', NOW()) "
            "ON CONFLICT (factor_name, market, universe) DO UPDATE SET "
            "ic_mean=EXCLUDED.ic_mean, ic_std=EXCLUDED.ic_std, ic_ir=EXCLUDED.ic_ir, "
            "ic_positive_ratio=EXCLUDED.ic_positive_ratio, "
            "symbol_count=EXCLUDED.symbol_count, date_count=EXCLUDED.date_count, "
            "total_values=EXCLUDED.total_values, ingest_batch_id='', "
            "computed_at=EXCLUDED.computed_at",
            (
                factor_name,
                market,
                universe,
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
            "DELETE FROM factor_ic_timeseries WHERE factor_name=%s AND market=%s AND universe=%s",
            (factor_name, market, universe),
        )
        rows = [
            (factor_name, market, universe, ts.date(), float(value))
            for ts, value in ic.items()
            if value is not None and value == value and abs(value) != float("inf")
        ]
        if rows:
            execute_values(
                conn.cursor(),
                "INSERT INTO factor_ic_timeseries "
                "(factor_name, market, universe, date, ic_value) VALUES %s "
                "ON CONFLICT (factor_name, market, universe, date) DO UPDATE "
                "SET ic_value=EXCLUDED.ic_value",
                rows,
                page_size=5000,
            )


def _run_job(job_id: str) -> None:
    worker_id = jobs.claim_job(job_id)
    if not worker_id:
        return
    job = jobs.job_row(job_id)
    if not job:
        return
    stop = threading.Event()
    heartbeat = threading.Thread(
        target=jobs.heartbeat_loop, args=(job_id, worker_id, stop), daemon=True
    )
    heartbeat.start()
    cancel = _cancel_checker(job_id)
    started = time.time()
    status = "completed"
    error = None
    try:
        factors = _load_factors(
            job["job_type"], job["market"], _universe(job), job["factor_name"]
        )
        if not factors:
            _log(job_id, "No factors matched the job", "warning")
            jobs.update_job(
                job_id,
                worker_id,
                progress=100,
                total=0,
                computed=0,
                skipped=0,
                current="",
            )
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
                _log(job_id, f"{row['factor_name']}: {exc}", "error")

        _log(job_id, f"Loading panel market={job['market']} fields={sorted(field_union)}")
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

        if not jobs.update_job(
            job_id, worker_id, progress=10, total=len(compiled), computed=0, skipped=0, current=""
        ):
            raise ComputeCancelled("job is no longer owned by this worker")

        computed = 0
        skipped = 0
        total = len(compiled)
        for index, (row, ast) in enumerate(compiled):
            if cancel() or not jobs.job_is_alive(job_id, worker_id):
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
                if summary["n_dates"] and jobs.job_is_alive(job_id, worker_id):
                    _persist_ic(name, job["market"], _universe(job), ic, summary, coverage)
                    computed += 1
                    if job.get("with_analysis"):
                        _store_analysis(row, name, job, panel, values, period)
                else:
                    skipped += 1
                    _log(job_id, f"{name}: no valid IC dates", "warning")
            except ComputeCancelled:
                raise
            except Exception as exc:
                skipped += 1
                _log(job_id, f"{name}: {exc}", "error")
                logger.warning("factor compute failed: %s: %s", name, exc)

            progress = 10 + int(85 * (index + 1) / max(total, 1))
            if not jobs.update_job(
                job_id,
                worker_id,
                progress=progress,
                total=total,
                computed=computed,
                skipped=skipped,
                current=name,
            ):
                raise ComputeCancelled("job is no longer owned by this worker")

        jobs.update_job(
            job_id, worker_id, progress=100, total=total, computed=computed, skipped=skipped, current=""
        )
        _log(job_id, f"Completed: {computed} computed, {skipped} skipped")
    except ComputeCancelled:
        status = "cancelled"
        _log(job_id, "Cancelled", "warning")
    except Exception as exc:
        status = "failed"
        error = str(exc)
        _log(job_id, f"Job failed: {exc}", "error")
        logger.exception("compute job failed")
    finally:
        stop.set()
        jobs.finish_job(job_id, worker_id, status, error, time.time() - started)


def _load_factors(
    job_type: str, market: str, universe: str, factor_name: str
) -> list[dict]:
    columns = "factor_name, expression, processors, forward_period, category, description, factor_type"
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
                "SELECT factor_name FROM factor_ic_metrics WHERE market=%s AND universe=%s",
                (market, universe),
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
        rows = jobs.job_rows(limit=1)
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
]
