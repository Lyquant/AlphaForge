"""Celery application configuration for AlphaForge.

When CELERY_BROKER_URL is set, Celery is used for async task execution.
When not set, falls back to the existing PostgreSQL-based task queue.

Usage:
    celery -A backend.core.celery_app worker --loglevel=info

Or use the standalone worker:
    cd worker && python celery_worker.py
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

# Lazy init — only create Celery app if broker URL is configured
_celery_app = None


def get_celery_app():
    """Get or create Celery application. Returns None if not configured."""
    global _celery_app
    if _celery_app is not None:
        return _celery_app

    broker_url = os.environ.get("CELERY_BROKER_URL")
    if not broker_url:
        logger.debug("CELERY_BROKER_URL not set, Celery disabled")
        return None

    try:
        from celery import Celery

        _celery_app = Celery(
            "alphaforge",
            broker=broker_url,
            backend=os.environ.get("CELERY_RESULT_BACKEND", broker_url),
            include=[
                "backend.tasks.celery_tasks",
            ],
        )

        _celery_app.conf.update(
            task_serializer="json",
            accept_content=["json"],
            result_serializer="json",
            timezone="Asia/Shanghai",
            enable_utc=True,
            task_track_started=True,
            task_acks_late=True,
            worker_prefetch_multiplier=1,
            task_default_queue="default",
            task_queues={
                "default": {"routing_key": "default.#"},
                "factor_compute": {"routing_key": "factor.#"},
                "training": {"routing_key": "training.#"},
            },
            task_routes={
                "backend.tasks.celery_tasks.run_factor_compute": {"queue": "factor_compute"},
                "backend.tasks.celery_tasks.run_training": {"queue": "training"},
            },
        )

        logger.info(f"Celery configured with broker: {broker_url}")
        return _celery_app

    except ImportError:
        logger.warning("celery not installed, async tasks disabled")
        return None
    except Exception as e:
        logger.warning(f"Celery initialization failed: {e}")
        return None


def run_task_sync(task_fn, *args, **kwargs):
    """Run a task via Celery if available, otherwise execute synchronously.

    This provides a transparent fallback so code doesn't need to check
    whether Celery is configured.

    Args:
        task_fn: The function to execute
        *args, **kwargs: Arguments to pass to the function

    Returns:
        Task result (sync) or AsyncResult (Celery)
    """
    app = get_celery_app()
    if app is None:
        logger.debug(f"Running task synchronously: {task_fn.__name__}")
        return task_fn(*args, **kwargs)

    # Celery is available — dispatch as async task
    logger.debug(f"Dispatching task to Celery: {task_fn.__name__}")
    return task_fn.delay(*args, **kwargs)
