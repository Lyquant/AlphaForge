"""Gymnasium intraday timing environment for RL training."""

import gymnasium as gym
from gymnasium import spaces
import numpy as np
import pandas as pd
from typing import Optional, Dict, List


class MinuteTimingEnv(gym.Env):
    """Environment for intraday timing decisions."""

    metadata = {"render_modes": ["human"]}

    def __init__(
        self,
        minute_data: pd.DataFrame,
        symbol: str,
        initial_cash: float = 100_000.0,
        position_limit: int = 1000,
        transaction_cost: float = 0.001,
        lookback_bars: int = 20,
    ):
        self.minute_data = minute_data
        self.symbol = symbol
        self.initial_cash = initial_cash
        self.position_limit = position_limit
        self.transaction_cost = transaction_cost
        self.lookback_bars = lookback_bars

        self.n_bars = len(minute_data)
        self.state_dim = lookback_bars * 5 + 3
        self.action_space = spaces.Discrete(9)
        self.observation_space = spaces.Box(
            low=-np.inf, high=np.inf, shape=(self.state_dim,), dtype=np.float32
        )

        self.current_step = lookback_bars
        self.position = 0
        self.cash = initial_cash
        self.entry_price = 0.0
        self.pnl_history: List[float] = []

    def _get_state(self, step: int) -> np.ndarray:
        if step < self.lookback_bars or step >= self.n_bars:
            return np.zeros(self.state_dim, dtype=np.float32)

        window = self.minute_data.iloc[step - self.lookback_bars : step]
        closes = window["close"].values

        returns = np.diff(closes) / closes[:-1]
        returns = np.pad(returns, (1, 0), "constant", constant_values=0)
        hl_range = (window["high"].values - window["low"].values) / closes
        volume = window["volume"].values
        vol_norm = volume / np.mean(volume) if np.mean(volume) > 0 else np.ones_like(volume)
        momentum = (closes - closes[0]) / closes[0]
        vwap = (window["close"].values * window["volume"].values).sum() / window[
            "volume"
        ].values.sum()
        vwap_dev = (closes - vwap) / vwap if vwap > 0 else np.zeros_like(closes)

        pos_features = np.zeros(3, dtype=np.float32)
        pos_features[0] = self.position / self.position_limit
        pos_features[1] = self.cash / self.initial_cash
        pos_features[2] = (
            (self._get_current_price(step) - self.entry_price) / self.entry_price
            if self.entry_price > 0
            else 0.0
        )

        return np.concatenate(
            [returns, hl_range, vol_norm, momentum, vwap_dev, pos_features]
        ).astype(np.float32)

    def _get_current_price(self, step: int) -> float:
        return float(self.minute_data.iloc[min(step, self.n_bars - 1)]["close"])

    def reset(self, seed: Optional[int] = None, options: Optional[Dict] = None) -> tuple:
        super().reset(seed=seed)
        self.current_step = self.lookback_bars
        self.position = 0
        self.cash = self.initial_cash
        self.entry_price = 0.0
        self.pnl_history = []
        return self._get_state(self.current_step), {}

    def step(self, action: int) -> tuple:
        if self.current_step >= self.n_bars - 1:
            return self._get_state(self.current_step), 0.0, True, False, {}

        current_price = self._get_current_price(self.current_step)
        action_type = action % 3
        size_bucket = action // 3
        size_map = {0: 0.1, 1: 0.3, 2: 0.6}
        size_ratio = size_map[size_bucket]

        reward = 0.0
        trade_info = {"action": "hold", "size": 0, "price": current_price}

        if action_type == 1:
            max_affordable = int(self.cash / (current_price * (1 + self.transaction_cost + 0.0005)))
            target_size = int(self.position_limit * size_ratio)
            buy_size = min(target_size, max_affordable, self.position_limit - self.position)
            if buy_size > 0:
                cost = buy_size * current_price * (1 + self.transaction_cost + 0.0005)
                self.cash -= cost
                if self.position == 0:
                    self.entry_price = current_price
                self.position += buy_size
                trade_info = {"action": "buy", "size": buy_size, "price": current_price}
        elif action_type == 2:
            target_size = int(self.position_limit * size_ratio)
            sell_size = min(target_size, self.position)
            if sell_size > 0 and self.position > 0:
                revenue = sell_size * current_price * (1 - self.transaction_cost - 0.0005)
                realized_pnl = sell_size * (current_price - self.entry_price)
                self.cash += revenue
                self.position -= sell_size
                self.pnl_history.append(realized_pnl)
                reward += realized_pnl / self.initial_cash
                trade_info = {
                    "action": "sell",
                    "size": sell_size,
                    "price": current_price,
                    "pnl": realized_pnl,
                }
                if self.position == 0:
                    self.entry_price = 0.0

        unrealized_pnl = (
            self.position * (current_price - self.entry_price) if self.position > 0 else 0.0
        )
        reward += 0.1 * unrealized_pnl / self.initial_cash

        self.current_step += 1
        done = self.current_step >= self.n_bars - 1

        return (
            self._get_state(self.current_step),
            float(reward),
            done,
            False,
            {
                "step": self.current_step,
                "price": current_price,
                "position": self.position,
                "cash": self.cash,
                "trade": trade_info,
                "unrealized_pnl": unrealized_pnl,
            },
        )

    def get_metrics(self) -> Dict[str, float]:
        total_pnl = sum(self.pnl_history)
        n_trades = len(self.pnl_history)
        return {
            "total_pnl": float(total_pnl),
            "return_pct": float(total_pnl / self.initial_cash * 100),
            "n_trades": n_trades,
            "win_rate": float(sum(1 for p in self.pnl_history if p > 0) / len(self.pnl_history))
            if self.pnl_history
            else 0.0,
        }
