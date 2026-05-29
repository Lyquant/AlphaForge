"""Task repository layer — SQL operations only, wraps core/db.py."""
from __future__ import annotations

import json

from backend.core.db import execute, execute_one, query


def get_task_row(task_id: str) -> dict | None:
    return execute_one("SELECT * FROM tasks WHERE id = %s", (task_id,))


def list_task_rows(type_filter: str | None, status_filter: str | None) -> list[dict]:
    sql = "SELECT * FROM tasks WHERE 1=1"
    params: list = []
    if type_filter:
        sql += " AND type = %s"
        params.append(type_filter)
    if status_filter:
        sql += " AND status = %s"
        params.append(status_filter)
    sql += " ORDER BY created_at DESC"
    return query(sql, tuple(params))


def insert_task_row(task: dict) -> None:
    execute(
        """INSERT INTO tasks
        (id, name, type, env, status, progress, priority, params_json, metrics_json, error, created_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            task["id"], task["name"], task["type"], task.get("env"),
            task["status"], task["progress"], task["priority"],
            json.dumps(task.get("params", {})),
            json.dumps(task.get("metrics")),
            task.get("error", ""),
            task["created_at"],
        ),
    )


def update_task_row(task: dict) -> None:
    execute(
        """UPDATE tasks SET
        status=%s, progress=%s, started_at=%s, completed_at=%s,
        duration_seconds=%s, params_json=%s, metrics_json=%s, error=%s
        WHERE id=%s""",
        (
            task["status"], task["progress"],
            task.get("started_at"),
            task.get("completed_at"),
            task.get("duration_seconds"),
            json.dumps(task.get("params", {})),
            json.dumps(task.get("metrics")),
            task.get("error", ""),
            task["id"],
        ),
    )
