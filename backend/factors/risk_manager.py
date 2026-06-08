"""Risk management module for factor portfolio backtesting.

Provides:
- Drawdown stop-loss monitoring and triggers
- Position limits (single stock max weight, sector concentration)
- Industry exposure analysis and limits
- Portfolio concentration metrics (HHI, effective N)
- Tail risk metrics (VaR, CVaR, skewness, kurtosis)
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class RiskConfig:
    """Risk constraints for portfolio construction."""

    # Drawdown limits
    max_drawdown_pct: float = 0.15          # 15% max drawdown stop-loss
    trailing_window: int = 60               # Trailing window for drawdown calc (trading days)

    # Position limits
    max_single_weight: float = 0.10         # Max 10% per stock
    min_single_weight: float = 0.001        # Min 0.1% per stock (effectively zero)
    top5_max_weight: float = 0.40           # Top 5 stocks max 40% combined

    # Industry exposure limits
    max_industry_deviation: float = 0.15    # Max ±15% industry deviation from benchmark
    max_sector_concentration: float = 0.30  # Max 30% in any single sector

    # Tail risk
    var_confidence: float = 0.95            # VaR confidence level
    cvar_confidence: float = 0.95           # CVaR (Expected Shortfall) confidence


@dataclass
class RiskMetrics:
    """Comprehensive risk metrics for a portfolio."""

    # Drawdown
    max_drawdown: float = 0.0
    current_drawdown: float = 0.0
    drawdown_duration: int = 0              # Days in current drawdown
    max_drawdown_duration: int = 0          # Worst drawdown duration
    stop_loss_triggered: bool = False
    stop_loss_date: str = ""

    # Concentration
    hhi: float = 0.0                        # Herfindahl-Hirschman Index
    effective_n_stocks: float = 0.0         # 1/HHI
    top5_weight: float = 0.0
    top10_weight: float = 0.0
    single_max_weight: float = 0.0
    position_limit_breaches: int = 0

    # Tail risk
    var_95: float = 0.0
    cvar_95: float = 0.0
    skewness: float = 0.0
    excess_kurtosis: float = 0.0
    worst_day: float = 0.0
    worst_5day: float = 0.0

    # Industry exposure
    industry_exposures: list[dict] = field(default_factory=list)
    industry_breaches: int = 0

    # Risk-adjusted
    calmar_ratio: float = 0.0               # Annual return / max drawdown
    sortino_ratio: float = 0.0              # Return / downside deviation
    omega_ratio: float = 0.0                # Gain/Loss ratio

    def to_dict(self) -> dict:
        return {
            "max_drawdown": round(self.max_drawdown, 4),
            "current_drawdown": round(self.current_drawdown, 4),
            "drawdown_duration": self.drawdown_duration,
            "max_drawdown_duration": self.max_drawdown_duration,
            "stop_loss_triggered": self.stop_loss_triggered,
            "stop_loss_date": self.stop_loss_date,
            "hhi": round(self.hhi, 4),
            "effective_n_stocks": round(self.effective_n_stocks, 1),
            "top5_weight": round(self.top5_weight, 4),
            "top10_weight": round(self.top10_weight, 4),
            "single_max_weight": round(self.single_max_weight, 4),
            "position_limit_breaches": self.position_limit_breaches,
            "var_95": round(self.var_95, 4),
            "cvar_95": round(self.cvar_95, 4),
            "skewness": round(self.skewness, 4),
            "excess_kurtosis": round(self.excess_kurtosis, 4),
            "worst_day": round(self.worst_day, 4),
            "worst_5day": round(self.worst_5day, 4),
            "calmar_ratio": round(self.calmar_ratio, 2),
            "sortino_ratio": round(self.sortino_ratio, 2),
            "omega_ratio": round(self.omega_ratio, 2),
            "industry_exposures": self.industry_exposures,
            "industry_breaches": self.industry_breaches,
        }


class RiskManager:
    """Evaluate and monitor portfolio risk."""

    def __init__(self, config: Optional[RiskConfig] = None):
        self.config = config or RiskConfig()

    def compute_risk_metrics(
        self,
        daily_returns: list[float],
        dates: Optional[list[str]] = None,
        weights: Optional[list[dict]] = None,
        industry_map: Optional[dict[str, str]] = None,
    ) -> RiskMetrics:
        """Compute comprehensive risk metrics.

        Args:
            daily_returns: List of daily portfolio returns.
            dates: Corresponding dates.
            weights: List of {"date": str, "symbol": str, "weight": float}.
            industry_map: Symbol → industry mapping.
        """
        metrics = RiskMetrics()
        if not daily_returns:
            return metrics

        arr = np.array(daily_returns, dtype=float)
        dates_list = dates or [str(i) for i in range(len(arr))]

        # ── Drawdown Analysis ──
        cum = np.cumprod(1 + arr)
        running_max = np.maximum.accumulate(cum)
        drawdowns = (cum - running_max) / (running_max + 1e-8)

        metrics.max_drawdown = float(drawdowns.min())
        metrics.current_drawdown = float(drawdowns[-1])

        # Drawdown duration
        in_drawdown = drawdowns < -1e-6
        if in_drawdown.any():
            # Current drawdown duration
            if in_drawdown[-1]:
                # Count consecutive True from end
                dd_end = len(in_drawdown) - 1
                dd_start = dd_end
                while dd_start > 0 and in_drawdown[dd_start - 1]:
                    dd_start -= 1
                metrics.drawdown_duration = dd_end - dd_start + 1
            # Max drawdown duration
            max_dd_start = np.argmin(drawdowns)
            # Find when drawdown started (last peak before min)
            if max_dd_start > 0:
                peak_idx = np.argmax(cum[:max_dd_start + 1])
                metrics.max_drawdown_duration = max_dd_start - peak_idx
            else:
                metrics.max_drawdown_duration = 0

        # Stop-loss check
        if abs(metrics.max_drawdown) > self.config.max_drawdown_pct:
            metrics.stop_loss_triggered = True
            # Find the date when stop-loss would have been triggered
            for i, dd in enumerate(drawdowns):
                if abs(dd) > self.config.max_drawdown_pct:
                    metrics.stop_loss_date = dates_list[i] if i < len(dates_list) else ""
                    break

        # ── Concentration Metrics ──
        if weights:
            # Group by date, compute concentration per date
            weight_df = pd.DataFrame(weights)
            if not weight_df.empty and "weight" in weight_df.columns:
                for date, group in weight_df.groupby("date"):
                    w = group["weight"].values
                    w = w[w > 0]
                    if len(w) == 0:
                        continue
                    w = w / w.sum()

                    # HHI
                    hhi = float(np.sum(w ** 2))
                    if hhi > metrics.hhi:
                        metrics.hhi = hhi

                    # Top weights
                    w_sorted = np.sort(w)[::-1]
                    metrics.top5_weight = max(metrics.top5_weight, float(np.sum(w_sorted[:5])))
                    metrics.top10_weight = max(metrics.top10_weight, float(np.sum(w_sorted[:10])))
                    metrics.single_max_weight = max(metrics.single_max_weight, float(w_sorted[0]))

                    # Position limit breach
                    if w_sorted[0] > self.config.max_single_weight:
                        metrics.position_limit_breaches += 1

                # Effective N stocks
                if metrics.hhi > 1e-8:
                    metrics.effective_n_stocks = 1.0 / metrics.hhi

        # ── Tail Risk ──
        metrics.var_95 = float(np.percentile(arr, (1 - self.config.var_confidence) * 100))
        # CVaR = mean of returns worse than VaR
        tail_mask = arr <= metrics.var_95
        if tail_mask.any():
            metrics.cvar_95 = float(arr[tail_mask].mean())
        else:
            metrics.cvar_95 = metrics.var_95

        if len(arr) > 2:
            metrics.skewness = float(pd.Series(arr).skew())
            metrics.excess_kurtosis = float(pd.Series(arr).kurtosis())

        metrics.worst_day = float(arr.min())
        if len(arr) >= 5:
            # Worst 5-day cumulative return
            worst_5 = min(
                float(np.prod(1 + arr[i:i+5]) - 1)
                for i in range(len(arr) - 4)
            )
            metrics.worst_5day = worst_5

        # ── Risk-Adjusted Metrics ──
        annual_return = float(np.mean(arr)) * 252
        if abs(metrics.max_drawdown) > 1e-8:
            metrics.calmar_ratio = round(annual_return / abs(metrics.max_drawdown), 2)

        # Sortino: return / downside deviation
        downside = arr[arr < 0]
        if len(downside) > 0:
            downside_std = float(np.sqrt(np.mean(downside ** 2)))
            metrics.sortino_ratio = annual_return / (downside_std + 1e-8) * np.sqrt(252)

        # Omega: gains / losses
        gains = arr[arr > 0].sum()
        losses = abs(arr[arr < 0].sum())
        if losses > 1e-8:
            metrics.omega_ratio = gains / losses

        # ── Industry Exposure ──
        if weights and industry_map:
            metrics.industry_exposures = self._compute_industry_exposure(
                weights, industry_map
            )
            metrics.industry_breaches = sum(
                1 for ie in metrics.industry_exposures
                if abs(ie.get("deviation", 0)) > self.config.max_industry_deviation
            )

        return metrics

    def _compute_industry_exposure(
        self,
        weights: list[dict],
        industry_map: dict[str, str],
    ) -> list[dict]:
        """Compute industry-level portfolio exposure."""
        from collections import defaultdict

        industry_weight = defaultdict(float)
        total_weight = 0.0

        for w in weights:
            symbol = w.get("symbol", "")
            weight = w.get("weight", 0)
            if weight <= 0:
                continue
            industry = industry_map.get(symbol, "Unknown")
            industry_weight[industry] += weight
            total_weight += weight

        if total_weight <= 0:
            return []

        exposures = []
        for industry, w in sorted(industry_weight.items(), key=lambda x: -x[1]):
            pct = w / total_weight
            exposures.append({
                "industry": industry,
                "weight": round(pct, 4),
                "deviation": 0,  # Would need benchmark weights for deviation
            })

        return exposures

    def check_position_limits(
        self,
        weights: dict[str, float],
    ) -> list[dict]:
        """Check if portfolio weights violate position limits.

        Args:
            weights: Symbol → weight mapping.

        Returns:
            List of violations.
        """
        violations = []
        total = sum(w for w in weights.values() if w > 0)
        if total <= 0:
            return violations

        # Normalize
        norm = {k: v / total for k, v in weights.items()}

        # Single stock max
        for symbol, w in norm.items():
            if w > self.config.max_single_weight:
                violations.append({
                    "type": "single_stock_max",
                    "symbol": symbol,
                    "weight": round(w, 4),
                    "limit": self.config.max_single_weight,
                })

        # Top 5 concentration
        top5 = sorted(norm.values(), reverse=True)[:5]
        if sum(top5) > self.config.top5_max_weight:
            violations.append({
                "type": "top5_concentration",
                "weight": round(sum(top5), 4),
                "limit": self.config.top5_max_weight,
            })

        return violations

    def apply_drawdown_stop_loss(
        self,
        portfolio_value: list[dict],
    ) -> dict:
        """Check if a drawdown stop-loss would have been triggered.

        Args:
            portfolio_value: List of {"date": str, "value": float}.

        Returns:
            Dict with trigger info.
        """
        if len(portfolio_value) < self.config.trailing_window:
            return {"triggered": False, "reason": "insufficient_data"}

        values = np.array([p["value"] for p in portfolio_value])
        dates = [p["date"] for p in portfolio_value]

        running_max = np.maximum.accumulate(values)
        drawdowns = (values - running_max) / (running_max + 1e-8)

        max_dd = float(drawdowns.min())

        if abs(max_dd) > self.config.max_drawdown_pct:
            trigger_idx = int(np.argmin(drawdowns))
            return {
                "triggered": True,
                "max_drawdown": round(max_dd, 4),
                "threshold": self.config.max_drawdown_pct,
                "trigger_date": dates[trigger_idx],
                "trigger_value": round(float(values[trigger_idx]), 2),
                "peak_value": round(float(running_max[trigger_idx]), 2),
                "days_to_peak": int(trigger_idx - int(np.argmax(values[:trigger_idx + 1]))),
            }

        return {
            "triggered": False,
            "max_drawdown": round(max_dd, 4),
            "threshold": self.config.max_drawdown_pct,
        }
