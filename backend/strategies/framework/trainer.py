"""RL training pipeline for dual-layer strategy.

Uses stable-baselines3 (PPO) for both selection and timing environments.
"""

import logging
from typing import Dict, Any, List
from pathlib import Path
from datetime import datetime

import numpy as np

from backend.strategies.framework.selection_env import StockSelectionEnv
from backend.strategies.framework.timing_env import MinuteTimingEnv

logger = logging.getLogger(__name__)


class DualRLTrainer:
    """Trainer for dual-layer RL strategy using stable-baselines3."""

    def __init__(self, config: Dict[str, Any], output_dir: Path = None):
        self.config = config
        self.output_dir = output_dir or Path(__file__).parent.parent.parent / "data" / "rl_models"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.selection_model = None
        self.timing_model = None
        self.training_history: List[Dict] = []

    def train_selection(
        self, factor_data, price_data, universe, n_episodes: int = 100
    ) -> Dict[str, List[float]]:
        """Train selection layer with PPO."""
        from stable_baselines3 import PPO

        sel_config = self.config.get("selection", {})
        env = StockSelectionEnv(
            factor_data=factor_data,
            price_data=price_data,
            universe=universe,
            top_n=sel_config.get("top_n", 3),
            transaction_cost=sel_config.get("transaction_cost", 0.001),
            lookback_days=sel_config.get("lookback_days", 20),
        )

        self.selection_model = PPO(
            "MlpPolicy",
            env,
            learning_rate=sel_config.get("lr", 3e-4),
            gamma=sel_config.get("gamma", 0.99),
            clip_range=sel_config.get("clip_epsilon", 0.2),
            verbose=0,
        )
        self.selection_model.learn(total_timesteps=n_episodes * len(universe))

        history = {"episode_return": [], "sharpe": [], "max_drawdown": []}
        for ep in range(n_episodes):
            env.reset()
            done = False
            ep_reward = 0.0
            while not done:
                action, _ = self.selection_model.predict(env.observation_space.sample(), deterministic=False)
                _, reward, done, _, info = env.step(action)
                ep_reward += reward
            metrics = env.get_metrics()
            history["episode_return"].append(ep_reward)
            history["sharpe"].append(metrics.get("sharpe", 0))
            history["max_drawdown"].append(metrics.get("max_drawdown", 0))
            self.training_history.append({"episode": ep, "type": "selection", "return": ep_reward})

        return history

    def train_timing(
        self, minute_data, symbol: str, n_episodes: int = 100
    ) -> Dict[str, List[float]]:
        """Train timing layer with PPO."""
        from stable_baselines3 import PPO

        timing_config = self.config.get("timing", {})
        env = MinuteTimingEnv(
            minute_data=minute_data,
            symbol=symbol,
            initial_cash=timing_config.get("initial_cash", 100_000.0),
            transaction_cost=timing_config.get("transaction_cost", 0.001),
            lookback_bars=timing_config.get("lookback_bars", 20),
        )

        self.timing_model = PPO(
            "MlpPolicy",
            env,
            learning_rate=timing_config.get("lr", 1e-4),
            gamma=timing_config.get("gamma", 0.99),
            verbose=0,
        )
        self.timing_model.learn(total_timesteps=n_episodes * 240)  # ~1 trading day in minutes

        history = {"episode_pnl": [], "win_rate": [], "n_trades": []}
        for ep in range(n_episodes):
            env.reset()
            done = False
            ep_pnl = 0.0
            while not done:
                action, _ = self.timing_model.predict(env.observation_space.sample(), deterministic=False)
                _, reward, done, _, info = env.step(action)
                ep_pnl += reward
            metrics = env.get_metrics()
            history["episode_pnl"].append(ep_pnl)
            history["win_rate"].append(metrics.get("win_rate", 0))
            history["n_trades"].append(metrics.get("n_trades", 0))
            self.training_history.append({"episode": ep, "type": "timing", "pnl": ep_pnl})

        return history

    def save_models(self, prefix: str = ""):
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        if self.selection_model:
            path = str(self.output_dir / f"{prefix}selection_{timestamp}")
            self.selection_model.save(path)
        if self.timing_model:
            path = str(self.output_dir / f"{prefix}timing_{timestamp}")
            self.timing_model.save(path)
        logger.info(f"Saved models to {self.output_dir}")

    def load_models(self, selection_path: str, timing_path: str):
        from stable_baselines3 import PPO
        if selection_path:
            self.selection_model = PPO.load(selection_path)
        if timing_path:
            self.timing_model = PPO.load(timing_path)
        logger.info("Loaded models")
