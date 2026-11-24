"""Platform activity log and in-app notifications (module-neutral)."""

from __future__ import annotations

from backend.core.db import execute, query


def log(
    strategy_id: str,
    message: str,
    *,
    scope: str = "",
    ref_id: str = "",
    level: str = "info",
) -> None:
    execute(
        "INSERT INTO strategy_logs (strategy_id, scope, ref_id, level, message) "
        "VALUES (%s, %s, %s, %s, %s)",
        (strategy_id, scope, ref_id, level, str(message)[:4000]),
    )


def list_logs(
    strategy_id: str = "", scope: str = "", limit: int = 100
) -> list[dict]:
    clauses = []
    params: list = []
    if strategy_id:
        clauses.append("strategy_id=%s")
        params.append(strategy_id)
    if scope:
        clauses.append("scope=%s")
        params.append(scope)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(limit)
    return query(
        "SELECT id, strategy_id, scope, ref_id, level, message, created_at "
        f"FROM strategy_logs{where} ORDER BY id DESC LIMIT %s",
        tuple(params),
    )


def notify(
    strategy_id: str,
    title: str,
    body: str = "",
    *,
    account_id: str = "",
    kind: str = "info",
) -> None:
    execute(
        "INSERT INTO strategy_notifications (strategy_id, account_id, kind, title, body) "
        "VALUES (%s, %s, %s, %s, %s)",
        (strategy_id, account_id, kind, str(title)[:300], str(body)[:4000]),
    )


def list_notifications(unread_only: bool = False, limit: int = 100) -> list[dict]:
    where = " WHERE is_read=FALSE" if unread_only else ""
    return query(
        "SELECT id, strategy_id, account_id, kind, title, body, is_read, created_at "
        f"FROM strategy_notifications{where} ORDER BY id DESC LIMIT %s",
        (limit,),
    )


def mark_read(notification_id: int | None = None, account_id: str = "") -> int:
    if notification_id is None:
        if account_id:
            return execute(
                "UPDATE strategy_notifications SET is_read=TRUE "
                "WHERE is_read=FALSE AND (account_id=%s OR account_id='')",
                (account_id,),
            )
        return execute("UPDATE strategy_notifications SET is_read=TRUE WHERE is_read=FALSE")
    return execute(
        "UPDATE strategy_notifications SET is_read=TRUE WHERE id=%s", (notification_id,)
    )


__all__ = [
    "list_logs",
    "list_notifications",
    "log",
    "mark_read",
    "notify",
]
