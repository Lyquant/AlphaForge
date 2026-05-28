"""Backtest performance metrics

Computes:
- Annualized return, volatility, Sharpe ratio
- Maximum drawdown and drawdown duration
- Win rate, profit/loss ratio
- Monthly/annual return distribution
- Calmar ratio, Sortino ratio
"""

import numpy as np
import pandas as pd
from dataclasses import dataclass, field


@dataclass
class BacktestMetrics:
    """Complete backtest performance metrics."""

    total_return: float = 0.0
    annualized_return: float = 0.0
    annualized_volatility: float = 0.0
    sharpe_ratio: float = 0.0
    sortino_ratio: float = 0.0
    calmar_ratio: float = 0.0
    max_drawdown: float = 0.0
    max_drawdown_duration: int = 0
    win_rate: float = 0.0
    profit_loss_ratio: float = 0.0
    total_trades: int = 0
    total_commission: float = 0.0
    avg_holding_period: float = 0.0
    monthly_returns: list = field(default_factory=list)

    def summary(self) -> str:
        lines = [
            "=== Backtest Performance ===",
            f"Total Return:        {self.total_return:.2%}",
            f"Annualized Return:   {self.annualized_return:.2%}",
            f"Annualized Vol:      {self.annualized_volatility:.2%}",
            f"Sharpe Ratio:        {self.sharpe_ratio:.3f}",
            f"Sortino Ratio:       {self.sortino_ratio:.3f}",
            f"Calmar Ratio:        {self.calmar_ratio:.3f}",
            f"Max Drawdown:        {self.max_drawdown:.2%}",
            f"Max DD Duration:     {self.max_drawdown_duration} days",
            f"Win Rate:            {self.win_rate:.2%}",
            f"Profit/Loss Ratio:   {self.profit_loss_ratio:.3f}",
            f"Total Trades:        {self.total_trades}",
            f"Total Commission:    {self.total_commission:.2f}",
        ]
        return "\n".join(lines)


def compute_metrics(
    portfolio_values: pd.Series,
    trade_log: list[dict] = None,
    risk_free_rate: float = 0.02,
) -> BacktestMetrics:
    """Compute comprehensive backtest metrics.

    Args:
        portfolio_values: Time series of portfolio total value
        trade_log: List of trade dicts with pnl, hold_days, etc.
        risk_free_rate: Annual risk-free rate

    Returns:
        BacktestMetrics instance
    """
    metrics = BacktestMetrics()

    if portfolio_values.empty or len(portfolio_values) < 2:
        return metrics

    # Daily returns
    daily_returns = portfolio_values.pct_change().dropna()

    # Total return
    metrics.total_return = (portfolio_values.iloc[-1] / portfolio_values.iloc[0]) - 1

    # Annualized return
    n_days = len(daily_returns)
    metrics.annualized_return = (1 + metrics.total_return) ** (252 / n_days) - 1

    # Annualized volatility
    metrics.annualized_volatility = daily_returns.std() * np.sqrt(252)

    # Sharpe ratio
    daily_rf = (1 + risk_free_rate) ** (1 / 252) - 1
    excess_returns = daily_returns - daily_rf
    if daily_returns.std() > 1e-10:
        metrics.sharpe_ratio = (excess_returns.mean() / daily_returns.std()) * np.sqrt(252)

    # Sortino ratio (downside deviation)
    downside = daily_returns[daily_returns < 0]
    if len(downside) > 0 and downside.std() > 1e-10:
        metrics.sortino_ratio = (
            (excess_returns.mean() / downside.std()) * np.sqrt(252)
        )

    # Maximum drawdown
    cummax = portfolio_values.cummax()
    drawdown = (portfolio_values - cummax) / cummax
    metrics.max_drawdown = drawdown.min()

    # Max drawdown duration
    is_recovery = portfolio_values >= cummax.shift(1)
    dd_start = None
    max_dd_days = 0
    for i, (idx, recovering) in enumerate(is_recovery.items()):
        if not recovering and dd_start is None:
            dd_start = i
        elif recovering and dd_start is not None:
            max_dd_days = max(max_dd_days, i - dd_start)
            dd_start = None
    if dd_start is not None:
        max_dd_days = max(max_dd_days, len(is_recovery) - dd_start)
    metrics.max_drawdown_duration = max_dd_days

    # Calmar ratio
    if abs(metrics.max_drawdown) > 1e-10:
        metrics.calmar_ratio = metrics.annualized_return / abs(metrics.max_drawdown)

    # Monthly returns
    if isinstance(portfolio_values.index, pd.DatetimeIndex):
        monthly = portfolio_values.resample("ME").last()
        metrics.monthly_returns = monthly.pct_change().dropna().tolist()

    # Trade-level metrics
    if trade_log:
        metrics.total_trades = len(trade_log)
        pnls = [t.get("pnl", 0) for t in trade_log]
        wins = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p <= 0]

        metrics.win_rate = len(wins) / len(pnls) if pnls else 0
        avg_win = np.mean(wins) if wins else 0
        avg_loss = abs(np.mean(losses)) if losses else 1
        metrics.profit_loss_ratio = avg_win / avg_loss if avg_loss > 1e-10 else 0

        metrics.total_commission = sum(t.get("cost", 0) for t in trade_log)

        hold_days = [t.get("hold_days", 0) for t in trade_log]
        metrics.avg_holding_period = np.mean(hold_days) if hold_days else 0

    return metrics
