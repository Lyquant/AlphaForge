"""FastAPI routes for live trading API — receive QMT pushes (P&L, positions, orders).

PostgreSQL + TimescaleDB only.
"""
import logging
from datetime import datetime

from fastapi import APIRouter, Query

from backend.live_trading.repository import (
    upsert_position, insert_order, insert_pnl, insert_account,
    get_positions, get_orders, get_pnl, get_account,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/live", tags=["live"])


# ---------------------------------------------------------------------------
# Push endpoints (QMT → AlphaForge)
# ---------------------------------------------------------------------------

@router.post("/positions")
@router.post("/position")
async def push_position(data: dict):
    """Receive position snapshot from QMT."""
    incoming = data.get("positions", [data]) if isinstance(data.get("positions"), list) else [data]
    for pos in incoming:
        upsert_position(pos)
    return {"status": "ok", "count": len(incoming)}


@router.post("/order")
@router.post("/orders")
async def push_order(data: dict):
    """Receive order update from QMT."""
    incoming = data.get("orders", [data]) if isinstance(data.get("orders"), list) else [data]
    for order in incoming:
        insert_order(order)
    return {"status": "ok", "count": len(incoming)}


@router.post("/pnl")
async def push_pnl(data: dict):
    """Receive P&L snapshot from QMT."""
    insert_pnl(data)
    return {"status": "ok"}


@router.post("/account")
async def push_account(data: dict):
    """Receive account snapshot from QMT."""
    insert_account(data)
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Query endpoints
# ---------------------------------------------------------------------------

@router.get("/positions")
async def get_positions_endpoint(account_type: str | None = Query(None), account_id: str | None = Query(None)):
    positions = get_positions(account_type, account_id)
    return {"positions": positions, "count": len(positions)}


@router.get("/orders")
async def get_orders_endpoint(limit: int = 100, account_type: str | None = Query(None), account_id: str | None = Query(None)):
    orders = get_orders(limit, account_type, account_id)
    return {"orders": orders, "count": len(orders)}


@router.get("/pnl")
async def get_pnl_endpoint(limit: int = 500, account_type: str | None = Query(None), account_id: str | None = Query(None)):
    pnl = get_pnl(limit, account_type, account_id)
    return {"pnl": pnl, "count": len(pnl)}


@router.get("/account")
async def get_account_endpoint(account_type: str | None = Query(None), account_id: str | None = Query(None)):
    account, history_count = get_account(account_type, account_id)
    return {"account": account, "history_count": history_count}


@router.get("/strategies")
async def get_strategies(account_id: str | None = Query(None)):
    """Proxy to trading terminal's /api/strategies endpoint."""
    import httpx
    from backend.core.config import get_qmt_headers
    from backend.live_trading.qmt_fetcher import get_qmt_url

    qmt_url = get_qmt_url()
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(f"{qmt_url}/api/strategies", headers=get_qmt_headers())
            if resp.status_code == 200:
                data = resp.json()
                strategies = data.get("strategies", [])
                if account_id:
                    strategies = [s for s in strategies if s.get("account_id") == account_id]
                return {"strategies": strategies}
    except Exception as e:
        logger.warning(f"Failed to fetch strategies from trading terminal: {e}")
    return {"strategies": []}


@router.get("/trading/accounts")
async def list_trading_accounts():
    """Proxy to trading terminal's /api/trading/accounts endpoint."""
    import httpx
    from backend.core.config import get_qmt_headers
    from backend.live_trading.qmt_fetcher import get_qmt_url

    qmt_url = get_qmt_url()
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(f"{qmt_url}/api/trading/accounts", headers=get_qmt_headers())
            if resp.status_code == 200:
                return resp.json()
    except Exception as e:
        logger.warning(f"Failed to fetch accounts from trading terminal: {e}")
    return {"accounts": []}
