"""The module's own daily scheduler.

AlphaForge owns the sync cadence: a daemon thread wakes up at the configured
time, queues a sync job and lets the job runner do the work. The pg_cron jobs
in the market database stay responsible for database-level maintenance
(VACUUM, health snapshots).
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import threading

from backend.core.leader import DATA_SCHEDULER, LeaderLock
from backend.datafeed.config import get_data_setting
from backend.datafeed.providers.registry import resolve_provider_chain

logger = logging.getLogger(__name__)


def _sync_time() -> str:
    """Configured sync time (HH:MM), falling back to the environment."""
    default = os.getenv("DATA_SYNC_TIME", "18:20")
    return str(get_data_setting("schedule.time", default))


class SyncScheduler:
    """Runs the daily sync at ``schedule.time`` (local time)."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_run: dt.datetime | None = None
        self._last_error: str | None = None
        self._leader = LeaderLock(DATA_SCHEDULER, "data-scheduler")

    # ── lifecycle ────────────────────────────────────────────────────

    def start(self) -> bool:
        if not get_data_setting("schedule.enabled", True):
            logger.info("data scheduler disabled by configuration")
            return False
        if self._thread is not None and self._thread.is_alive():
            return True
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="data-scheduler", daemon=True)
        self._thread.start()
        logger.info("data scheduler started (daily at %s)", _sync_time())
        return True

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2)
        self._thread = None
        self._leader.release()

    # ── loop ─────────────────────────────────────────────────────────

    def _next_run(self) -> dt.datetime:
        now = dt.datetime.now()
        hour, _, minute = _sync_time().partition(":")
        try:
            target = now.replace(hour=int(hour), minute=int(minute), second=0, microsecond=0)
        except ValueError:
            target = now.replace(hour=18, minute=20, second=0, microsecond=0)
        if target <= now:
            target += dt.timedelta(days=1)
        return target

    def _loop(self) -> None:
        while not self._stop.is_set():
            if not self._leader.try_acquire():
                self._stop.wait(30)
                continue
            target = self._next_run()
            while not self._stop.is_set():
                remaining = (target - dt.datetime.now()).total_seconds()
                if remaining <= 0:
                    break
                if not self._leader.try_acquire():
                    break
                self._stop.wait(min(remaining, 60))
            if self._stop.is_set():
                return
            if not self._leader.is_leader:
                continue
            try:
                self.run_once()
            except Exception as exc:  # pragma: no cover - the loop must survive
                self._last_error = str(exc)
                logger.exception("scheduled data sync failed")

    # ── work ─────────────────────────────────────────────────────────

    def run_once(self, datasets: list[str] | None = None, mode: str = "incremental") -> dict:
        """Queue a sync run right now."""
        from backend.datafeed.sync import enqueue_sync

        names = datasets or list(get_data_setting("sync.datasets", []))
        chain = resolve_provider_chain()
        result = enqueue_sync(names, chain, mode=mode)
        self._last_run = dt.datetime.now()
        self._last_error = None
        logger.info("queued scheduled data sync for %s via %s", ",".join(names), ",".join(chain))
        return result

    def status(self) -> dict:
        return {
            "running": bool(self._thread and self._thread.is_alive()),
            "enabled": bool(get_data_setting("schedule.enabled", True)),
            "time": _sync_time(),
            "next_run": self._next_run().isoformat(timespec="seconds") if self._thread else None,
            "last_run": self._last_run.isoformat(timespec="seconds") if self._last_run else None,
            "last_error": self._last_error,
        }


SCHEDULER = SyncScheduler()


__all__ = ["SCHEDULER", "SyncScheduler"]
