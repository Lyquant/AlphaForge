"""Daily-line stock selection RL environment."""

import gymnasium as gym
from gymnasium import spaces
import numpy as np
import pandas as pd
from typing import Optional, Dict, List


class StockSelectionEnv(gym.Env):
    """Environment for daily stock selection."""

    metadata = {"render_modes": ["human"]}

    def __init__(
        self,
        factor_data: pd.DataFrame,
        price_data: Dict[str, pd.DataFrame],
        universe: List[str],
        top_n: int = 3,
        initial_capital: float = 1_000_000.0,
        transaction_cost: float = 0.001,
        lookback_days: int = 20,
    ):
        self.factor_data = factor_data
        self.price_data = price_data
        self.universe = universe
        self.top_n = top_n
        self.initial_capital = initial_capital
        self.transaction_cost = transaction_cost
        self.lookback_days = lookback_days

        self.n_stocks = len(universe)
        self.state_dim = self.n_stocks + 8

        self.action_space = spaces.Box(low=0.0, high=1.0, shape=(self.n_stocks,), dtype=np.float32)
        self.observation_space = spaces.Box(
            low=-np.inf, high=np.inf, shape=(self.state_dim,), dtype=np.float32
        )

        self.current_step = 0
        # positions stores number of shares (int), not cash value
        self.positions: Dict[str, int] = {}
        self.cash = initial_capital
        self.portfolio_value = initial_capital
        self.daily_returns: List[float] = []

    def _get_dates(self) -> List[str]:
        dates = self.factor_data.index.get_level_values(0).unique()
        return sorted(dates.tolist())

    def _get_state(self, date_idx: int) -> np.ndarray:
        dates = self._get_dates()
        if date_idx < self.lookback_days or date_idx >= len(dates):
            return np.zeros(self.state_dim, dtype=np.float32)

        current_date = dates[date_idx]
        factor_scores = np.zeros(self.n_stocks, dtype=np.float32)

        for i, symbol in enumerate(self.universe):
            try:
                score = self.factor_data.loc[(current_date, symbol), "score"]
                factor_scores[i] = float(score) if pd.notna(score) else 0.0
            except (KeyError, TypeError):
                factor_scores[i] = 0.0

        market_features = np.zeros(5, dtype=np.float32)
        portfolio_features = self._get_portfolio_features(current_date)

        return np.concatenate([factor_scores, market_features, portfolio_features]).astype(
            np.float32
        )

    def _get_portfolio_features(self, date: str) -> np.ndarray:
        features = np.zeros(3, dtype=np.float32)
        features[0] = self.cash / self.portfolio_value if self.portfolio_value > 0 else 1.0
        positions_held = sum(1 for s in self.positions.values() if s > 0)
        features[1] = positions_held / self.top_n
        # Position market value ratio based on current prices
        pos_market_value = 0.0
        for symbol, shares in self.positions.items():
            if shares > 0:
                price = self._get_price(symbol, date)
                if price:
                    pos_market_value += shares * price
        features[2] = pos_market_value / self.portfolio_value if self.portfolio_value > 0 else 0.0
        return features

    def reset(self, seed: Optional[int] = None, options: Optional[Dict] = None) -> tuple:
        super().reset(seed=seed)
        self.current_step = self.lookback_days
        self.positions = {symbol: 0 for symbol in self.universe}
        self.cash = self.initial_capital
        self.portfolio_value = self.initial_capital
        self.daily_returns = []
        return self._get_state(self.current_step), {}

    def step(self, action: np.ndarray) -> tuple:
        dates = self._get_dates()
        if self.current_step >= len(dates):
            return self._get_state(self.current_step - 1), 0.0, True, False, {}

        current_date = dates[self.current_step]

        # Capture portfolio value BEFORE any modifications
        prev_value = self.portfolio_value

        selected_indices = np.argsort(action)[-self.top_n :]
        selected_stocks = [self.universe[i] for i in selected_indices]

        # Only rebalance if portfolio is empty or selection changed
        current_holdings = {s for s, qty in self.positions.items() if qty > 0}
        target_set = set(selected_stocks)
        if not current_holdings or current_holdings != target_set:
            self._rebalance(selected_stocks, current_date)
        self._update_portfolio_value(current_date)

        current_return = (self.portfolio_value - prev_value) / prev_value if prev_value > 0 else 0.0
        self.daily_returns.append(current_return)

        reward = self._compute_reward(current_return, len(selected_stocks))
        self.current_step += 1
        done = self.current_step >= len(dates) - 1

        return (
            self._get_state(min(self.current_step, len(dates) - 1)),
            float(reward),
            done,
            False,
            {
                "date": current_date,
                "portfolio_value": self.portfolio_value,
                "selected_stocks": selected_stocks,
            },
        )

    def _rebalance(self, target_stocks: List[str], date: str):
        # Sell positions no longer in target — compute revenue from shares * price
        for symbol in list(self.positions.keys()):
            if symbol not in target_stocks and self.positions[symbol] > 0:
                price = self._get_price(symbol, date)
                if price:
                    shares = self.positions[symbol]
                    revenue = shares * price * (1 - self.transaction_cost)
                    self.cash += revenue
                    self.positions[symbol] = 0

        # Buy target stocks — convert cash allocation into share counts
        if target_stocks:
            allocation_per_stock = self.cash * 0.95 / len(target_stocks)
            for symbol in target_stocks:
                price = self._get_price(symbol, date)
                if price:
                    budget = min(allocation_per_stock, self.cash * 0.3)
                    shares = int(budget // price)
                    if shares > 0:
                        cost = shares * price * (1 + self.transaction_cost)
                        if cost <= self.cash:
                            self.positions[symbol] += shares
                            self.cash -= cost

    def _get_price(self, symbol: str, date: str) -> Optional[float]:
        df = self.price_data.get(symbol)
        if df is None or df.empty:
            return None
        row = df[df["date"] == date]
        return float(row["close"].values[0]) if not row.empty and "close" in row.columns else None

    def _update_portfolio_value(self, date: str):
        """Total = cash + sum(shares * price) for all positions."""
        total = self.cash
        for symbol, shares in self.positions.items():
            if shares > 0:
                df = self.price_data.get(symbol)
                if df is not None and not df.empty:
                    row = df[df["date"] == date]
                    if not row.empty and "close" in row.columns:
                        price = float(row["close"].values[0])
                        total += shares * price
        self.portfolio_value = max(total, 0.0)

    def _compute_reward(self, daily_return: float, n_trades: int) -> float:
        # Base reward: portfolio return
        reward = daily_return

        # Penalty for excessive trading (only if too many trades)
        if n_trades > self.top_n * 2:
            reward -= n_trades * self.transaction_cost * 0.5

        # Small penalty for large drawdowns
        if len(self.daily_returns) > 20:
            recent = self.daily_returns[-20:]
            cum_ret = np.prod(1 + np.array(recent)) - 1
            if cum_ret < -0.1:  # penalize if recent drawdown > 10%
                reward -= 0.1 * abs(cum_ret)

        return float(reward)

    def get_metrics(self) -> Dict[str, float]:
        if len(self.daily_returns) < 2:
            return {"total_return": 0.0, "sharpe": 0.0, "max_drawdown": 0.0}

        returns = np.array(self.daily_returns)
        total_return = np.prod(1 + returns) - 1
        mean_ret, std_ret = np.mean(returns), np.std(returns)
        sharpe = (mean_ret - 0.02 / 252) / std_ret * np.sqrt(252) if std_ret > 0 else 0.0

        cumulative = np.cumprod(1 + returns)
        running_max = np.maximum.accumulate(cumulative)
        max_drawdown = np.min((cumulative - running_max) / running_max)

        return {
            "total_return": float(total_return),
            "sharpe": float(sharpe),
            "max_drawdown": float(max_drawdown),
        }
