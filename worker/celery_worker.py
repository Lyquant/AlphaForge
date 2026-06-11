"""Standalone Celery worker for AlphaForge tasks.

Usage:
    cd worker && conda activate af-worker
    python celery_worker.py

Or directly:
    celery -A backend.core.celery_app worker --loglevel=info --queues=default,factor_compute,training

Requires:
    CELERY_BROKER_URL=redis://localhost:6379/0
"""

from __future__ import annotations

import logging
import os
import signal
import sys

# Add project root to path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
logger = logging.getLogger("celery_worker")


def main():
    logger.info("=" * 60)
    logger.info("AlphaForge Celery Worker")
    logger.info("=" * 60)

    broker = os.environ.get("CELERY_BROKER_URL")
    if not broker:
        logger.error("CELERY_BROKER_URL not set. Cannot start Celery worker.")
        logger.info("Fallback: using PostgreSQL-based task queue via worker.py")
        # Optionally fall back to the polling-based worker
        try:
            logger.info("Starting polling-based worker as fallback...")
            import worker.worker as polling_worker
            polling_worker.main()
        except Exception as e:
            logger.error(f"Polling worker also failed: {e}")
            sys.exit(1)
        return

    logger.info(f"Broker: {broker}")

    from backend.core.celery_app import get_celery_app
    app = get_celery_app()

    if app is None:
        logger.error("Celery app not initialized. Check CELERY_BROKER_URL and redis-py installation.")
        sys.exit(1)

    # Graceful shutdown
    def shutdown(signum, frame):
        logger.info("Shutting down Celery worker...")
        app.control.shutdown()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    logger.info("Starting Celery worker (queues: default, factor_compute, training)")
    logger.info("Use Ctrl+C to stop")

    # Start the worker inline
    argv = [
        "worker",
        "--loglevel=info",
        "--queues=default,factor_compute,training",
        "--concurrency=4",
        "--prefetch-multiplier=1",
        "--max-tasks-per-child=100",
    ]
    app.worker_main(argv)


if __name__ == "__main__":
    main()
