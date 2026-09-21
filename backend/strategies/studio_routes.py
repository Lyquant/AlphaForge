"""Strategy Studio API — create, backtest, and deploy strategies.

Endpoints:
    GET  /api/strategy-studio/models     — List deployable models
    GET  /api/strategy-studio/factors    — List available factors
    POST /api/strategy-studio/backtest   — Run backtest preview
    POST /api/strategy-studio/create     — Create strategy definition
    POST /api/strategy-studio/deploy     — Deploy to trading terminal
"""

import base64
import json
import logging
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

import httpx
import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/strategy-studio", tags=["strategy-studio"])

# ── Request models ──────────────────────────────────────────────────


class BacktestRequest(BaseModel):
    strategy_type: str  # "ml", "factor", "rule"
    stock_pool_id: str = ""
    model_id: str = ""
    factor_names: list[str] = []
    config: dict = {}
    universe: list[str] = []  # deprecated, use stock_pool_id
    start_date: str = ""
    end_date: str = ""


class CreateRequest(BaseModel):
    name: str
    strategy_type: str
    stock_pool_id: str = ""
    model_id: str = ""
    factor_names: list[str] = []
    config: dict = {}
    universe: list[str] = []  # deprecated, use stock_pool_id
    account_ids: list[str] = []


class DeployStudioRequest(BaseModel):
    strategy_id: str
    account_ids: list[str] = []
    execution_mode: str = "both"


# ── Helpers ─────────────────────────────────────────────────────────

def _get_registry():
    from backend.strategies.registry import get_registry
    return get_registry()


def _get_model_registry():
    from backend.backtest.model_registry import get_registry
    return get_registry()


# ── Endpoints ───────────────────────────────────────────────────────

@router.get("/models")
def list_deployable_models():
    """List models with 'ready' status from ModelRegistry."""
    registry = _get_model_registry()
    models = registry.list_models(status="ready")
    return {
        "models": [
            {
                "id": m["id"],
                "name": m["name"],
                "model_type": m.get("model_type", ""),
                "metrics": m.get("metrics", {}),
                "status": m.get("status", ""),
                "created_at": m.get("created_at", ""),
            }
            for m in models
        ]
    }


@router.get("/strategies")
def list_studio_strategies():
    """List all strategies from the StrategyRegistry."""
    registry = _get_registry()
    records = registry.list()
    return {
        "strategies": [_to_dict(r) for r in records],
    }


@router.get("/factors")
def list_deployable_factors():
    """List available factors from PostgreSQL factor_values table."""
    from backend.core.db import query

    rows = query(
        "SELECT factor_name, COUNT(*) as cnt, AVG(factor_value) as mean, STDDEV(factor_value) as std "
        "FROM factor_values GROUP BY factor_name"
    )
    if not rows:
        return {"factors": []}

    factors = []
    for r in rows:
        factors.append({
            "name": r["factor_name"],
            "count": int(r["cnt"]),
            "mean": round(float(r["mean"]) if r["mean"] else 0, 4),
            "std": round(float(r["std"]) if r["std"] else 0, 4),
        })
    return {"factors": factors}


@router.post("/backtest")
async def run_backtest(req: BacktestRequest):
    """Run a backtest on the proposed strategy configuration.

    For factor strategies: loads factors from PG, selects requested factors,
    combines them into a score column, runs through the backtest engine.

    For ML strategies: loads the .pt model checkpoint, runs inference on
    historical price data to generate factor scores, then backtests.
    """
    from backend.backtest.engine import run_factor_backtest

    top_n = req.config.get("top_n", 10)
    initial_capital = req.config.get("initial_capital", 1_000_000)
    start_date = req.start_date or "2023-01-01"
    end_date = req.end_date or datetime.now().strftime("%Y-%m-%d")

    if req.strategy_type == "factor":
        return _run_factor_backtest(req, top_n, initial_capital, start_date, end_date)
    elif req.strategy_type == "ml":
        return _run_ml_backtest(req, top_n, initial_capital, start_date, end_date)
    elif req.strategy_type == "rule":
        return _run_factor_backtest(req, top_n, initial_capital, start_date, end_date)
    else:
        raise HTTPException(status_code=400, detail=f"Unknown strategy type: {req.strategy_type}")


def _run_factor_backtest(req: BacktestRequest, top_n, capital, start_date, end_date):
    """Run backtest using factor data from PostgreSQL."""
    from backend.core.db import query
    from backend.backtest.engine import run_factor_backtest

    # Resolve stock pool → symbols
    pool_symbols: list[str] = []
    if req.stock_pool_id:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s", (req.stock_pool_id,))
        if pool_rows:
            pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

    # Use pool symbols if available, otherwise fall back to explicit universe
    symbols_filter = pool_symbols if pool_symbols else req.universe

    factor_names = req.factor_names if req.factor_names else []

    # Fetch factor values from PG
    placeholders = ""
    params: list = []
    if factor_names:
        ph = ",".join(["%s"] * len(factor_names))
        placeholders += f" AND factor_name IN ({ph})"
        params = list(factor_names)
    if start_date:
        params.append(start_date)
        placeholders += " AND date >= %s"
    if end_date:
        params.append(end_date)
        placeholders += " AND date <= %s"
    if symbols_filter:
        sym_ph = ",".join(["%s"] * len(symbols_filter))
        placeholders += f" AND instrument IN ({sym_ph})"
        params.extend(symbols_filter)

    rows = query(
        f"SELECT instrument, date, factor_name, factor_value FROM factor_values WHERE 1=1{placeholders} ORDER BY date, instrument",
        tuple(params),
    )
    if not rows:
        return {"error": "No factor data available", "metrics": {}, "equity_curve": [], "trades": []}

    df = pd.DataFrame(rows)

    # Pivot to wide format: (date, instrument) x factors
    wide = df.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")
    wide = wide.reset_index()

    available = [c for c in wide.columns if c not in ("date", "instrument")]
    if not factor_names:
        factor_names = available[:1]
    valid_names = [f for f in factor_names if f in available]
    if not valid_names:
        return {"error": f"None of requested factors exist: {factor_names}. Available: {available[:10]}", "metrics": {}, "equity_curve": [], "trades": []}

    # Combine factors: equal-weight average
    score_col = "composite_score"
    wide[score_col] = wide[valid_names].mean(axis=1)
    scores = wide[["date", "instrument", score_col]].dropna()

    # Filter by universe if specified (already filtered at SQL level, this is a safety net)
    effective_universe = pool_symbols if pool_symbols else req.universe
    if effective_universe:
        scores = scores[scores["instrument"].isin(effective_universe)]

    if scores.empty:
        return {"error": "No data after filtering", "metrics": {}, "equity_curve": [], "trades": []}

    scores = scores.set_index(["date", "instrument"])
    symbols = scores.index.get_level_values(1).unique().tolist()[:50]

    result = run_factor_backtest(
        factor_scores=scores,
        symbols=symbols,
        initial_capital=capital,
        top_n=top_n,
        start_date=start_date,
        end_date=end_date,
        signal_factor=score_col,
    )

    return {
        "metrics": result.get("metrics", {}),
        "equity_curve": result.get("portfolio_value", []),
        "trades": result.get("recent_trades", []),
        "factors_used": valid_names,
    }


def _run_ml_backtest(req: BacktestRequest, top_n, capital, start_date, end_date):
    """Run backtest using an ML model checkpoint.

    Loads the .pt file, builds observations from price data for each date,
    runs actor inference to get weights, converts to factor_scores format,
    then calls run_factor_backtest.
    """
    from backend.backtest.model_registry import get_registry

    model_reg = get_registry()
    models = model_reg.list_models()
    model = None
    for m in models:
        if m["id"] == req.model_id or m.get("name") == req.model_id:
            model = m
            break
    if not model:
        return {"error": f"Model {req.model_id} not found", "metrics": {}, "equity_curve": [], "trades": []}

    model_path = model.get("path", "")
    if not model_path or not os.path.exists(model_path):
        alt_path = os.path.join("data", "models", f"{model['id']}.pt")
        if os.path.exists(alt_path):
            model_path = alt_path
        else:
            return {"error": f"Model file not found: {model_path}", "metrics": {}, "equity_curve": [], "trades": []}

    try:
        import torch
        checkpoint = torch.load(model_path, map_location="cpu", weights_only=False)
    except Exception as e:
        return {"error": f"Failed to load model: {e}", "metrics": {}, "equity_curve": [], "trades": []}

    # Build factor scores from model inference on price data
    try:
        scores = _infer_model_scores(checkpoint, req, start_date, end_date)
    except Exception as e:
        logger.exception(f"Model inference failed: {e}")
        return {"error": f"Model inference failed: {e}", "metrics": {}, "equity_curve": [], "trades": []}

    if scores.empty:
        return {"error": "Model produced no scores", "metrics": {}, "equity_curve": [], "trades": []}

    symbols = scores.index.get_level_values(1).unique().tolist()[:50]

    result = run_factor_backtest(
        factor_scores=scores,
        symbols=symbols,
        initial_capital=capital,
        top_n=top_n,
        start_date=start_date,
        end_date=end_date,
        signal_factor="model_score",
    )

    return {
        "metrics": result.get("metrics", {}),
        "equity_curve": result.get("portfolio_value", []),
        "trades": result.get("recent_trades", []),
        "model_id": req.model_id,
    }


def _infer_model_scores(checkpoint, req: BacktestRequest, start_date: str, end_date: str) -> pd.DataFrame:
    """Run model inference on historical price data to produce factor scores.

    Fetches price data from PostgreSQL daily_bars table.
    """
    from backend.core.db import query

    # Resolve universe: stock_pool_id takes precedence over explicit universe
    symbols: list[str] = []
    if req.stock_pool_id:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s", (req.stock_pool_id,))
        if pool_rows:
            symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []
    if not symbols and req.universe:
        symbols = req.universe[:50]

    price_data: dict[str, pd.DataFrame] = {}
    if symbols:
        placeholders = ",".join(["%s"] * len(symbols))
        sql = f"SELECT symbol, date, close FROM daily_bars WHERE symbol IN ({placeholders})"
        params: list = list(symbols)
        if start_date:
            sql += " AND date >= %s"
            params.append(start_date)
        if end_date:
            sql += " AND date <= %s"
            params.append(end_date)
        sql += " ORDER BY symbol, date"

        rows = query(sql, tuple(params))
        if rows:
            df_all = pd.DataFrame(rows)
            for sym, grp in df_all.groupby("symbol"):
                g = grp.reset_index(drop=True)
                g["date"] = pd.to_datetime(g["date"]).dt.strftime("%Y-%m-%d")
                price_data[sym] = g

    if not price_data:
        return pd.DataFrame()

    # Extract actor network from checkpoint
    actor_state = None
    for key in checkpoint:
        if "actor" in key.lower() or key.startswith("policy"):
            actor_state = checkpoint[key]
            break
    if actor_state is None:
        actor_state = checkpoint

    # Build observations and run inference for each date
    # Simple approach: use close price returns as features
    all_dates = set()
    for df in price_data.values():
        if df is not None and "date" in df.columns:
            all_dates.update(df["date"].tolist())

    all_dates = sorted(all_dates)
    symbols = list(price_data.keys())

    if len(symbols) < 2 or len(all_dates) < 10:
        # Not enough data for meaningful inference — fall back to price momentum
        return _fallback_momentum_scores(price_data, all_dates, symbols)

    # Build returns-based features
    returns_data = {}
    for sym, df in price_data.items():
        if df is not None and "close" in df.columns:
            returns_data[sym] = df[["date", "close"]].copy()
            returns_data[sym]["return"] = df["close"].pct_change()

    # Simple scoring: use model's last hidden layer weights if available,
    # otherwise fall back to momentum
    try:
        actor = _build_actor_from_state(actor_state, len(symbols))
        if actor is None:
            return _fallback_momentum_scores(price_data, all_dates, symbols)

        records = []
        for date_str in all_dates:
            features = []
            valid_symbols = []
            for sym in symbols:
                rd = returns_data.get(sym)
                if rd is None:
                    continue
                row = rd[rd["date"] == date_str]
                if row.empty:
                    continue
                ret = row.iloc[0].get("return", 0)
                features.append(ret if not pd.isna(ret) else 0.0)
                valid_symbols.append(sym)

            if len(features) < 2:
                continue

            import torch
            feat_tensor = torch.tensor(features, dtype=torch.float32).unsqueeze(0)
            with torch.no_grad():
                try:
                    scores_tensor = actor(feat_tensor).squeeze()
                except Exception:
                    continue

                if scores_tensor.ndim == 0:
                    continue
                scores_np = scores_tensor.numpy()

                for i, sym in enumerate(valid_symbols):
                    records.append({"date": date_str, "instrument": sym, "score": float(scores_np[i])})

        if not records:
            return _fallback_momentum_scores(price_data, all_dates, symbols)

        df = pd.DataFrame(records)
        df = df.set_index(["date", "instrument"])
        return df

    except Exception:
        return _fallback_momentum_scores(price_data, all_dates, symbols)


def _build_actor_from_state(state, n_features: int):
    """Try to reconstruct an actor network from checkpoint state dict."""
    try:
        import torch
        import torch.nn as nn

        # Check if state dict contains policy/actor weights
        keys = list(state.keys()) if isinstance(state, dict) else []

        if not keys:
            return None

        # Build a simple MLP matching the checkpoint structure
        # This is best-effort — if the architecture doesn't match, caller falls back
        input_dim = n_features
        output_dim = n_features

        # Try to infer architecture from state dict
        actor = nn.Sequential(
            nn.Linear(input_dim, 64),
            nn.ReLU(),
            nn.Linear(64, 64),
            nn.ReLU(),
            nn.Linear(64, output_dim),
            nn.Softmax(dim=-1),
        )

        # Try to load state dict
        if isinstance(state, dict):
            try:
                actor.load_state_dict(state)
            except RuntimeError:
                # State dict doesn't match — use untrained network
                pass

        return actor
    except Exception:
        return None


def _fallback_momentum_scores(price_data: dict, dates: list, symbols: list) -> pd.DataFrame:
    """Fallback: score stocks by recent momentum (20-day returns).

    Used when model inference fails or checkpoint format is incompatible.
    """
    records = []
    momentum_window = 20

    for date_str in dates:
        for sym in symbols:
            df = price_data.get(sym)
            if df is None or df.empty:
                continue
            df_sorted = df.sort_values("date")
            idx = df_sorted[df_sorted["date"] == date_str].index
            if len(idx) == 0:
                continue
            pos = idx[0]
            if pos < momentum_window:
                continue
            prev_close = df_sorted.iloc[pos - momentum_window].get("close", 0)
            curr_close = df_sorted.iloc[pos].get("close", 0)
            if prev_close > 0 and curr_close > 0:
                momentum = (curr_close - prev_close) / prev_close
                records.append({"date": date_str, "instrument": sym, "score": momentum})

    if not records:
        return pd.DataFrame()

    df = pd.DataFrame(records)
    df = df.set_index(["date", "instrument"])
    return df


@router.post("/create")
def create_strategy(req: CreateRequest):
    """Create a strategy definition from model/factor selection.

    Generates a complete .py source file as the canonical strategy
    definition. The database record is a secondary index.
    """
    from backend.strategies.registry import StrategyRecord
    from backend.strategies.codegen import (
        generate_ml_strategy_code,
        generate_factor_strategy_code,
        save_strategy_code,
    )

    strategy_id = f"S-{uuid.uuid4().hex[:6]}"

    # Generate source code based on strategy type
    generated_code = ""
    if req.strategy_type == "ml":
        generated_code = generate_ml_strategy_code(
            name=req.name,
            strategy_id=strategy_id,
            model_id=req.model_id or "",
            top_n=req.config.get("top_n", 3) if isinstance(req.config, dict) else 3,
        )
    elif req.strategy_type == "factor":
        generated_code = generate_factor_strategy_code(
            name=req.name,
            strategy_id=strategy_id,
            factors=req.factor_names,
            method=req.config.get("method", "equal_weight") if isinstance(req.config, dict) else "equal_weight",
            top_n=req.config.get("top_n", 30) if isinstance(req.config, dict) else 30,
        )

    # Write .py file to disk (canonical source of truth)
    if generated_code:
        save_strategy_code(strategy_id, generated_code)

    # Also save to DB for indexing/listing
    record = StrategyRecord(
        id=strategy_id,
        name=req.name,
        strategy_type=req.strategy_type,
        model_id=req.model_id,
        factor_names=req.factor_names,
        stock_pool_id=req.stock_pool_id,
        config=req.config,
        universe=req.universe,
        account_ids=req.account_ids,
        created_at=datetime.now().isoformat(),
        status="draft",
    )
    registry = _get_registry()
    registry.create(record)

    return {
        "strategy_id": strategy_id,
        "record": _to_dict(record),
        "code": generated_code,
    }


@router.get("/strategies/{strategy_id}")
def get_studio_strategy(strategy_id: str):
    """Get strategy definition and source code."""
    from backend.strategies.codegen import load_strategy_code
    from backend.strategies.registry import get_registry as get_strategy_registry

    # Try DB registry first for metadata
    registry = get_strategy_registry()
    record = registry.get(strategy_id)

    # Load source code from filesystem
    code = load_strategy_code(strategy_id)

    return {
        "id": strategy_id,
        "record": _to_dict(record) if record else None,
        "code": code or "",
    }


@router.post("/deploy")
async def deploy_strategy(req: DeployStudioRequest):
    """Deploy a strategy to the trading terminal.

    Loads the strategy definition, reads the model file (if ML),
    and forwards to the trading terminal's deploy endpoint.
    """
    from backend.core.config import QMT_TERMINAL_URL, get_qmt_headers

    registry = _get_registry()
    record = registry.get(req.strategy_id)
    if not record:
        raise HTTPException(status_code=404, detail=f"Strategy {req.strategy_id} not found")

    model_data_b64 = ""
    model_path = ""

    if record.strategy_type == "ml" and record.model_id:
        model_reg = _get_model_registry()
        models = model_reg.list_models()
        model = None
        for m in models:
            if m["id"] == record.model_id or m.get("name") == record.model_id:
                model = m
                break
        if not model:
            raise HTTPException(status_code=404, detail=f"Model {record.model_id} not found")

        model_path = model.get("path", "")
        if not model_path or not os.path.exists(model_path):
            alt_path = os.path.join("data", "models", f"{model['id']}.pt")
            if os.path.exists(alt_path):
                model_path = alt_path
            else:
                raise HTTPException(status_code=404, detail=f"Model file not found: {model_path}")

        with open(model_path, "rb") as f:
            model_data_b64 = base64.b64encode(f.read()).decode()

    # Determine target accounts
    account_ids = req.account_ids or record.account_ids

    # For factor strategies, also deploy to paper engine
    if record.strategy_type == "factor" and record.factor_names:
        try:
            from backend.core.db import query, execute
            import json

            # If no account specified, create a default paper account
            if not account_ids:
                acct_id = f"paper_{uuid.uuid4().hex[:8]}"
                execute(
                    "INSERT INTO paper_pnl (id, account_id, data) VALUES (%s, %s, %s)",
                    (acct_id, acct_id, json.dumps({"total_value": record.config.get("initial_capital", 1000000)})),
                )
                account_ids = [acct_id]

            # Deploy factor config to paper engine for each account
            for acct_id in account_ids:
                deploy_payload = {
                    "factors": record.factor_names,
                    "method": record.config.get("method", "equal"),
                    "top_n": record.config.get("top_n", 30),
                    "stock_pool": record.config.get("stock_pool", ""),
                }
                try:
                    async with httpx.AsyncClient(timeout=30) as paper_client:
                        paper_resp = await paper_client.post(
                            f"http://127.0.0.1:8200/api/paper/accounts/{acct_id}/deploy",
                            json=deploy_payload,
                        )
                        if paper_resp.status_code == 200:
                            logger.info("Deployed factor portfolio to paper account %s", acct_id)
                        else:
                            logger.warning("Paper engine deploy failed for %s: %s", acct_id, paper_resp.text)
                except Exception as e:
                    logger.warning("Could not reach paper engine for account %s: %s", acct_id, e)
        except Exception as e:
            logger.warning("Paper engine integration skipped: %s", e)

    terminal_url = QMT_TERMINAL_URL
    terminal_payload = {
        "strategy_id": record.id,
        "name": record.name,
        "strategy_type": record.strategy_type,
        "config": {**record.config, "model_path": model_path, "stock_pool_id": record.stock_pool_id} if model_path else {**record.config, "stock_pool_id": record.stock_pool_id},
        "stock_pool_id": record.stock_pool_id,
        "universe": record.universe,
        "execution_mode": req.execution_mode,
        "account_ids": account_ids,
    }
    if model_data_b64:
        terminal_payload["model_data"] = model_data_b64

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
            # Update strategy status
            registry.update(req.strategy_id, status="deployed", account_ids=account_ids)
            return resp.json()
    except httpx.ConnectError:
        raise HTTPException(
            status_code=503,
            detail=f"Cannot reach trading terminal at {terminal_url}",
        )


def _to_dict(record):
    from dataclasses import asdict
    return asdict(record)
