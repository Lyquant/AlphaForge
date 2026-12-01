"""Shared durable job queue.

``compute_jobs`` is the only queue: workers claim rows with ``FOR UPDATE SKIP
LOCKED`` under a short advisory lock, run one job per process, and report
progress through a ``JobContext``. Concurrency is a per-type capacity
(``JOB_CONCURRENCY_*``), not a single-active-slot index, so dozens of backtests
can queue and run in parallel.

Writes are fenced by ``worker_id``: a reaped worker cannot resurrect a job or
finish someone else's row.
"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from psycopg.types.json import Jsonb

from backend.core.db import Array, execute, execute_one, query, transaction

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = ("queued", "running")
STATUSES = ("queued", "running", "completed", "failed", "cancelled")
HEARTBEAT_SECONDS = 15
STALE_SECONDS = int(os.getenv("JOB_STALE_SECONDS", "120"))
JOB_TIMEOUT_SECONDS = int(os.getenv("JOB_TIMEOUT_SECONDS", "7200"))
QUEUE_TTL_HOURS = float(os.getenv("JOB_QUEUE_TTL_HOURS", "24"))
PROJECT_CONCURRENCY = int(os.getenv("JOB_PROJECT_CONCURRENCY", "8"))
MAX_QUEUE_PER_PROJECT = int(os.getenv("JOB_MAX_QUEUE_PER_PROJECT", "500"))
CLAIM_LOCK = 847310


class JobConflict(RuntimeError):
    """A duplicate job is already queued/running, or a project queue is full."""

    def __init__(self, message: str, job_id: str = "") -> None:
        super().__init__(message)
        self.job_id = job_id


def new_job_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def _new_worker_id() -> str:
    return f"pid-{os.getpid()}-{uuid.uuid4().hex[:8]}"


def concurrency_limits() -> dict[str, int]:
    """Per-type worker capacity, read at call time so tests can override env."""
    default = int(os.getenv("JOB_CONCURRENCY_DEFAULT", "2"))
    limits = {
        "backtest": int(os.getenv("JOB_CONCURRENCY_BACKTEST", "4")),
        "all": int(os.getenv("JOB_CONCURRENCY_FACTOR", "2")),
        "single": int(os.getenv("JOB_CONCURRENCY_FACTOR", "2")),
        "missing": int(os.getenv("JOB_CONCURRENCY_FACTOR", "2")),
        "sync": int(os.getenv("JOB_CONCURRENCY_SYNC", "1")),
        "market_sync": int(os.getenv("JOB_CONCURRENCY_MARKET_SYNC", "1")),
        "indicator_alerts": int(os.getenv("JOB_CONCURRENCY_INDICATOR", "2")),
        "trading_tick": int(os.getenv("JOB_CONCURRENCY_TRADING", "1")),
        "trading_step": int(os.getenv("JOB_CONCURRENCY_TRADING", "1")),
        "trading_match": int(os.getenv("JOB_CONCURRENCY_TRADING", "1")),
        "plan_execute": int(os.getenv("JOB_CONCURRENCY_TRADING", "1")),
        "strategy_preview": int(os.getenv("JOB_CONCURRENCY_PREVIEW", "2")),
        "agent_turn": int(os.getenv("JOB_CONCURRENCY_AGENT", "2")),
        "agent_reindex": int(os.getenv("JOB_CONCURRENCY_REINDEX", "1")),
        "agent_reflect": int(os.getenv("JOB_CONCURRENCY_REFLECT", "2")),
        "agent_task_tick": int(os.getenv("JOB_CONCURRENCY_TASK", "2")),
    }
    limits["default"] = default
    return limits


def limit_for(job_type: str) -> int:
    limits = concurrency_limits()
    return max(1, int(limits.get(job_type, limits["default"])))


def enqueue_job(
    job_id: str,
    job_type: str,
    *,
    advisory_lock: int | None = None,
    factor_name: str = "",
    market: str = "",
    total: int = 0,
    start_date=None,
    end_date=None,
    with_analysis: bool = False,
    params: dict | None = None,
    slot: int = 1,
    priority: int = 100,
    max_attempts: int = 1,
    dedupe_key: str = "",
    parent_id: str = "",
    project: str = "",
    available_at: datetime | None = None,
) -> dict:
    """Insert a queued job.

    ``dedupe_key`` conflicts with an active row raise ``JobConflict`` (the
    existing job id is attached). ``advisory_lock`` and ``slot`` are accepted
    for backward compatibility but no longer serialize anything.
    """
    del advisory_lock  # the slot-based single-active model was removed in v6
    dedupe_key = (dedupe_key or "").strip()
    project = (project or "").strip()
    params = params or {}
    if project:
        active = execute_one(
            "SELECT count(*) AS n FROM compute_jobs WHERE project=%s "
            "AND status IN ('queued','running')",
            (project,),
        )
        if active and int(active["n"]) >= MAX_QUEUE_PER_PROJECT:
            raise JobConflict(
                f"project '{project}' already has {int(active['n'])} active jobs"
            )
    rows = query(
        "INSERT INTO compute_jobs "
        "(id, job_type, factor_name, market, status, slot, total, with_analysis, "
        " start_date, end_date, params, priority, max_attempts, dedupe_key, "
        " parent_id, project, available_at) "
        "VALUES (%s, %s, %s, %s, 'queued', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
        "        COALESCE(%s, NOW())) "
        "ON CONFLICT DO NOTHING RETURNING id",
        (
            job_id,
            job_type,
            factor_name,
            market,
            int(slot),
            int(total),
            with_analysis,
            start_date,
            end_date,
            Jsonb(params),
            int(priority),
            max(1, int(max_attempts)),
            dedupe_key,
            parent_id,
            project,
            available_at,
        ),
    )
    if not rows:
        existing = execute_one(
            "SELECT id, status FROM compute_jobs WHERE dedupe_key=%s "
            "AND status IN ('queued','running') LIMIT 1",
            (dedupe_key,),
        )
        raise JobConflict(
            "an identical job is already queued or running",
            str(existing["id"]) if existing else "",
        )
    return {
        "id": job_id,
        "job_type": job_type,
        "market": market,
        "factor_name": factor_name,
        "parent_id": parent_id,
        "status": "queued",
    }


def claim_job(job_id: str, worker_id: str | None = None) -> str | None:
    """Claim one specific queued job (used by inline execution and tests)."""
    worker_id = worker_id or _new_worker_id()
    rows = query(
        "UPDATE compute_jobs SET status='running', started_at=NOW(), heartbeat_at=NOW(), "
        "worker_id=%s, attempts=attempts+1 "
        "WHERE id=%s AND status='queued' RETURNING id",
        (worker_id, job_id),
    )
    return worker_id if rows else None


def claim_next(
    types: Iterable[str],
    worker_id: str,
    *,
    limits: dict[str, int] | None = None,
    project_limit: int | None = None,
) -> dict | None:
    """Claim the highest-priority queued job whose type has capacity.

    The claim runs under a short global advisory lock so the capacity count and
    the status update are atomic across processes. Job execution happens
    outside the lock; workers never wait on each other beyond a few ms.
    """
    requested = [str(t) for t in types]
    if not requested:
        return None
    limits = limits or concurrency_limits()
    project_limit = PROJECT_CONCURRENCY if project_limit is None else project_limit
    with transaction():
        execute_one("SELECT pg_advisory_xact_lock(%s)", (CLAIM_LOCK,))
        running_rows = query(
            "SELECT job_type, count(*) AS n FROM compute_jobs "
            "WHERE status='running' GROUP BY job_type"
        )
        running = {row["job_type"]: int(row["n"]) for row in running_rows}
        ready = [
            job_type
            for job_type in requested
            if running.get(job_type, 0)
            < max(1, int(limits.get(job_type, limits.get("default", 1))))
        ]
        if not ready:
            return None
        row = execute_one(
            "SELECT id FROM compute_jobs j "
            "WHERE j.status='queued' AND j.available_at <= NOW() "
            "AND j.job_type = ANY(%s) "
            "AND (j.project = '' OR ("
            "  SELECT count(*) FROM compute_jobs p "
            "  WHERE p.status='running' AND p.project=j.project) < %s) "
            "ORDER BY j.priority, j.available_at, j.created_at "
            "FOR UPDATE SKIP LOCKED LIMIT 1",
            (Array(ready), int(project_limit)),
        )
        if not row:
            return None
        claimed = execute_one(
            "UPDATE compute_jobs SET status='running', started_at=NOW(), "
            "heartbeat_at=NOW(), worker_id=%s, attempts=attempts+1 "
            "WHERE id=%s AND status='queued' RETURNING *",
            (worker_id, row["id"]),
        )
    return claimed


@dataclass
class JobContext:
    """Progress/log/finish handle passed to a job handler."""

    job_id: str
    worker_id: str
    started: float = field(default_factory=time.monotonic)

    def update(self, **fields: Any) -> bool:
        return update_job(self.job_id, self.worker_id, **fields)

    def log(self, message: str, level: str = "info") -> None:
        log_job(self.job_id, message, level)

    def alive(self) -> bool:
        return job_is_alive(self.job_id, self.worker_id)

    def cancel_requested(self) -> bool:
        return cancel_requested(self.job_id)

    def finish(self, status: str = "completed", error: str | None = None) -> None:
        finish_job(self.job_id, self.worker_id, status, error, time.monotonic() - self.started)

    def retry_or_fail(self, error: str) -> str:
        return retry_or_fail(self, error)


def job_is_alive(job_id: str, worker_id: str) -> bool:
    row = execute_one(
        "SELECT 1 AS ok FROM compute_jobs "
        "WHERE id=%s AND status='running' AND worker_id=%s",
        (job_id, worker_id),
    )
    return bool(row)


def _jsonable(value: Any) -> Any:
    """Make handler results JSONB-safe (dates, datetimes, tuples)."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def update_job(
    job_id: str,
    worker_id: str,
    *,
    progress: int | None = None,
    total: int | None = None,
    computed: int | None = None,
    skipped: int | None = None,
    current: str | None = None,
    result: dict | None = None,
) -> bool:
    """Update progress. Returns False when the job is no longer owned."""
    sets = ["heartbeat_at=NOW()"]
    params: list = []
    if progress is not None:
        sets.append("progress=%s")
        params.append(max(0, min(100, int(progress))))
    if total is not None:
        sets.append("total=%s")
        params.append(int(total))
    if computed is not None:
        sets.append("computed=%s")
        params.append(int(computed))
    if skipped is not None:
        sets.append("skipped=%s")
        params.append(int(skipped))
    if current is not None:
        sets.append("current_factor=%s")
        params.append(current)
    if result is not None:
        sets.append("result=%s")
        params.append(Jsonb(_jsonable(result)))
    params.extend([job_id, worker_id])
    changed = execute(
        f"UPDATE compute_jobs SET {', '.join(sets)} "
        "WHERE id=%s AND status='running' AND worker_id=%s",
        tuple(params),
    )
    return changed > 0


def heartbeat_job(job_id: str, worker_id: str) -> None:
    execute(
        "UPDATE compute_jobs SET heartbeat_at=NOW() "
        "WHERE id=%s AND status='running' AND worker_id=%s",
        (job_id, worker_id),
    )


def finish_job(
    job_id: str,
    worker_id: str,
    status: str,
    error: str | None,
    duration_seconds: float,
) -> None:
    execute(
        "UPDATE compute_jobs SET status=%s, error=%s, completed_at=NOW(), "
        "duration_seconds=%s, current_factor='', "
        "progress=CASE WHEN %s='completed' THEN 100 ELSE progress END "
        "WHERE id=%s AND status='running' AND worker_id=%s",
        (status, error, round(float(duration_seconds), 3), status, job_id, worker_id),
    )


def retry_or_fail(ctx: JobContext, error: str) -> str:
    """Requeue the job when attempts remain, otherwise mark it failed."""
    row = execute_one(
        "SELECT attempts, max_attempts FROM compute_jobs WHERE id=%s", (ctx.job_id,)
    )
    attempts = int((row or {}).get("attempts") or 0)
    max_attempts = int((row or {}).get("max_attempts") or 1)
    if attempts < max_attempts:
        delay = min(300, 5 * (2 ** max(0, attempts - 1)))
        changed = execute(
            "UPDATE compute_jobs SET status='queued', worker_id='', available_at=%s, "
            "error=%s, heartbeat_at=NULL, started_at=NULL "
            "WHERE id=%s AND status='running' AND worker_id=%s",
            (datetime.now(UTC) + timedelta(seconds=delay), error[:2000], ctx.job_id, ctx.worker_id),
        )
        if changed:
            log_job(ctx.job_id, f"retry scheduled in {delay}s: {error[:300]}", "warning")
            return "queued"
    ctx.finish("failed", error[:2000])
    return "failed"


def log_job(job_id: str, message: str, level: str = "info") -> None:
    try:
        execute(
            "INSERT INTO compute_job_logs (job_id, level, message) VALUES (%s, %s, %s)",
            (job_id, level, message),
        )
    except Exception:  # pragma: no cover - logging must never break a job
        logger.debug("job log insert failed", exc_info=True)


def cancel_active_job(
    slot: int | None = None,
    *,
    job_type: str | None = None,
    job_id: str | None = None,
) -> dict | None:
    """Request cancellation of active jobs; queued ones are cancelled at once."""
    clauses = ["status IN ('queued','running')"]
    params: list = []
    if job_id:
        clauses = ["status IN ('queued','running')", "id=%s"]
        params.append(job_id)
    elif job_type:
        clauses.append("job_type=%s")
        params.append(job_type)
    elif slot is not None:
        clauses.append("slot=%s")
        params.append(int(slot))
    rows = query(
        f"SELECT * FROM compute_jobs WHERE {' AND '.join(clauses)} "
        "ORDER BY created_at DESC LIMIT 1",
        tuple(params),
    )
    if not rows:
        return None
    job = rows[0]
    if job["status"] == "queued":
        execute(
            "UPDATE compute_jobs SET status='cancelled', cancel_requested=TRUE, "
            "completed_at=NOW(), duration_seconds=NULL "
            "WHERE id=%s AND status='queued'",
            (job["id"],),
        )
    else:
        execute(
            "UPDATE compute_jobs SET cancel_requested=TRUE WHERE id=%s AND status='running'",
            (job["id"],),
        )
    return execute_one("SELECT * FROM compute_jobs WHERE id=%s", (job["id"],)) or job


def cancel_job(job_id: str) -> dict | None:
    row = execute_one("SELECT * FROM compute_jobs WHERE id=%s", (job_id,))
    if not row:
        return None
    if row["status"] == "queued":
        execute(
            "UPDATE compute_jobs SET status='cancelled', cancel_requested=TRUE, "
            "completed_at=NOW(), duration_seconds=NULL "
            "WHERE id=%s AND status='queued'",
            (job_id,),
        )
    elif row["status"] == "running":
        execute(
            "UPDATE compute_jobs SET cancel_requested=TRUE WHERE id=%s AND status='running'",
            (job_id,),
        )
    return execute_one("SELECT * FROM compute_jobs WHERE id=%s", (job_id,))


def retry_job(job_id: str) -> dict | None:
    row = execute_one("SELECT * FROM compute_jobs WHERE id=%s", (job_id,))
    if not row or row["status"] not in ("failed", "cancelled"):
        return None
    execute(
        "UPDATE compute_jobs SET status='queued', attempts=0, worker_id='', error=NULL, "
        "cancel_requested=FALSE, available_at=NOW(), started_at=NULL, completed_at=NULL, "
        "progress=0, computed=0, skipped=0, current_factor='', result='{}'::jsonb "
        "WHERE id=%s",
        (job_id,),
    )
    return execute_one("SELECT * FROM compute_jobs WHERE id=%s", (job_id,))


def cancel_requested(job_id: str) -> bool:
    row = execute_one("SELECT cancel_requested FROM compute_jobs WHERE id=%s", (job_id,))
    return bool(row and row["cancel_requested"])


def reclaim_stale_jobs(
    stale_seconds: int = STALE_SECONDS,
    timeout_seconds: int = JOB_TIMEOUT_SECONDS,
    job_types: Iterable[str] | None = None,
) -> int:
    """Requeue or fail jobs whose worker died, or that ran past the timeout."""
    now = datetime.now(UTC)
    type_clause = ""
    params: list = []
    types = [str(t) for t in job_types] if job_types else []
    if types:
        type_clause = " AND job_type = ANY(%s)"
    changed = 0
    for reason, where in (
        (
            "worker lost",
            "status='running' AND COALESCE(heartbeat_at, started_at, created_at) "
            "< %s - make_interval(secs => %s)",
        ),
        (
            "timeout",
            "status='running' AND started_at < %s - make_interval(secs => %s)",
        ),
    ):
        run_params: list = [now, int(stale_seconds if reason == "worker lost" else timeout_seconds)]
        clause = where + type_clause
        if types:
            run_params.append(Array(types))
        requeued = execute(
            f"UPDATE compute_jobs SET status='queued', worker_id='', heartbeat_at=NULL, "
            f"started_at=NULL, error=%s, available_at=NOW() + interval '30 seconds' "
            f"WHERE {clause} AND attempts < max_attempts",
            (reason, *run_params),
        )
        failed = execute(
            f"UPDATE compute_jobs SET status='failed', error=%s, completed_at=%s, "
            f"duration_seconds=EXTRACT(EPOCH FROM (%s - created_at)) "
            f"WHERE {clause} AND attempts >= max_attempts",
            (reason, now, now, *run_params),
        )
        changed += requeued + failed
    queued_failed = execute(
        "UPDATE compute_jobs SET status='failed', error='queue expired', "
        "completed_at=NOW(), duration_seconds=EXTRACT(EPOCH FROM (NOW() - created_at)) "
        "WHERE status='queued' AND created_at < NOW() - make_interval(hours => %s)"
        + type_clause,
        (int(QUEUE_TTL_HOURS), *([Array(types)] if types else [])),
    )
    return changed + queued_failed


def heartbeat_loop(job_id: str, worker_id: str, stop: threading.Event) -> None:
    while not stop.wait(HEARTBEAT_SECONDS):
        try:
            heartbeat_job(job_id, worker_id)
        except Exception:  # pragma: no cover
            logger.debug("heartbeat failed", exc_info=True)


def _filters(
    status: str = "",
    job_type: str = "",
    types: Iterable[str] | None = None,
    project: str = "",
    parent_id: str = "",
    target: str = "",
    params_filter: dict | None = None,
    q: str = "",
    date_from=None,
    date_to=None,
) -> tuple[str, list]:
    clauses: list[str] = []
    params: list = []
    if status == "active":
        clauses.append("status IN ('queued','running')")
    elif status:
        clauses.append("status=%s")
        params.append(status)
    type_list = [str(t) for t in types] if types else []
    if job_type:
        clauses.append("job_type=%s")
        params.append(job_type)
    elif type_list:
        clauses.append("job_type = ANY(%s)")
        params.append(Array(type_list))
    if project:
        clauses.append("project=%s")
        params.append(project)
    if parent_id:
        clauses.append("parent_id=%s")
        params.append(parent_id)
    if target:
        clauses.append(
            "(factor_name=%s OR params->>'strategy_id'=%s OR params->>'instance_id'=%s "
            "OR params->>'account_id'=%s)"
        )
        params.extend([target, target, target, target])
    if q.strip():
        like = f"%{q.strip()}%"
        clauses.append(
            "(id ILIKE %s OR factor_name ILIKE %s OR parent_id ILIKE %s "
            "OR params->>'name' ILIKE %s OR params->>'run_id' ILIKE %s)"
        )
        params.extend([like, like, like, like, like])
    if date_from:
        clauses.append("created_at >= %s")
        params.append(date_from)
    if date_to:
        clauses.append("created_at < (%s::date + 1)")
        params.append(date_to)
    if params_filter:
        clauses.append("params @> %s")
        params.append(Jsonb(params_filter))
    return ("WHERE " + " AND ".join(clauses)) if clauses else "", params


def job_rows(
    limit: int = 50,
    status: str = "",
    job_type: str = "",
    params_filter: dict | None = None,
    *,
    offset: int = 0,
    types: Iterable[str] | None = None,
    project: str = "",
    parent_id: str = "",
    target: str = "",
    q: str = "",
    date_from=None,
    date_to=None,
) -> list[dict]:
    where, params = _filters(
        status,
        job_type,
        types,
        project,
        parent_id,
        target,
        params_filter,
        q,
        date_from,
        date_to,
    )
    params.extend([max(1, min(500, int(limit))), max(0, int(offset))])
    return query(
        f"SELECT * FROM compute_jobs {where} ORDER BY created_at DESC LIMIT %s OFFSET %s",
        tuple(params),
    )


def job_count(
    status: str = "",
    job_type: str = "",
    *,
    types: Iterable[str] | None = None,
    project: str = "",
    parent_id: str = "",
    target: str = "",
    q: str = "",
    date_from=None,
    date_to=None,
) -> int:
    where, params = _filters(
        status,
        job_type,
        types,
        project,
        parent_id,
        target,
        q=q,
        date_from=date_from,
        date_to=date_to,
    )
    row = execute_one(f"SELECT count(*) AS n FROM compute_jobs {where}", tuple(params))
    return int(row["n"]) if row else 0


def job_row(job_id: str) -> dict | None:
    return execute_one("SELECT * FROM compute_jobs WHERE id=%s", (job_id,))


def job_logs(job_id: str, limit: int = 50, after_id: int = 0) -> list[dict]:
    rows = query(
        "SELECT id, ts, level, message FROM compute_job_logs "
        "WHERE job_id=%s AND id > %s ORDER BY id DESC LIMIT %s",
        (job_id, int(after_id), max(1, min(500, int(limit)))),
    )
    return list(reversed(rows))


def active_job(job_type: str | None = None) -> dict | None:
    if job_type:
        rows = query(
            "SELECT * FROM compute_jobs WHERE status IN ('queued','running') "
            "AND job_type=%s ORDER BY created_at DESC LIMIT 1",
            (job_type,),
        )
    else:
        rows = query(
            "SELECT * FROM compute_jobs WHERE status IN ('queued','running') "
            "ORDER BY created_at DESC LIMIT 1"
        )
    return rows[0] if rows else None


def create_batch(
    batch_id: str,
    job_type: str,
    *,
    label: str = "",
    project: str = "",
    total: int = 0,
    params: dict | None = None,
    parent_batch_id: str = "",
) -> dict:
    execute(
        "INSERT INTO job_batches (batch_id, job_type, label, project, total, params, "
        "parent_batch_id) VALUES (%s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (batch_id) DO NOTHING",
        (
            batch_id,
            job_type,
            label,
            project,
            int(total),
            Jsonb(params or {}),
            str(parent_batch_id or ""),
        ),
    )
    return get_batch(batch_id) or {}


def batch_job_ids(batch_id: str) -> list[str]:
    """A root batch owns no jobs; its child chunks do."""
    rows = query(
        "SELECT batch_id FROM job_batches WHERE batch_id=%s OR parent_batch_id=%s",
        (batch_id, batch_id),
    )
    return [str(row["batch_id"]) for row in rows] or [batch_id]


def get_batch(batch_id: str) -> dict | None:
    row = execute_one("SELECT * FROM job_batches WHERE batch_id=%s", (batch_id,))
    if not row:
        return None
    ids = Array(batch_job_ids(batch_id))
    counts = query(
        "SELECT status, count(*) AS n FROM compute_jobs WHERE parent_id = ANY(%s::text[]) "
        "GROUP BY status",
        (Array(ids),),
    )
    # A sweep belongs to the source version its runs were created from; the UI
    # groups research by version, so the batch list needs that label.
    version_row = execute_one(
        "SELECT source_version FROM backtest_runs WHERE batch_id = ANY(%s::text[]) "
        "AND source_version IS NOT NULL ORDER BY source_version DESC LIMIT 1",
        (Array(ids),),
    )
    by_status = {entry["status"]: int(entry["n"]) for entry in counts}
    row["status_counts"] = by_status
    row["completed"] = by_status.get("completed", 0)
    row["failed"] = by_status.get("failed", 0)
    row["cancelled"] = by_status.get("cancelled", 0)
    row["running"] = by_status.get("running", 0)
    row["queued"] = by_status.get("queued", 0)
    row["done"] = row["completed"] + row["failed"] + row["cancelled"]
    row["source_version"] = version_row["source_version"] if version_row else None
    return row


def list_batches(limit: int = 50, offset: int = 0) -> list[dict]:
    rows = query(
        "SELECT * FROM job_batches WHERE parent_batch_id='' "
        "ORDER BY created_at DESC LIMIT %s OFFSET %s",
        (max(1, min(200, int(limit))), max(0, int(offset))),
    )
    return [get_batch(row["batch_id"]) or row for row in rows]


def batch_count() -> int:
    row = execute_one("SELECT count(*) AS n FROM job_batches WHERE parent_batch_id=''")
    return int(row["n"]) if row else 0


def cancel_batch(batch_id: str) -> int:
    rows = query(
        "SELECT id FROM compute_jobs WHERE parent_id = ANY(%s::text[]) "
        "AND status IN ('queued','running')",
        (Array(batch_job_ids(batch_id)),),
    )
    changed = 0
    for row in rows:
        if cancel_job(row["id"]):
            changed += 1
    return changed


def job_summary() -> dict:
    rows = query(
        "SELECT job_type, status, count(*) AS n FROM compute_jobs "
        "WHERE status IN ('queued','running','failed') "
        "AND (status <> 'failed' OR completed_at > NOW() - interval '24 hours') "
        "GROUP BY job_type, status"
    )
    counts = {"queued": 0, "running": 0, "failed_today": 0}
    by_type: dict[str, dict[str, int]] = {}
    for row in rows:
        status = "failed_today" if row["status"] == "failed" else row["status"]
        counts[status] = counts.get(status, 0) + int(row["n"])
        entry = by_type.setdefault(row["job_type"], {"queued": 0, "running": 0, "failed_today": 0})
        entry[status] = entry.get(status, 0) + int(row["n"])
    oldest = execute_one(
        "SELECT EXTRACT(EPOCH FROM NOW() - min(created_at)) AS seconds "
        "FROM compute_jobs WHERE status='queued'"
    )
    return {
        "counts": counts,
        "by_type": by_type,
        "oldest_queued_seconds": float(oldest["seconds"]) if oldest and oldest["seconds"] else 0.0,
        "workers": worker_status(),
    }


def prune_workers(older_than_days: int = 7) -> int:
    return execute(
        "DELETE FROM worker_heartbeats WHERE last_poll_at < NOW() - make_interval(days => %s)",
        (int(older_than_days),),
    )


def heartbeat_worker(
    worker_id: str,
    role: str = "backtest",
    meta: dict | None = None,
    *,
    types: str = "",
    concurrency: int = 1,
) -> None:
    """Record that a worker process is alive and what it can run."""
    execute(
        "INSERT INTO worker_heartbeats "
        "(worker_id, role, last_poll_at, meta, types, concurrency) "
        "VALUES (%s, %s, NOW(), %s, %s, %s) "
        "ON CONFLICT (worker_id) DO UPDATE SET role=EXCLUDED.role, "
        "last_poll_at=NOW(), meta=EXCLUDED.meta, types=EXCLUDED.types, "
        "concurrency=EXCLUDED.concurrency",
        (worker_id, role, Jsonb(meta or {}), types, int(concurrency)),
    )


def worker_status() -> list[dict]:
    return query(
        "SELECT worker_id, role, types, concurrency, last_poll_at, "
        "EXTRACT(EPOCH FROM NOW() - last_poll_at) AS age_seconds "
        "FROM worker_heartbeats ORDER BY last_poll_at DESC"
    )


def throttle(key: str, interval: float) -> bool:
    """Return True at most once per `interval` seconds for the given key."""
    now = time.monotonic()
    with _throttle_lock:
        last = _throttle_state.get(key, 0.0)
        if now - last < interval:
            return False
        _throttle_state[key] = now
        return True


_throttle_lock = threading.Lock()
_throttle_state: dict[str, float] = {}


__all__ = [
    "ACTIVE_STATUSES",
    "HEARTBEAT_SECONDS",
    "JOB_TIMEOUT_SECONDS",
    "JobConflict",
    "JobContext",
    "PROJECT_CONCURRENCY",
    "QUEUE_TTL_HOURS",
    "STALE_SECONDS",
    "STATUSES",
    "active_job",
    "batch_count",
    "cancel_active_job",
    "cancel_batch",
    "cancel_job",
    "cancel_requested",
    "claim_job",
    "claim_next",
    "concurrency_limits",
    "create_batch",
    "enqueue_job",
    "finish_job",
    "get_batch",
    "heartbeat_job",
    "heartbeat_loop",
    "heartbeat_worker",
    "job_count",
    "job_is_alive",
    "job_logs",
    "job_row",
    "job_rows",
    "job_summary",
    "limit_for",
    "list_batches",
    "log_job",
    "new_job_id",
    "prune_workers",
    "reclaim_stale_jobs",
    "retry_job",
    "retry_or_fail",
    "throttle",
    "update_job",
    "worker_status",
]
