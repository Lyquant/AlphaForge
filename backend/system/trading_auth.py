"""Trading terminal registration and JWT auth.

Mirrors the worker auth pattern (training_nodes.py):
1. Terminal registers with shared secret (TRADING_SECRET env var)
2. Backend issues JWT token (24h expiry)
3. Terminal uses JWT for all subsequent requests
4. Backend also generates its own JWT for requests TO the terminal

Endpoints:
- POST /api/trading/auth/register — bootstrap registration
- POST /api/trading/auth/refresh — refresh JWT before expiry
- GET  /api/trading/auth/status   — terminal status
"""

import json
import logging
import os
import uuid
from datetime import UTC, datetime

import hmac
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from backend.auth import create_trading_token, verify_trading_token
from backend.core.db import execute, execute_one, query

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/trading/auth", tags=["trading-auth"])


class TradingRegister(BaseModel):
    name: str
    hostname: str = ""
    system_info: dict = {}


def _upsert_trading_node(name: str, hostname: str, system_info: dict) -> tuple[str, str]:
    """Create or find existing trading node. Returns (node_id, node_name)."""
    row = execute_one("SELECT id, name FROM trading_nodes WHERE name = %s", (name,))
    if row:
        node_id = row["id"]
        execute(
            "UPDATE trading_nodes SET hostname = %s, system_info = %s, "
            "last_heartbeat = NOW(), status = 'online' WHERE id = %s",
            (hostname, json.dumps(system_info), node_id),
        )
        return node_id, row["name"]

    node_id = f"trading-{uuid.uuid4().hex[:8]}"
    execute(
        "INSERT INTO trading_nodes (id, name, hostname, system_info, status, last_heartbeat, created_at) "
        "VALUES (%s, %s, %s, %s, 'online', NOW(), NOW())",
        (node_id, name, hostname, json.dumps(system_info)),
    )
    return node_id, name


@router.post("/register")
async def register_trading(body: TradingRegister, request: Request):
    """Register a trading terminal. Requires X-Trading-Secret header."""
    secret = os.environ.get("TRADING_SECRET")
    if not secret:
        raise HTTPException(status_code=503, detail="Trading auth not configured (TRADING_SECRET not set)")

    provided = request.headers.get("X-Trading-Secret", "")
    if not provided or not hmac.compare_digest(provided, secret):
        raise HTTPException(status_code=401, detail="Invalid trading secret")

    node_id, node_name = _upsert_trading_node(body.name, body.hostname, body.system_info)
    token = create_trading_token(node_id, node_name)

    logger.info("Trading terminal registered: %s (%s)", node_name, node_id)
    return {
        "ok": True,
        "node_id": node_id,
        "name": node_name,
        "status": "online",
        "token": token,
    }


@router.post("/refresh")
async def refresh_token(request: Request):
    """Refresh a trading JWT token. Requires valid Bearer token."""
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Bearer token required")

    info = verify_trading_token(auth_header[7:])
    if not info:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    token = create_trading_token(info["node_id"], info["node_name"])
    execute("UPDATE trading_nodes SET last_heartbeat = NOW() WHERE id = %s", (info["node_id"],))
    return {"ok": True, "token": token}


@router.get("/status")
async def trading_status():
    """Return trading terminal status."""
    row = execute_one("SELECT id, name, hostname, status, system_info, last_heartbeat FROM trading_nodes ORDER BY created_at DESC LIMIT 1")
    if row:
        return {
            "node_id": row["id"],
            "name": row["name"],
            "hostname": row["hostname"],
            "status": row["status"],
            "system_info": json.loads(row["system_info"]) if isinstance(row.get("system_info"), str) else (row.get("system_info") or {}),
            "last_heartbeat": row["last_heartbeat"],
        }
    return {"status": "not_registered"}
