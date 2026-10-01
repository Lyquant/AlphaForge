"""Notification service — in-memory notification store with simple API.

Notifications are created when:
- Compute jobs complete/fail
- Monitoring detects warning/critical factors
- Mining jobs complete
- Batch analysis completes

Clients poll GET /api/notifications?since=<timestamp> for new notifications.
"""

import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter

logger = logging.getLogger(__name__)
router = APIRouter()

# In-memory notification store (bounded)
_notifications: list[dict] = []
_MAX_NOTIFICATIONS = 200


def _add_notification(type: str, title: str, message: str, level: str = "info", data: dict | None = None) -> dict:
    """Add a notification to the store."""
    notif = {
        "id": f"notif-{uuid.uuid4().hex[:8]}",
        "type": type,
        "title": title,
        "message": message,
        "level": level,  # info, warning, error, success
        "data": data or {},
        "created_at": datetime.now(timezone.utc).isoformat(),
        "read": False,
    }
    _notifications.append(notif)
    # Trim old notifications
    if len(_notifications) > _MAX_NOTIFICATIONS:
        del _notifications[: len(_notifications) - _MAX_NOTIFICATIONS]
    return notif


# ── Convenience functions for other modules ──

def notify_compute_complete(job_id: str, factor_count: int, duration: float):
    _add_notification(
        type="compute_complete",
        title="Compute Complete",
        message=f"{factor_count} factors computed in {duration:.0f}s",
        level="success",
        data={"job_id": job_id, "factor_count": factor_count},
    )


def notify_compute_failed(job_id: str, error: str):
    _add_notification(
        type="compute_failed",
        title="Compute Failed",
        message=f"Job {job_id[:12]} failed: {error[:100]}",
        level="error",
        data={"job_id": job_id, "error": error},
    )


def notify_monitoring_alert(factor_name: str, status: str, ic_drift: float):
    level = "warning" if status == "warning" else "error"
    _add_notification(
        type="monitoring_alert",
        title=f"Factor Alert: {factor_name}",
        message=f"Status: {status}, IC drift: {ic_drift:.4f}",
        level=level,
        data={"factor_name": factor_name, "status": status, "ic_drift": ic_drift},
    )


def notify_mining_complete(job_id: str, factor_count: int):
    _add_notification(
        type="mining_complete",
        title="Mining Complete",
        message=f"{factor_count} candidate factors found",
        level="success",
        data={"job_id": job_id, "factor_count": factor_count},
    )


# ── API Endpoints ──

@router.get("/notifications")
def list_notifications(since: str = "", unread_only: bool = False, limit: int = 50):
    """List notifications. If 'since' is provided, only returns newer ones."""
    result = _notifications
    if since:
        result = [n for n in result if n["created_at"] > since]
    if unread_only:
        result = [n for n in result if not n["read"]]
    # Return most recent first
    result = sorted(result, key=lambda x: x["created_at"], reverse=True)[:limit]
    return {"notifications": result, "total": len(_notifications), "unread": sum(1 for n in _notifications if not n["read"])}


@router.post("/notifications/{notif_id}/read")
def mark_notification_read(notif_id: str):
    """Mark a notification as read."""
    for n in _notifications:
        if n["id"] == notif_id:
            n["read"] = True
            return {"status": "ok"}
    return {"status": "not_found"}


@router.post("/notifications/read-all")
def mark_all_read():
    """Mark all notifications as read."""
    for n in _notifications:
        n["read"] = True
    return {"status": "ok", "count": len(_notifications)}


@router.get("/notifications/stream")
def notification_stream():
    """SSE stream for real-time notifications.

    Clients connect and receive new notifications as Server-Sent Events.
    """
    import asyncio

    from fastapi.responses import StreamingResponse

    async def event_generator():
        last_count = len(_notifications)
        while True:
            await asyncio.sleep(2)
            current_count = len(_notifications)
            if current_count > last_count:
                new_notifs = _notifications[last_count:]
                for n in new_notifs:
                    yield f"data: {json.dumps(n)}\n\n"
                last_count = current_count

    return StreamingResponse(event_generator(), media_type="text/event-stream")
