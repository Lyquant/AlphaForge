"""Gymnasium stock selection environment for RL training."""

import gymnasium as gym
from gymnasium import spaces
import numpy as np
import pandas as pd
from typing import Optional, Dict, List


class StockSelectionEnv(gym.Env):
    """Environment for daily stock selection.

    Positions are tracked as number of shares (not dollar value).
    Portfolio value = cash + sum(shares * current_price).
    Reward = portfolio return rate (change in total value).
    """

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
        train_ratio: float = 0.8,  # 80% train, 20% test
    ):
        self.factor_data = factor_data
        self.price_data = price_data
        self.universe = universe
        self.top_n = top_n
        self.initial_capital = initial_capital
        self.transaction_cost = transaction_cost
        self.lookback_days = lookback_days
        self.train_ratio = train_ratio

        self.n_stocks = len(universe)
        # Per-stock: 5 features (score, 5d_ret, 20d_ret, vol, price_pos)
        # Market: 3 features (market_ret, market_vol, breadth)
        # Portfolio: 3 features (cash_ratio, position_ratio, cum_return)
        self.state_dim = self.n_stocks * 5 + 3 + 3

        self.action_space = spaces.Box(low=0.0, high=1.0, shape=(self.n_stocks,), dtype=np.float32)
        self.observation_space = spaces.Box(
            low=-np.inf, high=np.inf, shape=(self.state_dim,), dtype=np.float32
        )

        self.current_step = 0
        self.positions: Dict[str, float] = {}  # symbol -> number of shares
        self.cash = initial_capital
        self.portfolio_value = initial_capital
        self.daily_returns: List[float] = []

        # Split dates into train and test
        all_dates = self._get_dates()
        split_idx = int(len(all_dates) * train_ratio)
        self.train_dates = all_dates[:split_idx]
        self.test_dates = all_dates[split_idx:] if split_idx < len(all_dates) else []

    def _get_dates(self) -> List[str]:
        dates = self.factor_data.index.get_level_values(0).unique()
        return sorted(dates.tolist())

    def _get_state(self, date_idx: int) -> np.ndarray:
        """Get observation state with rich features per stock."""
        dates = self._get_dates()
        if date_idx < self.lookback_days or date_idx >= len(dates):
            return np.zeros(self.state_dim, dtype=np.float32)

        current_date = dates[date_idx]

        # Per-stock features (5 features per stock)
        stock_features = np.zeros((self.n_stocks, 5), dtype=np.float32)
        for i, symbol in enumerate(self.universe):
            try:
                # Feature 1: Factor score (momentum signal)
                score = self.factor_data.loc[(current_date, symbol), "score"]
                stock_features[i, 0] = float(score) if pd.notna(score) else 0.0

                # Features 2-5: Price-based features
                df = self.price_data.get(symbol)
                if df is not None and not df.empty:
                    # Get recent prices for this stock
                    date_mask = df["date"].astype(str).str[:10] <= current_date[:10]
                    recent = df[date_mask].tail(self.lookback_days)
                    if len(recent) >= 5:
                        closes = recent["close"].values.astype(float)
                        # Feature 2: 5-day return
                        stock_features[i, 1] = (closes[-1] / closes[-5] - 1) if len(closes) >= 5 else 0.0
                        # Feature 3: 20-day return (if available)
                        stock_features[i, 2] = (closes[-1] / closes[-20] - 1) if len(closes) >= 20 else closes[-1] / closes[0] - 1
                        # Feature 4: Volatility (20-day std of returns)
                        if len(closes) >= 20:
                            returns = np.diff(closes[-21:]) / closes[-21:-1]
                            stock_features[i, 3] = np.std(returns) if len(returns) > 1 else 0.0
                        # Feature 5: Price position (current vs 20d high/low)
                        if len(closes) >= 20:
                            high_20 = np.max(closes[-20:])
                            low_20 = np.min(closes[-20:])
                            stock_features[i, 4] = (closes[-1] - low_20) / (high_20 - low_20 + 1e-8)
            except Exception:
                pass

        # Market features (3 features)
        market_features = np.zeros(3, dtype=np.float32)
        # Compute market-level statistics from all stocks
        all_returns = stock_features[:, 1]  # 5-day returns
        valid_returns = all_returns[all_returns != 0]
        if len(valid_returns) > 0:
            market_features[0] = np.mean(valid_returns)  # Market return
            market_features[1] = np.std(valid_returns)   # Market volatility
            market_features[2] = np.mean(valid_returns > 0)  # Breadth (% stocks up)

        # Portfolio features (3 features)
        portfolio_features = self._get_portfolio_features()

        # Flatten stock features
        flat_stock_features = stock_features.flatten()

        return np.concatenate([flat_stock_features, market_features, portfolio_features]).astype(
            np.float32
        )

    def _get_portfolio_features(self) -> np.ndarray:
        features = np.zeros(3, dtype=np.float32)
        features[0] = self.cash / self.portfolio_value if self.portfolio_value > 0 else 1.0
        features[1] = len([p for p in self.positions.values() if p > 0]) / max(self.top_n, 1)
        features[2] = self.portfolio_value / self.initial_capital - 1.0  # cumulative return
        return features

    def _get_price(self, symbol: str, date: str) -> Optional[float]:
        df = self.price_data.get(symbol)
        if df is None or df.empty:
            return None
        date_str = str(date)[:10]
        row = df[df["date"].astype(str).str[:10] == date_str]
        return float(row["close"].values[0]) if not row.empty and "close" in row.columns else None

    def _calc_portfolio_value(self, date: str) -> float:
        """Calculate total portfolio value at current prices."""
        total = self.cash
        for symbol, shares in self.positions.items():
            if shares > 0:
                price = self._get_price(symbol, date)
                if price is not None:
                    total += shares * price
        return max(total, 0.0)

    def reset(self, seed: Optional[int] = None, options: Optional[Dict] = None) -> tuple:
        super().reset(seed=seed)
        self.current_step = self.lookback_days
        self.positions = {symbol: 0.0 for symbol in self.universe}
        self.cash = self.initial_capital
        self.portfolio_value = self.initial_capital
        self.daily_returns = []
        return self._get_state(self.current_step), {}

    def step(self, action: np.ndarray) -> tuple:
        dates = self._get_dates()
        if self.current_step >= len(dates):
            return self._get_state(self.current_step - 1), 0.0, True, False, {}

        current_date = dates[self.current_step]
        selected_indices = np.argsort(action)[-self.top_n:]
        selected_stocks = [self.universe[i] for i in selected_indices]

        prev_value = self.portfolio_value

        # Only rebalance if portfolio is empty or selection changed
        current_holdings = {s for s, qty in self.positions.items() if qty > 0}
        target_set = set(selected_stocks)
        n_trades = 0
        if not current_holdings or current_holdings != target_set:
            self._rebalance(selected_stocks, current_date)
            # Count actual trades (number of stocks that changed)
            n_trades = len(current_holdings.symmetric_difference(target_set))

        self.portfolio_value = self._calc_portfolio_value(current_date)

        current_return = (self.portfolio_value - prev_value) / prev_value if prev_value > 0 else 0.0
        self.daily_returns.append(current_return)

        reward = self._compute_reward(current_return, n_trades)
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
        """Sell positions not in target, buy target stocks with equal dollar allocation."""
        # Sell stocks no longer in target
        for symbol in list(self.positions.keys()):
            if symbol not in target_stocks and self.positions[symbol] > 0:
                price = self._get_price(symbol, date)
                if price:
                    self.cash += self.positions[symbol] * price * (1 - self.transaction_cost)
                    self.positions[symbol] = 0.0

        # Buy target stocks with equal allocation
        if target_stocks:
            # Calculate total available capital for allocation
            alloc_capital = self.cash * 0.95  # keep 5% cash buffer
            per_stock = alloc_capital / len(target_stocks)
            for symbol in target_stocks:
                price = self._get_price(symbol, date)
                if price and price > 0:
                    shares = per_stock / price
                    # Round down to nearest 100 (A-share lot size)
                    shares = (shares // 100) * 100
                    if shares > 0:
                        cost = shares * price * (1 + self.transaction_cost)
                        if cost <= self.cash:
                            self.positions[symbol] = shares
                            self.cash -= cost

    def _compute_reward(self, daily_return: float, n_trades: int) -> float:
        """Reward aligned with long-term compounding returns."""
        # Base reward: log return (encourages compounding)
        reward = np.log1p(daily_return) if daily_return > -1 else -10.0

        # Transaction cost penalty (linear with number of trades)
        # Each trade costs ~0.1% (buy + sell = 0.2% round trip)
        if n_trades > 0:
            reward -= n_trades * self.transaction_cost * 2.0  # buy + sell

        # Bonus for positive cumulative performance (encourages growth)
        if len(self.daily_returns) >= 20:
            recent = np.array(self.daily_returns[-20:])
            cum_ret = np.prod(1 + recent) - 1
            if cum_ret > 0.05:  # 5% in 20 days
                reward += 0.01 * cum_ret
            elif cum_ret < -0.1:  # penalize large drawdowns
                reward -= 0.05 * abs(cum_ret)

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
        drawdowns = (cumulative - running_max) / running_max
        max_drawdown = np.min(drawdowns) if len(drawdowns) > 0 else 0.0

        return {
            "total_return": float(total_return),
            "sharpe": float(sharpe),
            "max_drawdown": float(max_drawdown),
            "win_rate": float(np.mean(returns > 0)),
            "n_trades": len(returns),
        }

    def validate(self, model) -> Dict[str, float]:
        """Validate a trained model on test set (out-of-sample)."""
        if not self.test_dates:
            return {"test_return": 0.0, "test_sharpe": 0.0, "test_max_drawdown": 0.0}

        # Reset environment to test period
        self.current_step = 0
        self.positions = {symbol: 0.0 for symbol in self.universe}
        self.cash = self.initial_capital
        self.portfolio_value = self.initial_capital
        self.daily_returns = []

        # Run simulation on test dates
        for date in self.test_dates:
            state = self._get_state_for_date(date)
            action = model.predict(state, deterministic=True)[0]
            self._step_with_date(action, date)

        return {
            "test_return": float(np.prod(1 + np.array(self.daily_returns)) - 1),
            "test_sharpe": float((np.mean(self.daily_returns) - 0.02/252) / (np.std(self.daily_returns) + 1e-8) * np.sqrt(252)),
            "test_max_drawdown": float(np.min((np.cumprod(1 + np.array(self.daily_returns)) - np.maximum.accumulate(np.cumprod(1 + np.array(self.daily_returns)))) / np.maximum.accumulate(np.cumprod(1 + np.array(self.daily_returns))))) if len(self.daily_returns) > 0 else 0.0,
        }

    def _get_state_for_date(self, date: str) -> np.ndarray:
        """Get state for a specific date (for validation)."""
        if date not in self.factor_data.index.get_level_values(0):
            return np.zeros(self.state_dim, dtype=np.float32)

        factor_scores = np.zeros(self.n_stocks, dtype=np.float32)
        for i, symbol in enumerate(self.universe):
            try:
                score = self.factor_data.loc[(date, symbol), "score"]
                factor_scores[i] = float(score) if pd.notna(score) else 0.0
            except (KeyError, TypeError):
                factor_scores[i] = 0.0

        market_features = np.zeros(5, dtype=np.float32)
        portfolio_features = self._get_portfolio_features()
        return np.concatenate([factor_scores, market_features, portfolio_features]).astype(np.float32)

    def _step_with_date(self, action: np.ndarray, date: str):
        """Execute one step with a specific date (for validation)."""
        selected_indices = np.argsort(action)[-self.top_n:]
        selected_stocks = [self.universe[i] for i in selected_indices]

        prev_value = self.portfolio_value
        current_holdings = {s for s, qty in self.positions.items() if qty > 0}
        target_set = set(selected_stocks)
        if not current_holdings or current_holdings != target_set:
            self._rebalance(selected_stocks, date)

        self.portfolio_value = self._calc_portfolio_value(date)
        current_return = (self.portfolio_value - prev_value) / prev_value if prev_value > 0 else 0.0
        self.daily_returns.append(current_return)
