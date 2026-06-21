"""Stock Pool Management API — CRUD for named stock pools."""

import json
import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from backend.core.db import execute, query

logger = __import__("logging").getLogger(__name__)
router = APIRouter(prefix="/api/data/pools", tags=["data-pools"])


def _ts() -> str:
    return datetime.utcnow().isoformat(timespec="seconds") + "Z"


class PoolCreate(BaseModel):
    name: str
    description: str = ""
    pool_type: str = "manual"
    symbols: list[str] = []


class PoolUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    symbols: Optional[list[str]] = None


class PoolResponse(BaseModel):
    id: str
    name: str
    description: str
    pool_type: str
    symbol_count: int
    symbols: list[str]
    created_at: str
    updated_at: str


class PoolListResponse(BaseModel):
    pools: list[dict]
    total: int


@router.get("/")
async def list_pools():
    """List all stock pools."""
    rows = query("SELECT * FROM stock_pools ORDER BY created_at DESC")
    pools = []
    for r in rows:
        syms = json.loads(r["symbols"]) if isinstance(r["symbols"], str) else []
        pools.append({
            "id": r["id"], "name": r["name"],
            "description": r.get("description", ""),
            "pool_type": r.get("pool_type", "manual"),
            "symbol_count": int(r.get("symbol_count", len(syms))),
            "symbols": syms,
            "created_at": str(r["created_at"]),
            "updated_at": str(r.get("updated_at", r["created_at"])),
        })
    return PoolListResponse(pools=pools, total=len(pools))


@router.post("/", response_model=PoolResponse, status_code=201)
async def create_pool(payload: PoolCreate):
    """Create a new stock pool."""
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="Pool name required")
    pool_id = f"pool_{uuid.uuid4().hex[:8]}"
    symbols = payload.symbols or []
    execute(
        """INSERT INTO stock_pools (id, name, description, pool_type, symbols, symbol_count, created_at, updated_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
        (pool_id, payload.name, payload.description, payload.pool_type,
         json.dumps(symbols), len(symbols), _ts(), _ts()),
    )
    return PoolResponse(
        id=pool_id, name=payload.name, description=payload.description,
        pool_type=payload.pool_type, symbol_count=len(symbols),
        symbols=symbols, created_at=_ts(), updated_at=_ts(),
    )


@router.get("/stock-status")
async def get_stock_status(
    st: bool = Query(False),
    suspended: bool = Query(False),
    delisted: bool = Query(False),
):
    """Query stock status. Default returns active non-ST stocks."""
    if delisted:
        where = "WHERE is_trading = FALSE"
    elif suspended:
        where = "WHERE is_suspended = TRUE"
    elif st:
        where = "WHERE is_trading = TRUE AND is_st = TRUE"
    else:
        where = "WHERE is_trading = TRUE AND is_st = FALSE AND is_suspended = FALSE"
    rows = query(f"SELECT * FROM stock_status {where} ORDER BY code LIMIT 1000")
    return {"stocks": rows, "total": len(rows)}


@router.post("/sync-qmt-pools")
async def sync_qmt_pools():
    """Manually sync QMT sector pools into stock_pools table."""
    from backend.data_sources.routes import _get_qmt_url, _sync_qmt_sector_pools
    qmt_url = _get_qmt_url()
    _sync_qmt_sector_pools(qmt_url)
    rows = query("SELECT id, name, symbol_count FROM stock_pools WHERE id LIKE 'pool_qmt_%%'")
    return {"ok": True, "pools": [{"id": r["id"], "name": r["name"], "count": r["symbol_count"]} for r in rows]}


# ── Pool CRUD (/{pool_id} catch-all routes) ──────────────────────────────

@router.get("/{pool_id}", response_model=PoolResponse)
async def get_pool(pool_id: str):
    """Get a stock pool by ID."""
    rows = query("SELECT * FROM stock_pools WHERE id = %s", (pool_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Pool not found")
    r = rows[0]
    syms = json.loads(r["symbols"]) if isinstance(r["symbols"], str) else []
    return PoolResponse(
        id=r["id"], name=r["name"], description=r.get("description", ""),
        pool_type=r.get("pool_type", "manual"),
        symbol_count=int(r.get("symbol_count", len(syms))),
        symbols=syms, created_at=str(r["created_at"]),
        updated_at=str(r.get("updated_at", r["created_at"])),
    )


@router.put("/{pool_id}", response_model=PoolResponse)
async def update_pool(pool_id: str, payload: PoolUpdate):
    """Update a stock pool."""
    rows = query("SELECT * FROM stock_pools WHERE id = %s", (pool_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Pool not found")
    r = rows[0]
    updates = {}
    if payload.name is not None:
        updates["name"] = payload.name
    if payload.description is not None:
        updates["description"] = payload.description
    if payload.symbols is not None:
        updates["symbols"] = json.dumps(payload.symbols)
        updates["symbol_count"] = len(payload.symbols)
    if updates:
        updates["updated_at"] = _ts()
        sets = ", ".join(f"{k} = %s" for k in updates)
        vals = list(updates.values()) + [pool_id]
        execute(f"UPDATE stock_pools SET {sets} WHERE id = %s", tuple(vals))
    return await get_pool(pool_id)


@router.delete("/{pool_id}")
async def delete_pool(pool_id: str):
    """Delete a stock pool."""
    rows = query("SELECT id FROM stock_pools WHERE id = %s", (pool_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Pool not found")
    execute("DELETE FROM stock_pools WHERE id = %s", (pool_id,))
    return {"ok": True}


@router.post("/{pool_id}/symbols")
async def add_symbols(pool_id: str, payload: list[str]):
    """Add symbols to a pool."""
    rows = query("SELECT * FROM stock_pools WHERE id = %s", (pool_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Pool not found")
    r = rows[0]
    existing = json.loads(r["symbols"]) if isinstance(r["symbols"], str) else []
    merged = list(dict.fromkeys(existing + payload))
    execute(
        "UPDATE stock_pools SET symbols = %s, symbol_count = %s, updated_at = %s WHERE id = %s",
        (json.dumps(merged), len(merged), _ts(), pool_id),
    )
    return {"ok": True, "symbol_count": len(merged)}


@router.delete("/{pool_id}/symbols/{symbol}")
async def remove_symbol(pool_id: str, symbol: str):
    """Remove a symbol from a pool."""
    rows = query("SELECT * FROM stock_pools WHERE id = %s", (pool_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Pool not found")
    r = rows[0]
    existing = json.loads(r["symbols"]) if isinstance(r["symbols"], str) else []
    merged = [s for s in existing if s != symbol]
    execute(
        "UPDATE stock_pools SET symbols = %s, symbol_count = %s, updated_at = %s WHERE id = %s",
        (json.dumps(merged), len(merged), _ts(), pool_id),
    )
    return {"ok": True, "symbol_count": len(merged)}
