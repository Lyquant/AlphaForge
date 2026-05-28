"""Backtest engine - event-driven simulation

Runs a factor-based strategy through historical data with:
- Daily rebalancing
- Realistic transaction costs
- A-share trading rules (T+1, lot size, price limits)
- Signal generation from factor scores
"""

import sys
from pathlib import Path
from typing import Callable, Optional
import logging

import numpy as np
import pandas as pd

# Add parent to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from backend.backtest.cost_model import CostModel
from backend.backtest.portfolio import Portfolio
from backend.backtest.metrics import BacktestMetrics, compute_metrics
from backend.core.db import query

logger = logging.getLogger(__name__)


class SignalGenerator:
    """Generate trading signals from factor data."""

    def __init__(
        self,
        factor_scores: pd.DataFrame,
        top_n: int = 3,
        min_score: float = 0.0,
    ):
        """
        Args:
            factor_scores: MultiIndex DataFrame (date, instrument) x score
            top_n: Number of stocks to select each day
            min_score: Minimum score threshold
        """
        self.factor_scores = factor_scores
        self.top_n = top_n
        self.min_score = min_score

    def get_signals(self, date) -> list[str]:
        """Get top N stocks to hold on a given date.

        Returns:
            List of symbols to hold
        """
        # Try direct lookup first, then try converting to Timestamp
        try:
            day_scores = self.factor_scores.loc[date]
        except KeyError:
            try:
                day_scores = self.factor_scores.loc[pd.Timestamp(date)]
            except (KeyError, ValueError):
                return []

        if day_scores.empty:
            return []

        # Filter by minimum score
        if day_scores.ndim == 1:
            day_scores = day_scores.to_frame("score")

        score_col = day_scores.columns[0]
        valid = day_scores[day_scores[score_col] >= self.min_score].dropna()

        if valid.empty:
            return []

        # Select top N
        top = valid.nlargest(self.top_n, score_col)
        return top.index.get_level_values(0).tolist() if isinstance(top.index, pd.MultiIndex) else top.index.tolist()


class BacktestEngine:
    """Event-driven backtest engine.

    Simulates trading day by day:
    1. Load daily OHLCV data for all stocks
    2. Generate signals from factor scores
    3. Rebalance portfolio to match signals
    4. Track portfolio value with realistic costs
    """

    def __init__(
        self,
        portfolio: Portfolio,
        signal_generator: SignalGenerator,
        cost_model: CostModel = None,
    ):
        self.portfolio = portfolio
        self.signal_gen = signal_generator
        self.cost = cost_model or CostModel()
        self.optimizer = None
        self.price_data: dict[str, pd.DataFrame] = {}
        self._returns_data: Optional[pd.DataFrame] = None

    def load_price_data(self, symbols: list[str], start_date: str = None, end_date: str = None):
        """Pre-load price data for all relevant symbols from PostgreSQL."""
        placeholders = ",".join(["%s"] * len(symbols))
        sql = f"SELECT symbol, date, open, high, low, close, volume, amount, adjusted_close FROM daily_bars WHERE symbol IN ({placeholders})"
        params: list = list(symbols)
        if start_date:
            sql += " AND date >= %s"
            params.append(start_date)
        if end_date:
            sql += " AND date <= %s"
            params.append(end_date)
        sql += " ORDER BY symbol, date"

        rows = query(sql, tuple(params))
        df_all = pd.DataFrame(rows) if rows else pd.DataFrame()

        self.price_data = {}
        if not df_all.empty:
            for sym, grp in df_all.groupby("symbol"):
                self.price_data[sym] = grp.reset_index(drop=True)

        # Normalize date column to string for consistent comparison
        for sym in self.price_data:
            if self.price_data[sym] is not None and not self.price_data[sym].empty:
                self.price_data[sym]["date"] = pd.to_datetime(self.price_data[sym]["date"]).dt.strftime("%Y-%m-%d")
        logger.info(f"Loaded price data for {len(self.price_data)} symbols")
        # Build returns DataFrame for optimizer
        self._build_returns_data()

    def _build_returns_data(self):
        """Build a returns DataFrame from loaded price data."""
        frames = []
        for sym, df in self.price_data.items():
            if df is not None and not df.empty and "close" in df.columns:
                s = df.set_index("date")["close"].pct_change()
                s.name = sym
                frames.append(s)
        if frames:
            self._returns_data = pd.concat(frames, axis=1).dropna(how="all")

    def get_price(self, symbol: str, date: str, field: str = "close") -> Optional[float]:
        """Get price for a symbol on a specific date."""
        df = self.price_data.get(symbol)
        if df is None or df.empty:
            return None
        row = df[df["date"] == date]
        if row.empty:
            return None
        return row.iloc[0].get(field)

    def get_prev_close(self, symbol: str, date: str) -> Optional[float]:
        """Get previous day's close for price limit check."""
        df = self.price_data.get(symbol)
        if df is None or df.empty:
            return None
        df_sorted = df.sort_values("date")
        idx = df_sorted[df_sorted["date"] == date].index
        if len(idx) == 0:
            return None
        pos = idx[0]
        if pos > 0:
            return df_sorted.iloc[pos - 1].get("close")
        return None

    def get_trading_dates(self) -> list:
        """Get sorted list of available trading dates (as strings)."""
        all_dates = set()
        for df in self.price_data.values():
            if df is not None and not df.empty and "date" in df.columns:
                all_dates.update(df["date"].tolist())
        return sorted(all_dates)

    def _normalize_date(self, date) -> str:
        """Normalize date to string format YYYY-MM-DD."""
        if hasattr(date, "strftime"):
            return date.strftime("%Y-%m-%d")
        return str(date)[:10]

    def rebalance(self, date: str, target_symbols: list[str], day_index: int = 0):
        """Rebalance portfolio to hold target symbols.

        If an optimizer is configured, uses optimized weights; otherwise
        falls back to equal-weight allocation.

        Args:
            date: Current trading date
            target_symbols: Symbols the signal wants to hold
            day_index: Trading day counter for rolling rebalance frequency
        """
        # Compute target weights
        if self.optimizer is not None and self._returns_data is not None:
            weights = self.optimizer.get_weights(
                self._returns_data, date, target_symbols, day_index=day_index,
            )
        else:
            weights = pd.Series(
                np.ones(len(target_symbols)) / len(target_symbols),
                index=target_symbols,
            ) if target_symbols else pd.Series(dtype=float)

        if weights.empty:
            return

        current_holdings = {s for s, p in self.portfolio.positions.items() if p.quantity > 0}
        all_symbols = set(weights.index) | current_holdings

        # Get current portfolio value for allocation
        price_map = {}
        for sym in all_symbols:
            price = self.get_price(sym, date)
            if price is not None:
                price_map[sym] = price

        current_value = self.portfolio.compute_market_value(price_map)

        # Rebalance each existing position to match target weight
        for symbol in list(current_holdings):
            target_weight = weights.get(symbol, 0.0)
            price = self.get_price(symbol, date)
            if price is None or price <= 0:
                continue
            prev_close = self.get_prev_close(symbol, date)
            if not self.portfolio.check_price_limit(price, prev_close or price, symbol):
                continue

            pos = self.portfolio.get_position(symbol)
            if target_weight <= 0 or (pos.can_sell() and target_weight < weights.get(symbol, 0)):
                # Reduce or close position
                if pos.can_sell():
                    cost = self.cost.sell_cost(price, pos.quantity)
                    self.portfolio.sell(symbol, pos.quantity, price, cost, date)
            elif not pos.can_sell():
                # T+1: can't sell today, hold
                pass

        # Adjust / buy new positions to match target weights
        for symbol, weight in weights.items():
            if weight <= 0.05:  # Skip tiny allocations (<5%)
                continue

            price = self.get_price(symbol, date)
            if price is None or price <= 0:
                continue
            prev_close = self.get_prev_close(symbol, date)
            if not self.portfolio.check_price_limit(price, prev_close or price, symbol):
                continue

            pos = self.portfolio.get_position(symbol)
            current_value_sym = pos.quantity * price
            target_value = weight * self.portfolio.compute_market_value(price_map)

            if target_value > current_value_sym + price:  # Buy more
                budget = target_value - current_value_sym
                est_qty = int(budget / price)
                cost_info = self.cost.buy_cost(price, est_qty)
                quantity = int(budget / (price * (1 + cost_info["cost_rate"])))
                if quantity > 0:
                    self.portfolio.buy(symbol, quantity, price, cost_info, date)
            elif current_value_sym > target_value + price and pos.can_sell():
                # Sell excess
                sell_value = current_value_sym - target_value
                sell_qty = int(sell_value / price)
                if sell_qty > 0:
                    cost = self.cost.sell_cost(price, sell_qty)
                    self.portfolio.sell(symbol, sell_qty, price, cost, date)

    def run(self) -> BacktestMetrics:
        """Run the backtest.

        Returns:
            BacktestMetrics with complete performance summary
        """
        trading_dates = self.get_trading_dates()
        logger.info(f"Starting backtest: {len(trading_dates)} trading days")

        for day_idx, date in enumerate(trading_dates):
            # Start of day: update T+1 availability
            self.portfolio.on_new_day(date)

            # Get target signals
            target_symbols = self.signal_gen.get_signals(date)

            if target_symbols:
                # Rebalance to target
                self.rebalance(date, target_symbols, day_index=day_idx)

            # End of day: mark to market
            price_map = {}
            for sym in self.portfolio.positions:
                price = self.get_price(sym, date)
                if price is not None:
                    price_map[sym] = price

            total_value = self.portfolio.compute_market_value(price_map)
            self.portfolio.record_daily_value(date, total_value)

            if len(trading_dates) <= 20 or (trading_dates.index(date) + 1) % 20 == 0:
                logger.info(
                    f"Day {trading_dates.index(date)+1}/{len(trading_dates)}: "
                    f"value={total_value:.2f}, cash={self.portfolio.cash:.2f}, "
                    f"positions={len(self.portfolio.positions)}"
                )

        # Compute metrics
        daily_values = self.portfolio.get_daily_values()
        metrics = compute_metrics(daily_values, self.portfolio.trade_log)

        logger.info(f"Backtest complete:\n{metrics.summary()}")
        return metrics


def run_factor_backtest(
    factor_scores: pd.DataFrame = None,
    symbols: list[str] = None,
    initial_capital: float = 1_000_000.0,
    top_n: int = 3,
    start_date: str = None,
    end_date: str = None,
    signal_factor: str = None,
    signal_fn: Callable = None,
) -> dict:
    """Convenience function to run a factor-based backtest.

    Can be called two ways:
    1. With factor_scores DataFrame directly
    2. With signal_factor name (fetches from PG factor_values)

    Returns:
        Dict with metrics, portfolio_value, recent_trades
    """
    # Mode 2: build factor scores from PG factor_values
    if factor_scores is None and signal_factor:
        placeholders = ""
        params: list = [signal_factor]
        if start_date:
            params.append(start_date)
            placeholders += " AND date >= %s"
        if end_date:
            params.append(end_date)
            placeholders += " AND date <= %s"

        rows = query(
            f"SELECT instrument, date, factor_value FROM factor_values WHERE factor_name = %s{placeholders} ORDER BY date, instrument",
            tuple(params),
        )
        if not rows:
            return {"error": "No factor data", "metrics": {}, "portfolio_value": [], "recent_trades": []}

        factor_scores = pd.DataFrame(rows)
        factor_scores.columns = ["instrument", "date", "score"]
        factor_scores = factor_scores.dropna()
        factor_scores = factor_scores.set_index(["date", "instrument"])
        if symbols is None:
            symbols = factor_scores.index.get_level_values(1).unique().tolist()[:50]

    if factor_scores is None:
        return {"error": "No data", "metrics": {}, "portfolio_value": [], "recent_trades": []}

    portfolio = Portfolio(initial_capital=initial_capital)
    signal_gen = SignalGenerator(factor_scores, top_n=top_n)

    engine = BacktestEngine(
        portfolio=portfolio,
        signal_generator=signal_gen,
    )

    engine.load_price_data(symbols, start_date, end_date)
    metrics = engine.run()

    # Convert to dict for API response
    daily_values = portfolio.get_daily_values()
    pv = [{"date": d, "value": round(v, 2)} for d, v in daily_values[:60]]
    trades = [
        {
            "date": t.date, "side": t.side, "symbol": t.symbol,
            "quantity": t.quantity, "price": round(t.price, 2),
        }
        for t in portfolio.trade_log[-20:]
    ]

    return {
        "metrics": {
            "total_return": round(metrics.total_return, 4),
            "annual_return": round(metrics.annual_return, 4),
            "sharpe_ratio": round(metrics.sharpe_ratio, 4),
            "max_drawdown": round(metrics.max_drawdown, 4),
            "total_trades": metrics.total_trades,
            "win_rate": round(metrics.win_rate, 4),
        },
        "portfolio_value": pv,
        "recent_trades": trades,
        "signal_factor": signal_factor,
    }
