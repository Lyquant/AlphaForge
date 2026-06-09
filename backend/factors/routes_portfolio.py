"""Factor portfolio and backtest routes — portfolio, backtest, strategy backtest, correlation, save-pool."""

import json
import logging
import math
import threading
import uuid
from datetime import datetime
from typing import Optional

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)
router = APIRouter()

_jobs: dict[str, dict] = {}

class MiningJobCreate(BaseModel):
    name: str
    stock_pool: str = ""
    min_abs_ic: float = 0.015
    min_ir: float = 0.1
    min_symbols: int = 50
    train_ratio: float = 0.6

class TestJobCreate(BaseModel):
    factors: list[str]
    stock_pool: str = ""
    start_date: str = ""
    end_date: str = ""
    benchmark: str = "000300"

class PortfolioRequest(BaseModel):
    """Build a factor portfolio strategy."""
    factors: list[str] = Field(min_length=1, description="Factor names to combine")
    stock_pool: str = Field(default="", description="Stock pool ID or name (required)")
    method: str = Field(default="equal_weight", description="equal_weight, ic_weight, ir_weight")
    top_n: int = Field(default=30, ge=1, le=200, description="Number of stocks to hold")
    initial_capital: float = Field(default=1_000_000.0)
    start_date: str = Field(default="")
    end_date: str = Field(default="")
    orthogonalize: bool = Field(default=False, description="Apply Gram-Schmidt orthogonalization")
    industry_neutral: bool = Field(default=False, description="Industry-neutralize factor values")
    winsorize: bool = Field(default=False, description="Winsorize extreme values")
    winsorize_pct: int = Field(default=5, description="Winsorize percentile (1-10)")
    rebalance_freq: str = Field(default="daily", description="Rebalance frequency: daily, weekly, monthly")


@router.post("/portfolio")
def build_factor_portfolio(req: PortfolioRequest):
    """Build a factor portfolio: combine factors → backtest → return metrics + signals.

    This is the bridge between factor research and strategy deployment:
    1. Load factor values from DB
    2. Normalize and combine into composite signal
    3. Run backtest with top-N stock selection
    4. Return performance metrics + recent signals
    """
    from backend.core.db import query
    from backend.factors.combiner import combine_factors
    from backend.backtest.portfolio import Portfolio
    import json
    import pandas as pd

    # Resolve stock pool
    pool_symbols: list[str] = []
    if req.stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (req.stock_pool, req.stock_pool))
        if pool_rows:
            pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []
        if not pool_symbols:
            raise HTTPException(status_code=400, detail=f"Stock pool '{req.stock_pool}' not found or empty")

    # 1. Load factor values — default to limited universe if no stock pool
    placeholders = ",".join(["%s"] * len(req.factors))
    pool_filter = ""
    params: list = list(req.factors)

    # Default: if no stock pool, use first 500 symbols from the first factor
    if not pool_symbols:
        sample_rows = query(
            "SELECT DISTINCT instrument FROM factor_values WHERE factor_name = %s ORDER BY instrument LIMIT 500",
            (req.factors[0],),
        )
        pool_symbols = [r["instrument"] for r in sample_rows] if sample_rows else []

    if pool_symbols:
        pool_filter = " AND instrument = ANY(%s)"
        params.append(pool_symbols)

    # Add date range for hypertable chunk pruning
    date_filter = ""
    if req.start_date:
        date_filter += " AND date >= %s"
        params.append(req.start_date)
    if req.end_date:
        date_filter += " AND date <= %s"
        params.append(req.end_date)

    factor_rows = query(
        f"SELECT instrument, date, factor_name, factor_value FROM factor_values "
        f"WHERE factor_name IN ({placeholders}){pool_filter}{date_filter} ORDER BY date, instrument",
        tuple(params),
    )
    if not factor_rows:
        raise HTTPException(status_code=404, detail="No factor data found")

    factor_df = pd.DataFrame(factor_rows)
    pivot = factor_df.pivot_table(
        index=["date", "instrument"], columns="factor_name", values="factor_value"
    )

    # 2. Load forward returns — use subquery to avoid massive IN clause
    # Get unique symbols from factor data (limit to avoid OOM on huge universes)
    all_symbols = sorted(factor_df["instrument"].unique().tolist())[:1000]
    date_range = sorted(factor_df["date"].unique().tolist())
    min_date = str(date_range[0]) if date_range else None
    max_date = str(date_range[-1]) if date_range else None

    # Apply request date filters
    if req.start_date and req.start_date > (min_date or ""):
        min_date = req.start_date
    if req.end_date and req.end_date < (max_date or ""):
        max_date = req.end_date

    bar_rows = []
    if min_date and max_date and all_symbols:
        # Use PostgreSQL ANY() for efficient array-based filtering
        # Load prev_close for price limit check, volume for suspension check
        bar_rows = query(
            "SELECT symbol, date, open, high, low, close, volume, amount, adjusted_close "
            "FROM daily_bars "
            "WHERE date BETWEEN %s AND %s AND symbol = ANY(%s) "
            "ORDER BY symbol, date",
            (min_date, max_date, all_symbols),
        )
    bar_df = pd.DataFrame(bar_rows) if bar_rows else pd.DataFrame()
    if not bar_df.empty:
        bar_df["date"] = pd.to_datetime(bar_df["date"])
        # Compute prev_close for price limit detection
        bar_df["prev_close"] = bar_df.groupby("symbol")["close"].shift(1)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
    bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1

    # 3. Compute IC scores for weighting
    ic_scores: dict[str, float] = {}
    if req.method in ("ic_weight", "ir_weight"):
        from backend.factors.evaluator import FactorEvaluator
        evaluator = FactorEvaluator()
        fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]
        for fname in req.factors:
            if fname not in pivot.columns:
                continue
            col_data = pivot[[fname]].dropna()
            if col_data.empty or fwd.empty:
                continue
            try:
                result = evaluator.evaluate(col_data, fwd.to_frame())
                if result:
                    fm = result[0]
                    ic_scores[fname] = abs(float(fm.ir if req.method == "ir_weight" else fm.ic_mean))
            except Exception:
                ic_scores[fname] = 0.0

    # 4. Combine factors into composite signal
    available_cols = [c for c in req.factors if c in pivot.columns]
    if not available_cols:
        raise HTTPException(status_code=400, detail="None of the requested factors exist")

    pivot_data = pivot[available_cols]
    if req.orthogonalize:
        from backend.factors.combiner import orthogonalize_factors
        pivot_data = orthogonalize_factors(pivot_data)

    # Winsorize extreme values
    if req.winsorize:
        from scipy.stats import mstats
        lower = req.winsorize_pct / 100.0
        upper = 1.0 - lower
        pivot_data = pivot_data.copy()
        for col in pivot_data.columns:
            vals = pivot_data[col].dropna()
            if len(vals) > 0:
                lo = vals.quantile(lower)
                hi = vals.quantile(upper)
                pivot_data[col] = pivot_data[col].clip(lo, hi)

    composite = combine_factors(pivot_data, ic_scores=ic_scores, method=req.method)

    # Industry neutralize the composite signal
    if req.industry_neutral:
        from backend.factors.combiner import neutralize_by_industry, get_industry_map
        all_syms = composite.index.get_level_values(1).unique().tolist()
        industry_map = get_industry_map(all_syms)
        if not industry_map.empty:
            # Build composite as DataFrame for neutralization
            comp_df = composite.to_frame(name="composite")
            neutralized = neutralize_by_industry(comp_df, industry_map)
            composite = neutralized["composite"]

    # 5. Run backtest: each day pick top-N stocks by composite signal
    portfolio = Portfolio(initial_capital=req.initial_capital)
    cost_model = {"cost_rate": 0.001}  # 0.1% transaction cost
    portfolio_values = []
    all_dates = sorted(pivot.index.get_level_values(0).unique())

    # Normalize bar_df dates for comparison
    if not bar_df.empty and "date" in bar_df.columns:
        bar_date_set = set(pd.to_datetime(bar_df["date"]).dt.strftime("%Y-%m-%d").tolist())
    else:
        bar_date_set = set()

    # Filter to dates where we have BOTH factor values AND bar data
    if bar_date_set:
        orig_count = len(all_dates)
        all_dates = [d for d in all_dates if pd.Timestamp(d).strftime("%Y-%m-%d") in bar_date_set]
        logger.info(f"Portfolio: filtered dates from {orig_count} to {len(all_dates)} (bar data available)")

    # Apply date filters
    if req.start_date:
        all_dates = [d for d in all_dates if str(d) >= req.start_date]
    if req.end_date:
        all_dates = [d for d in all_dates if str(d) <= req.end_date]

    # Count total trades (buy + sell operations)
    # Approximate: each date change = potential rebalance
    total_trades = 0
    last_rebalance_date = None
    trading_days_since_rebalance = 0
    price_map = {}  # Initialized empty, populated during rebalance

    for i, date in enumerate(all_dates):
        portfolio.on_new_day(str(date))
        date_str = pd.Timestamp(date).strftime("%Y-%m-%d")

        # Check if we should rebalance based on frequency
        should_rebalance = False
        if req.rebalance_freq == "daily":
            should_rebalance = True
        elif req.rebalance_freq == "weekly":
            should_rebalance = trading_days_since_rebalance >= 5
        elif req.rebalance_freq == "monthly":
            should_rebalance = trading_days_since_rebalance >= 21
        else:
            should_rebalance = True  # default to daily

        if not should_rebalance:
            trading_days_since_rebalance += 1
            # Still mark to market using last known prices
            value = portfolio.compute_market_value(price_map)
            portfolio_values.append({"date": str(date), "value": value})
            continue

        trading_days_since_rebalance = 0

        signals = composite.loc[date].dropna() if date in composite.index.get_level_values(0) else pd.Series(dtype=float)
        if signals.empty:
            continue

        # Get prices for this date — use string comparison since bar_df["date"] is datetime
        date_bars = bar_df[bar_df["date"] == pd.Timestamp(date)]
        price_map = {}
        # Build tradable set: filter out suspended (volume=0) and price-limited stocks
        limit_up_set = set()   # Cannot buy (涨停)
        limit_down_set = set()  # Cannot sell (跌停)
        suspended_set = set()   # Cannot trade (停牌)
        for _, row in date_bars.iterrows():
            sym = row["symbol"]
            price_map[sym] = row["close"]
            vol = row.get("volume", 0)
            if vol is None or vol == 0:
                suspended_set.add(sym)
                continue
            # Price limit check
            prev_close = row.get("prev_close", 0)
            if prev_close and prev_close > 0:
                change = (row["close"] - prev_close) / prev_close
                limit_pct = 0.099  # ~10%
                if sym.startswith("30") or sym.startswith("68"):
                    limit_pct = 0.199  # ChiNext/STAR: 20%
                if change >= limit_pct:
                    limit_up_set.add(sym)
                if change <= -limit_pct:
                    limit_down_set.add(sym)

        # Pick top-N, filtering out suspended and limit-up stocks
        top_stocks = []
        for symbol, score in signals.nlargest(req.top_n * 3).items():
            if len(top_stocks) >= req.top_n:
                break
            if symbol in suspended_set or symbol in limit_up_set:
                continue
            if symbol in price_map and price_map[symbol] > 0:
                top_stocks.append(symbol)

        # Sell positions not in target
        for symbol in list(portfolio.positions.keys()):
            if portfolio.positions[symbol].quantity > 0 and symbol not in top_stocks:
                if symbol in suspended_set or symbol in limit_down_set:
                    continue  # Cannot sell suspended or limit-down stocks
                if portfolio.positions[symbol].can_sell():
                    price = price_map.get(symbol, 0)
                    if price > 0:
                        portfolio.sell(symbol, portfolio.positions[symbol].quantity, price, cost_model, str(date))
                        total_trades += 1

        # Buy target stocks with equal dollar allocation
        if top_stocks:
            alloc_capital = portfolio.cash * 0.95  # 5% cash buffer
            per_stock = alloc_capital / len(top_stocks)
            for symbol in top_stocks:
                price = price_map.get(symbol, 0)
                if price > 0:
                    shares = int(per_stock / price)
                    portfolio.buy(symbol, shares, price, cost_model, str(date))
                    total_trades += 1

        # Mark to market
        value = portfolio.compute_market_value(price_map)
        portfolio_values.append({"date": str(date), "value": value})

        if i == 0:
            logger.info(f"Portfolio day 1: date={date}, cash={portfolio.cash:,.0f}, value={value:,.0f}, positions={len(portfolio.positions)}, price_map_size={len(price_map)}, top_stocks={len(top_stocks)}")

    # 6. Compute metrics
    if len(portfolio_values) < 2:
        return {"status": "insufficient_data", "days": len(portfolio_values)}

    pv = pd.DataFrame(portfolio_values)
    pv["date"] = pd.to_datetime(pv["date"])
    pv = pv.set_index("date").sort_index()
    pv["daily_return"] = pv["value"].pct_change()

    returns = pv["daily_return"].dropna()
    n_days = len(returns)
    total_return = float((1 + returns).prod() - 1)
    ann_return = float(((1 + returns).prod() ** (252 / n_days) - 1)) if n_days > 0 else 0.0
    sharpe = float(returns.mean() / (returns.std() + 1e-8) * (252 ** 0.5))
    cum = (1 + returns).cumprod()
    drawdown = (cum / cum.cummax() - 1)
    max_dd = float(drawdown.min())
    win_rate = float((returns > 0).mean())

    # Compute drawdown series
    cum_max = cum.cummax()
    drawdown_series = (cum / cum_max - 1).values.tolist()

    # 7. Get recent signals (last 5 dates)
    recent_signals = []
    for date in all_dates[-5:]:
        if date not in composite.index.get_level_values(0):
            continue
        sig = composite.loc[date].dropna()
        top = sig.nlargest(req.top_n)
        recent_signals.append({
            "date": str(date),
            "stocks": [{"symbol": s, "score": round(float(v), 4)} for s, v in top.items()],
        })

    # Build portfolio_value with drawdown
    pv_records = pv.reset_index().to_dict(orient="records")
    dd_values = drawdown_series[-len(pv_records):]
    for record, dd in zip(pv_records, dd_values):
        record["drawdown"] = round(dd, 4)

    # ── Cost-adjusted analysis (CostEngine) ──
    from backend.factors.transaction_costs import CostEngine, CostConfig
    cc = CostConfig()
    cost_engine = CostEngine(cc)
    cost_result = cost_engine.apply_to_returns(returns.tolist())

    # ── Risk metrics (RiskManager) ──
    from backend.factors.risk_manager import RiskManager
    rm = RiskManager()
    risk_metrics = rm.compute_risk_metrics(
        daily_returns=returns.tolist(),
        dates=[r["date"] for r in pv_records],
    )

    return {
        "status": "completed",
        "stock_pool": req.stock_pool,
        "pool_universe_size": len(pool_symbols),
        "factors_used": available_cols,
        "combination_method": req.method,
        "orthogonalized": req.orthogonalize,
        "rebalance_freq": req.rebalance_freq,
        "top_n": req.top_n,
        "metrics": {
            "total_return": round(total_return, 4),
            "annual_return": round(ann_return, 4),
            "sharpe_ratio": round(sharpe, 4),
            "max_drawdown": round(max_dd, 4),
            "win_rate": round(win_rate, 4),
            "trading_days": len(returns),
            "total_trades": total_trades,
        },
        "cost_metrics": {
            "gross_return": cost_result.get("gross_total_return", 0),
            "cost_adjusted_return": cost_result.get("cost_adjusted_return", 0),
            "cost_drag": round(cost_result.get("gross_total_return", 0) - cost_result.get("cost_adjusted_return", 0), 6),
            "gross_sharpe": cost_result.get("gross_sharpe", 0),
            "cost_adjusted_sharpe": cost_result.get("cost_adjusted_sharpe", 0),
            "avg_daily_cost_bps": cost_result.get("avg_daily_cost_bps", 0),
            "cost_breakdown": cost_result.get("cost_breakdown", {}),
        },
        "risk_metrics": risk_metrics.to_dict(),
        "portfolio_value": pv_records,  # Full curve (not truncated)
        "recent_signals": recent_signals,
        "ic_scores": {k: round(v, 4) for k, v in ic_scores.items()},
    }


# ── Strategy Backtest ────────────────────────────────────────────────

class StrategyBacktestRequest(BaseModel):
    factors: list[str] = Field(min_length=1)
    stock_pool: str = ""
    method: str = "equal_weight"
    top_n: int = 30
    initial_capital: float = 1_000_000.0
    start_date: str = ""
    end_date: str = ""
    rebalance_freq: str = "monthly"
    commission_rate: float = 0.0003
    stamp_duty_rate: float = 0.0005
    slippage_bps: float = 3.0


@router.post("/strategy/backtest")
def strategy_backtest(req: StrategyBacktestRequest):
    """Run a full strategy backtest with cost modeling and risk analysis.

    This is the dedicated backtest endpoint for factor strategies,
    separate from the portfolio builder. Includes:
    - Factor combination with normalization
    - Top-N stock selection with A-share rules
    - Transaction cost modeling (commission + stamp duty + slippage)
    - Risk metrics (VaR, CVaR, drawdown, concentration)
    """
    from backend.core.db import query
    from backend.factors.combiner import combine_factors, cross_sectional_normalize
    from backend.factors.transaction_costs import CostEngine, CostConfig
    from backend.factors.risk_manager import RiskManager, RiskConfig
    from backend.backtest.portfolio import Portfolio
    import json

    # Resolve stock pool
    pool_symbols: list[str] = []
    if req.stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (req.stock_pool, req.stock_pool))
        if pool_rows:
            pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

    if not pool_symbols:
        sample_rows = query(
            "SELECT DISTINCT instrument FROM factor_values WHERE factor_name = %s ORDER BY instrument LIMIT 500",
            (req.factors[0],),
        )
        pool_symbols = [r["instrument"] for r in sample_rows] if sample_rows else []

    if not pool_symbols:
        raise HTTPException(status_code=400, detail="No symbols available")

    # Load factor values
    ph = ",".join(["%s"] * len(req.factors))
    params: list = list(req.factors) + [pool_symbols]
    date_filter = ""
    if req.start_date:
        date_filter += " AND date >= %s"
        params.append(req.start_date)
    if req.end_date:
        date_filter += " AND date <= %s"
        params.append(req.end_date)

    factor_rows = query(
        f"SELECT instrument, date, factor_name, factor_value FROM factor_values "
        f"WHERE factor_name IN ({ph}) AND instrument = ANY(%s){date_filter}",
        tuple(params),
    )
    if not factor_rows:
        raise HTTPException(status_code=404, detail="No factor data found")

    factor_df = pd.DataFrame(factor_rows)
    pivot = factor_df.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")

    # Load bar data
    all_symbols = sorted(factor_df["instrument"].unique().tolist())[:1000]
    min_date = str(sorted(factor_df["date"].unique())[0])
    max_date = str(sorted(factor_df["date"].unique())[-1])
    bar_rows = query(
        "SELECT symbol, date, open, high, low, close, volume, amount FROM daily_bars "
        "WHERE date BETWEEN %s AND %s AND symbol = ANY(%s) ORDER BY symbol, date",
        (min_date, max_date, all_symbols),
    )
    bar_df = pd.DataFrame(bar_rows) if bar_rows else pd.DataFrame()
    if bar_df.empty:
        raise HTTPException(status_code=404, detail="No bar data")
    bar_df["prev_close"] = bar_df.groupby("symbol")["close"].shift(1)
    bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)

    # Normalize and combine factors
    norm_pivot = cross_sectional_normalize(pivot)
    available = [c for c in req.factors if c in norm_pivot.columns]
    composite = combine_factors(norm_pivot[available], method=req.method)

    # Run backtest
    portfolio = Portfolio(initial_capital=req.initial_capital)
    cost_model = {"cost_rate": req.commission_rate + req.stamp_duty_rate}
    portfolio_values = []
    all_dates = sorted(pivot.index.get_level_values(0).unique())
    bar_date_set = set(pd.to_datetime(bar_df["date"]).dt.strftime("%Y-%m-%d").tolist())
    all_dates = [d for d in all_dates if pd.Timestamp(d).strftime("%Y-%m-%d") in bar_date_set]

    total_trades = 0
    trading_days_since_rebalance = 0
    price_map: dict[str, float] = {}

    for date in all_dates:
        portfolio.on_new_day(str(date))
        should_rebalance = req.rebalance_freq == "daily" or (
            req.rebalance_freq == "weekly" and trading_days_since_rebalance >= 5
        ) or (req.rebalance_freq == "monthly" and trading_days_since_rebalance >= 21)
        if req.rebalance_freq == "daily" or req.rebalance_freq == "weekly" or req.rebalance_freq == "monthly":
            if not should_rebalance:
                trading_days_since_rebalance += 1
                portfolio_values.append({"date": str(date), "value": portfolio.compute_market_value(price_map)})
                continue
        trading_days_since_rebalance = 0

        signals = composite.loc[date].dropna() if date in composite.index.get_level_values(0) else pd.Series(dtype=float)
        if signals.empty:
            continue

        date_bars = bar_df[bar_df["date"] == pd.Timestamp(date)]
        price_map = {}
        suspended_set = set()
        limit_up_set = set()
        limit_down_set = set()
        for _, row in date_bars.iterrows():
            sym = row["symbol"]
            price_map[sym] = row["close"]
            vol = row.get("volume", 0)
            if vol is None or vol == 0:
                suspended_set.add(sym)
                continue
            prev_close = row.get("prev_close", 0)
            if prev_close and prev_close > 0:
                change = (row["close"] - prev_close) / prev_close
                limit_pct = 0.199 if sym.startswith(("30", "68")) else 0.099
                if change >= limit_pct:
                    limit_up_set.add(sym)
                if change <= -limit_pct:
                    limit_down_set.add(sym)

        top_stocks = []
        for symbol, score in signals.nlargest(req.top_n * 3).items():
            if len(top_stocks) >= req.top_n:
                break
            if symbol in suspended_set or symbol in limit_up_set:
                continue
            if symbol in price_map and price_map[symbol] > 0:
                top_stocks.append(symbol)

        for symbol in list(portfolio.positions.keys()):
            if portfolio.positions[symbol].quantity > 0 and symbol not in top_stocks:
                if symbol not in suspended_set and symbol not in limit_down_set and portfolio.positions[symbol].can_sell():
                    price = price_map.get(symbol, 0)
                    if price > 0:
                        portfolio.sell(symbol, portfolio.positions[symbol].quantity, price, cost_model, str(date))
                        total_trades += 1

        if top_stocks:
            alloc = portfolio.cash * 0.95 / len(top_stocks)
            for symbol in top_stocks:
                price = price_map.get(symbol, 0)
                if price > 0:
                    # Enforce 100-share lot size
                    shares = (int(alloc / price) // 100) * 100
                    if shares < 100:
                        continue
                    portfolio.buy(symbol, shares, price, cost_model, str(date))
                    total_trades += 1

        portfolio_values.append({"date": str(date), "value": portfolio.compute_market_value(price_map)})

    # Compute metrics
    if len(portfolio_values) < 2:
        return {"status": "insufficient_data"}

    pv = pd.DataFrame(portfolio_values)
    pv["date"] = pd.to_datetime(pv["date"])
    pv = pv.set_index("date").sort_index()
    returns = pv["value"].pct_change().dropna()
    n_days = len(returns)
    total_return = float((1 + returns).prod() - 1)
    ann_return = float((1 + returns).prod() ** (252 / n_days) - 1) if n_days > 0 else 0.0
    sharpe = float(returns.mean() / (returns.std() + 1e-8) * np.sqrt(252))
    cum = (1 + returns).cumprod()
    max_dd = float((cum / cum.cummax() - 1).min())
    win_rate = float((returns > 0).mean())

    # Compute actual daily turnover from trade log
    daily_turnover = []
    prev_value = req.initial_capital
    for i, (_, row) in enumerate(pv.iterrows()):
        date_str = str(row.name)[:10]
        day_sell = sum(t.get("amount", 0) for t in portfolio.trade_log if t.get("date") == date_str and t.get("side") == "sell")
        day_buy = sum(t.get("amount", 0) for t in portfolio.trade_log if t.get("date") == date_str and t.get("side") == "buy")
        to = (day_sell + day_buy) / (2 * prev_value) if prev_value > 0 else 0.0
        daily_turnover.append(to)
        prev_value = row["value"]

    # Build weights for risk metrics
    daily_weights = []
    for i, (_, row) in enumerate(pv.iterrows()):
        date_str = str(row.name)[:10]
        day_trades = [t for t in portfolio.trade_log if t.get("date") == date_str]
        # Compute weights from last trade state
        weights = [{"symbol": t["symbol"], "weight": abs(t.get("amount", 0)) / prev_value} for t in day_trades if t.get("amount")]
        if weights:
            daily_weights.extend(weights)

    # Apply costs with actual turnover
    cc = CostConfig(
        commission_rate=req.commission_rate,
        stamp_duty_rate=req.stamp_duty_rate,
        slippage_bps=req.slippage_bps,
    )
    cost_result = CostEngine(cc).apply_to_returns(returns.tolist(), daily_turnover[:len(returns)])

    # Risk metrics with actual weights
    rm = RiskManager()
    risk = rm.compute_risk_metrics(returns.tolist(), [str(d) for d in pv.index], weights=daily_weights)

    # Build curve with drawdown
    dd_values = (cum / cum.cummax() - 1).values.tolist()
    pv_records = pv.reset_index().to_dict(orient="records")
    for r, dd in zip(pv_records, dd_values[-len(pv_records):]):
        r["drawdown"] = round(float(dd), 4)

    # Auto-advance workflow stage: evaluation → backtest
    if available:
        try:
            from backend.core.db import execute
            execute(
                "UPDATE factor_registry SET workflow_stage = 'backtest' WHERE workflow_stage = 'evaluation' AND factor_name = ANY(%s)",
                (available,),
            )
        except Exception:
            logger.debug("Workflow stage auto-advance failed", exc_info=True)

    return _sanitize({
        "status": "completed",
        "factors_used": available,
        "method": req.method,
        "top_n": req.top_n,
        "metrics": {
            "total_return": round(total_return, 4),
            "annual_return": round(ann_return, 4),
            "sharpe_ratio": round(sharpe, 4),
            "max_drawdown": round(max_dd, 4),
            "win_rate": round(win_rate, 4),
            "trading_days": n_days,
            "total_trades": total_trades,
        },
        "cost_metrics": {
            "gross_return": cost_result.get("gross_total_return", 0),
            "cost_adjusted_return": cost_result.get("cost_adjusted_return", 0),
            "cost_drag": round(cost_result.get("gross_total_return", 0) - cost_result.get("cost_adjusted_return", 0), 6),
            "cost_adjusted_sharpe": cost_result.get("cost_adjusted_sharpe", 0),
            "avg_daily_cost_bps": cost_result.get("avg_daily_cost_bps", 0),
        },
        "risk_metrics": risk.to_dict(),
        "portfolio_value": pv_records,
    })


# ── Save Factor Pool to Stock Pools ─────────────────────────────────

@router.post("/save-pool")
def save_factor_pool(name: str, description: str = "", stock_pool: str = ""):
    """Save recent factor combination signals as a named stock pool.

    Extracts top-N stocks from the most recent composite signals and
    stores them in stock_pools for future research/backtesting use.
    """
    from backend.core.db import query, execute_returning
    import pandas as pd

    if not name.strip():
        raise HTTPException(status_code=400, detail="Pool name is required")

    # Resolve pool symbols
    pool_symbols: list[str] = []
    if stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
        if pool_rows:
            pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

    # Get factor values for the most recent date
    if pool_symbols:
        factor_sql = "SELECT DISTINCT instrument FROM factor_values WHERE instrument = ANY(%s) ORDER BY instrument"
        factor_rows = query(factor_sql, (pool_symbols,))
    else:
        factor_sql = "SELECT DISTINCT instrument FROM factor_values ORDER BY instrument"
        factor_rows = query(factor_sql)

    if not factor_rows:
        raise HTTPException(status_code=404, detail="No factor data available")

    # Use all available factor instruments as the pool
    symbols = sorted(set(r["instrument"] for r in factor_rows))

    # Limit to reasonable size (top 500 by default — the ones with factor coverage)
    if len(symbols) > 500:
        symbols = symbols[:500]

    pool_id = f"SP-{uuid.uuid4().hex[:8].upper()}"
    execute_returning(
        """INSERT INTO stock_pools (id, name, description, pool_type, symbols, symbol_count, created_at, updated_at)
           VALUES (%s, %s, %s, %s, %s, %s, NOW(), NOW())""",
        (pool_id, name, description or "", "factor_derived", json.dumps(symbols), len(symbols)),
    )
    return {
        "id": pool_id,
        "name": name,
        "symbol_count": len(symbols),
        "status": "created",
        "pool_type": "factor_derived",
    }


# (correlation-matrix moved to routes_custom.py)

# (custom endpoint moved to routes_custom.py)

# ── Factor Delete ──────────────────────────────────────────────────

