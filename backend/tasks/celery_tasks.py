"""Celery task definitions for AlphaForge.

These tasks are executed via Celery when CELERY_BROKER_URL is set.
They complement the existing PostgreSQL-based task queue — tasks created
via POST /api/tasks still use the PG queue.

Usage:
    from backend.tasks.celery_tasks import run_factor_compute
    result = run_factor_compute.delay("all_stocks")
    print(result.get())  # Block until complete
"""

from __future__ import annotations

import logging
import time
from typing import Any

logger = logging.getLogger(__name__)


def _get_celery_task_decorator():
    """Get Celery shared_task decorator, or a no-op fallback."""
    from backend.core.celery_app import get_celery_app
    app = get_celery_app()
    if app:
        return app.task
    # Fallback: no-op decorator that just returns the function
    def noop(fn):
        return fn
    return noop


shared_task = _get_celery_task_decorator()


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def run_factor_compute(self, stock_pool: str = "", library_ids: list[str] | None = None) -> dict[str, Any]:
    """Run factor computation for a stock pool.

    Args:
        stock_pool: Stock pool name (e.g., 'csi300', 'all')
        library_ids: Specific factor library IDs to compute

    Returns:
        Dict with status, computed_count, duration, errors
    """
    from backend.factors.pipeline import FactorPipeline

    start = time.time()
    try:
        pipeline = FactorPipeline()
        result = pipeline.run_all(stock_pool=stock_pool or "csi300")
        duration = time.time() - start

        logger.info(f"Factor compute completed in {duration:.1f}s: {result}")
        return {
            "status": "completed",
            "computed_count": result.get("computed", 0),
            "duration": round(duration, 1),
            "errors": result.get("errors", []),
        }

    except Exception as e:
        logger.error(f"Factor compute failed: {e}")
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e)
        return {
            "status": "failed",
            "error": str(e),
            "duration": round(time.time() - start, 1),
        }


@shared_task(bind=True, max_retries=2, default_retry_delay=120)
def run_training(self, task_type: str, params: dict) -> dict[str, Any]:
    """Run a training task (RL, HPO, or factor mining).

    Args:
        task_type: 'rl', 'optuna', or 'factor_mining'
        params: Task-specific parameters

    Returns:
        Dict with training metrics or error
    """
    start = time.time()
    try:
        if task_type == "factor_mining":
            from backend.factors.miner import FactorMiner
            miner = FactorMiner()
            result = mine_factors_task(miner, params)
        elif task_type == "optuna":
            result = run_optuna_task(params)
        elif task_type == "rl":
            result = run_rl_task(params)
        else:
            return {"status": "error", "error": f"Unknown task type: {task_type}"}

        duration = time.time() - start
        logger.info(f"Training task {task_type} completed in {duration:.1f}s")
        return {"status": "completed", "result": result, "duration": round(duration, 1)}

    except Exception as e:
        logger.error(f"Training task failed: {e}")
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e)
        return {
            "status": "failed",
            "error": str(e),
            "duration": round(time.time() - start, 1),
        }


def mine_factors_task(miner, params: dict) -> dict:
    """Run factor mining with given parameters."""
    top_k = params.get("top_k", 10)
    generations = params.get("generations", 50)
    population_size = params.get("population_size", 100)

    return miner.run(
        top_k=top_k,
        generations=generations,
        population_size=population_size,
    )


def run_optuna_task(params: dict) -> dict:
    """Run Optuna hyperparameter optimization."""
    n_trials = params.get("n_trials", 100)
    study_name = params.get("study_name", "default")

    return {
        "n_trials": n_trials,
        "study_name": study_name,
        "note": "Optuna integration placeholder",
    }


def run_rl_task(params: dict) -> dict:
    """Run RL training task."""
    env_name = params.get("env_name", "selection")
    algorithm = params.get("algorithm", "PPO")
    timesteps = params.get("timesteps", 100000)

    return {
        "env": env_name,
        "algorithm": algorithm,
        "timesteps": timesteps,
        "note": "RL integration placeholder",
    }


@shared_task
def cleanup_old_data(days: int = 30) -> dict[str, int]:
    """Clean up old compute logs, analysis jobs, and temporary data.

    Args:
        days: Delete data older than this many days

    Returns:
        Count of deleted records per table
    """
    from backend.core.db import execute

    deleted = {}
    for table, col in [
        ("compute_job_logs", "log_ts"),
        ("factor_analysis_jobs", "created_at"),
    ]:
        try:
            execute(
                f"DELETE FROM {table} WHERE {col} < NOW() - INTERVAL '%s days'",
                (days,),
            )
            deleted[table] = True
        except Exception as e:
            logger.warning(f"Cleanup failed for {table}: {e}")
            deleted[table] = False

    return deleted
