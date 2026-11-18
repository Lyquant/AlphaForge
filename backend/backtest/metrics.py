"""Performance metrics for a backtest run."""

from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS_PER_YEAR = 252
DEFAULT_RISK_FREE = 0.02


def _series(values) -> pd.Series:
    if isinstance(values, pd.Series):
        return values.dropna()
    return pd.Series([v for v in values if v is not None and v == v], dtype=float)


def drawdown_series(equity: pd.Series) -> pd.Series:
    """Drawdown from the running peak, as a negative fraction."""
    if equity.empty:
        return equity
    peak = equity.cummax()
    return (equity / peak.replace(0.0, np.nan) - 1.0).fillna(0.0)


def compute_metrics(
    equity: pd.Series,
    benchmark: pd.Series | None = None,
    trades: list[dict] | None = None,
    *,
    initial_cash: float = 0.0,
    risk_free: float = DEFAULT_RISK_FREE,
    years: float | None = None,
    turnover: float = 0.0,
    avg_holdings: float = 0.0,
) -> dict:
    """The metric block shown on the backtest detail page.

    ``turnover`` and ``avg_holdings`` come from the equity frame, which owns
    the per-day portfolio state.
    """
    equity = _series(equity)
    trades = trades or []
    if equity.empty:
        return {
            "total_return": 0.0,
            "cagr": 0.0,
            "volatility": 0.0,
            "sharpe": 0.0,
            "max_drawdown": 0.0,
            "calmar": 0.0,
            "win_rate": 0.0,
            "trade_count": 0,
            "turnover": 0.0,
            "benchmark_return": 0.0,
            "excess_return": 0.0,
            "beta": 0.0,
            "alpha": 0.0,
            "information_ratio": 0.0,
            "avg_holdings": 0.0,
        }

    start_value = float(initial_cash or equity.iloc[0])
    end_value = float(equity.iloc[-1])
    total_return = end_value / start_value - 1.0 if start_value else 0.0

    if years is None:
        span = equity.index[-1] - equity.index[0]
        years = max(span.days / 365.25, 1 / 365.25) if len(equity) > 1 else 1 / 365.25

    cagr = (end_value / start_value) ** (1.0 / years) - 1.0 if start_value > 0 else 0.0

    returns = equity.pct_change().dropna()
    volatility = float(returns.std(ddof=1) * np.sqrt(TRADING_DAYS_PER_YEAR)) if len(returns) > 1 else 0.0
    daily_rf = risk_free / TRADING_DAYS_PER_YEAR
    sharpe = (
        float((returns.mean() - daily_rf) / returns.std(ddof=1) * np.sqrt(TRADING_DAYS_PER_YEAR))
        if len(returns) > 1 and returns.std(ddof=1) > 0
        else 0.0
    )

    drawdown = drawdown_series(equity)
    max_drawdown = float(drawdown.min()) if not drawdown.empty else 0.0
    calmar = float(cagr / abs(max_drawdown)) if max_drawdown < 0 else 0.0

    filled = [t for t in trades if t.get("status") == "filled"]
    closed: dict[str, float] = {}
    for trade in filled:
        code = str(trade.get("ts_code"))
        amount = float(trade.get("amount", 0.0))
        cost = float(trade.get("cost", 0.0))
        if trade.get("side") == "sell":
            closed[code] = closed.get(code, 0.0) + amount - cost
        else:
            closed[code] = closed.get(code, 0.0) - (amount + cost)
    winners = [value for value in closed.values() if value > 0]
    win_rate = len(winners) / len(closed) if closed else 0.0

    turnover = float(turnover)

    metrics = {
        "total_return": total_return,
        "cagr": cagr,
        "volatility": volatility,
        "sharpe": sharpe,
        "max_drawdown": max_drawdown,
        "calmar": calmar,
        "win_rate": win_rate,
        "trade_count": len(filled),
        "closed_positions": len(closed),
        "turnover": turnover,
        "turnover_annual": turnover / years if years else turnover,
        "avg_holdings": avg_holdings,
        "start_value": start_value,
        "end_value": end_value,
        "years": years,
    }

    bench = _series(benchmark) if benchmark is not None else None
    if bench is not None and not bench.empty:
        bench_return = float(bench.iloc[-1] / bench.iloc[0] - 1.0) if bench.iloc[0] else 0.0
        metrics["benchmark_return"] = bench_return
        metrics["excess_return"] = total_return - bench_return
        aligned = pd.concat([returns, bench.pct_change().dropna()], axis=1).dropna()
        aligned.columns = ["strategy", "benchmark"]
        if len(aligned) > 2:
            variance = float(aligned["benchmark"].var(ddof=1))
            if variance > 0:
                beta = float(aligned.cov().loc["strategy", "benchmark"] / variance)
                alpha = float(
                    (aligned["strategy"].mean() - beta * aligned["benchmark"].mean())
                    * TRADING_DAYS_PER_YEAR
                )
                active = aligned["strategy"] - aligned["benchmark"]
                tracking = float(active.std(ddof=1))
                metrics["beta"] = beta
                metrics["alpha"] = alpha
                metrics["information_ratio"] = (
                    float(active.mean() / tracking * np.sqrt(TRADING_DAYS_PER_YEAR))
                    if tracking > 0
                    else 0.0
                )
    return metrics


__all__ = ["DEFAULT_RISK_FREE", "TRADING_DAYS_PER_YEAR", "compute_metrics", "drawdown_series"]
