"""Unified endpoint management — register, heartbeat, and discover all components.

All endpoints (QMT, training workers, data sources) register on startup
and send periodic heartbeats. Health monitor uses this table for dynamic
discovery instead of hardcoded URLs.

API:
    POST /api/system/endpoints/register
    POST /api/system/endpoints/{id}/heartbeat
    POST /api/system/endpoints/{id}/unregister
    GET  /api/system/endpoints
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core.db import execute, query

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/system/endpoints", tags=["endpoints"])


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class RegisterRequest(BaseModel):
    name: str
    endpoint_type: str  # qmt, training_worker, data_source
    url: str = ""
    system_info: dict = Field(default_factory=dict)
    capabilities: list[str] = Field(default_factory=list)
    metadata: dict = Field(default_factory=dict)


class HeartbeatRequest(BaseModel):
    system_info: dict = Field(default_factory=dict)
    status: str | None = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ts():
    return datetime.now(UTC)


def _row_to_endpoint(row: dict) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "endpoint_type": row["endpoint_type"],
        "url": row.get("url", ""),
        "status": row["status"],
        "system_info": json.loads(row["system_info"]) if isinstance(row.get("system_info"), str) else {},
        "capabilities": json.loads(row["capabilities"]) if isinstance(row.get("capabilities"), str) else [],
        "metadata": json.loads(row["metadata"]) if isinstance(row.get("metadata"), str) else {},
        "last_heartbeat": row["last_heartbeat"].isoformat() if row.get("last_heartbeat") else None,
        "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
    }


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.post("/register")
async def register_endpoint(body: RegisterRequest):
    """Register an endpoint. Idempotent — reuses existing entry by name."""
    existing = query("SELECT id FROM endpoints WHERE name = %s", (body.name,))

    if existing:
        endpoint_id = existing[0]["id"]
        execute(
            """UPDATE endpoints SET status = 'online', url = %s,
            system_info = %s, capabilities = %s, metadata = %s,
            last_heartbeat = %s
            WHERE id = %s""",
            (
                body.url,
                json.dumps(body.system_info),
                json.dumps(body.capabilities),
                json.dumps(body.metadata),
                _ts(),
                endpoint_id,
            ),
        )
        logger.info("Endpoint re-registered: %s (%s)", endpoint_id, body.name)
    else:
        endpoint_id = f"ep_{uuid.uuid4().hex[:8]}"
        execute(
            """INSERT INTO endpoints
            (id, name, endpoint_type, url, system_info, capabilities, metadata, status, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'online', %s)""",
            (
                endpoint_id,
                body.name,
                body.endpoint_type,
                body.url,
                json.dumps(body.system_info),
                json.dumps(body.capabilities),
                json.dumps(body.metadata),
                _ts(),
            ),
        )
        logger.info("Endpoint registered: %s (%s, type=%s)", endpoint_id, body.name, body.endpoint_type)

    return {
        "ok": True,
        "endpoint_id": endpoint_id,
        "name": body.name,
        "status": "online",
    }


@router.post("/{endpoint_id}/heartbeat")
async def heartbeat(endpoint_id: str, body: HeartbeatRequest | None = None):
    """Update endpoint heartbeat and optional status."""
    rows = query("SELECT id FROM endpoints WHERE id = %s", (endpoint_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Endpoint not found")

    if body:
        updates = {"last_heartbeat": _ts()}
        if body.system_info:
            execute(
                "UPDATE endpoints SET last_heartbeat = %s, system_info = %s WHERE id = %s",
                (_ts(), json.dumps(body.system_info), endpoint_id),
            )
        elif body.status:
            execute(
                "UPDATE endpoints SET last_heartbeat = %s, status = %s WHERE id = %s",
                (_ts(), body.status, endpoint_id),
            )
        else:
            execute("UPDATE endpoints SET last_heartbeat = %s WHERE id = %s", (_ts(), endpoint_id))
    else:
        execute("UPDATE endpoints SET last_heartbeat = %s WHERE id = %s", (_ts(), endpoint_id))

    return {"ok": True, "status": "ok"}


@router.post("/{endpoint_id}/unregister")
async def unregister_endpoint(endpoint_id: str):
    """Mark an endpoint as offline."""
    rows = query("SELECT id FROM endpoints WHERE id = %s", (endpoint_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Endpoint not found")

    execute("UPDATE endpoints SET status = 'offline' WHERE id = %s", (endpoint_id,))
    logger.info("Endpoint unregistered: %s", endpoint_id)
    return {"ok": True, "endpoint_id": endpoint_id}


@router.get("")
async def list_endpoints():
    """List all registered endpoints."""
    rows = query("SELECT * FROM endpoints ORDER BY created_at DESC")
    return {"endpoints": [_row_to_endpoint(r) for r in rows], "total": len(rows)}
