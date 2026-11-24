"""Paper trading scheduler.

This process no longer executes trades itself: it enqueues a deduplicated
``trading_tick`` job every ``TRADER_POLL_SECONDS``. The queue's per-type
capacity keeps one tick at a time, and workers do the matching/planning.

    PYTHONPATH=. .venv/bin/python scripts/run_trader.py
"""

from __future__ import annotations

import logging
import os
import socket
import time

os.environ.setdefault("DB_POOL_MAX_SIZE", "4")

from backend.core import jobs, worker  # noqa: E402
from backend.core.db import init_pool, init_schema  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("alphaforge.trader")
WORKER_ID = f"trader-{socket.gethostname()}-{os.getpid()}"
POLL_SECONDS = float(os.getenv("TRADER_POLL_SECONDS", "5"))


def enqueue_tick() -> str | None:
    job_id = jobs.new_job_id("cj-tick")
    try:
        jobs.enqueue_job(
            job_id,
            "trading_tick",
            dedupe_key="trading_tick",
            priority=40,
            max_attempts=2,
        )
    except jobs.JobConflict:
        return None
    worker.submit(job_id)
    return job_id


def main() -> None:
    init_pool()
    if not init_schema():
        raise SystemExit("could not initialize the schema")
    logger.info("paper trading scheduler started as %s", WORKER_ID)
    while True:
        try:
            jobs.heartbeat_worker(
                WORKER_ID, "trader", {"pid": os.getpid()}, types="trading_tick"
            )
            job_id = enqueue_tick()
            if job_id:
                logger.info("queued trading tick %s", job_id)
        except KeyboardInterrupt:
            break
        except Exception:  # noqa: BLE001 - keep the scheduler alive
            logger.exception("trader enqueue failed")
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
