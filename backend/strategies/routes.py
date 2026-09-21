"""Strategy factory, registry, and component library API endpoints."""

import logging
import uuid
import os
import base64
from datetime import datetime
from typing import Optional

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/strategy-factory", tags=["strategy-factory"])

# ── Models ──────────────────────────────────────────────────────────

class IterationTaskCreate(BaseModel):
    strategy_id: str
    env: str
    agent: str
    episodes: int = 500
    variants: int = 3
    params: dict = {}


# ── Iteration Tasks ─────────────────────────────────────────────────
# Delegated to service layer (see backend/strategies/service.py)

from backend.strategies.service import (
    create_iteration_task as _create_task,
    list_iteration_tasks as _list_tasks,
    get_iteration_task as _get_task,
    cancel_iteration_task as _cancel_task,
    get_iteration_history as _get_history,
)


@router.get("/iteration-tasks")
def list_iteration_tasks(strategy_id: Optional[str] = None):
    tasks = _list_tasks(strategy_id)
    return {"tasks": tasks, "total": len(tasks)}


@router.get("/iteration-tasks/{task_id}")
def get_iteration_task(task_id: str):
    task = _get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


@router.get("/iteration-tasks/{task_id}/variants")
def get_task_variants(task_id: str):
    task = _get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return {"variants": task.get("variants", [])}


@router.post("/iteration-tasks")
def create_iteration_task(req: IterationTaskCreate):
    task = _create_task(req.strategy_id, req.env, req.agent, req.episodes, req.params)
    return {"status": "started", "task_id": task["id"]}


@router.post("/iteration-tasks/{task_id}/cancel")
def cancel_iteration_task(task_id: str):
    if not _cancel_task(task_id):
        raise HTTPException(status_code=404, detail="Task not found")
    return {"status": "cancelling"}


@router.post("/iteration-tasks/{task_id}/apply-best")
def apply_best_variant(task_id: str):
    task = _get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if not task.get("variants"):
        raise HTTPException(status_code=400, detail="No variants available")
    best = max(task["variants"], key=lambda v: v["sharpe"])
    return {"status": "applied", "variant": best}


@router.get("/iteration-history")
def get_iteration_history():
    return {"history": _get_history()}


# ── Strategy Registry ───────────────────────────────────────────────

@router.get("/registry/families")
def list_families(env: Optional[str] = None, agent: Optional[str] = None):
    """List strategy families."""
    families = [
        {
            "name": "StockSelection",
            "env": "selection",
            "agent": "PPO",
            "versions": [
                {"id": "SS-v1", "version": "1.0", "status": "archived",
                 "metrics": {"sharpe": 0.85, "annual_return": 0.12, "max_drawdown": 0.18, "win_rate": 0.52}},
                {"id": "SS-v2", "version": "2.0", "status": "archived",
                 "metrics": {"sharpe": 1.15, "annual_return": 0.18, "max_drawdown": 0.15, "win_rate": 0.55}},
                {"id": "SS-v3", "version": "3.0", "status": "active",
                 "metrics": {"sharpe": 1.42, "annual_return": 0.24, "max_drawdown": 0.12, "win_rate": 0.58}},
            ],
        },
        {
            "name": "MinuteTiming",
            "env": "timing",
            "agent": "DQN",
            "versions": [
                {"id": "MT-v1", "version": "1.0", "status": "archived",
                 "metrics": {"sharpe": 0.65, "annual_return": 0.08, "max_drawdown": 0.22, "win_rate": 0.48}},
                {"id": "MT-v2", "version": "2.0", "status": "active",
                 "metrics": {"sharpe": 0.92, "annual_return": 0.15, "max_drawdown": 0.16, "win_rate": 0.53}},
            ],
        },
        {
            "name": "Portfolio",
            "env": "portfolio",
            "agent": "SAC",
            "versions": [
                {"id": "PF-v1", "version": "1.0", "status": "active",
                 "metrics": {"sharpe": 1.05, "annual_return": 0.16, "max_drawdown": 0.14, "win_rate": 0.54}},
            ],
        },
    ]
    if env:
        families = [f for f in families if f["env"] == env]
    if agent:
        families = [f for f in families if f["agent"] == agent]
    return {"families": families}


@router.post("/registry/register")
def register_strategy(req: dict):
    """Register a new strategy version."""
    return {"status": "registered", "id": f"S-{uuid.uuid4().hex[:6]}"}


@router.post("/registry/compare")
def compare_strategies(req: dict):
    """Compare multiple strategy versions by their backtest metrics."""
    from backend.core.db import query
    import json

    strategy_ids = req.get("strategy_ids", [])
    if not strategy_ids:
        return {"comparison": [], "note": "No strategy IDs provided"}

    # Get strategy info
    strategies = []
    for sid in strategy_ids:
        row = query("SELECT id, name, strategy_type, config, backtest_metrics, status FROM strategies WHERE id = %s", (sid,))
        if row:
            s = row[0]
            metrics = json.loads(s["backtest_metrics"]) if isinstance(s["backtest_metrics"], str) else (s["backtest_metrics"] or {})
            strategies.append({
                "id": s["id"],
                "name": s["name"],
                "strategy_type": s["strategy_type"],
                "status": s["status"],
                "metrics": metrics,
            })

    # Compare key metrics
    compare_metrics = ["annual_return", "sharpe", "max_drawdown", "win_rate", "total_trades"]
    comparison = {
        "strategies": strategies,
        "metrics": {
            m: [s["metrics"].get(m, None) for s in strategies] for m in compare_metrics
        },
        "best": {},
    }
    for m in compare_metrics:
        values = [s["metrics"].get(m) for s in strategies if s["metrics"].get(m) is not None]
        if values:
            if m in ("max_drawdown",):
                comparison["best"][m] = strategies[min(range(len(strategies)), key=lambda i: strategies[i]["metrics"].get(m, float("inf")))]["name"] if values else None
            else:
                comparison["best"][m] = strategies[max(range(len(strategies)), key=lambda i: strategies[i]["metrics"].get(m, float("-inf")))]["name"] if values else None

    return {"comparison": comparison}


@router.get("/health/extended")
def health_extended():
    """Extended health check — DB, workers, queue status."""
    from backend.core.db import query, is_available
    import json

    result = {"ok": True, "checks": {}}

    # Database
    db_ok = is_available()
    result["checks"]["database"] = {"ok": db_ok}
    if db_ok:
        try:
            tasks = query("SELECT status, COUNT(*) as c FROM tasks GROUP BY status")
            result["checks"]["tasks"] = {t["status"]: int(t["c"]) for t in tasks}
        except Exception as e:
            result["checks"]["tasks"] = {"error": str(e)}

    # Workers
    nodes = query("SELECT name, status, envs, last_heartbeat FROM training_nodes ORDER BY name")
    result["checks"]["workers"] = [
        {
            "name": n["name"],
            "status": n["status"],
            "envs": json.loads(n["envs"]) if isinstance(n["envs"], str) else n["envs"],
            "last_heartbeat": str(n["last_heartbeat"]) if n.get("last_heartbeat") else None,
        }
        for n in (nodes or [])
    ]

    return result


# ── Component Library ───────────────────────────────────────────────

@router.get("/components/environments")
def list_environments():
    """List available training environments."""
    return {
        "environments": [
            {"id": "selection", "name": "StockSelection", "type": "daily",
             "description": "Daily stock selection with portfolio management",
             "observation_space": "stock_scores + market_state + portfolio_state",
             "action_space": "Box(0,1) per stock weights"},
            {"id": "timing", "name": "MinuteTiming", "type": "minute",
             "description": "Minute-level market timing for entry/exit",
             "observation_space": "price_features + volume_features + technical_indicators",
             "action_space": "Discrete(3): buy/hold/sell"},
            {"id": "portfolio", "name": "Portfolio", "type": "daily",
             "description": "Portfolio optimization with risk constraints",
             "observation_space": "asset_returns + covariances + risk_metrics",
             "action_space": "Box(0,1) portfolio weights"},
            {"id": "factor", "name": "FactorExposure", "type": "daily",
             "description": "Factor exposure management",
             "observation_space": "factor_loadings + factor_returns",
             "action_space": "Box(-1,1) factor exposures"},
        ]
    }


@router.get("/components/agents")
def list_agents():
    """List available RL agents."""
    return {
        "agents": [
            {"id": "ppo", "name": "PPO", "full_name": "Proximal Policy Optimization",
             "type": "policy_gradient", "compatible_with": ["selection", "portfolio", "factor"]},
            {"id": "dqn", "name": "DQN", "full_name": "Deep Q-Network",
             "type": "value_based", "compatible_with": ["timing"]},
            {"id": "sac", "name": "SAC", "full_name": "Soft Actor-Critic",
             "type": "policy_gradient", "compatible_with": ["portfolio", "factor"]},
            {"id": "a2c", "name": "A2C", "full_name": "Advantage Actor-Critic",
             "type": "policy_gradient", "compatible_with": ["selection", "timing", "portfolio"]},
        ]
    }


@router.get("/components/rewards")
def list_rewards():
    """List available reward functions."""
    return {
        "rewards": [
            {"id": "sharpe", "name": "Sharpe Ratio", "type": "risk_adjusted",
             "description": "Risk-adjusted return metric"},
            {"id": "pnl", "name": "P&L", "type": "absolute",
             "description": "Absolute profit and loss"},
            {"id": "risk_adjusted", "name": "Risk-adjusted P&L", "type": "risk_adjusted",
             "description": "P&L penalized by drawdown"},
            {"id": "sortino", "name": "Sortino Ratio", "type": "risk_adjusted",
             "description": "Downside risk-adjusted return"},
            {"id": "calmar", "name": "Calmar Ratio", "type": "risk_adjusted",
             "description": "Return / max drawdown"},
        ]
    }


@router.get("/components/compatibility-matrix")
def get_compatibility_matrix():
    """Get environment-agent compatibility matrix."""
    return {
        "matrix": {
            "selection": ["ppo", "a2c"],
            "timing": ["dqn", "a2c"],
            "portfolio": ["ppo", "sac", "a2c"],
            "factor": ["ppo", "sac"],
        }
    }


# ---------------------------------------------------------------------------
# Strategy deployment — server as orchestrator → forwards to trading terminal
# ---------------------------------------------------------------------------

class DeployRequest(BaseModel):
    model_id: str
    strategy_id: str = ""
    stock_pool_id: str = ""
    name: str = ""
    strategy_type: str = "ml"
    config: dict = {}
    universe: list[str] = []  # deprecated, use stock_pool_id
    execution_mode: str = "both"
    target_url: str = ""  # optional override


deploy_router = APIRouter(prefix="/api/strategies", tags=["strategy-deploy"])


@deploy_router.post("/deploy")
async def deploy_strategy(req: DeployRequest):
    """部署策略到交易终端。

    1. 从 ModelRegistry 查找模型文件路径
    2. 读取 .pt 文件 → base64 编码
    3. POST 到交易终端 /api/strategy/deploy
    """
    from backend.core.config import QMT_TERMINAL_URL
    from backend.backtest.model_registry import get_registry

    # 1. 获取模型信息
    registry = get_registry()
    models = registry.list_models()
    model = None
    for m in models:
        if m["id"] == req.model_id or m.get("name") == req.model_id:
            model = m
            break
    if not model:
        raise HTTPException(status_code=404, detail=f"Model {req.model_id} not found")

    model_path = model.get("path", "")
    if not model_path or not os.path.exists(model_path):
        # 尝试从默认目录查找
        alt_path = os.path.join("data", "models", f"{model['id']}.pt")
        if os.path.exists(alt_path):
            model_path = alt_path
        else:
            raise HTTPException(status_code=404, detail=f"Model file not found: {model_path}")

    # 2. 读取模型文件并 base64 编码
    with open(model_path, "rb") as f:
        model_bytes = f.read()
    model_b64 = base64.b64encode(model_bytes).decode()

    # 3. 构建交易终端 payload
    terminal_url = req.target_url or QMT_TERMINAL_URL
    terminal_payload = {
        "strategy_id": req.strategy_id or req.model_id,
        "name": req.name or model.get("name", req.model_id),
        "strategy_type": req.strategy_type,
        "model_data": model_b64,
        "config": {**req.config, "model_path": model_path, "stock_pool_id": req.stock_pool_id},
        "stock_pool_id": req.stock_pool_id,
        "universe": req.universe,
        "execution_mode": req.execution_mode,
    }

    # 4. POST 到交易终端
    from backend.core.config import get_qmt_headers
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(
                f"{terminal_url.rstrip('/')}/api/strategy/deploy",
                json=terminal_payload,
                headers=get_qmt_headers(),
            )
            if resp.status_code != 200:
                raise HTTPException(
                    status_code=resp.status_code,
                    detail=f"Trading terminal rejected deploy: {resp.text[:500]}",
                )
            return resp.json()
    except httpx.ConnectError:
        raise HTTPException(
            status_code=503,
            detail=f"Cannot reach trading terminal at {terminal_url}",
        )


# ---------------------------------------------------------------------------
# Strategy control proxy — forwards to trading terminal
# ---------------------------------------------------------------------------

@deploy_router.get("/deployed")
async def proxy_list_strategies(account_id: Optional[str] = None):
    """Proxy to trading terminal's /api/strategies endpoint."""
    from backend.core.config import QMT_TERMINAL_URL, get_qmt_headers
    qmt_url = QMT_TERMINAL_URL.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            params = {"account_id": account_id} if account_id else {}
            resp = await client.get(f"{qmt_url}/api/strategies", params=params, headers=get_qmt_headers())
            if resp.status_code == 200:
                return resp.json()
    except Exception as e:
        logger.warning(f"Failed to proxy strategies from trading terminal: {e}")
    return {"strategies": []}


@deploy_router.post("/{strategy_id}/trigger")
async def proxy_trigger_strategy(strategy_id: str, account_id: Optional[str] = None):
    """Proxy to trading terminal's /api/strategies/{id}/trigger endpoint."""
    from backend.core.config import QMT_TERMINAL_URL, get_qmt_headers
    qmt_url = QMT_TERMINAL_URL.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            params = {"account_id": account_id} if account_id else {}
            resp = await client.post(f"{qmt_url}/api/strategies/{strategy_id}/trigger", params=params, headers=get_qmt_headers())
            return resp.json()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Cannot reach trading terminal: {e}")


@deploy_router.post("/{strategy_id}/mode")
async def proxy_switch_strategy_mode(strategy_id: str, req: dict):
    """Proxy to trading terminal's /api/strategies/{id}/mode endpoint."""
    from backend.core.config import QMT_TERMINAL_URL, get_qmt_headers
    qmt_url = QMT_TERMINAL_URL.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(f"{qmt_url}/api/strategies/{strategy_id}/mode", json=req, headers=get_qmt_headers())
            return resp.json()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Cannot reach trading terminal: {e}")
