"""Factor Portfolio Orchestrator — end-to-end portfolio pipeline.

Connects existing modules (combiner, cost_engine, risk_manager, evaluator)
into a single callable pipeline for portfolio construction.

Usage:
    from backend.factors.orchestrator import FactorPortfolioOrchestrator
    orch = FactorPortfolioOrchestrator()
    result = orch.run_portfolio(config)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


# ── Configuration ──────────────────────────────────────────────────────

@dataclass
class PortfolioConfig:
    """Configuration for portfolio construction."""
    factors: list[str]
    stock_pool: str = ""
    method: str = "equal_weight"          # equal_weight, ic_weight, ir_weight
    top_n: int = 30
    initial_capital: float = 1_000_000.0
    start_date: str = ""
    end_date: str = ""
    orthogonalize: bool = False
    industry_neutral: bool = False
    market_cap_neutral: bool = False
    winsorize: bool = False
    winsorize_pct: float = 5.0
    rebalance_freq: str = "monthly"       # daily, weekly, monthly

    # Cost config (A-share defaults)
    commission_rate: float = 0.0003       # 万三
    stamp_duty_rate: float = 0.0005       # 印花税 sell-side
    slippage_bps: float = 3.0             # 滑点
    market_impact_coeff: float = 0.1      # 冲击系数

    # Risk config
    max_drawdown_pct: float = 0.15        # 回撤止损
    max_single_weight: float = 0.10       # 单票上限
    var_confidence: float = 0.95          # VaR 置信度


@dataclass
class PortfolioResult:
    """Result from portfolio construction."""
    status: str = "completed"
    factors_used: list[str] = field(default_factory=list)
    combination_method: str = "equal_weight"
    orthogonalized: bool = False
    rebalance_freq: str = "monthly"
    top_n: int = 30
    stock_pool: str = ""
    pool_universe_size: int = 0

    # Portfolio curve
    portfolio_value: list[dict] = field(default_factory=list)  # [{date, value, drawdown}]
    daily_returns: list[float] = field(default_factory=list)

    # Metrics
    total_return: float = 0.0
    annual_return: float = 0.0
    sharpe_ratio: float = 0.0
    max_drawdown: float = 0.0
    win_rate: float = 0.0
    total_trades: int = 0
    trading_days: int = 0

    # Cost-adjusted metrics
    cost_adjusted_return: float = 0.0
    cost_adjusted_sharpe: float = 0.0
    cost_drag: float = 0.0
    cost_breakdown: dict = field(default_factory=dict)

    # Risk metrics
    risk_metrics: dict = field(default_factory=dict)
    stop_loss_triggered: bool = False
    stop_loss_info: dict = field(default_factory=dict)

    # Signals
    recent_signals: list[dict] = field(default_factory=list)
    ic_scores: dict[str, float] = field(default_factory=dict)


# ── Orchestrator ───────────────────────────────────────────────────────

class FactorPortfolioOrchestrator:
    """End-to-end factor portfolio pipeline.

    1. Load factor values → normalize → optional neutralization/orthogonalization
    2. Combine factors → composite signal
    3. Top-N stock selection → portfolio backtest with A-share rules
    4. Apply transaction costs (CostEngine)
    5. Compute risk metrics (RiskManager)
    6. Return full result
    """

    def run_portfolio(
        self,
        config: PortfolioConfig,
        pivot: pd.DataFrame,
        bar_df: pd.DataFrame,
        pool_symbols: list[str],
    ) -> PortfolioResult:
        """Run the full portfolio pipeline.

        Args:
            config: Portfolio configuration.
            pivot: MultiIndex DataFrame (date, instrument) × factor_columns.
            bar_df: DataFrame with OHLCV data including 'date', 'symbol', 'close', etc.
            pool_symbols: List of symbols in the stock pool.

        Returns:
            PortfolioResult with metrics, curve, and risk analysis.
        """
        result = PortfolioResult(
            factors_used=list(pivot.columns),
            combination_method=config.method,
            orthogonalized=config.orthogonalize,
            rebalance_freq=config.rebalance_freq,
            top_n=config.top_n,
            stock_pool=config.stock_pool,
            pool_universe_size=len(pool_symbols),
        )

        # ── Step 1: Pre-processing ──
        pivot_data = self._preprocess(pivot, config)

        # ── Step 2: Factor combination ──
        ic_scores = self._compute_ic_scores(pivot_data, bar_df, config)
        composite = self._combine(pivot_data, ic_scores, config)

        # Apply neutralization to composite
        if config.industry_neutral or config.market_cap_neutral:
            composite = self._neutralize_composite(composite, bar_df, config)

        result.ic_scores = {k: round(v, 4) for k, v in ic_scores.items()}

        # ── Step 3: Portfolio backtest ──
        portfolio_values, total_trades, daily_turnover, daily_weights = self._run_backtest(
            composite, bar_df, config,
        )

        if len(portfolio_values) < 2:
            result.status = "insufficient_data"
            result.portfolio_value = portfolio_values
            return result

        result.portfolio_value = portfolio_values
        result.total_trades = total_trades

        # ── Step 4: Compute raw metrics ──
        pv = pd.DataFrame(portfolio_values)
        pv["date"] = pd.to_datetime(pv["date"])
        pv = pv.set_index("date").sort_index()
        pv["daily_return"] = pv["value"].pct_change()
        returns = pv["daily_return"].dropna()

        n_days = len(returns)
        result.trading_days = n_days
        result.total_return = float((1 + returns).prod() - 1)
        result.annual_return = float((1 + returns).prod() ** (252 / n_days) - 1) if n_days > 0 else 0.0
        result.sharpe_ratio = float(returns.mean() / (returns.std() + 1e-8) * np.sqrt(252))
        result.win_rate = float((returns > 0).mean())
        result.daily_returns = returns.tolist()

        # Drawdown series
        cum = (1 + returns).cumprod()
        cum_max = cum.cummax()
        drawdown = cum / cum_max - 1
        result.max_drawdown = float(drawdown.min())

        # Build drawdown series for portfolio_value
        dd_values = drawdown.values.tolist()
        pv_records = pv.reset_index().to_dict(orient="records")
        for record, dd in zip(pv_records, dd_values[-len(pv_records):]):
            record["drawdown"] = round(float(dd), 4)
        result.portfolio_value = pv_records

        # ── Step 5: Apply transaction costs (using actual turnover) ──
        self._apply_costs(result, returns, pv_records, daily_turnover, config)

        # ── Step 6: Risk analysis (using actual weights) ──
        self._compute_risk(result, returns, pv_records, daily_weights, config)

        # ── Step 7: Recent signals ──
        all_dates = sorted(pivot.index.get_level_values(0).unique())
        result.recent_signals = self._recent_signals(composite, all_dates, config.top_n)

        return result

    def _preprocess(
        self,
        pivot: pd.DataFrame,
        config: PortfolioConfig,
    ) -> pd.DataFrame:
        """Normalize, winsorize, and optionally orthogonalize factor data."""
        from backend.factors.combiner import cross_sectional_normalize, orthogonalize_factors

        pivot_data = pivot.copy()

        # Winsorize extreme values
        if config.winsorize:
            lower = config.winsorize_pct / 100.0
            upper = 1.0 - lower
            for col in pivot_data.columns:
                vals = pivot_data[col].dropna()
                if len(vals) > 0:
                    lo = vals.quantile(lower)
                    hi = vals.quantile(upper)
                    pivot_data[col] = pivot_data[col].clip(lo, hi)

        # Orthogonalize factors
        if config.orthogonalize:
            pivot_data = orthogonalize_factors(pivot_data)

        # Cross-sectional normalization (always done before combining)
        pivot_data = cross_sectional_normalize(pivot_data)

        return pivot_data

    def _compute_ic_scores(
        self,
        pivot: pd.DataFrame,
        bar_df: pd.DataFrame,
        config: PortfolioConfig,
    ) -> dict[str, float]:
        """Compute IC/IR scores for weighting."""
        if config.method not in ("ic_weight", "ir_weight"):
            return {}

        from backend.factors.evaluator import FactorEvaluator

        evaluator = FactorEvaluator()
        ic_scores: dict[str, float] = {}

        # Build forward returns
        if bar_df.empty:
            return ic_scores

        bar_df = bar_df.copy()
        bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
        bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
        fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

        if fwd.empty:
            return ic_scores

        for fname in config.factors:
            if fname not in pivot.columns:
                continue
            col_data = pivot[[fname]].dropna()
            if col_data.empty:
                continue
            try:
                eval_result = evaluator.evaluate(col_data, fwd.to_frame())
                if eval_result:
                    fm = eval_result[0]
                    ic_scores[fname] = abs(float(
                        fm.ir if config.method == "ir_weight" else fm.ic_mean
                    ))
            except Exception as e:
                logger.warning(f"IC computation failed for {fname}: {e}")
                ic_scores[fname] = 0.0

        return ic_scores

    def _combine(
        self,
        pivot: pd.DataFrame,
        ic_scores: dict[str, float],
        config: PortfolioConfig,
    ) -> pd.Series:
        """Combine factors into composite signal."""
        from backend.factors.combiner import combine_factors

        available = [c for c in config.factors if c in pivot.columns]
        if not available:
            return pd.Series(dtype=float)

        return combine_factors(pivot[available], ic_scores=ic_scores, method=config.method)

    def _neutralize_composite(
        self,
        composite: pd.Series,
        bar_df: pd.DataFrame,
        config: PortfolioConfig,
    ) -> pd.Series:
        """Apply neutralization to composite signal."""
        from backend.factors.combiner import neutralize_by_industry, neutralize_market_cap, get_industry_map

        comp_df = composite.to_frame(name="composite")

        if config.market_cap_neutral and not bar_df.empty:
            # Load actual market cap from fundamental_valuation table
            from backend.core.db import query
            all_dates = sorted(composite.index.get_level_values(0).unique())
            all_syms = composite.index.get_level_values(1).unique().tolist()
            mc_rows = query(
                "SELECT code, date, market_cap FROM fundamental_valuation "
                "WHERE code = ANY(%s) AND date >= %s AND date <= %s AND market_cap IS NOT NULL",
                (all_syms, str(min(all_dates).date()), str(max(all_dates).date()),),
            )
            if mc_rows:
                mc_df = pd.DataFrame(mc_rows)
                mc_df = mc_df.rename(columns={"code": "symbol"})
                mc_df["date"] = pd.to_datetime(mc_df["date"])
                mc_df = mc_df.set_index(["date", "symbol"])
                if not mc_df.empty:
                    neutralized = neutralize_market_cap(comp_df, mc_df)
                    comp_df = neutralized[["composite"]]

        if config.industry_neutral:
            all_syms = composite.index.get_level_values(1).unique().tolist()
            industry_map = get_industry_map(all_syms)
            if not industry_map.empty:
                neutralized = neutralize_by_industry(comp_df, industry_map)
                comp_df = neutralized[["composite"]]

        return comp_df["composite"]

    def _run_backtest(
        self,
        composite: pd.Series,
        bar_df: pd.DataFrame,
        config: PortfolioConfig,
    ) -> tuple[list[dict], int, list[float], list[dict]]:
        """Run portfolio backtest with A-share trading rules.

        Returns:
            (portfolio_value records, total_trades, daily_turnover, daily_weights)
        """
        from backend.backtest.portfolio import Portfolio

        portfolio = Portfolio(initial_capital=config.initial_capital)
        cost_model = {"cost_rate": config.commission_rate + config.stamp_duty_rate}

        portfolio_values = []
        all_dates = sorted(composite.index.get_level_values(0).unique())

        # Filter to dates where bar data exists
        if not bar_df.empty:
            bar_date_set = set(pd.to_datetime(bar_df["date"]).dt.strftime("%Y-%m-%d").tolist())
            all_dates = [d for d in all_dates if pd.Timestamp(d).strftime("%Y-%m-%d") in bar_date_set]

        # Apply date filters
        if config.start_date:
            all_dates = [d for d in all_dates if str(d) >= config.start_date]
        if config.end_date:
            all_dates = [d for d in all_dates if str(d) <= config.end_date]

        total_trades = 0
        trading_days_since_rebalance = 0
        price_map: dict[str, float] = {}  # Persist across days for suspended stock valuation
        daily_turnover: list[float] = []
        daily_weights: list[dict] = []
        prev_total_value = config.initial_capital

        # Pre-build full price map for all dates (used for mark-to-market on suspended days)
        all_prices: dict[pd.Timestamp, dict[str, float]] = {}
        if not bar_df.empty:
            for date_str, grp in bar_df.groupby("date"):
                dt = pd.Timestamp(date_str)
                all_prices[dt] = {}
                for _, row in grp.iterrows():
                    all_prices[dt][row["symbol"]] = row["close"]

        for date in all_dates:
            portfolio.on_new_day(str(date))
            date_str = str(date)
            date_ts = pd.Timestamp(date)

            # Rebalance frequency check
            is_rebalance_day = False
            if config.rebalance_freq == "daily":
                is_rebalance_day = True
            elif config.rebalance_freq == "weekly":
                is_rebalance_day = trading_days_since_rebalance >= 5
            elif config.rebalance_freq == "monthly":
                is_rebalance_day = trading_days_since_rebalance >= 21
            else:
                is_rebalance_day = True

            if not is_rebalance_day:
                trading_days_since_rebalance += 1
                # Update price_map with today's prices (keep previous for suspended stocks)
                if date_ts in all_prices:
                    price_map.update(all_prices[date_ts])
                value = portfolio.compute_market_value(price_map)
                portfolio_values.append({"date": date_str, "value": value})
                # Compute weights for non-rebalance days too
                daily_weights.extend(self._compute_weights(portfolio, price_map, value))
                daily_turnover.append(0.0)
                prev_total_value = value
                continue

            trading_days_since_rebalance = 0

            signals = composite.loc[date].dropna() if date in composite.index.get_level_values(0) else pd.Series(dtype=float)
            if signals.empty:
                # Still update price_map for suspended stocks
                if date_ts in all_prices:
                    price_map.update(all_prices[date_ts])
                daily_turnover.append(0.0)
                continue

            # Get prices and build tradable set
            date_bars = bar_df[bar_df["date"] == pd.Timestamp(date)]
            suspended_set = set()
            limit_up_set = set()
            limit_down_set = set()

            # Update price_map: merge today's prices (keeps yesterday's for suspended stocks)
            if date_ts in all_prices:
                price_map.update(all_prices[date_ts])

            for _, row in date_bars.iterrows():
                sym = row["symbol"]
                vol = row.get("volume", 0)
                if vol is None or vol == 0:
                    suspended_set.add(sym)
                    continue
                # Price limit detection
                prev_close = row.get("prev_close", 0)
                if prev_close and prev_close > 0:
                    change = (row["close"] - prev_close) / prev_close
                    limit_pct = 0.099
                    if sym.startswith(("30", "68")):
                        limit_pct = 0.199
                    if change >= limit_pct:
                        limit_up_set.add(sym)
                    if change <= -limit_pct:
                        limit_down_set.add(sym)

            # Pick top-N stocks (filter suspended and limit-up)
            top_stocks = []
            for symbol, score in signals.nlargest(config.top_n * 3).items():
                if len(top_stocks) >= config.top_n:
                    break
                if symbol in suspended_set or symbol in limit_up_set:
                    continue
                if symbol in price_map and price_map[symbol] > 0:
                    top_stocks.append(symbol)

            # Sell positions not in target (T+1 enforced by Portfolio.can_sell)
            for symbol in list(portfolio.positions.keys()):
                pos = portfolio.positions[symbol]
                if pos.quantity > 0 and symbol not in top_stocks:
                    if symbol in suspended_set or symbol in limit_down_set:
                        continue
                    if pos.can_sell():
                        price = price_map.get(symbol, 0)
                        if price > 0:
                            portfolio.sell(symbol, pos.quantity, price, cost_model, date_str)
                            total_trades += 1

            # Buy target stocks — enforce lot size (100 shares)
            if top_stocks:
                alloc_capital = portfolio.cash * 0.95
                per_stock = alloc_capital / len(top_stocks)
                for symbol in top_stocks:
                    price = price_map.get(symbol, 0)
                    if price > 0:
                        # Enforce 100-share lot size
                        shares = (int(per_stock / price) // 100) * 100
                        if shares < 100:
                            continue  # Not enough for one lot
                        portfolio.buy(symbol, shares, price, cost_model, date_str)
                        total_trades += 1

            # Mark to market
            value = portfolio.compute_market_value(price_map)
            portfolio_values.append({"date": date_str, "value": value})

            # Compute daily turnover = sold_value / prev_total_value
            today_sell_value = sum(
                t.get("amount", 0) for t in portfolio.trade_log
                if t.get("date") == date_str and t.get("side") == "sell"
            )
            today_buy_value = sum(
                t.get("amount", 0) for t in portfolio.trade_log
                if t.get("date") == date_str and t.get("side") == "buy"
            )
            turnover = (today_sell_value + today_buy_value) / (2 * prev_total_value) if prev_total_value > 0 else 0.0
            daily_turnover.append(turnover)

            # Compute current weights
            daily_weights.extend(self._compute_weights(portfolio, price_map, value))

            prev_total_value = value

        return portfolio_values, total_trades, daily_turnover, daily_weights

    def _compute_weights(
        self, portfolio, price_map: dict, total_value: float
    ) -> list[dict]:
        """Compute current portfolio weights for risk analysis."""
        if total_value <= 0:
            return []
        weights = []
        for symbol, pos in portfolio.positions.items():
            if pos.quantity > 0:
                price = price_map.get(symbol, pos.avg_cost)
                mv = pos.quantity * price
                weights.append({
                    "symbol": symbol,
                    "weight": mv / total_value,
                })
        return weights

    def _apply_costs(
        self,
        result: PortfolioResult,
        returns: pd.Series,
        pv_records: list[dict],
        daily_turnover: list[float],
        config: PortfolioConfig,
    ) -> None:
        """Apply transaction costs using actual turnover from trades."""
        from backend.factors.transaction_costs import CostEngine, CostConfig

        cc = CostConfig(
            commission_rate=config.commission_rate,
            stamp_duty_rate=config.stamp_duty_rate,
            slippage_bps=config.slippage_bps,
            market_impact_coeff=config.market_impact_coeff,
        )
        engine = CostEngine(cc)

        # Align turnover length with returns length
        turnover = list(daily_turnover)
        if len(turnover) > len(returns):
            turnover = turnover[:len(returns)]
        elif len(turnover) < len(returns):
            # Pad with zeros (non-trading days)
            turnover = [0.0] * (len(returns) - len(turnover)) + turnover

        cost_result = engine.apply_to_returns(
            returns.tolist(),
            turnover,
        )

        result.cost_adjusted_return = cost_result.get("cost_adjusted_return", 0.0)
        result.cost_adjusted_sharpe = cost_result.get("cost_adjusted_sharpe", 0.0)
        result.cost_drag = round(cost_result.get("gross_total_return", 0.0) - cost_result.get("cost_adjusted_return", 0.0), 6)
        result.cost_breakdown = cost_result.get("cost_breakdown", {})

    def _compute_risk(
        self,
        result: PortfolioResult,
        returns: pd.Series,
        pv_records: list[dict],
        daily_weights: list[dict],
        config: PortfolioConfig,
    ) -> None:
        """Compute comprehensive risk metrics using actual portfolio weights."""
        from backend.factors.risk_manager import RiskManager, RiskConfig

        rc = RiskConfig(
            max_drawdown_pct=config.max_drawdown_pct,
            max_single_weight=config.max_single_weight,
            var_confidence=config.var_confidence,
        )
        rm = RiskManager(rc)

        risk_metrics = rm.compute_risk_metrics(
            daily_returns=returns.tolist(),
            dates=[r["date"] for r in pv_records],
            weights=daily_weights,
        )

        result.risk_metrics = risk_metrics.to_dict()
        result.stop_loss_triggered = risk_metrics.stop_loss_triggered
        if risk_metrics.stop_loss_triggered:
            result.stop_loss_info = {
                "date": risk_metrics.stop_loss_date,
                "max_drawdown": risk_metrics.max_drawdown,
            }

    def _recent_signals(
        self,
        composite: pd.Series,
        all_dates: list,
        top_n: int,
    ) -> list[dict]:
        """Get recent trading signals (last 5 dates)."""
        signals = []
        for date in all_dates[-5:]:
            if date not in composite.index.get_level_values(0):
                continue
            sig = composite.loc[date].dropna()
            top = sig.nlargest(top_n)
            signals.append({
                "date": str(date),
                "stocks": [{"symbol": s, "score": round(float(v), 4)} for s, v in top.items()],
            })
        return signals
