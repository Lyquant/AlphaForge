"""Paper trading management — strategy assignment, PnL persistence, equity curves.

PostgreSQL + TimescaleDB only.
"""

import json
import logging
import uuid
from datetime import datetime
from typing import Optional

import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.core.db import execute, query

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/paper", tags=["paper_trading"])

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class PaperAccountCreate(BaseModel):
    name: str
    initial_capital: float = 1_000_000.0
    strategy_ids: list[str] = []
    symbols: list[str] = []
    stock_pool_id: str = ""


class PaperAccountResponse(BaseModel):
    id: str
    name: str
    initial_capital: float
    strategy_ids: list[str]
    symbols: list[str]
    stock_pool_id: str
    status: str
    created_at: str
    updated_at: Optional[str] = None


class StrategyAssignPayload(BaseModel):
    strategy_ids: list[str]


class UniversePayload(BaseModel):
    symbols: list[str]


class StockPoolPayload(BaseModel):
    stock_pool_id: str


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now_iso() -> str:
    return datetime.now().isoformat()


def _row_to_account_dict(row: dict) -> dict:
    for field in ("strategy_ids", "symbols"):
        val = row.get(field)
        if isinstance(val, str):
            try:
                row[field] = json.loads(val)
            except Exception:
                row[field] = []
        elif val is None:
            row[field] = []
    created = row.get("created_at")
    if created and hasattr(created, "isoformat"):
        row["created_at"] = created.isoformat()
    return row


def _ensure_account_exists_pg(account_id: str):
    rows = query("SELECT id FROM paper_accounts WHERE id = %s", (account_id,))
    if not rows:
        now = _now_iso()
        execute(
            "INSERT INTO paper_accounts (id, name, initial_capital, strategy_ids, symbols, status, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (account_id, account_id, 0.0, "[]", "[]", "running", now),
        )


# ---------------------------------------------------------------------------
# Account CRUD
# ---------------------------------------------------------------------------

@router.post("/accounts", response_model=PaperAccountResponse, status_code=201)
async def create_paper_account(payload: PaperAccountCreate):
    account_id = f"paper_{uuid.uuid4().hex[:8]}"
    now = _now_iso()
    execute(
        """INSERT INTO paper_accounts
        (id, name, initial_capital, strategy_ids, symbols, stock_pool_id, status, created_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
        (account_id, payload.name, payload.initial_capital,
         json.dumps(payload.strategy_ids), json.dumps(payload.symbols),
         payload.stock_pool_id, "running", now),
    )
    row = query("SELECT * FROM paper_accounts WHERE id = %s", (account_id,))
    return _row_to_account_dict(row[0])


@router.get("/accounts", response_model=list[PaperAccountResponse])
async def list_paper_accounts():
    rows = query("SELECT * FROM paper_accounts ORDER BY created_at DESC")
    result = []
    for r in rows:
        acct = _row_to_account_dict(r)
        pool_id = acct.get("stock_pool_id", "")
        acct["stock_pool_name"] = ""
        if pool_id:
            pool_rows = query("SELECT name FROM stock_pools WHERE id = %s", (pool_id,))
            if pool_rows:
                acct["stock_pool_name"] = pool_rows[0]["name"]
        result.append(acct)
    return result


@router.get("/accounts/{account_id}", response_model=PaperAccountResponse)
async def get_paper_account(account_id: str):
    rows = query("SELECT * FROM paper_accounts WHERE id = %s", (account_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Paper account not found")
    acct = _row_to_account_dict(rows[0])
    pool_id = acct.get("stock_pool_id", "")
    acct["stock_pool_name"] = ""
    if pool_id:
        pool_rows = query("SELECT name FROM stock_pools WHERE id = %s", (pool_id,))
        if pool_rows:
            acct["stock_pool_name"] = pool_rows[0]["name"]
    return acct


@router.post("/accounts/{account_id}/strategies")
async def assign_strategies(account_id: str, payload: StrategyAssignPayload):
    rows = query("SELECT id FROM paper_accounts WHERE id = %s", (account_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Paper account not found")
    execute(
        "UPDATE paper_accounts SET strategy_ids = %s, created_at = created_at WHERE id = %s",
        (json.dumps(payload.strategy_ids), account_id),
    )
    return {"ok": True, "strategy_ids": payload.strategy_ids}


@router.post("/accounts/{account_id}/universe")
async def set_universe(account_id: str, payload: UniversePayload):
    rows = query("SELECT id FROM paper_accounts WHERE id = %s", (account_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Paper account not found")
    execute(
        "UPDATE paper_accounts SET symbols = %s, created_at = created_at WHERE id = %s",
        (json.dumps(payload.symbols), account_id),
    )
    return {"ok": True, "symbols": payload.symbols}


@router.post("/accounts/{account_id}/stock_pool")
async def set_stock_pool(account_id: str, payload: StockPoolPayload):
    """Link a paper account to a stock pool. Resolves pool symbols and updates universe."""
    rows = query("SELECT id FROM paper_accounts WHERE id = %s", (account_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Paper account not found")
    pool_id = payload.stock_pool_id
    symbols = []
    if pool_id:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s", (pool_id,))
        if pool_rows:
            symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else (pool_rows[0]["symbols"] or [])
    execute(
        "UPDATE paper_accounts SET stock_pool_id = %s, symbols = %s, created_at = created_at WHERE id = %s",
        (pool_id, json.dumps(symbols), account_id),
    )
    return {"ok": True, "stock_pool_id": pool_id, "symbols": symbols}


@router.post("/accounts/{account_id}/stop")
async def stop_paper_account(account_id: str):
    rows = query("SELECT id FROM paper_accounts WHERE id = %s", (account_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Paper account not found")
    execute("UPDATE paper_accounts SET status = 'stopped' WHERE id = %s", (account_id,))
    return {"ok": True}


@router.post("/accounts/{account_id}/start")
async def start_paper_account(account_id: str):
    rows = query("SELECT id FROM paper_accounts WHERE id = %s", (account_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Paper account not found")
    execute("UPDATE paper_accounts SET status = 'running' WHERE id = %s", (account_id,))
    return {"ok": True}


@router.delete("/accounts/{account_id}")
async def delete_paper_account(account_id: str):
    rows = query("SELECT id, status FROM paper_accounts WHERE id = %s", (account_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Paper account not found")
    if rows[0]["status"] == "running":
        raise HTTPException(status_code=409, detail="Stop account before deleting")
    from backend.core.db import transaction
    with transaction() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM paper_accounts WHERE id = %s", (account_id,))
        cur.execute("DELETE FROM paper_pnl WHERE account_id = %s", (account_id,))
        cur.execute("DELETE FROM paper_orders WHERE account_id = %s", (account_id,))
        cur.execute("DELETE FROM paper_positions WHERE account_id = %s", (account_id,))
        cur.close()
    return {"ok": True}


# ---------------------------------------------------------------------------
# My Strategies — list deployed factor portfolio strategies
# ---------------------------------------------------------------------------

@router.get("/strategies")
async def list_factor_strategies():
    """List all deployed factor portfolio strategies across paper accounts.

    Returns a summary of each account that has a factor_portfolio config
    in its notes field, including live performance metrics.
    """
    rows = query("SELECT * FROM paper_accounts WHERE notes IS NOT NULL AND notes != 'null' ORDER BY created_at DESC")
    strategies = []
    for r in rows:
        notes = r.get("notes")
        if not notes:
            continue
        try:
            cfg = json.loads(notes)
        except Exception:
            continue
        if cfg.get("type") != "factor_portfolio":
            continue

        factors = cfg.get("factors", [])
        if not factors:
            continue

        # Get pool name
        pool_ref = cfg.get("stock_pool", "")
        pool_name = pool_ref
        if pool_ref:
            pool_rows = query("SELECT name FROM stock_pools WHERE id = %s OR name = %s", (pool_ref, pool_ref))
            if pool_rows:
                pool_name = pool_rows[0]["name"]

        # Get latest PnL
        pnl_rows = query(
            "SELECT data FROM paper_pnl WHERE account_id = %s ORDER BY id DESC LIMIT 1",
            (r["id"],),
        )
        latest_pnl = json.loads(pnl_rows[0]["data"]) if pnl_rows else {}

        initial = float(r.get("initial_capital", 1000000))
        total_value = latest_pnl.get("total_value", initial)
        total_return = round((total_value / initial - 1) * 100, 2) if initial > 0 else 0

        strategies.append({
            "account_id": r["id"],
            "name": r["name"],
            "status": r["status"],
            "factors": factors,
            "method": cfg.get("method", "equal_weight"),
            "top_n": cfg.get("top_n", 3),
            "stock_pool": pool_name,
            "initial_capital": initial,
            "total_value": round(total_value, 2),
            "total_return_pct": total_return,
            "n_positions": latest_pnl.get("n_positions", 0),
            "n_orders": cfg.get("trade_count", 0),
            "last_trade_date": cfg.get("last_trade_date", ""),
            "created_at": str(r["created_at"]) if r.get("created_at") else "",
        })

    return {"strategies": strategies, "total": len(strategies)}


# ---------------------------------------------------------------------------
# Equity curve & history queries
# ---------------------------------------------------------------------------

@router.get("/accounts/{account_id}/equity")
async def get_equity_curve(account_id: str):
    rows = query("SELECT id FROM paper_accounts WHERE id = %s", (account_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Paper account not found")
    data_rows = query(
        "SELECT data FROM paper_pnl WHERE account_id = %s ORDER BY id ASC",
        (account_id,),
    )
    curve = [json.loads(r["data"]) for r in data_rows]
    return {"curve": curve, "count": len(curve)}


@router.get("/accounts/{account_id}/orders")
async def get_paper_orders(account_id: str, limit: int = 100):
    rows = query("SELECT id FROM paper_accounts WHERE id = %s", (account_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Paper account not found")
    data_rows = query(
        "SELECT data FROM paper_orders WHERE account_id = %s ORDER BY id DESC LIMIT %s",
        (account_id, limit),
    )
    orders = [json.loads(r["data"]) for r in reversed(data_rows)]
    return {"orders": orders, "count": len(orders)}


@router.get("/accounts/{account_id}/positions")
async def get_paper_positions(account_id: str):
    rows = query("SELECT id FROM paper_accounts WHERE id = %s", (account_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Paper account not found")
    data_rows = query(
        "SELECT data FROM paper_positions WHERE account_id = %s ORDER BY id DESC LIMIT 1",
        (account_id,),
    )
    if not data_rows:
        return {"positions": [], "count": 0}
    positions = json.loads(data_rows[0]["data"])
    if isinstance(positions, list):
        return {"positions": positions, "count": len(positions)}
    return {"positions": [positions], "count": 1}


# ---------------------------------------------------------------------------
# Ingest endpoints — called by QMT push server
# ---------------------------------------------------------------------------

@router.post("/ingest/pnl")
async def ingest_pnl(account_id: str, data: dict):
    _ensure_account_exists_pg(account_id)
    data["account_id"] = account_id
    execute(
        "INSERT INTO paper_pnl (account_id, data, created_at) VALUES (%s, %s, NOW())",
        (account_id, json.dumps(data)),
    )
    return {"ok": True}


@router.post("/ingest/order")
async def ingest_order(account_id: str, data: dict):
    _ensure_account_exists_pg(account_id)
    data["account_id"] = account_id
    execute(
        "INSERT INTO paper_orders (account_id, data, created_at) VALUES (%s, %s, NOW())",
        (account_id, json.dumps(data)),
    )
    return {"ok": True}


@router.post("/ingest/positions")
async def ingest_positions(account_id: str, data: dict):
    _ensure_account_exists_pg(account_id)
    positions = data.get("positions", [data])
    for p in positions:
        p["account_id"] = account_id
    execute(
        "DELETE FROM paper_positions WHERE account_id = %s",
        (account_id,),
    )
    execute(
        "INSERT INTO paper_positions (account_id, data, updated_at) VALUES (%s, %s, NOW())",
        (account_id, json.dumps(positions)),
    )
    return {"ok": True}
