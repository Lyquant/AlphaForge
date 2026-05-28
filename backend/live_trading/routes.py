"""FastAPI routes for live trading API — receive QMT pushes (P&L, positions, orders).

PostgreSQL + TimescaleDB only.
"""

import json
import logging
from datetime import datetime

from fastapi import APIRouter, Query

from backend.core.db import execute, query

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/live", tags=["live"])


def _now_iso() -> str:
    return datetime.now().isoformat()


# ---------------------------------------------------------------------------
# Position helpers
# ---------------------------------------------------------------------------

def _upsert_position(pos: dict) -> None:
    execute(
        """INSERT INTO live_positions (symbol, account_type, account_id, data, updated_at)
           VALUES (%s,%s,%s,%s,NOW())
           ON CONFLICT (symbol, account_type, account_id) DO UPDATE SET data=EXCLUDED.data, updated_at=NOW()""",
        (pos.get("symbol", ""), pos.get("account_type", "live"), pos.get("account_id", ""), json.dumps(pos)),
    )


def _insert_order(order: dict) -> None:
    execute(
        """INSERT INTO live_orders (order_id, symbol, account_type, account_id, data, created_at)
           VALUES (%s,%s,%s,%s,%s,NOW())""",
        (order.get("order_id", ""), order.get("symbol", ""), order.get("account_type", "live"), order.get("account_id", ""), json.dumps(order)),
    )
    execute("DELETE FROM live_orders WHERE id NOT IN (SELECT id FROM live_orders ORDER BY id DESC LIMIT 5000)")


def _insert_pnl(data: dict) -> None:
    execute(
        """INSERT INTO live_pnl (account_type, account_id, data, created_at)
           VALUES (%s,%s,%s,NOW())""",
        (data.get("account_type", "live"), data.get("account_id", ""), json.dumps(data)),
    )
    execute("DELETE FROM live_pnl WHERE id NOT IN (SELECT id FROM live_pnl ORDER BY id DESC LIMIT 10000)")


def _insert_account(data: dict) -> None:
    execute(
        """INSERT INTO live_accounts (account_type, account_id, data, created_at)
           VALUES (%s,%s,%s,NOW())""",
        (data.get("account_type", "live"), data.get("account_id", ""), json.dumps(data)),
    )
    execute("DELETE FROM live_accounts WHERE id NOT IN (SELECT id FROM live_accounts ORDER BY id DESC LIMIT 1000)")


# ---------------------------------------------------------------------------
# Query helpers
# ---------------------------------------------------------------------------

def _build_where(account_type: str | None, account_id: str | None) -> tuple:
    conds = []
    params = []
    if account_type:
        conds.append("account_type = %s")
        params.append(account_type)
    if account_id:
        conds.append("account_id = %s")
        params.append(account_id)
    where = "WHERE " + " AND ".join(conds) if conds else ""
    return where, tuple(params)


# ---------------------------------------------------------------------------
# Push endpoints (QMT → AlphaForge)
# ---------------------------------------------------------------------------

@router.post("/positions")
@router.post("/position")
async def push_position(data: dict):
    """Receive position snapshot from QMT."""
    incoming = data.get("positions", [data]) if isinstance(data.get("positions"), list) else [data]
    for pos in incoming:
        _upsert_position(pos)
    return {"status": "ok", "count": len(incoming)}


@router.post("/order")
@router.post("/orders")
async def push_order(data: dict):
    """Receive order update from QMT."""
    incoming = data.get("orders", [data]) if isinstance(data.get("orders"), list) else [data]
    for order in incoming:
        _insert_order(order)
    return {"status": "ok", "count": len(incoming)}


@router.post("/pnl")
async def push_pnl(data: dict):
    """Receive P&L snapshot from QMT."""
    _insert_pnl(data)
    return {"status": "ok"}


@router.post("/account")
async def push_account(data: dict):
    """Receive account snapshot from QMT."""
    _insert_account(data)
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Query endpoints
# ---------------------------------------------------------------------------

@router.get("/positions")
async def get_positions(account_type: str | None = Query(None), account_id: str | None = Query(None)):
    where, params = _build_where(account_type, account_id)
    rows = query(f"SELECT data FROM live_positions {where}", params)
    positions = [json.loads(r["data"]) for r in rows]
    return {"positions": positions, "count": len(positions)}


@router.get("/orders")
async def get_orders(limit: int = 100, account_type: str | None = Query(None), account_id: str | None = Query(None)):
    where, params = _build_where(account_type, account_id)
    rows = query(f"SELECT data FROM live_orders {where} ORDER BY id DESC LIMIT %s", params + (limit,))
    orders = [json.loads(r["data"]) for r in reversed(rows)]
    return {"orders": orders, "count": len(orders)}


@router.get("/pnl")
async def get_pnl(limit: int = 500, account_type: str | None = Query(None), account_id: str | None = Query(None)):
    where, params = _build_where(account_type, account_id)
    rows = query(f"SELECT data FROM live_pnl {where} ORDER BY id DESC LIMIT %s", params + (limit,))
    pnl = [json.loads(r["data"]) for r in reversed(rows)]
    return {"pnl": pnl, "count": len(pnl)}


@router.get("/account")
async def get_account(account_type: str | None = Query(None), account_id: str | None = Query(None)):
    where, params = _build_where(account_type, account_id)
    rows = query(f"SELECT data FROM live_accounts {where} ORDER BY id DESC LIMIT 1", params)
    history_rows = query(f"SELECT COUNT(*) as c FROM live_accounts {where}", params)
    history_count = history_rows[0]["c"] if history_rows else 0
    if not rows or not rows[0]:
        return {"account": None, "history_count": history_count}
    return {"account": json.loads(rows[0]["data"]), "history_count": history_count}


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
