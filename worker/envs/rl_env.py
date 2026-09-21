"""RL training environment using stable-baselines3 (PPO/A2C/DQN)."""

import logging
import os
from pathlib import Path

import numpy as np
import pandas as pd

from config import MODEL_DIR, ensure_dirs

logger = logging.getLogger(__name__)


class _TrainingCallback:
    """Callback that emits per-step metrics during SB3 training."""

    def __init__(self, progress_callback=None):
        self.progress_callback = progress_callback
        self.step = 0
        self.total_steps = 0
        self.losses = []
        self.rewards = []
        self.episode_rewards = []
        self._current_ep_reward = 0.0

    def on_step(self, locals_dict: dict, globals_dict: dict) -> bool:
        self.step += 1
        # Extract loss from the model
        if 'loss' in locals_dict:
            self.losses.append(float(locals_dict['loss']))
        return True

    def on_rollout_end(self, locals_dict: dict):
        # Capture rollout metrics
        if 'rollout/ep_rew_mean' in locals_dict:
            self.rewards.append(float(locals_dict['rollout/ep_rew_mean']))

    def on_training_end(self):
        pass

    def get_metrics(self) -> dict:
        return {
            "loss_curve": self.losses,
            "reward_curve": self.rewards,
            "total_steps": self.step,
        }


class RLEnv:
    """Reinforcement learning training via stable-baselines3."""

    def __init__(self, run_id: str = ""):
        self.run_id = run_id or "run_001"
        ensure_dirs()

    def run(self, params: dict, data_path: str | None = None, progress_callback=None) -> tuple[dict, list[str]]:
        from stable_baselines3 import A2C, PPO
        from stable_baselines3.common.callbacks import BaseCallback

        algorithm = params.get("algorithm", "ppo").upper()
        model_class = {"PPO": PPO, "A2C": A2C}.get(algorithm, PPO)
        timesteps = params.get("timesteps", 10000)
        env_type = params.get("env_type", "selection")

        logger.info("RLEnv.run(algorithm=%s, env_type=%s, timesteps=%d)", algorithm, env_type, timesteps)

        gym_env = self._make_env(env_type, data_path, params)
        if gym_env is None:
            return {"sharpe": 0.0, "error": "env_creation_failed"}, []

        # Create callback for per-step metrics
        callback = _TrainingCallback(progress_callback=progress_callback)

        class _ProgressCallback(BaseCallback):
            """SB3 callback that tracks training progress and reports metrics."""

            def __init__(self, cb, total_steps, progress_cb):
                super().__init__(verbose=0)
                self._cb = cb
                self._total = total_steps
                self._progress_cb = progress_cb

            def _on_step(self) -> bool:
                return self._cb.on_step(self.locals, self.globals)

            def _on_rollout_end(self):
                self._cb.on_rollout_end(self.locals)
                # Report progress percentage with stage info
                if self._progress_cb and self._total > 0:
                    pct = min(100, int(self.num_timesteps / self._total * 100))
                    detail = f"Training {self.num_timesteps}/{self._total} steps"
                    try:
                        self._progress_cb(float(pct), stage="Training", detail=detail)
                    except Exception:
                        pass

            def _on_training_end(self):
                self._cb.on_training_end()

        sb3_callback = _ProgressCallback(callback, timesteps, progress_callback)

        obs_dim = gym_env.observation_space.shape[0]
        # Handle both Box (continuous) and Discrete (categorical) action spaces
        if hasattr(gym_env.action_space, "shape") and gym_env.action_space.shape:
            action_dim = gym_env.action_space.shape[0]
        else:
            action_dim = gym_env.action_space.n

        # Build algorithm-specific config
        config = {
            "learning_rate": params.get("learning_rate", 3e-4),
            "n_steps": params.get("n_steps", 2048),
            "gamma": params.get("gamma", 0.99),
            "verbose": 0,
        }
        # PPO-specific params (A2C doesn't support these)
        if algorithm == "PPO":
            config["batch_size"] = params.get("batch_size", 64)
            config["n_epochs"] = params.get("n_epochs", 10)

        from stable_baselines3.common.vec_env import DummyVecEnv
        vec_env = DummyVecEnv([lambda: gym_env])
        model = model_class("MlpPolicy", vec_env, **config)
        model.learn(total_timesteps=timesteps, callback=sb3_callback)

        env_metrics = gym_env.get_metrics() if hasattr(gym_env, "get_metrics") else {}
        training_metrics = callback.get_metrics()

        # Validate on test set if available
        test_metrics = {}
        if hasattr(gym_env, "validate") and hasattr(gym_env, "test_dates") and gym_env.test_dates:
            try:
                from stable_baselines3.common.vec_env import DummyVecEnv
                test_env = DummyVecEnv([lambda: gym_env])
                test_model = model_class("MlpPolicy", test_env, **config)
                test_model.set_parameters(model.get_parameters())
                test_metrics = gym_env.validate(test_model)
                test_env.close()
            except Exception as e:
                logger.warning("Validation failed: %s", e)

        # Include data info in metrics for traceability
        data_info = params.get("_data", {})
        metrics = {
            "sharpe": env_metrics.get("sharpe", 0.0),
            "total_return": env_metrics.get("total_return", 0.0),
            "max_drawdown": env_metrics.get("max_drawdown", 0.0),
            "algorithm": algorithm,
            "timesteps": timesteps,
            "obs_dim": obs_dim,
            "action_dim": action_dim,
            # Per-step training curves
            "loss_curve": training_metrics["loss_curve"],
            "reward_curve": training_metrics["reward_curve"],
            "training_steps": training_metrics["total_steps"],
            # Validation metrics (out-of-sample)
            "test_return": test_metrics.get("test_return", 0.0),
            "test_sharpe": test_metrics.get("test_sharpe", 0.0),
            "test_max_drawdown": test_metrics.get("test_max_drawdown", 0.0),
            # Data traceability
            "data_universe": data_info.get("universe", []),
            "data_n_stocks": data_info.get("n_stocks", 0),
            "data_date_range": data_info.get("date_range", {}),
            "data_rows": data_info.get("rows", 0),
        }

        artifact_path = str(MODEL_DIR / f"{self.run_id}.pt")
        model.save(artifact_path)
        logger.info("RLEnv: model saved to %s", artifact_path)

        vec_env.close()
        return metrics, [artifact_path]

    @staticmethod
    def _make_env(env_type: str, data_path: str | None, params: dict):
        try:
            if env_type == "selection":
                return _make_selection_env(data_path, params)
            elif env_type == "timing":
                return _make_timing_env(data_path, params)
            else:
                return _make_selection_env(data_path, params)
        except Exception as e:
            logger.error("Failed to make env: %s", e)
            return None


def _fetch_daily_bars(sym: str, limit: int = 2000) -> pd.DataFrame | None:
    """Fetch daily bars from backend PostgreSQL API (up to ~8 years)."""
    server_url = os.environ.get("SERVER_URL", "")
    if not server_url:
        return None
    try:
        import httpx
        token = os.environ.get("WORKER_SECRET", "")
        headers = {"X-Worker-Token": token} if token else {}
        resp = httpx.get(
            f"{server_url}/api/data/history/daily",
            params={"symbol": sym, "limit": limit},
            headers=headers,
            timeout=30,
        )
        if resp.status_code == 200:
            bars = resp.json()
            if bars and isinstance(bars, list) and len(bars) > 0:
                df = pd.DataFrame(bars)
                df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
                return df
    except Exception:
        pass
    return None


def _build_env_data(universe: list[str]) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]] | None:
    """Build factor_data (MultiIndex) and price_data (dict) from backend API."""
    all_dfs = []
    price_data = {}
    data_range = {"min": None, "max": None}
    for sym in universe:
        bar_df = _fetch_daily_bars(sym, limit=2000)
        if bar_df is None or bar_df.empty:
            continue
        price_data[sym] = bar_df[["date", "close"]].copy()

        # Compute predictive features
        close = bar_df["close"].astype(float)
        volume = bar_df.get("volume", pd.Series(1, index=bar_df.index)).astype(float)

        # Rolling returns (predictive signal)
        ret_5 = close.pct_change(5)
        ret_10 = close.pct_change(10)
        ret_20 = close.pct_change(20)

        # Volatility (risk signal)
        vol_20 = close.pct_change().rolling(20).std()

        # Volume trend
        vol_ma5 = volume.rolling(5).mean()
        vol_ma20 = volume.rolling(20).mean()
        vol_trend = vol_ma5 / (vol_ma20 + 1e-8)

        # Composite score (momentum + volume)
        score = (ret_5 * 0.3 + ret_10 * 0.3 + ret_20 * 0.2 - vol_20 * 0.1 + vol_trend * 0.1)
        score = (score - score.mean()) / (score.std() + 1e-8)

        factor_df = bar_df.copy()
        factor_df["instrument"] = sym
        factor_df["score"] = score.fillna(0)
        all_dfs.append(factor_df[["date", "instrument", "score"]])

    if not all_dfs:
        return None
    df = pd.concat(all_dfs, ignore_index=True)
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")

    # Track data range
    dates = pd.to_datetime(df["date"])
    data_range = {"min": dates.min().strftime("%Y-%m-%d"), "max": dates.max().strftime("%Y-%m-%d")}

    df = df.set_index(["date", "instrument"])
    return df, price_data, data_range


def _make_synthetic_data(universe: list[str]) -> tuple[pd.DataFrame, dict[str, pd.DataFrame], dict]:
    """Generate synthetic factor + price data as last resort."""
    dates = pd.bdate_range(end=pd.Timestamp.today(), periods=200).strftime("%Y-%m-%d").tolist()
    all_dfs = []
    price_data = {}
    for sym in universe:
        close = np.cumsum(np.random.randn(len(dates)) * 0.02 + 0.0005) + 10
        price_data[sym] = pd.DataFrame({"date": dates, "close": close})
        all_dfs.append(pd.DataFrame({
            "date": dates, "instrument": sym,
            "score": (close - close.mean()) / close.std() if close.std() > 0 else np.random.randn(len(dates)),
        }))
    df = pd.concat(all_dfs, ignore_index=True)
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    data_range = {"min": dates[0], "max": dates[-1], "synthetic": True}
    df = df.set_index(["date", "instrument"])
    return df, price_data, data_range


def _make_selection_env(data_path, params):
    from envs.selection_env import StockSelectionEnv

    universe = params.get("universe", ["000001.SZ", "000002.SZ", "000063.SZ", "600000.SH", "600036.SH"])

    result = _build_env_data(universe)
    if result is None:
        logger.warning("No bars from backend API, falling back to synthetic data")
        df, price_data, data_range = _make_synthetic_data(universe)
    else:
        df, price_data, data_range = result

    # Store data info in params for traceability
    params["_data"] = {
        "universe": universe,
        "n_stocks": len(universe),
        "date_range": data_range,
        "rows": len(df),
    }

    return StockSelectionEnv(
        factor_data=df,
        price_data=price_data,
        universe=universe,
        top_n=params.get("top_n", 3),
        initial_capital=params.get("initial_capital", 1_000_000.0),
        transaction_cost=params.get("transaction_cost", 0.001),
        lookback_days=params.get("lookback_days", 20),
    )


def _make_timing_env(data_path, params):
    from envs.timing_env import MinuteTimingEnv

    n_bars = params.get("n_bars", 1000)
    symbol = params.get("symbol", "000001.SZ")
    dates = pd.date_range(end=pd.Timestamp.today(), periods=n_bars, freq="5min")

    df = pd.DataFrame({
        "symbol": [symbol] * n_bars,
        "datetime": dates,
        "open": np.cumsum(np.random.randn(n_bars) * 0.01 + 0.0001) + 10,
        "high": np.cumsum(np.random.randn(n_bars) * 0.01 + 0.0001) + 10.05,
        "low": np.cumsum(np.random.randn(n_bars) * 0.01 + 0.0001) + 9.95,
        "close": np.cumsum(np.random.randn(n_bars) * 0.01 + 0.0001) + 10,
        "volume": np.random.randint(1e4, 1e6, n_bars),
        "amount": np.random.randint(1e5, 1e7, n_bars),
    })

    return MinuteTimingEnv(
        minute_data=df,
        symbol=symbol,
        initial_cash=params.get("initial_cash", 100_000.0),
        position_limit=params.get("position_limit", 1000),
        transaction_cost=params.get("transaction_cost", 0.001),
    )
