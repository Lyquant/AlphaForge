"""PostgreSQL outbox for versioned domain events.

AlphaForge runs as a single process today; this table is the cheap equivalent
of QuantDinger's Kafka topics and is the seam a future worker process or
external consumer can drain.
"""

from __future__ import annotations

from psycopg.types.json import Jsonb

from backend.core.db import execute_returning, query


def emit(topic: str, payload: dict) -> int:
    rows = execute_returning(
        "INSERT INTO event_log (topic, payload) VALUES (%s, %s) RETURNING id",
        (topic, Jsonb(payload)),
    )
    return int(rows[0]["id"]) if rows else 0


def list_events(topic: str = "", limit: int = 100) -> list[dict]:
    if topic:
        return query(
            "SELECT id, topic, payload, created_at FROM event_log "
            "WHERE topic=%s ORDER BY id DESC LIMIT %s",
            (topic, limit),
        )
    return query(
        "SELECT id, topic, payload, created_at FROM event_log ORDER BY id DESC LIMIT %s",
        (limit,),
    )


__all__ = ["emit", "list_events"]
