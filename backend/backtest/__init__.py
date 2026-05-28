"""Backtest framework for A-share quantitative strategies

Modules:
- cost_model: Transaction cost model (commission, stamp duty, slippage)
- portfolio: Portfolio management (T+1, lot size, price limits)
- engine: Event-driven backtest engine
- metrics: Performance metrics (Sharpe, drawdown, win rate, etc.)
"""

from backend.backtest.cost_model import CostModel
from backend.backtest.portfolio import Portfolio, Position, Order
from backend.backtest.engine import BacktestEngine, SignalGenerator, run_factor_backtest
from backend.backtest.metrics import BacktestMetrics, compute_metrics

__all__ = [
    "CostModel",
    "Portfolio",
    "Position",
    "Order",
    "BacktestEngine",
    "SignalGenerator",
    "run_factor_backtest",
    "BacktestMetrics",
    "compute_metrics",
]
