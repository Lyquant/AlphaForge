"""Optuna hyperparameter search environment."""

import logging
import os
from pathlib import Path

import numpy as np

from config import MODEL_DIR, ensure_dirs

logger = logging.getLogger(__name__)


class OptunaEnv:
    """Hyperparameter optimization via Optuna for RL training.

    Runs a multi-trial Optuna study where each trial trains an RL agent
    with sampled hyperparameters and evaluates its performance.

    Expected params:
        n_trials: number of Optuna trials (default: 20)
        direction: "maximize" or "minimize" (default: "maximize")
        algorithm: "ppo" or "a2c" (default: "ppo")
        env_type: "selection" or "timing" (default: "selection")
        timesteps: timesteps per trial (default: 5000, kept low for speed)
        study_name: Optuna study name (default: "hpo_run")
        storage: Optuna storage URL (default: sqlite:///optuna.db)
        objective_metric: metric to optimize (default: "sharpe")
    """

    def __init__(self, run_id: str = ""):
        self.run_id = run_id or "hpo_001"
        ensure_dirs()

    def run(self, params: dict, data_path: str | None = None,
            progress_callback=None) -> tuple[dict, list[str]]:
        import optuna

        n_trials = params.get("n_trials", 20)
        direction = params.get("direction", "maximize")
        algorithm = params.get("algorithm", "ppo").upper()
        env_type = params.get("env_type", "selection")
        timesteps = params.get("timesteps", 5000)
        study_name = params.get("study_name", self.run_id)
        storage = params.get("storage", f"sqlite:///{self.run_id}_optuna.db")
        objective_metric = params.get("objective_metric", "sharpe")

        logger.info("OptunaEnv.run(trials=%d, algo=%s, env=%s, metric=%s)",
                     n_trials, algorithm, env_type, objective_metric)

        def objective(trial: optuna.Trial) -> float:
            """Single trial: sample hyperparameters, train RL agent, return metric."""
            # Sample hyperparameters
            lr = trial.suggest_float("learning_rate", 1e-5, 1e-3, log=True)
            n_steps = trial.suggest_categorical("n_steps", [256, 512, 1024, 2048])
            batch_size = trial.suggest_categorical("batch_size", [32, 64, 128, 256])
            n_epochs = trial.suggest_int("n_epochs", 3, 20)
            gamma = trial.suggest_float("gamma", 0.9, 0.999)
            gae_lambda = trial.suggest_float("gae_lambda", 0.8, 0.99)
            ent_coef = trial.suggest_float("entropy_coef", 0.0, 0.1)

            trial_params = {
                "learning_rate": lr,
                "n_steps": n_steps,
                "batch_size": batch_size,
                "n_epochs": n_epochs,
                "gamma": gamma,
                "gae_lambda": gae_lambda,
                "entropy_coef": ent_coef,
                "algorithm": algorithm.lower(),
                "env_type": env_type,
                "timesteps": timesteps,
                "universe": params.get("universe", ["000001.SZ", "000002.SZ", "000063.SZ"]),
                "n_stocks": params.get("n_stocks", 10),
                "top_n": params.get("top_n", 3),
                "transaction_cost": params.get("transaction_cost", 0.001),
            }

            # Train RL agent with these hyperparameters
            try:
                from stable_baselines3 import A2C, PPO
                from stable_baselines3.common.vec_env import DummyVecEnv

                model_class = {"PPO": PPO, "A2C": A2C}.get(algorithm, PPO)

                # Reuse same env creation logic as RLEnv
                gym_env = self._make_env(env_type, trial_params)
                if gym_env is None:
                    return -999.0

                vec_env = DummyVecEnv([lambda: gym_env])
                config = {
                    "learning_rate": lr,
                    "n_steps": n_steps,
                    "batch_size": batch_size,
                    "n_epochs": n_epochs,
                    "gamma": gamma,
                    "gae_lambda": gae_lambda,
                    "ent_coef": ent_coef,
                    "verbose": 0,
                }
                model = model_class("MlpPolicy", vec_env, **config)
                model.learn(total_timesteps=timesteps)

                env_metrics = gym_env.get_metrics() if hasattr(gym_env, "get_metrics") else {}
                value = env_metrics.get(objective_metric, 0.0)

                # Report trial metrics to Optuna
                trial.set_user_attr("total_return", env_metrics.get("total_return", 0.0))
                trial.set_user_attr("max_drawdown", env_metrics.get("max_drawdown", 0.0))
                trial.set_user_attr("algorithm", algorithm)

                vec_env.close()
                return value if value is not None else 0.0

            except Exception as e:
                logger.warning("Trial %d failed: %s", trial.number, e)
                return -999.0

        # Run Optuna study
        study = optuna.create_study(
            study_name=study_name,
            direction=direction,
            storage=storage,
            load_if_exists=True,
            sampler=optuna.samplers.TPESampler(seed=42),
        )

        study.optimize(
            objective,
            n_trials=n_trials,
            callbacks=[
                self._make_progress_callback(progress_callback, n_trials),
            ],
        )

        # Extract best trial
        best_trial = study.best_trial
        best_params = best_trial.params
        best_value = best_trial.value

        logger.info("OptunaEnv: best_value=%.4f, params=%s", best_value, best_params)

        # Save best model by retraining with best params
        artifact_path = self._retrain_best(best_params, algorithm, env_type, timesteps)

        metrics = {
            "best_value": best_value,
            "best_params": best_params,
            "n_trials": n_trials,
            "study_name": study_name,
            "objective_metric": objective_metric,
            "trial_history": [
                {"trial": t.number, "value": t.value, "params": t.params}
                for t in study.trials
            ],
        }

        return metrics, [artifact_path] if artifact_path else []

    def _make_progress_callback(self, progress_callback, n_trials):
        """Create Optuna callback that reports study progress."""
        def callback(study, trial):
            if progress_callback and n_trials > 0:
                pct = min(100, int((trial.number + 1) / n_trials * 100))
                try:
                    progress_callback(float(pct), stage="HPO", detail=f"Trial {trial.number+1}/{n_trials}")
                except Exception:
                    pass
        return callback

    @staticmethod
    def _make_env(env_type: str, params: dict):
        """Create gym environment for a trial."""
        try:
            if env_type == "selection":
                from envs.selection_env import StockSelectionEnv
                universe = params.get("universe", ["000001.SZ", "000002.SZ"])
                return StockSelectionEnv(
                    factor_data=None,  # synthetic data for HPO speed
                    price_data=None,
                    universe=universe,
                    top_n=params.get("top_n", 3),
                    initial_capital=1_000_000.0,
                    transaction_cost=params.get("transaction_cost", 0.001),
                )
            elif env_type == "timing":
                from envs.timing_env import MinuteTimingEnv
                import pandas as pd
                n_bars = 500
                dates = pd.date_range(end=pd.Timestamp.today(), periods=n_bars, freq="5min")
                import pandas as pd
                df = pd.DataFrame({
                    "symbol": ["000001.SZ"] * n_bars,
                    "datetime": dates,
                    "open": np.cumsum(np.random.randn(n_bars) * 0.01) + 10,
                    "high": np.cumsum(np.random.randn(n_bars) * 0.01) + 10.05,
                    "low": np.cumsum(np.random.randn(n_bars) * 0.01) + 9.95,
                    "close": np.cumsum(np.random.randn(n_bars) * 0.01) + 10,
                    "volume": np.random.randint(1e4, 1e6, n_bars),
                    "amount": np.random.randint(1e5, 1e7, n_bars),
                })
                return MinuteTimingEnv(
                    minute_data=df,
                    symbol="000001.SZ",
                    initial_cash=100_000.0,
                    position_limit=1000,
                    transaction_cost=0.001,
                )
        except Exception as e:
            logger.error("Failed to make env: %s", e)
        return None

    def _retrain_best(self, best_params: dict, algorithm: str, env_type: str,
                      timesteps: int) -> str:
        """Retrain with best hyperparameters and save model."""
        try:
            from stable_baselines3 import A2C, PPO
            from stable_baselines3.common.vec_env import DummyVecEnv

            model_class = {"PPO": PPO, "A2C": A2C}.get(algorithm, PPO)
            gym_env = self._make_env(env_type, best_params)
            if gym_env is None:
                return ""

            vec_env = DummyVecEnv([lambda: gym_env])
            config = {
                "learning_rate": best_params.get("learning_rate", 3e-4),
                "n_steps": best_params.get("n_steps", 2048),
                "batch_size": best_params.get("batch_size", 64),
                "n_epochs": best_params.get("n_epochs", 10),
                "gamma": best_params.get("gamma", 0.99),
                "gae_lambda": best_params.get("gae_lambda", 0.95),
                "ent_coef": best_params.get("entropy_coef", 0.0),
                "verbose": 0,
            }
            model = model_class("MlpPolicy", vec_env, **config)
            model.learn(total_timesteps=timesteps)

            artifact_path = str(MODEL_DIR / f"{self.run_id}_best.pt")
            model.save(artifact_path)
            vec_env.close()
            logger.info("Best model saved to %s", artifact_path)
            return artifact_path
        except Exception as e:
            logger.error("Failed to retrain best: %s", e)
            return ""
