"""Local paper trading engine — simulates factor-based strategy execution.

Bridges factor research → paper trading:
1. Deploy a factor portfolio config to a paper account
2. Engine computes composite signals from factor_values in DB
3. Simulates daily rebalance with A-share rules (T+1, 100-lot, fees)
4. Records orders, positions, PnL in PostgreSQL

Usage:
    # One-click deploy from factor portfolio API result
    POST /api/paper/accounts/{id}/deploy  {"factors": [...], "top_n": 3, ...}

    # Execute one trading day (called manually or via cron)
    POST /api/paper/accounts/{id}/execute

    # Run all pending days (backfill)
    POST /api/paper/accounts/{id}/backfill
"""

import asyncio
import json
import logging
import os
import threading
import time
from datetime import datetime, date
from typing import Optional

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

logger = logging.getLogger(__name__)


def _get_trading_setting(key: str, default=None):
    """Read a trading setting from DB, falling back to code default."""
    try:
        from backend.system.settings import get_trading_settings
        ts = get_trading_settings()
        parts = key.split(".")
        cur = ts
        for p in parts:
            if isinstance(cur, dict) and p in cur:
                cur = cur[p]
            else:
                return default
        return cur
    except Exception:
        return default

# Per-account lock to prevent concurrent read-modify-write races
_account_locks: dict[str, threading.Lock] = {}
_locks_lock = threading.Lock()


def _account_lock(account_id: str) -> threading.Lock:
    with _locks_lock:
        if account_id not in _account_locks:
            _account_locks[account_id] = threading.Lock()
        return _account_locks[account_id]

from backend.core.db import execute, execute_one, query
from backend.factors.combiner import combine_factors

router = APIRouter(prefix="/api/paper", tags=["paper-engine"])

# ---------------------------------------------------------------------------
# Config storage
# ---------------------------------------------------------------------------

class DeployRequest(BaseModel):
    """Deploy a factor portfolio as a paper trading strategy."""
    factors: list[str]
    stock_pool: str = ""          # pool_id or pool_name (required)
    method: str = "equal_weight"  # equal_weight, ic_weight, ir_weight
    top_n: int = 3
    initial_capital: float = 1_000_000.0
    name: str = ""


class PaperStrategyConfig:
    """Read/write strategy config from paper_accounts.notes (JSON)."""

    @staticmethod
    def load(account_id: str) -> Optional[dict]:
        row = execute_one(
            "SELECT notes FROM paper_accounts WHERE id = %s",
            (account_id,),
        )
        if not row or not row.get("notes"):
            return None
        return json.loads(row["notes"])

    @staticmethod
    def save(account_id: str, config: dict):
        execute(
            "UPDATE paper_accounts SET notes = %s WHERE id = %s",
            (json.dumps(config), account_id),
        )


# ---------------------------------------------------------------------------
# Signal computation
# ---------------------------------------------------------------------------

def _resolve_stock_pool(pool_ref) -> list[str]:
    """Resolve a stock pool reference to a list of symbols.

    Args:
        pool_ref: can be:
            - "pool_xxx" (stock_pools table ID)
            - "Some Pool Name" (stock_pools table name)
            - {"pool_id": "pool_xxx"} (dict with pool_id)
            - {"pool_name": "xxx"} (dict with pool_name)
            - list[str] (raw symbol list, passed through)
            - None or empty (no filtering)
    Returns:
        List of symbols, or empty list if no filtering.
    """
    if not pool_ref:
        return []
    if isinstance(pool_ref, list):
        return pool_ref

    pool_id = None
    if isinstance(pool_ref, str):
        pool_id = pool_ref
    elif isinstance(pool_ref, dict):
        pool_id = pool_ref.get("pool_id") or pool_ref.get("pool")

    if pool_id:
        # Try by ID first
        rows = query("SELECT symbols FROM stock_pools WHERE id = %s", (pool_id,))
        if rows:
            import json
            syms = json.loads(rows[0]["symbols"]) if isinstance(rows[0]["symbols"], str) else []
            if syms:
                return syms
        # Try by name
        rows = query("SELECT symbols FROM stock_pools WHERE name = %s", (pool_id,))
        if rows:
            import json
            syms = json.loads(rows[0]["symbols"]) if isinstance(rows[0]["symbols"], str) else []
            if syms:
                return syms

    return []


def _compute_signals(
    factors: list[str],
    method: str,
    top_n: int,
    stock_pool=None,
    target_date: Optional[date] = None,
) -> tuple[dict[str, float], pd.DataFrame]:
    """Compute factor composite signals for a given date.

    Args:
        stock_pool: pool_id, pool_name, or raw symbol list to filter universe

    Returns:
        (top_stocks: {symbol: score}, full_signals: DataFrame)
    """
    symbols = _resolve_stock_pool(stock_pool)

    # Load factor values — filtered by stock pool if specified
    placeholders = ",".join(["%s"] * len(factors))
    date_filter = ""
    pool_filter = ""
    params: list = list(factors)
    if target_date:
        date_filter = " AND date = %s"
        params.append(target_date.isoformat() if hasattr(target_date, 'isoformat') else str(target_date))
    if symbols:
        pool_filter = " AND instrument = ANY(%s)"
        params.append(symbols)

    rows = query(
        f"SELECT instrument, date, factor_name, factor_value FROM factor_values "
        f"WHERE factor_name IN ({placeholders}){date_filter}{pool_filter} ORDER BY date, instrument",
        tuple(params),
    )
    if not rows:
        return {}, pd.DataFrame()

    factor_df = pd.DataFrame(rows)
    pivot = factor_df.pivot_table(
        index=["date", "instrument"], columns="factor_name", values="factor_value"
    )

    # Compute IC scores for weighting
    ic_scores: dict[str, float] = {}
    if method in ("ic_weight", "ir_weight"):
        from backend.factors.evaluator import FactorEvaluator

        bar_rows = query("SELECT symbol, date, close FROM daily_bars ORDER BY symbol, date")
        if bar_rows:
            bar_df = pd.DataFrame(bar_rows)
            bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
            bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
            fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

            evaluator = FactorEvaluator()
            for fname in factors:
                if fname not in pivot.columns:
                    continue
                col_data = pivot[[fname]].dropna()
                if col_data.empty or fwd.empty:
                    continue
                try:
                    result = evaluator.evaluate(col_data, fwd.to_frame())
                    if result:
                        fm = result[0]
                        ic_scores[fname] = abs(float(fm.ir if method == "ir_weight" else fm.ic_mean))
                except Exception:
                    ic_scores[fname] = 0.0

    available_cols = [c for c in factors if c in pivot.columns]
    if not available_cols:
        return {}, pd.DataFrame()

    composite = combine_factors(pivot[available_cols], ic_scores=ic_scores, method=method)

    # Get signals for target date (or latest available)
    if target_date is None:
        all_dates = sorted(composite.index.get_level_values(0).unique())
        target_date = all_dates[-1] if all_dates else None

    if target_date is None or target_date not in composite.index.get_level_values(0):
        return {}, composite

    signals = composite.loc[target_date].dropna()
    top_stocks = dict(signals.nlargest(top_n))
    return top_stocks, composite


def _get_prices_for_date(target_date: date) -> dict[str, float]:
    """Get latest closing prices for all symbols on a given date."""
    rows = query(
        "SELECT symbol, close FROM daily_bars WHERE date = %s",
        (target_date.isoformat(),),
    )
    return {r["symbol"]: float(r["close"]) for r in rows} if rows else {}


def _get_latest_prices(symbols: list[str]) -> dict[str, float]:
    """Get most recent prices for given symbols."""
    placeholders = ",".join(["%s"] * len(symbols))
    rows = query(
        f"""SELECT DISTINCT ON (symbol) symbol, close
            FROM daily_bars WHERE symbol IN ({placeholders})
            ORDER BY symbol, date DESC""",
        tuple(symbols),
    )
    return {r["symbol"]: float(r["close"]) for r in rows} if rows else {}


# ---------------------------------------------------------------------------
# Paper trading state management
# ---------------------------------------------------------------------------

class PaperAccountState:
    """Manage paper account state: cash, positions, PnL."""

    def __init__(self, account_id: str):
        self.account_id = account_id

    def load(self) -> dict:
        row = execute_one(
            "SELECT initial_capital, notes FROM paper_accounts WHERE id = %s",
            (self.account_id,),
        )
        if not row:
            raise ValueError(f"Paper account {self.account_id} not found")

        notes = json.loads(row["notes"]) if row.get("notes") else {}
        return {
            "cash": notes.get("cash", float(row["initial_capital"])),
            "positions": notes.get("positions", {}),  # {symbol: {qty, avg_cost}}
            "total_value": notes.get("total_value", float(row["initial_capital"])),
            "last_trade_date": notes.get("last_trade_date"),
            "trade_count": notes.get("trade_count", 0),
        }

    def save(self, state: dict):
        """Persist state to paper_accounts.notes."""
        row = execute_one(
            "SELECT notes FROM paper_accounts WHERE id = %s",
            (self.account_id,),
        )
        existing = json.loads(row["notes"]) if row and row.get("notes") else {}
        existing.update({
            "cash": state["cash"],
            "positions": state["positions"],
            "total_value": state["total_value"],
            "last_trade_date": state.get("last_trade_date"),
            "trade_count": state.get("trade_count", 0),
        })
        execute(
            "UPDATE paper_accounts SET notes = %s WHERE id = %s",
            (json.dumps(existing), self.account_id),
        )

    def record_order(self, order: dict):
        """Record a trade order."""
        order["created_at"] = datetime.now().isoformat()
        order["account_id"] = self.account_id
        execute(
            "INSERT INTO paper_orders (account_id, data, created_at) VALUES (%s, %s, NOW())",
            (self.account_id, json.dumps(order)),
        )

    def record_pnl(self, pnl: dict):
        """Record daily PnL snapshot."""
        pnl["created_at"] = datetime.now().isoformat()
        pnl["account_id"] = self.account_id
        execute(
            "INSERT INTO paper_pnl (account_id, data, created_at) VALUES (%s, %s, NOW())",
            (self.account_id, json.dumps(pnl)),
        )

    def record_positions(self, positions: list[dict]):
        """Record current positions snapshot."""
        execute(
            "DELETE FROM paper_positions WHERE account_id = %s",
            (self.account_id,),
        )
        execute(
            "INSERT INTO paper_positions (account_id, data, updated_at) VALUES (%s, %s, NOW())",
            (self.account_id, json.dumps(positions)),
        )


# ---------------------------------------------------------------------------
# Trade execution
# ---------------------------------------------------------------------------

LOT_SIZE = 100     # A-share lot size (fixed by exchange rules)


def _get_cost_rate() -> float:
    """Get transaction cost rate from settings, falling back to code default."""
    return _get_trading_setting("paper.cost_rate", 0.001)


def _round_lot(qty: int) -> int:
    return (qty // LOT_SIZE) * LOT_SIZE


def execute_rebalance(
    account_id: str,
    target_stocks: dict[str, float],  # {symbol: score}
    price_map: dict[str, float],
    trade_date: str,
) -> list[dict]:
    """Rebalance paper account to target stock weights.

    A-share T+1 compliant: positions bought today cannot be sold until next day.

    Strategy: sell non-targets (T+1 eligible), buy targets with equal dollar allocation.

    Returns:
        List of executed orders.
    """
    state_mgr = PaperAccountState(account_id)
    state = state_mgr.load()

    cash = state["cash"]
    positions: dict[str, dict] = state["positions"]  # {symbol: {qty, avg_cost, buy_date}}
    target_symbols = set(target_stocks.keys())
    orders = []

    # 1. Sell positions not in target (T+1 check: only sell if bought before today)
    for symbol in list(positions.keys()):
        if symbol not in target_symbols:
            pos = positions[symbol]
            buy_date = pos.get("buy_date", "")
            # T+1: only sell if buy_date < trade_date
            available = pos["qty"] if buy_date < trade_date else 0
            if available > 0:
                price = price_map.get(symbol, 0)
                if price > 0:
                    proceeds = available * price * (1 - _get_cost_rate())
                    cash += proceeds
                    orders.append({
                        "date": trade_date,
                        "symbol": symbol,
                        "side": "sell",
                        "qty": available,
                        "price": price,
                        "proceeds": round(proceeds, 2),
                        "cost": round(available * price * _get_cost_rate(), 2),
                        "pnl": round((price - pos["avg_cost"]) * available - available * price * _get_cost_rate(), 2),
                    })
                    del positions[symbol]
            elif available == 0 and pos["qty"] > 0:
                # T+1 restricted: mark as unavailable today
                orders.append({
                    "date": trade_date,
                    "symbol": symbol,
                    "side": "sell_blocked_t1",
                    "qty": pos["qty"],
                    "price": price_map.get(symbol, 0),
                    "reason": f"T+1 restricted (bought {buy_date})",
                })

    # 2. Buy target stocks with equal dollar allocation
    if target_symbols:
        alloc_capital = cash * 0.95  # 5% cash buffer
        per_stock = alloc_capital / len(target_symbols)
        for symbol in target_symbols:
            price = price_map.get(symbol, 0)
            if price > 0:
                qty = _round_lot(int(per_stock / price))
                if qty > 0:
                    cost = qty * price * (1 + _get_cost_rate())
                    if cost <= cash:
                        cash -= cost
                        if symbol in positions:
                            old = positions[symbol]
                            total_qty = old["qty"] + qty
                            old["avg_cost"] = (old["qty"] * old["avg_cost"] + qty * price) / total_qty
                            old["qty"] = total_qty
                            old["buy_date"] = trade_date  # New shares have today's buy date
                        else:
                            positions[symbol] = {"qty": qty, "avg_cost": price, "buy_date": trade_date}
                        orders.append({
                            "date": trade_date,
                            "symbol": symbol,
                            "side": "buy",
                            "qty": qty,
                            "price": price,
                            "cost": round(qty * price * _get_cost_rate(), 2),
                            "amount": round(qty * price, 2),
                        })

    # 3. Compute total value
    total_value = cash
    position_list = []
    for symbol, pos in positions.items():
        current_price = price_map.get(symbol, pos["avg_cost"])
        market_value = pos["qty"] * current_price
        buy_date = pos.get("buy_date", "")
        available = pos["qty"] if buy_date < trade_date else 0
        total_value += market_value
        position_list.append({
            "symbol": symbol,
            "qty": pos["qty"],
            "available_qty": available,
            "avg_cost": round(pos["avg_cost"], 4),
            "current_price": current_price,
            "market_value": round(market_value, 2),
            "unrealized_pnl": round((current_price - pos["avg_cost"]) * pos["qty"], 2),
            "buy_date": buy_date,
        })

    # 4. Record orders
    for order in orders:
        state_mgr.record_order(order)

    # 5. Save state
    state["cash"] = cash
    state["positions"] = positions
    state["total_value"] = total_value
    state["last_trade_date"] = trade_date
    state["trade_count"] = state.get("trade_count", 0) + len(orders)
    state_mgr.save(state)

    # 6. Record positions snapshot
    state_mgr.record_positions(position_list)

    # 7. Record PnL
    row = execute_one(
        "SELECT initial_capital FROM paper_accounts WHERE id = %s",
        (account_id,),
    )
    initial = float(row["initial_capital"]) if row else 1_000_000.0
    state_mgr.record_pnl({
        "date": trade_date,
        "total_value": round(total_value, 2),
        "cash": round(cash, 2),
        "position_value": round(total_value - cash, 2),
        "daily_return": round((total_value / initial - 1), 6),
        "n_positions": len(positions),
        "n_orders": len(orders),
    })

    return orders


# ---------------------------------------------------------------------------
# API Endpoints
# ---------------------------------------------------------------------------

@router.post("/accounts/{account_id}/deploy")
async def deploy_factor_portfolio(account_id: str, req: DeployRequest):
    """One-click deploy: factor portfolio → paper trading account.

    1. Validates factors exist in DB
    2. Saves strategy config to account notes
    3. Runs initial backfill from available historical data
    4. Returns initial state + recent signals
    """
    # Verify account exists
    row = execute_one("SELECT id, initial_capital FROM paper_accounts WHERE id = %s", (account_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Paper account not found")

    # Verify stock pool exists and has symbols
    pool_symbols = _resolve_stock_pool(req.stock_pool)
    if not pool_symbols:
        raise HTTPException(status_code=400, detail=f"Stock pool '{req.stock_pool}' not found or empty")

    # Verify factors exist in DB for the pool universe
    sym_placeholders = ",".join(["%s"] * len(pool_symbols))
    factor_placeholders = ",".join(["%s"] * len(req.factors))
    available = query(
        f"SELECT DISTINCT factor_name FROM factor_values "
        f"WHERE factor_name IN ({factor_placeholders}) AND instrument IN ({sym_placeholders})",
        tuple(req.factors) + tuple(pool_symbols),
    )
    available_names = {r["factor_name"] for r in available} if available else set()
    missing = [f for f in req.factors if f not in available_names]
    if missing:
        raise HTTPException(status_code=400, detail=f"Factors not found in DB: {missing}")

    # Save strategy config
    config = {
        "type": "factor_portfolio",
        "factors": req.factors,
        "stock_pool": req.stock_pool,
        "method": req.method,
        "top_n": req.top_n,
        "deployed_at": datetime.now().isoformat(),
    }
    PaperStrategyConfig.save(account_id, config)

    # Update account universe from stock pool
    execute(
        "UPDATE paper_accounts SET symbols = %s WHERE id = %s",
        (json.dumps(pool_symbols), account_id),
    )

    # Start fresh — no historical backfill, strategy runs forward from today
    execute(
        "UPDATE paper_accounts SET notes = %s WHERE id = %s",
        (json.dumps(config), account_id),
    )

    return {
        "status": "deployed",
        "account_id": account_id,
        "config": config,
    }


class LiveDeployRequest(DeployRequest):
    """One-click deploy to both backend and QMT trading terminal."""
    trading_url: str = ""       # e.g. "http://192.168.1.100:9000"
    api_token: str = ""         # QMT trading terminal API token
    execution_mode: str = "paper"  # "live", "paper", "both"
    cash_budget: float = 0.0    # optional: total cash budget for buying
    volume_per_stock: int = 0   # optional: fixed shares per stock


@router.post("/accounts/{account_id}/live_deploy")
async def live_deploy_to_terminal(account_id: str, req: LiveDeployRequest):
    """One-click deploy factor portfolio to QMT paper trading terminal.

    1. Deploys to backend paper account (backfill historical)
    2. Deploys strategy config to QMT trading terminal via HTTP
    3. QMT terminal will run the strategy on schedule, executing real orders

    The trading terminal strategy type is "factor_portfolio" which:
    - Calls GET /api/paper/accounts/{id}/signals on this backend
    - Compares targets with real positions
    - Generates buy/sell signals for QMT SDK execution
    """
    if not req.trading_url:
        raise HTTPException(status_code=400, detail="trading_url required for live deploy")

    # Step 1: Deploy to backend paper account
    deploy_req = DeployRequest(
        factors=req.factors,
        stock_pool=req.stock_pool,
        method=req.method,
        top_n=req.top_n,
        initial_capital=req.initial_capital,
        name=req.name,
    )
    backend_result = await deploy_factor_portfolio(account_id, deploy_req)

    # Step 2: Deploy strategy config to QMT trading terminal
    import requests as http_requests

    strategy_id = f"factor_portfolio_{account_id}"
    trade_config = {
        "account_id": account_id,
        "backend_url": os.environ.get("BACKEND_URL", "http://localhost:8200"),
        "api_token": req.api_token,
        "stock_pool": req.stock_pool,
        "factors": req.factors,
        "method": req.method,
        "top_n": req.top_n,
        "execution_mode": req.execution_mode,
        "schedule": {
            "type": "daily",
            "time": "09:25",  # pre-market
        },
    }
    if req.cash_budget > 0:
        trade_config["cash_budget"] = req.cash_budget
    if req.volume_per_stock > 0:
        trade_config["volume_per_stock"] = req.volume_per_stock

    deploy_payload = {
        "strategy_id": strategy_id,
        "name": req.name or f"因子组合-{req.factors[0]}",
        "strategy_type": "factor_portfolio",
        "config": trade_config,
        "execution_mode": req.execution_mode,
        "account_ids": [account_id] if account_id else [],
    }

    try:
        resp = http_requests.post(
            f"{req.trading_url.rstrip('/')}/api/strategy/deploy",
            json=deploy_payload,
            headers={"X-Api-Token": req.api_token} if req.api_token else {},
            timeout=15,
        )
        resp.raise_for_status()
        qmt_result = resp.json()
    except Exception as e:
        logger.warning(f"Failed to deploy to QMT terminal: {e}")
        qmt_result = {"error": str(e)}

    return {
        "status": "live_deployed",
        "account_id": account_id,
        "strategy_id": strategy_id,
        "backend": backend_result,
        "qmt_terminal": qmt_result,
        "trading_url": req.trading_url,
    }


def _backfill_account(account_id: str, config: dict) -> dict:
    """Run historical backfill for a paper account."""
    from backend.core.db import query
    import pandas as pd

    factors = config["factors"]
    method = config["method"]
    top_n = config["top_n"]
    stock_pool = config.get("stock_pool")

    # Resolve stock pool symbols
    symbols = _resolve_stock_pool(stock_pool)

    # Get all available trading dates
    rows = query("SELECT DISTINCT date FROM daily_bars ORDER BY date")
    if not rows:
        return {"status": "no_data", "days": 0}

    all_dates = [r["date"] for r in rows]

    # Get available dates with factor data (filtered by pool symbols if specified)
    placeholders = ",".join(["%s"] * len(factors))
    factor_where = f"WHERE factor_name IN ({placeholders})"
    factor_params: list = list(factors)
    if symbols:
        factor_where += " AND instrument = ANY(%s)"
        factor_params.append(symbols)
    factor_dates = query(
        f"SELECT DISTINCT date FROM factor_values {factor_where} ORDER BY date",
        tuple(factor_params),
    )
    factor_date_set = {r["date"] for r in factor_dates} if factor_dates else set()

    # Filter to dates that have both bar data and factor data
    trade_dates = [d for d in all_dates if d in factor_date_set]

    if not trade_dates:
        return {"status": "no_overlap", "days": 0}

    state_mgr = PaperAccountState(account_id)
    total_orders = 0

    for trade_date in trade_dates:
        try:
            top_stocks, _ = _compute_signals(factors, method, top_n, stock_pool, target_date=trade_date)
            if not top_stocks:
                continue

            price_map = _get_prices_for_date(trade_date)
            if not price_map:
                continue

            orders = execute_rebalance(account_id, top_stocks, price_map, trade_date.isoformat())
            total_orders += len(orders)
        except Exception as e:
            logger.warning(f"Backfill error on {trade_date}: {e}")
            continue

    # Load final state
    state = state_mgr.load()

    row = execute_one("SELECT initial_capital FROM paper_accounts WHERE id = %s", (account_id,))
    initial = float(row["initial_capital"]) if row else 1_000_000.0

    return {
        "status": "completed",
        "days_processed": len(trade_dates),
        "total_orders": total_orders,
        "final_value": round(state["total_value"], 2),
        "return_pct": round((state["total_value"] / initial - 1) * 100, 2),
        "cash": round(state["cash"], 2),
        "n_positions": len(state["positions"]),
    }


@router.post("/accounts/{account_id}/execute")
async def execute_today(account_id: str):
    """Execute one day of paper trading using the deployed strategy.

    Computes current factor signals and rebalances the portfolio.
    Call this daily (e.g. via cron after market close).
    Uses per-account lock to prevent concurrent read-modify-write races.
    """
    lock = _account_lock(account_id)
    if not lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Another execution is in progress for this account")
    try:
        return _execute_today_inner(account_id)
    finally:
        lock.release()


def _execute_today_inner(account_id: str):
    config = PaperStrategyConfig.load(account_id)
    if not config:
        raise HTTPException(status_code=400, detail="No strategy deployed. Use /deploy first.")

    # Get latest trading date
    row = execute_one("SELECT MAX(date) as d FROM daily_bars")
    if not row or not row["d"]:
        raise HTTPException(status_code=400, detail="No daily bar data available")

    latest_date = row["d"]

    # Check if we already traded on this date
    state = PaperAccountState(account_id).load()
    if state.get("last_trade_date") == latest_date.isoformat():
        return {"status": "already_executed", "date": latest_date.isoformat()}

    # Compute signals
    top_stocks, _ = _compute_signals(config["factors"], config["method"], config["top_n"], config.get("stock_pool"), target_date=latest_date)
    if not top_stocks:
        return {"status": "no_signals", "date": latest_date.isoformat()}

    # Get prices
    price_map = _get_prices_for_date(latest_date)
    if not price_map:
        return {"status": "no_prices", "date": latest_date.isoformat()}

    # Execute
    orders = execute_rebalance(account_id, top_stocks, price_map, latest_date.isoformat())

    # Load updated state
    state = PaperAccountState(account_id).load()

    return {
        "status": "executed",
        "date": latest_date.isoformat(),
        "orders_executed": len(orders),
        "orders": orders,
        "total_value": round(state["total_value"], 2),
        "cash": round(state["cash"], 2),
        "positions": state["positions"],
    }


@router.post("/accounts/{account_id}/backfill")
async def backfill_strategy(account_id: str):
    """Re-run full historical backfill (reset account state first)."""
    config = PaperStrategyConfig.load(account_id)
    if not config:
        raise HTTPException(status_code=400, detail="No strategy deployed.")

    # Reset account state
    row = execute_one("SELECT initial_capital FROM paper_accounts WHERE id = %s", (account_id,))
    initial = float(row["initial_capital"]) if row else 1_000_000.0
    reset_notes = {
        "type": "factor_portfolio",
        "factors": config["factors"],
        "method": config["method"],
        "top_n": config["top_n"],
        "deployed_at": config.get("deployed_at"),
        "cash": initial,
        "positions": {},
        "total_value": initial,
        "trade_count": 0,
    }
    execute(
        "UPDATE paper_accounts SET notes = %s WHERE id = %s",
        (json.dumps(reset_notes), account_id),
    )
    # Clear historical orders/positions/pnl
    execute("DELETE FROM paper_orders WHERE account_id = %s", (account_id,))
    execute("DELETE FROM paper_positions WHERE account_id = %s", (account_id,))
    execute("DELETE FROM paper_pnl WHERE account_id = %s", (account_id,))

    result = _backfill_account(account_id, config)
    return result


@router.get("/accounts/{account_id}/signals")
async def get_today_signals(account_id: str):
    """Get today's target stocks for live paper trading.

    Called by QMT trading terminal to know which stocks to hold today.
    Returns: {date, targets: [{symbol, score}], cash_pct, top_n}
    """
    config = PaperStrategyConfig.load(account_id)
    if not config:
        raise HTTPException(status_code=400, detail="No strategy deployed. Use /deploy first.")

    from datetime import date as date_type
    from backend.core.db import query

    # Get latest trading date
    row = query("SELECT MAX(date) as d FROM daily_bars")
    if not row or not row[0]["d"]:
        raise HTTPException(status_code=400, detail="No daily bar data available")

    latest_date = row[0]["d"]

    top_stocks, _ = _compute_signals(
        config["factors"], config["method"], config["top_n"], config.get("stock_pool"),
        target_date=latest_date,
    )
    if not top_stocks:
        return {"status": "no_signals", "date": latest_date.isoformat()}

    # Get prices for capital allocation info
    price_map = _get_prices_for_date(latest_date)

    return {
        "status": "ok",
        "date": latest_date.isoformat(),
        "targets": [
            {"symbol": s, "score": round(v, 4)}
            for s, v in sorted(top_stocks.items(), key=lambda x: x[1], reverse=True)
        ],
        "top_n": config["top_n"],
        "cash_buffer_pct": _get_trading_setting("paper.cash_buffer_pct", 5.0),
        "prices": {s: round(p, 4) for s, p in price_map.items() if s in top_stocks},
    }


@router.get("/accounts/{account_id}/status")
async def get_paper_status(account_id: str):
    """Get paper account live status: current state + config + recent performance."""
    account = execute_one("SELECT * FROM paper_accounts WHERE id = %s", (account_id,))
    if not account:
        raise HTTPException(status_code=404, detail="Paper account not found")

    state = PaperAccountState(account_id).load()
    config = PaperStrategyConfig.load(account_id)

    # Recent PnL (last 20 days)
    pnl_rows = query(
        "SELECT data FROM paper_pnl WHERE account_id = %s ORDER BY id DESC LIMIT 20",
        (account_id,),
    )
    pnl_history = [json.loads(r["data"]) for r in reversed(pnl_rows)] if pnl_rows else []

    # Recent orders (last 10)
    order_rows = query(
        "SELECT data FROM paper_orders WHERE account_id = %s ORDER BY id DESC LIMIT 10",
        (account_id,),
    )
    recent_orders = [json.loads(r["data"]) for r in reversed(order_rows)] if order_rows else []

    # Current positions
    pos_rows = query(
        "SELECT data FROM paper_positions WHERE account_id = %s ORDER BY id DESC LIMIT 1",
        (account_id,),
    )
    positions = json.loads(pos_rows[0]["data"]) if pos_rows else []

    initial = float(account["initial_capital"])
    total_ret = (state["total_value"] / initial - 1) * 100 if initial > 0 else 0

    return {
        "account": {
            "id": account["id"],
            "name": account["name"],
            "initial_capital": initial,
            "status": account["status"],
        },
        "strategy": config,
        "live_state": {
            "total_value": round(state["total_value"], 2),
            "cash": round(state["cash"], 2),
            "position_value": round(state["total_value"] - state["cash"], 2),
            "total_return_pct": round(total_ret, 2),
            "last_trade_date": state.get("last_trade_date"),
            "trade_count": state.get("trade_count", 0),
            "n_positions": len(state["positions"]),
        },
        "positions": positions,
        "recent_orders": recent_orders,
        "pnl_history": pnl_history,
    }


# ── Paper Trading Auto-Scheduler ────────────────────────────────────

# Track last-executed-date per account to avoid redundant runs
_last_executed_cache: dict[str, str] = {}
_scheduler_running = False


def _get_paper_schedule_interval() -> int:
    """Get scheduler interval from settings (default 1800s = 30min)."""
    try:
        from backend.core.db import execute_one
        row = execute_one("SELECT value FROM system_settings WHERE key = 'paper_trading.schedule_interval'")
        if row:
            return int(row["value"])
    except Exception:
        pass
    return 1800  # default 30 minutes


async def _paper_scheduler_loop(interval: int = 1800):
    """Background loop: periodically execute paper accounts that are due."""
    global _scheduler_running
    if _scheduler_running:
        logger.warning("Paper scheduler already running, skipping duplicate start")
        return
    _scheduler_running = True

    logger.info(f"Paper trading auto-scheduler started (interval={interval}s)")
    while True:
        try:
            accounts = query(
                "SELECT id, status, notes FROM paper_accounts WHERE status = 'running' AND notes IS NOT NULL"
            )
            for acct in accounts:
                account_id = acct["id"]
                try:
                    notes = json.loads(acct["notes"]) if isinstance(acct["notes"], str) else acct["notes"]
                    if not notes or notes.get("type") != "factor_portfolio":
                        continue

                    # Get latest trading date
                    row = execute_one("SELECT MAX(date) as d FROM daily_bars")
                    if not row or not row["d"]:
                        continue
                    latest_date = row["d"].isoformat() if hasattr(row["d"], "isoformat") else str(row["d"])

                    # Skip if already executed for this date
                    cached = _last_executed_cache.get(account_id)
                    if cached == latest_date:
                        continue
                    state = PaperAccountState(account_id).load()
                    if state.get("last_trade_date") == latest_date:
                        _last_executed_cache[account_id] = latest_date
                        continue

                    # Execute
                    logger.info(f"Auto-executing paper account {account_id} for {latest_date}")
                    result = _execute_today_inner(account_id)
                    _last_executed_cache[account_id] = latest_date

                    # Emit notification
                    try:
                        from backend.factors.routes_notifications import _notifications
                        _notifications.append({
                            "id": f"paper_exec_{account_id}_{int(time.time())}",
                            "type": "paper_execute",
                            "title": f"Paper account {account_id} executed",
                            "detail": f"Date: {latest_date}, Orders: {result.get('orders_executed', 0)}, Value: {result.get('total_value', 0)}",
                            "time": datetime.now().isoformat(),
                            "read": False,
                        })
                    except Exception:
                        pass
                except Exception as e:
                    logger.warning(f"Auto-execute error for paper account {account_id}: {e}")

        except Exception as e:
            logger.warning(f"Paper scheduler loop error: {e}")

        await asyncio.sleep(interval)
    _scheduler_running = False


def start_paper_scheduler(interval: int = 0):
    """Start paper trading auto-scheduler (called from app lifespan)."""
    if interval <= 0:
        interval = _get_paper_schedule_interval()
    asyncio.create_task(_paper_scheduler_loop(interval))
    logger.info(f"Paper trading scheduler started (interval={interval}s)")
