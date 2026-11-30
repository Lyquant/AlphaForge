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


def _calendar_days(index: pd.Index, start: int, end: int) -> int:
    """Inclusive calendar-day span between two positions of an equity curve."""
    if end < start:
        return 0
    try:
        span = index[end].normalize() - index[start].normalize()
        return max(1, int(span.days) + 1)
    except (AttributeError, TypeError):
        return end - start + 1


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
    periods_per_year: int = TRADING_DAYS_PER_YEAR,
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
            "sortino": 0.0,
            "max_drawdown": 0.0,
            "max_drawdown_days": 0,
            "recovery_days": 0,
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

    if start_value > 0 and end_value > 0:
        cagr = (end_value / start_value) ** (1.0 / years) - 1.0
    elif start_value > 0:
        cagr = -1.0
    else:
        cagr = 0.0

    returns = equity.pct_change().dropna()
    bars = max(int(periods_per_year), 1)
    volatility = float(returns.std(ddof=1) * np.sqrt(bars)) if len(returns) > 1 else 0.0
    daily_rf = risk_free / bars
    sharpe = (
        float((returns.mean() - daily_rf) / returns.std(ddof=1) * np.sqrt(bars))
        if len(returns) > 1 and returns.std(ddof=1) > 0
        else 0.0
    )
    downside = returns - daily_rf
    downside = downside[downside < 0]
    downside_dev = float(np.sqrt((downside**2).mean())) if len(downside) else 0.0
    sortino = (
        float((returns.mean() - daily_rf) / downside_dev * np.sqrt(bars))
        if downside_dev > 0
        else 0.0
    )

    drawdown = drawdown_series(equity)
    # Durations are calendar days, not bars: on an intraday equity curve a
    # 4-hour drawdown is not "24 days" just because it spans 24 bars.
    max_drawdown_days = 0
    recovery_days = 0
    if not drawdown.empty:
        underwater = (drawdown < 0).to_numpy()
        run_start: int | None = None
        for position, flag in enumerate(underwater):
            if flag and run_start is None:
                run_start = position
            elif not flag and run_start is not None:
                max_drawdown_days = max(
                    max_drawdown_days, _calendar_days(equity.index, run_start, position - 1)
                )
                run_start = None
        if run_start is not None:
            max_drawdown_days = max(
                max_drawdown_days, _calendar_days(equity.index, run_start, len(equity) - 1)
            )
        trough_pos = int(np.argmin(drawdown.to_numpy()))
        peak_value = float(equity.iloc[: trough_pos + 1].max()) if trough_pos >= 0 else 0.0
        if trough_pos >= 0 and trough_pos < len(equity) - 1:
            recovered = equity.iloc[trough_pos + 1 :]
            hit = recovered[recovered >= peak_value]
            recovery_start = trough_pos + 1
            recovery_end = (
                recovery_start + int(recovered.index.get_loc(hit.index[0]))
                if len(hit)
                else len(equity) - 1
            )
            recovery_days = _calendar_days(equity.index, recovery_start, recovery_end)
    max_drawdown = float(drawdown.min()) if not drawdown.empty else 0.0
    calmar = float(cagr / abs(max_drawdown)) if max_drawdown < 0 else 0.0

    filled = [t for t in trades if t.get("status") == "filled"]
    sells = [t for t in filled if t.get("side") == "sell"]
    if sells and all("pnl" in trade for trade in sells):
        closed_count = len(sells)
        win_rate = sum(1 for trade in sells if float(trade["pnl"]) > 0) / closed_count
    else:
        closed: dict[str, float] = {}
        for trade in filled:
            code = str(trade.get("symbol") or trade.get("ts_code") or "")
            if not code:
                continue
            amount = float(trade.get("amount", 0.0))
            cost = float(trade.get("cost", 0.0))
            if trade.get("side") == "sell":
                closed[code] = closed.get(code, 0.0) + amount - cost
            else:
                closed[code] = closed.get(code, 0.0) - (amount + cost)
        closed_count = len(closed)
        win_rate = (
            sum(1 for value in closed.values() if value > 0) / closed_count if closed_count else 0.0
        )

    turnover = float(turnover)

    metrics = {
        "total_return": total_return,
        "cagr": cagr,
        "volatility": volatility,
        "sharpe": sharpe,
        "sortino": sortino,
        "max_drawdown": max_drawdown,
        "max_drawdown_days": max_drawdown_days,
        "recovery_days": recovery_days,
        "positive_days": float((returns > 0).mean()) if len(returns) else 0.0,
        "best_day": float(returns.max()) if len(returns) else 0.0,
        "worst_day": float(returns.min()) if len(returns) else 0.0,
        "calmar": calmar,
        "win_rate": win_rate,
        "trade_count": len(filled),
        "closed_positions": closed_count,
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
                    (aligned["strategy"].mean() - beta * aligned["benchmark"].mean()) * bars
                )
                active = aligned["strategy"] - aligned["benchmark"]
                tracking = float(active.std(ddof=1))
                metrics["beta"] = beta
                metrics["alpha"] = alpha
                metrics["information_ratio"] = (
                    float(active.mean() / tracking * np.sqrt(bars)) if tracking > 0 else 0.0
                )
    return metrics


__all__ = ["DEFAULT_RISK_FREE", "TRADING_DAYS_PER_YEAR", "compute_metrics", "drawdown_series"]
