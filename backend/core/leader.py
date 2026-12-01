"""Advisory-lock leader election for per-process schedulers.

Each uvicorn worker starts its own data scheduler, alert loop and health
monitor. Only the process holding the session advisory lock may run them; the
lock is released automatically if the process or its connection dies, and the
other processes retry.
"""

from __future__ import annotations

import logging
import os
from contextlib import suppress

import psycopg

logger = logging.getLogger(__name__)


class LeaderLock:
    def __init__(self, key: int, name: str = "") -> None:
        self.key = int(key)
        self.name = name or str(key)
        self._conn: psycopg.Connection | None = None

    @property
    def is_leader(self) -> bool:
        return self._conn is not None and not self._conn.closed

    def try_acquire(self) -> bool:
        """Become the leader, or confirm we still are. Never blocks."""
        if self.is_leader:
            return True
        dsn = os.getenv("DATABASE_URL", "").strip()
        if not dsn:
            return False
        try:
            conn = psycopg.connect(dsn, autocommit=True, application_name=f"leader:{self.name}")
            row = conn.execute("SELECT pg_try_advisory_lock(%s)", (self.key,)).fetchone()
            if row and row[0]:
                self._conn = conn
                logger.info("leader acquired: %s", self.name)
                return True
            conn.close()
        except Exception as exc:  # noqa: BLE001 - a scheduler must not crash the app
            logger.warning("leader election failed for %s: %s", self.name, exc)
            self._conn = None
        return False

    def release(self) -> None:
        conn, self._conn = self._conn, None
        if conn is None:
            return
        with suppress(Exception):
            conn.execute("SELECT pg_advisory_unlock(%s)", (self.key,))
        with suppress(Exception):
            conn.close()
        logger.info("leader released: %s", self.name)

    def __enter__(self) -> LeaderLock:
        self.try_acquire()
        return self

    def __exit__(self, *exc_info) -> None:
        self.release()


DATA_SCHEDULER = 847320
INDICATOR_SCHEDULER = 847321
RETENTION = 847322
HEALTH_MONITOR = 847323
TRADING_TICK = 847324
AGENT_SCHEDULER = 847325
AGENT_TASK_SCHEDULER = 847326


__all__ = [
    "AGENT_SCHEDULER",
    "AGENT_TASK_SCHEDULER",
    "DATA_SCHEDULER",
    "HEALTH_MONITOR",
    "INDICATOR_SCHEDULER",
    "LeaderLock",
    "RETENTION",
    "TRADING_TICK",
]
