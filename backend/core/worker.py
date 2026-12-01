"""Worker process: claim durable jobs and dispatch them to handlers.

The API only enqueues in production (``WORKER_MODE=external``); workers are
plain processes started by systemd (or by hand). Each process runs one job at
a time by default; start several processes to scale CPU-bound work, or pass
``--concurrency`` for I/O-heavy queues.

Inline mode keeps development simple: ``submit(job_id)`` runs the job in a
small local executor so a single ``make dev-backend`` still works.
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import cast

from backend.core import jobs

logger = logging.getLogger(__name__)

Handler = Callable[[dict, jobs.JobContext], None]

# job_type -> (module, function). Imported lazily so the API process does not
# pull the backtest/indicator/trading stacks just to enqueue.
HANDLER_SPECS: dict[str, tuple[str, str]] = {
    "backtest": ("backend.backtest.runner", "run_claimed"),
    "all": ("backend.factors.engine.compute", "run_claimed"),
    "single": ("backend.factors.engine.compute", "run_claimed"),
    "missing": ("backend.factors.engine.compute", "run_claimed"),
    "sync": ("backend.datafeed.sync", "run_claimed"),
    "market_sync": ("backend.markets.history", "run_claimed"),
    "strategy_preview": ("backend.strategies.service", "run_preview_job"),
    "indicator_alerts": ("backend.indicators.alerts", "run_check_job"),
    "trading_tick": ("backend.trading.runtime", "run_tick_job"),
    "trading_step": ("backend.trading.runtime", "run_step_job"),
    "trading_match": ("backend.trading.runtime", "run_match_job"),
    "plan_execute": ("backend.trading.runtime", "run_plan_job"),
    "agent_turn": ("backend.agent.assistant", "run_turn_job"),
    "agent_reindex": ("backend.agent.embeddings", "run_reindex_job"),
    "agent_reflect": ("backend.agent.learning", "run_reflect_job"),
    "agent_task_tick": ("backend.agent.tasks", "run_tick_job"),
}

ALL_TYPES = tuple(HANDLER_SPECS)

_INLINE_EXECUTOR: ThreadPoolExecutor | None = None
_INLINE_LOCK = threading.Lock()
_INLINE_CONCURRENCY = int(os.getenv("INLINE_CONCURRENCY", "1"))
_INLINE_FUTURES: set = set()


def handler_for(job_type: str) -> Handler | None:
    spec = HANDLER_SPECS.get(job_type)
    if not spec:
        return None
    module_name, function_name = spec
    module = __import__(module_name, fromlist=[function_name])
    return cast(Handler, getattr(module, function_name))


def external_mode() -> bool:
    return os.getenv("WORKER_MODE", "inline").strip().lower() == "external"


def _inline_executor() -> ThreadPoolExecutor:
    global _INLINE_EXECUTOR
    with _INLINE_LOCK:
        if _INLINE_EXECUTOR is None:
            _INLINE_EXECUTOR = ThreadPoolExecutor(
                max_workers=max(1, _INLINE_CONCURRENCY), thread_name_prefix="inline-job"
            )
        return _INLINE_EXECUTOR


def submit(job_id: str) -> None:
    """Run a freshly enqueued job inline, unless an external worker owns work."""
    if external_mode():
        return
    future = _inline_executor().submit(execute_job, job_id)
    with _INLINE_LOCK:
        _INLINE_FUTURES.add(future)
    future.add_done_callback(_forget)


def _forget(future) -> None:
    with _INLINE_LOCK:
        _INLINE_FUTURES.discard(future)


def wait_idle(timeout: float = 120.0) -> bool:
    """Wait for inline jobs to finish (tests and graceful shutdown)."""
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        with _INLINE_LOCK:
            pending = [future for future in _INLINE_FUTURES if not future.done()]
        if not pending:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)


def execute_job(job_id: str, worker_id: str | None = None) -> bool:
    """Claim one specific job and run its handler. Returns True when claimed."""
    worker_id = jobs.claim_job(job_id, worker_id)
    if not worker_id:
        return False
    job = jobs.job_row(job_id)
    if not job:
        return False
    ctx = jobs.JobContext(job_id=job_id, worker_id=worker_id)
    try:
        _dispatch(job, ctx)
    except Exception as exc:  # noqa: BLE001 - never strand a claimed job
        logger.exception("job %s crashed before dispatch", job_id)
        ctx.retry_or_fail(f"{type(exc).__name__}: {exc}")
    return True


def _dispatch(job: dict, ctx: jobs.JobContext) -> None:
    handler = handler_for(str(job.get("job_type") or ""))
    if handler is None:
        ctx.log(f"no handler registered for job_type '{job.get('job_type')}'", "error")
        ctx.finish("failed", f"no handler for job_type '{job.get('job_type')}'")
        return
    logger.info("job %s started (type=%s)", ctx.job_id, job.get("job_type"))
    stop = threading.Event()
    heartbeat = threading.Thread(
        target=jobs.heartbeat_loop, args=(ctx.job_id, ctx.worker_id, stop), daemon=True
    )
    heartbeat.start()
    try:
        handler(job, ctx)
    except Exception as exc:  # noqa: BLE001 - a job failure must not kill the worker
        logger.exception("job %s failed", ctx.job_id)
        ctx.log(f"{type(exc).__name__}: {exc}", "error")
        ctx.retry_or_fail(f"{type(exc).__name__}: {exc}")
    else:
        current = jobs.job_row(ctx.job_id) or {}
        if current.get("status") == "running" and current.get("worker_id") == ctx.worker_id:
            ctx.finish("completed")
    finally:
        stop.set()


def _worker_id() -> str:
    return f"worker-{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"


def run_once(types: list[str] | tuple[str, ...] | None = None) -> bool:
    """Claim and run one job. Returns False when the queue is empty."""
    selected = [t for t in (types or ALL_TYPES) if t in HANDLER_SPECS]
    worker_id = _worker_id()
    job = jobs.claim_next(selected, worker_id)
    if not job:
        return False
    ctx = jobs.JobContext(job_id=str(job["id"]), worker_id=worker_id)
    _dispatch(job, ctx)
    return True


def _loop(types: list[str], worker_id: str, stop: threading.Event, poll: float) -> None:
    last_reap = 0.0
    last_beat = 0.0
    while not stop.is_set():
        now = time.monotonic()
        if now - last_reap >= 30:
            try:
                jobs.reclaim_stale_jobs(job_types=types)
            except Exception:  # noqa: BLE001 - the loop must survive
                logger.debug("stale reclaim failed", exc_info=True)
            last_reap = now
        if now - last_beat >= 15:
            try:
                jobs.heartbeat_worker(
                    worker_id, "worker", {"pid": os.getpid(), "types": types},
                    types=",".join(types), concurrency=1,
                )
            except Exception:  # noqa: BLE001
                logger.debug("worker heartbeat failed", exc_info=True)
            last_beat = now
        try:
            job = jobs.claim_next(types, worker_id)
        except Exception:  # noqa: BLE001
            logger.exception("job claim failed")
            stop.wait(poll)
            continue
        if not job:
            stop.wait(poll)
            continue
        ctx = jobs.JobContext(job_id=str(job["id"]), worker_id=worker_id)
        _dispatch(job, ctx)
        stop.wait(0.1)


def run_forever(
    types: list[str] | tuple[str, ...] | None = None,
    *,
    concurrency: int = 1,
    poll_seconds: float = 1.0,
    stop: threading.Event | None = None,
) -> None:
    """Run workers until SIGTERM/SIGINT; each thread claims one job at a time."""
    selected = [t for t in (types or ALL_TYPES) if t in HANDLER_SPECS]
    unknown = [t for t in (types or []) if t not in HANDLER_SPECS]
    if unknown:
        raise ValueError(f"unknown job type(s): {unknown}")
    if not selected:
        raise ValueError("no job types selected")
    stop = stop or threading.Event()
    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stop.set())
    threads = []
    for index in range(max(1, concurrency)):
        worker_id = f"{_worker_id()}-{index + 1}"
        thread = threading.Thread(
            target=_loop,
            args=(selected, worker_id, stop, poll_seconds),
            name=f"job-worker-{index + 1}",
            daemon=True,
        )
        thread.start()
        threads.append(thread)
    logger.info(
        "worker started: types=%s concurrency=%s pid=%s", selected, concurrency, os.getpid()
    )
    try:
        while not stop.is_set():
            stop.wait(1.0)
    finally:
        stop.set()
        for thread in threads:
            thread.join(timeout=5)


__all__ = [
    "ALL_TYPES",
    "HANDLER_SPECS",
    "execute_job",
    "external_mode",
    "handler_for",
    "run_forever",
    "run_once",
    "submit",
    "wait_idle",
]
