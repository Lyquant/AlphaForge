"""Rate limiting with an in-process or PostgreSQL-backed window."""

from __future__ import annotations

import os
import threading
import time

_lock = threading.Lock()
_events: dict[str, list[float]] = {}
_MAX_KEYS = 20_000


def _memory_check(bucket: str, limit: int, window: int) -> tuple[bool, int]:
    now = time.time()
    cutoff = now - window
    with _lock:
        if len(_events) > _MAX_KEYS:
            _events.clear()
        timestamps = [t for t in _events.get(bucket, []) if t > cutoff]
        allowed = len(timestamps) < limit
        if allowed:
            timestamps.append(now)
        _events[bucket] = timestamps
        return allowed, len(timestamps)


def _postgres_check(bucket: str, limit: int, window: int) -> tuple[bool, int]:
    from backend.core.db import execute_returning

    rows = execute_returning(
        "INSERT INTO rate_limit_counters (bucket, window_start, count) "
        "VALUES (%s, to_timestamp(floor(extract(epoch FROM NOW()) / %s) * %s), 1) "
        "ON CONFLICT (bucket, window_start) DO UPDATE "
        "SET count = rate_limit_counters.count + 1 RETURNING count",
        (bucket, window, window),
    )
    count = int(rows[0]["count"]) if rows else 0
    return count <= limit, count


def check(bucket: str, limit: int, window: int = 60) -> tuple[bool, int]:
    backend = os.getenv("RATE_LIMIT_BACKEND", "memory").strip().lower()
    if backend == "postgres":
        try:
            return _postgres_check(bucket, limit, window)
        except Exception:
            # A limiter outage must not take the API down.
            pass
    return _memory_check(bucket, limit, window)


def reset() -> None:
    """Clear in-process counters (tests)."""
    with _lock:
        _events.clear()


__all__ = ["check", "reset"]
