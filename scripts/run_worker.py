"""External job worker.

Start one or more processes; each claims jobs from PostgreSQL. Scale CPU-bound
queues (backtests) by starting more processes, not by raising --concurrency.

    PYTHONPATH=. .venv/bin/python scripts/run_worker.py --types backtest
    PYTHONPATH=. .venv/bin/python scripts/run_worker.py --types all --concurrency 2
    PYTHONPATH=. .venv/bin/python scripts/run_worker.py --once
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

os.environ.setdefault("DB_POOL_MAX_SIZE", "4")

from backend.core import worker  # noqa: E402
from backend.core.db import init_pool, init_schema  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("alphaforge.worker")


def _types(value: str) -> list[str]:
    if not value or value.strip().lower() == "all":
        return list(worker.ALL_TYPES)
    selected = [item.strip() for item in value.split(",") if item.strip()]
    unknown = [item for item in selected if item not in worker.HANDLER_SPECS]
    if unknown:
        raise SystemExit(f"unknown job type(s): {unknown}")
    return selected


def main() -> int:
    parser = argparse.ArgumentParser(description="AlphaForge job worker")
    parser.add_argument("--types", default=os.getenv("WORKER_TYPES", "all"))
    parser.add_argument("--concurrency", type=int, default=int(os.getenv("WORKER_CONCURRENCY", "1")))
    parser.add_argument("--poll", type=float, default=float(os.getenv("WORKER_POLL_SECONDS", "1.0")))
    parser.add_argument("--once", action="store_true", help="drain the queue, then exit")
    args = parser.parse_args()

    selected = _types(args.types)
    init_pool()
    if not init_schema():
        logger.error("could not initialize the schema")
        return 1
    if args.once:
        ran = 0
        while worker.run_once(selected):
            ran += 1
        logger.info("ran %s job(s)", ran)
        return 0
    worker.run_forever(selected, concurrency=max(1, args.concurrency), poll_seconds=args.poll)
    return 0


if __name__ == "__main__":
    sys.exit(main())
