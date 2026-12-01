"""Retention for append-only operational tables."""

from __future__ import annotations

import logging
import os
import threading
import time

from backend.core.db import execute_one, transaction

logger = logging.getLogger(__name__)

POLICIES: dict[str, int] = {
    "event_log": 30,
    "strategy_logs": 30,
    "strategy_notifications": 30,
    "idempotency_keys": 7,
    "rate_limit_counters": 1,
    "trade_audit": 365,
    "backtest_runs": 365,
    "compute_jobs": 30,
    "compute_job_logs": 30,
    "job_batches": 90,
    "worker_heartbeats": 7,
    "agent_steps": 180,
    "agent_turns": 180,
    "agent_threads": 365,
    "agent_episodes": 365,
    "agent_lessons": 730,
    "agent_definition_versions": 365,
}


def purge() -> dict[str, int]:
    removed: dict[str, int] = {}
    with transaction():
        row = execute_one("SELECT pg_try_advisory_xact_lock(847305) AS ok")
        if not row or not row["ok"]:
            return removed
        for table, days in POLICIES.items():
            column = "created_at"
            if table == "compute_job_logs":
                column = "ts"
            elif table == "worker_heartbeats":
                column = "last_poll_at"
            elif table == "rate_limit_counters":
                column = "window_start"
            try:
                if table == "compute_jobs":
                    from backend.core.db import execute

                    count = execute(
                        "DELETE FROM compute_jobs WHERE status NOT IN ('queued','running') "
                        "AND created_at < NOW() - (%s || ' days')::interval",
                        (int(days),),
                    )
                else:
                    count = _delete(table, column, days)
                if count:
                    removed[table] = count
            except Exception as exc:  # noqa: BLE001 - one table must not block the rest
                logger.warning("retention failed for %s: %s", table, exc)
        try:
            from backend.agent import memory as agent_memory

            expired = agent_memory.purge_expired()
            if expired:
                removed["agent_memories"] = expired
        except Exception as exc:  # noqa: BLE001
            logger.warning("retention failed for agent_memories: %s", exc)
    return removed


def _delete(table: str, column: str, days: int) -> int:
    from backend.core.db import execute

    return execute(
        f"DELETE FROM {table} WHERE {column} < NOW() - (%s || ' days')::interval",
        (int(days),),
    )


def start_thread() -> threading.Thread | None:
    if os.getenv("RETENTION_ENABLED", "true").strip().lower() not in ("1", "true", "yes"):
        return None

    def _loop() -> None:
        while True:
            try:
                removed = purge()
                if removed:
                    logger.info("retention removed %s", removed)
            except Exception:  # noqa: BLE001
                logger.exception("retention pass failed")
            time.sleep(24 * 3600)

    thread = threading.Thread(target=_loop, name="retention", daemon=True)
    thread.start()
    return thread


__all__ = ["POLICIES", "purge", "start_thread"]
