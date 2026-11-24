"""Backward-compatible re-export of the platform activity service."""

from backend.core.activity import (  # noqa: F401
    list_logs,
    list_notifications,
    log,
    mark_read,
    notify,
)

__all__ = ["list_logs", "list_notifications", "log", "mark_read", "notify"]
