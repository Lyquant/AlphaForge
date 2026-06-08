"""Factor strategy management API endpoints.

Handles creation, viewing, editing, and deployment of factor portfolio strategies.
Now backed by PostgreSQL with filesystem fallback.
"""

import json
import logging
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/factor-strategies", tags=["factor-strategies"])


# ── Models ──────────────────────────────────────────────────────────

class FactorStrategyCreate(BaseModel):
    name: str
    factors: list[str]
    method: str = "equal_weight"
    top_n: int = 3
    stock_pool: str = ""
    initial_capital: float = 1_000_000.0
    backtest_metrics: dict = {}


class FactorStrategyUpdate(BaseModel):
    code: str


class FactorStrategyDeploy(BaseModel):
    account_id: str


# ── Endpoints ───────────────────────────────────────────────────────

@router.post("")
async def create_factor_strategy(req: FactorStrategyCreate):
    """Create a new factor portfolio strategy.

    1. Generates Python strategy code from config
    2. Saves to PostgreSQL (with filesystem fallback)
    3. Returns strategy ID and generated code
    """
    if not req.factors:
        raise HTTPException(status_code=400, detail="At least one factor is required")
    if req.top_n < 1 or req.top_n > 200:
        raise HTTPException(status_code=400, detail="top_n must be between 1 and 200")

    from backend.core.db import execute_returning
    from backend.strategies.factor_strategy_generator import generate_strategy_code, save_strategy
    import uuid

    strategy_id, code = generate_strategy_code(
        name=req.name,
        factors=req.factors,
        method=req.method,
        top_n=req.top_n,
        stock_pool=req.stock_pool,
        initial_capital=req.initial_capital,
    )

    config = {
        "name": req.name,
        "factors": req.factors,
        "method": req.method,
        "top_n": req.top_n,
        "stock_pool": req.stock_pool,
        "initial_capital": req.initial_capital,
    }

    # Save to filesystem for backward compatibility
    save_strategy(strategy_id, code, config)

    # Save to PostgreSQL
    try:
        execute_returning(
            "INSERT INTO factor_strategies "
            "(id, name, code, config, backtest_metrics, created_at) "
            "VALUES (%s, %s, %s, %s, %s, NOW())",
            (strategy_id, req.name, code, json.dumps(config), json.dumps(req.backtest_metrics or {})),
        )
    except Exception as e:
        logger.warning(f"Failed to save strategy to DB: {e}")

    return {
        "id": strategy_id,
        "name": req.name,
        "code": code,
        "config": config,
    }


@router.get("")
async def list_factor_strategies():
    """List all factor portfolio strategies (DB + filesystem)."""
    from backend.core.db import query
    from backend.strategies.factor_strategy_generator import list_strategies as list_fs_strategies

    strategies = []

    # Get DB strategies
    try:
        rows = query("SELECT * FROM factor_strategies ORDER BY created_at DESC")
        for r in (rows or []):
            config = json.loads(r["config"]) if isinstance(r.get("config"), str) else (r.get("config") or {})
            metrics = json.loads(r["backtest_metrics"]) if isinstance(r.get("backtest_metrics"), str) else (r.get("backtest_metrics") or {})
            strategies.append({
                "id": r["id"], "name": r.get("name", ""),
                "factors": config.get("factors", []),
                "method": config.get("method", "equal_weight"),
                "top_n": config.get("top_n", 3),
                "stock_pool": config.get("stock_pool", ""),
                "initial_capital": config.get("initial_capital", 1000000),
                "backtest_metrics": metrics,
                "source_session_id": r.get("source_session_id", ""),
                "status": r.get("status", "draft"),
                "created_at": str(r["created_at"]) if r.get("created_at") else None,
            })
    except Exception:
        pass

    # Also include filesystem-based strategies
    try:
        fs_strategies = list_fs_strategies()
        db_ids = {s["id"] for s in strategies}
        for fs in fs_strategies:
            if fs["id"] not in db_ids:
                fs["backtest_metrics"] = {}
                fs["source_session_id"] = ""
                fs["status"] = "draft"
                strategies.append(fs)
    except Exception:
        pass

    return {"strategies": strategies, "total": len(strategies)}


@router.get("/{strategy_id}")
async def get_factor_strategy(strategy_id: str):
    """Get a factor strategy by ID (code + config)."""
    from backend.core.db import execute_one
    from backend.strategies.factor_strategy_generator import load_strategy_code, load_strategy_config

    # Try DB first
    try:
        row = execute_one("SELECT * FROM factor_strategies WHERE id = %s", (strategy_id,))
        if row:
            config = json.loads(row["config"]) if isinstance(row.get("config"), str) else (row.get("config") or {})
            metrics = json.loads(row["backtest_metrics"]) if isinstance(row.get("backtest_metrics"), str) else (row.get("backtest_metrics") or {})
            return {
                "id": row["id"], "name": row.get("name", ""),
                "code": row.get("code", ""),
                "config": config, "backtest_metrics": metrics,
                "source_session_id": row.get("source_session_id", ""),
                "status": row.get("status", "draft"),
                "created_at": str(row["created_at"]) if row.get("created_at") else None,
            }
    except Exception:
        pass

    # Fallback to filesystem
    code = load_strategy_code(strategy_id)
    config = load_strategy_config(strategy_id)
    if not code and not config:
        raise HTTPException(status_code=404, detail=f"Strategy '{strategy_id}' not found")
    return {
        "id": strategy_id,
        "name": config.get("name", strategy_id) if config else strategy_id,
        "code": code or "",
        "config": config or {},
        "backtest_metrics": {},
        "source_session_id": "",
        "status": "draft",
        "created_at": config.get("created_at", "") if config else "",
    }


@router.put("/{strategy_id}")
async def update_factor_strategy(strategy_id: str, req: FactorStrategyUpdate):
    """Update factor strategy code."""
    from backend.core.db import execute
    from backend.strategies.factor_strategy_generator import save_strategy, load_strategy_config

    # Update filesystem
    code_path = save_strategy(strategy_id, req.code, load_strategy_config(strategy_id) or {})

    # Update DB if exists
    try:
        execute("UPDATE factor_strategies SET code = %s, updated_at = NOW() WHERE id = %s", (req.code, strategy_id))
    except Exception:
        pass

    return {"ok": True, "path": str(code_path)}


@router.delete("/{strategy_id}")
async def delete_factor_strategy_endpoint(strategy_id: str):
    """Delete a factor strategy."""
    from backend.core.db import execute
    from backend.strategies.factor_strategy_generator import delete_strategy

    # Delete from DB
    try:
        execute("DELETE FROM factor_strategies WHERE id = %s", (strategy_id,))
    except Exception:
        pass

    # Delete from filesystem
    delete_strategy(strategy_id)
    return {"ok": True, "deleted": strategy_id}


@router.post("/{strategy_id}/deploy")
async def deploy_factor_strategy(strategy_id: str, req: FactorStrategyDeploy):
    """Deploy a factor strategy to a paper trading account.

    1. Verifies strategy code exists
    2. Links strategy to paper account
    3. Runs initial backfill
    """
    from backend.strategies.factor_strategy_generator import load_strategy_code, load_strategy_config

    code = load_strategy_code(strategy_id)
    if not code:
        # Try DB
        from backend.core.db import execute_one
        row = execute_one("SELECT code FROM factor_strategies WHERE id = %s", (strategy_id,))
        if row:
            code = row.get("code", "")
        else:
            raise HTTPException(status_code=404, detail=f"Strategy '{strategy_id}' code not found")

    config = load_strategy_config(strategy_id) or {}

    # Deploy to paper account
    from backend.live_trading.paper_engine import PaperAccountState, _resolve_stock_pool
    from backend.core.db import query
    import pandas as pd

    # Verify account exists
    account_row = query("SELECT id, initial_capital FROM paper_accounts WHERE id = %s", (req.account_id,))
    if not account_row:
        raise HTTPException(status_code=404, detail=f"Paper account '{req.account_id}' not found")

    # Deploy factors (use the same deploy logic as paper_engine)
    from backend.live_trading.paper_engine import _backfill_account

    # Save strategy config to account notes
    strategy_config = {
        "type": "factor_portfolio",
        "strategy_id": strategy_id,
        "factors": config.get("factors", []),
        "stock_pool": config.get("stock_pool", ""),
        "method": config.get("method", "equal_weight"),
        "top_n": config.get("top_n", 3),
        "deployed_at": datetime.now().isoformat(),
    }
    from backend.live_trading.paper_engine import PaperStrategyConfig
    PaperStrategyConfig.save(req.account_id, strategy_config)

    # Run backfill
    backfill_config = {
        "factors": config.get("factors", []),
        "method": config.get("method", "equal_weight"),
        "top_n": config.get("top_n", 3),
        "stock_pool": config.get("stock_pool", ""),
    }
    backfill_result = _backfill_account(req.account_id, backfill_config)

    return {
        "status": "deployed",
        "account_id": req.account_id,
        "strategy_id": strategy_id,
        "backfill": backfill_result,
    }
