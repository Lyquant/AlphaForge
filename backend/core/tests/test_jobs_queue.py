"""Durable queue semantics: claim, limits, dedupe, retry, cancel."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from backend.core import jobs
from backend.core.db import execute


def _job(job_type: str = "backtest", **kwargs) -> str:
    job_id = f"t-{job_type}-{uuid.uuid4().hex[:8]}"
    jobs.enqueue_job(job_id, job_type, **kwargs)
    return job_id


def _worker() -> str:
    return f"test-{uuid.uuid4().hex[:8]}"


def test_concurrent_claims_do_not_duplicate(monkeypatch):
    monkeypatch.setenv("JOB_CONCURRENCY_BACKTEST", "10")
    ids = {_job() for _ in range(6)}
    claimed = []
    for _ in range(6):
        row = jobs.claim_next(["backtest"], _worker())
        assert row is not None
        claimed.append(row["id"])
    assert len(set(claimed)) == 6
    assert set(claimed) == ids
    assert jobs.claim_next(["backtest"], _worker()) is None


def test_per_type_capacity_is_enforced(monkeypatch):
    monkeypatch.setenv("JOB_CONCURRENCY_BACKTEST", "1")
    _job()
    _job()
    assert jobs.claim_next(["backtest"], _worker()) is not None
    assert jobs.claim_next(["backtest"], _worker()) is None


def test_priority_then_age_decides_the_order():
    old = _job(priority=200)
    new = _job(priority=10)
    assert jobs.claim_next(["backtest"], _worker())["id"] == new
    assert jobs.claim_next(["backtest"], _worker())["id"] == old


def test_dedupe_key_rejects_a_second_active_job():
    first = _job(dedupe_key="only-one")
    with pytest.raises(jobs.JobConflict) as excinfo:
        _job(dedupe_key="only-one")
    assert excinfo.value.job_id == first


def test_project_limit_stops_claiming_from_a_saturated_project():
    _job(project="proj")
    _job(project="proj")
    first = jobs.claim_next(
        ["backtest"], _worker(), limits={"backtest": 5}, project_limit=1
    )
    assert first is not None
    assert (
        jobs.claim_next(["backtest"], _worker(), limits={"backtest": 5}, project_limit=1)
        is None
    )


def test_retry_then_fail_after_attempts_are_exhausted():
    job_id = _job(max_attempts=2)
    worker_id = jobs.claim_job(job_id)
    assert worker_id
    first = jobs.JobContext(job_id=job_id, worker_id=worker_id)
    assert jobs.retry_or_fail(first, "transient") == "queued"
    row = jobs.job_row(job_id)
    assert row["status"] == "queued"
    assert row["attempts"] == 1
    assert row["available_at"] > datetime.now(UTC)
    execute("UPDATE compute_jobs SET available_at=NOW() WHERE id=%s", (job_id,))
    worker_id = jobs.claim_job(job_id)
    assert worker_id
    second = jobs.JobContext(job_id=job_id, worker_id=worker_id)
    assert jobs.retry_or_fail(second, "still broken") == "failed"
    assert jobs.job_row(job_id)["status"] == "failed"


def test_stale_reclaim_is_scoped_to_requested_types():
    first = _job(job_type="backtest")
    second = _job(job_type="sync")
    for job_id in (first, second):
        execute(
            "UPDATE compute_jobs SET status='running', worker_id='dead', attempts=1, "
            "started_at=NOW() - interval '1 hour', heartbeat_at=NOW() - interval '1 hour' "
            "WHERE id=%s",
            (job_id,),
        )
    jobs.reclaim_stale_jobs(stale_seconds=60, timeout_seconds=7200, job_types=["backtest"])
    assert jobs.job_row(first)["status"] == "failed"
    assert jobs.job_row(second)["status"] == "running"


def test_queued_jobs_are_not_failed_by_age_until_the_ttl(monkeypatch):
    monkeypatch.setenv("JOB_QUEUE_TTL_HOURS", "24")
    fresh = _job()
    execute(
        "UPDATE compute_jobs SET created_at=NOW() - interval '5 minutes' WHERE id=%s",
        (fresh,),
    )
    stale = _job()
    execute(
        "UPDATE compute_jobs SET created_at=NOW() - interval '48 hours' WHERE id=%s",
        (stale,),
    )
    jobs.reclaim_stale_jobs(job_types=["backtest"])
    assert jobs.job_row(fresh)["status"] == "queued"
    assert jobs.job_row(stale)["status"] == "failed"
    assert jobs.job_row(stale)["error"] == "queue expired"


def test_cancel_queued_and_running():
    queued = _job()
    cancelled = jobs.cancel_job(queued)
    assert cancelled and cancelled["status"] == "cancelled"
    assert cancelled["cancel_requested"] is True

    running = _job()
    assert jobs.claim_job(running)
    assert jobs.cancel_job(running)["cancel_requested"] is True
    assert jobs.job_row(running)["status"] == "running"


def test_retry_job_resets_terminal_jobs():
    job_id = _job()
    jobs.cancel_job(job_id)
    retried = jobs.retry_job(job_id)
    assert retried and retried["status"] == "queued"
    assert retried["cancel_requested"] is False


def test_batch_progress_aggregates_children():
    batch_id = f"batch-{uuid.uuid4().hex[:8]}"
    jobs.create_batch(batch_id, "backtest", label="grid", total=3)
    ids = [_job(parent_id=batch_id) for _ in range(3)]
    assert jobs.claim_job(ids[0])
    execute(
        "UPDATE compute_jobs SET status='completed', completed_at=NOW() WHERE id=%s",
        (ids[1],),
    )
    batch = jobs.get_batch(batch_id)
    assert batch is not None
    assert batch["total"] == 3
    assert batch["running"] == 1
    assert batch["completed"] == 1
    assert batch["queued"] == 1
    assert batch["done"] == 1


def test_job_result_serializes_dates_and_decimals():
    from datetime import date
    from decimal import Decimal

    job_id = _job()
    worker_id = jobs.claim_job(job_id)
    assert worker_id
    ctx = jobs.JobContext(job_id=job_id, worker_id=worker_id)
    assert ctx.update(result={"day": date(2026, 1, 5), "price": Decimal("10.5")})
    row = jobs.job_row(job_id)
    assert row["result"] == {"day": "2026-01-05", "price": 10.5}


def test_summary_reports_active_counts():
    _job()
    running = _job()
    assert jobs.claim_job(running)
    summary = jobs.job_summary()
    assert summary["counts"]["queued"] >= 1
    assert summary["counts"]["running"] >= 1
    assert summary["by_type"].get("backtest", {}).get("running", 0) >= 1
