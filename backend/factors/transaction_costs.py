"""Transaction cost modeling for factor backtesting.

Models realistic trading frictions so backtest returns reflect
what's achievable in live A-share trading:
- Commission: proportional fee on trade value
- Stamp duty: sell-side only tax (A-share specific)
- Slippage: price impact from bid-ask spread
- Market impact: permanent price move proportional to trade size
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class CostConfig:
    """Trading cost configuration.

    Defaults reflect typical A-share costs for retail accounts.
    """

    commission_rate: float = 0.0003     # 万三 (0.03% per trade, both sides)
    stamp_duty_rate: float = 0.0005     # 印花税 0.05% sell-side only (current A-share rate)
    slippage_bps: float = 3.0           # Bid-ask spread cost in basis points
    market_impact_coeff: float = 0.1    # Permanent impact coefficient (sqrt impact model)
    min_commission: float = 5.0         # Minimum commission in CNY (券商最低收费)

    def one_way_cost(self, is_sell: bool = False) -> float:
        """Total one-way cost as a fraction of trade value (excl. market impact)."""
        rate = self.commission_rate + self.slippage_bps / 1e4
        if is_sell:
            rate += self.stamp_duty_rate
        return rate


@dataclass
class TradeRecord:
    """Record of a single rebalancing trade."""

    date: str
    symbol: str
    direction: str  # "buy" or "sell"
    shares: int
    price: float
    value: float
    commission: float
    stamp_duty: float
    slippage_cost: float
    market_impact: float
    total_cost: float


class CostEngine:
    """Apply trading costs to daily return series.

    Takes daily group returns (from factor quintile analysis) and
    deducts realistic trading costs based on portfolio turnover.
    """

    def __init__(self, config: Optional[CostConfig] = None):
        self.config = config or CostConfig()

    def apply_to_returns(
        self,
        daily_returns: list[float],
        daily_turnover: Optional[list[float]] = None,
    ) -> dict:
        """Apply costs to a daily return series.

        Args:
            daily_returns: List of daily portfolio returns.
            daily_turnover: Daily turnover fraction (0-1). If None,
                estimates turnover from return sign changes.

        Returns:
            Dict with gross/cost-adjusted metrics.
        """
        if not daily_returns:
            return {
                "gross_total_return": 0, "cost_adjusted_return": 0,
                "total_costs": 0, "avg_daily_cost": 0, "n_trades": 0,
                "cost_breakdown": {"commission": 0, "stamp_duty": 0,
                                   "slippage": 0, "market_impact": 0},
                "cost_adjusted_sharpe": 0,
                "cost_adjusted_max_dd": 0,
            }

        arr = np.array(daily_returns, dtype=float)
        n = len(arr)

        # Estimate daily turnover if not provided
        if daily_turnover is None:
            # Heuristic: turnover ≈ fraction of sign changes in returns
            # More sophisticated: estimate from factor rank turnover
            daily_turnover = [0.15] * n  # ~15% daily turnover default

        # Compute per-day costs
        costs = np.zeros(n)
        breakdown = {"commission": 0.0, "stamp_duty": 0.0, "slippage": 0.0, "market_impact": 0.0}

        for i in range(n):
            turnover = daily_turnover[i] if i < len(daily_turnover) else 0.15
            if turnover <= 0:
                continue

            # Buy side costs (commission + slippage + impact)
            buy_cost = turnover * (self.config.commission_rate + self.config.slippage_bps / 1e4)

            # Sell side costs (commission + stamp duty + slippage + impact)
            sell_cost = turnover * (self.config.commission_rate + self.config.stamp_duty_rate + self.config.slippage_bps / 1e4)

            # Round-trip: assume half buy, half sell for rebalancing
            round_trip = (buy_cost + sell_cost) / 2

            # Market impact: proportional to sqrt(turnover)
            impact = self.config.market_impact_coeff * np.sqrt(turnover) * turnover

            day_cost = round_trip + impact
            costs[i] = day_cost
            breakdown["commission"] += round_trip * 0.6
            breakdown["stamp_duty"] += turnover * self.config.stamp_duty_rate * 0.5
            breakdown["slippage"] += turnover * self.config.slippage_bps / 1e4
            breakdown["market_impact"] += impact

        gross_cum = np.cumprod(1 + arr)
        net_cum = np.cumprod(1 + arr - costs)

        gross_total = float(gross_cum[-1] - 1) if n > 0 else 0.0
        net_total = float(net_cum[-1] - 1) if n > 0 else 0.0

        # Sharpe
        gross_sharpe = float(np.mean(arr) / (np.std(arr) + 1e-8)) * np.sqrt(252)
        net_returns = arr - costs
        net_sharpe = float(np.mean(net_returns) / (np.std(net_returns) + 1e-8)) * np.sqrt(252)

        # Max drawdown
        def _max_dd(cum_arr: np.ndarray) -> float:
            if len(cum_arr) < 2:
                return 0.0
            running_max = np.maximum.accumulate(cum_arr)
            dd = (cum_arr - running_max) / running_max
            return float(dd.min())

        gross_dd = _max_dd(gross_cum)
        net_dd = _max_dd(net_cum)

        return {
            "gross_total_return": round(gross_total, 6),
            "cost_adjusted_return": round(net_total, 6),
            "gross_sharpe": round(gross_sharpe, 2),
            "cost_adjusted_sharpe": round(net_sharpe, 2),
            "gross_max_drawdown": round(gross_dd, 6),
            "cost_adjusted_max_drawdown": round(net_dd, 6),
            "total_costs_pct": round(float(costs.sum()) * 100, 4),
            "avg_daily_cost_bps": round(float(np.mean(costs)) * 1e4, 2),
            "n_rebalance_days": int(np.sum(costs > 0)),
            "cost_breakdown": {k: round(v, 6) for k, v in breakdown.items()},
            "net_daily_returns": [round(float(r), 6) for r in net_returns],
            "config": {
                "commission_rate": self.config.commission_rate,
                "stamp_duty_rate": self.config.stamp_duty_rate,
                "slippage_bps": self.config.slippage_bps,
                "market_impact_coeff": self.config.market_impact_coeff,
            },
        }

    def apply_to_portfolio(
        self,
        portfolio_value: list[dict],
        turnover_data: Optional[list[dict]] = None,
    ) -> dict:
        """Apply costs to a portfolio value curve with signals.

        Args:
            portfolio_value: List of {"date": str, "value": float, ...}.
            turnover_data: Optional list of {"date": str, "turnover": float,
                "buy_value": float, "sell_value": float, "trades": [...]}.

        Returns:
            Cost-adjusted portfolio metrics and curve.
        """
        if not portfolio_value:
            return {"cost_adjusted_curve": [], "metrics": {}}

        daily_returns = []
        daily_turnover = []
        for i in range(1, len(portfolio_value)):
            prev_val = portfolio_value[i - 1].get("value", 1)
            curr_val = portfolio_value[i].get("value", 1)
            if prev_val > 0:
                daily_returns.append((curr_val - prev_val) / prev_val)
            else:
                daily_returns.append(0.0)

            # Extract turnover
            if turnover_data and i <= len(turnover_data):
                daily_turnover.append(turnover_data[i - 1].get("turnover", 0.15))
            else:
                daily_turnover.append(0.15)

        result = self.apply_to_returns(daily_returns, daily_turnover)

        # Build adjusted curve
        adjusted_curve = [{"date": portfolio_value[0]["date"], "value": 1.0}]
        cum = 1.0
        for i, ret in enumerate(result.get("net_daily_returns", daily_returns)):
            cum *= (1 + ret)
            adjusted_curve.append({
                "date": portfolio_value[i + 1]["date"],
                "value": round(cum, 4),
            })

        result["cost_adjusted_curve"] = adjusted_curve
        result["metrics"] = {
            "gross_return": result["gross_total_return"],
            "net_return": result["cost_adjusted_return"],
            "cost_drag": round(result["gross_total_return"] - result["cost_adjusted_return"], 6),
            "gross_sharpe": result["gross_sharpe"],
            "net_sharpe": result["cost_adjusted_sharpe"],
            "cost_adjusted_max_drawdown": result["cost_adjusted_max_drawdown"],
        }
        return result
