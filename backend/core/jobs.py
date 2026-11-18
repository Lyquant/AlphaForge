"""Shared background-job mechanics for the compute and data-sync workers.

Both job kinds live in the same ``compute_jobs`` table so the reaper, the
single-active-job rule and the progress payload behave identically:

- enqueue under an advisory transaction lock, so a second worker cannot start
- claim the row with a ``worker_id``; every later write is fenced by it
- heartbeat while the job runs; the reaper fails jobs whose worker died
- cancel by flag; the worker notices between units of work
"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from datetime import UTC, datetime

from psycopg.types.json import Jsonb

from backend.core.db import execute, execute_one, query, transaction

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = ("queued", "running")
HEARTBEAT_SECONDS = 15
STALE_SECONDS = int(os.getenv("JOB_STALE_SECONDS", "120"))
JOB_TIMEOUT_SECONDS = int(os.getenv("JOB_TIMEOUT_SECONDS", "7200"))


class JobConflict(RuntimeError):
    """Another job is queued or running."""


def new_job_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def enqueue_job(
    job_id: str,
    job_type: str,
    *,
    advisory_lock: int,
    factor_name: str = "",
    market: str = "",
    total: int = 0,
    start_date=None,
    end_date=None,
    with_analysis: bool = False,
    params: dict | None = None,
    slot: int = 1,
) -> dict:
    """Insert a queued job; raises JobConflict when one is already active.

    ``slot`` gives each job kind its own lane: the partial unique index on
    ``(slot)`` keeps one active job per lane, so a long backtest does not
    block a factor compute (and vice versa).
    """
    with transaction() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (advisory_lock,))
        existing = conn.execute(
            "SELECT id FROM compute_jobs WHERE status IN ('queued','running') AND slot=%s LIMIT 1",
            (int(slot),),
        ).fetchone()
        if existing:
            raise JobConflict("A job of this kind is already running")
        conn.execute(
            "INSERT INTO compute_jobs "
            "(id, job_type, factor_name, market, status, slot, total, with_analysis, "
            " start_date, end_date, params) "
            "VALUES (%s, %s, %s, %s, 'queued', %s, %s, %s, %s, %s, %s)",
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
                Jsonb(params or {}),
            ),
        )
    return {
        "id": job_id,
        "job_type": job_type,
        "market": market,
        "factor_name": factor_name,
    }


def claim_job(job_id: str) -> str | None:
    """Move a queued job to running and return its worker token."""
    worker_id = f"pid-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    rows = query(
        "UPDATE compute_jobs SET status='running', started_at=NOW(), heartbeat_at=NOW(), "
        "worker_id=%s WHERE id=%s AND status='queued' RETURNING id",
        (worker_id, job_id),
    )
    return worker_id if rows else None


def job_is_alive(job_id: str, worker_id: str) -> bool:
    row = execute_one(
        "SELECT 1 AS ok FROM compute_jobs "
        "WHERE id=%s AND status='running' AND worker_id=%s",
        (job_id, worker_id),
    )
    return bool(row)


def update_job(
    job_id: str,
    worker_id: str,
    *,
    progress: int | None = None,
    total: int | None = None,
    computed: int | None = None,
    skipped: int | None = None,
    current: str | None = None,
) -> bool:
    """Update progress. Returns False when the job is no longer owned."""
    sets = ["heartbeat_at=NOW()"]
    params: list = []
    if progress is not None:
        sets.append("progress=%s")
        params.append(int(progress))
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
        "duration_seconds=%s, current_factor='' "
        "WHERE id=%s AND status='running' AND worker_id=%s",
        (status, error, round(float(duration_seconds), 3), job_id, worker_id),
    )


def log_job(job_id: str, message: str, level: str = "info") -> None:
    try:
        execute(
            "INSERT INTO compute_job_logs (job_id, level, message) VALUES (%s, %s, %s)",
            (job_id, level, message),
        )
    except Exception:  # pragma: no cover - logging must never break a job
        logger.debug("job log insert failed", exc_info=True)


def cancel_active_job(slot: int | None = None) -> dict | None:
    """Request cancellation of the active job; queued jobs are cancelled outright.

    ``slot`` narrows the request to one lane, so cancelling a factor compute
    does not stop a running backtest.
    """
    clauses = ["status IN ('queued','running')"]
    params: list = []
    if slot is not None:
        clauses.append("slot=%s")
        params.append(int(slot))
    rows = query(
        f"UPDATE compute_jobs SET cancel_requested=TRUE WHERE {' AND '.join(clauses)} RETURNING *",
        tuple(params),
    )
    if not rows:
        return None
    job = rows[0]
    if job["status"] == "queued":
        execute(
            "UPDATE compute_jobs SET status='cancelled', completed_at=NOW(), "
            "duration_seconds=EXTRACT(EPOCH FROM (NOW() - created_at)) WHERE id=%s",
            (job["id"],),
        )
        job = execute_one("SELECT * FROM compute_jobs WHERE id=%s", (job["id"],)) or job
    return job


def cancel_requested(job_id: str) -> bool:
    row = execute_one("SELECT cancel_requested FROM compute_jobs WHERE id=%s", (job_id,))
    return bool(row and row["cancel_requested"])


def reclaim_stale_jobs(
    stale_seconds: int = STALE_SECONDS,
    timeout_seconds: int = JOB_TIMEOUT_SECONDS,
) -> int:
    """Fail jobs whose worker died, that were never claimed, or that timed out."""
    now = datetime.now(UTC)
    stale = execute(
        "UPDATE compute_jobs SET status='failed', error='worker lost', "
        "completed_at=%s, duration_seconds=EXTRACT(EPOCH FROM (%s - created_at)) "
        "WHERE status='running' "
        "AND COALESCE(heartbeat_at, started_at, created_at) < %s - make_interval(secs => %s)",
        (now, now, now, int(stale_seconds)),
    )
    queued = execute(
        "UPDATE compute_jobs SET status='failed', error='never claimed', "
        "completed_at=%s, duration_seconds=EXTRACT(EPOCH FROM (%s - created_at)) "
        "WHERE status='queued' AND created_at < %s - interval '60 seconds'",
        (now, now, now),
    )
    timed_out = execute(
        "UPDATE compute_jobs SET status='failed', error='timeout', "
        "completed_at=%s, duration_seconds=EXTRACT(EPOCH FROM (%s - created_at)) "
        "WHERE status='running' AND started_at < %s - make_interval(secs => %s)",
        (now, now, now, int(timeout_seconds)),
    )
    return stale + queued + timed_out


def heartbeat_loop(job_id: str, worker_id: str, stop: threading.Event) -> None:
    while not stop.wait(HEARTBEAT_SECONDS):
        try:
            heartbeat_job(job_id, worker_id)
        except Exception:  # pragma: no cover
            logger.debug("heartbeat failed", exc_info=True)


def job_rows(limit: int = 50, status: str = "", job_type: str = "") -> list[dict]:
    clauses = []
    params: list = []
    if status:
        clauses.append("status=%s")
        params.append(status)
    if job_type:
        clauses.append("job_type=%s")
        params.append(job_type)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(int(limit))
    return query(
        f"SELECT * FROM compute_jobs {where} ORDER BY created_at DESC LIMIT %s", tuple(params)
    )


def job_row(job_id: str) -> dict | None:
    return execute_one("SELECT * FROM compute_jobs WHERE id=%s", (job_id,))


def job_logs(job_id: str, limit: int = 50) -> list[dict]:
    rows = query(
        "SELECT ts, level, message FROM compute_job_logs WHERE job_id=%s ORDER BY id DESC LIMIT %s",
        (job_id, int(limit)),
    )
    return list(reversed(rows))


def active_job() -> dict | None:
    rows = query(
        "SELECT * FROM compute_jobs WHERE status IN ('queued','running') "
        "ORDER BY created_at DESC LIMIT 1"
    )
    return rows[0] if rows else None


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
    "STALE_SECONDS",
    "active_job",
    "cancel_active_job",
    "cancel_requested",
    "claim_job",
    "enqueue_job",
    "finish_job",
    "heartbeat_job",
    "heartbeat_loop",
    "job_is_alive",
    "job_logs",
    "job_row",
    "job_rows",
    "log_job",
    "new_job_id",
    "reclaim_stale_jobs",
    "throttle",
    "update_job",
]
