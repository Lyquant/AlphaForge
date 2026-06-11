"""Strategy base class — unified interface for all strategy types.

All strategies implement this interface:
- RL strategies (selection, timing)
- ML ranking strategies (LightGBM, XGBoost)
- Factor portfolio strategies

Usage:
    class MyStrategy(BaseStrategy):
        def train(self, params): ...
        def predict(self, data): ...
        def backtest(self, data): ...
"""

import json
import logging
import pickle
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class StrategyResult:
    """Result from strategy prediction."""
    date: str
    weights: dict  # {symbol: weight}
    metadata: dict = field(default_factory=dict)


@dataclass
class BacktestResult:
    """Result from backtesting a strategy."""
    strategy_name: str
    total_return: float = 0.0
    annual_return: float = 0.0
    sharpe_ratio: float = 0.0
    max_drawdown: float = 0.0
    win_rate: float = 0.0
    total_trades: int = 0
    avg_turnover: float = 0.0
    daily_returns: list = field(default_factory=list)
    trade_log: list = field(default_factory=list)
    metrics: dict = field(default_factory=dict)


class BaseStrategy(ABC):
    """Base class for all trading strategies.

    Subclasses must implement:
    - train(): Train the strategy model
    - predict(): Generate trading signals
    """

    def __init__(
        self,
        name: str,
        strategy_type: str = "base",
        model_path: str | Path | None = None,
    ):
        self.name = name
        self.strategy_type = strategy_type
        self.model_path = Path(model_path) if model_path else None
        self._is_trained = False
        self._params = {}

    @abstractmethod
    def train(self, params: dict) -> dict:
        """Train the strategy model.

        Args:
            params: Training parameters (hyperparams, data config, etc.)

        Returns:
            Training metrics dict
        """
        pass

    @abstractmethod
    def predict(self, data) -> StrategyResult:
        """Generate trading signals from backend.data_sources.

        Args:
            data: Input data (factors, prices, features)

        Returns:
            StrategyResult with weights per symbol
        """
        pass

    def backtest(
        self,
        data,
        start_date: str = None,
        end_date: str = None,
        initial_capital: float = 1_000_000,
        transaction_cost: float = 0.001,
    ) -> BacktestResult:
        """Backtest the strategy.

        Default implementation uses predict + simple portfolio simulation.
        Subclasses can override for custom backtest logic.
        """
        from backend.backtest.engine import run_factor_backtest

        result = BacktestResult(strategy_name=self.name)

        if not self._is_trained:
            logger.warning(f"Strategy {self.name} not trained, running untrained backtest")

        # Delegate to the backtest engine
        try:
            bt_result = run_factor_backtest(
                data=data,
                start_date=start_date,
                end_date=end_date,
                initial_capital=initial_capital,
                transaction_cost=transaction_cost,
                signal_fn=self.predict if self._is_trained else None,
            )
            result.__dict__.update({k: v for k, v in bt_result.items() if hasattr(result, k)})
        except Exception as e:
            logger.error(f"Backtest failed for {self.name}: {e}")
            result.metrics["error"] = str(e)

        return result

    def save(self, path: str | Path = None):
        """Save strategy model to disk as config.json + model.pkl."""
        path = Path(path) if path else self.model_path
        if path is None:
            raise ValueError("No path specified for saving")
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)

        # Save metadata as JSON
        config = {
            "name": self.name,
            "strategy_type": self.strategy_type,
            "params": self._params,
            "is_trained": self._is_trained,
            "saved_at": datetime.utcnow().isoformat(),
        }
        config_path = path.with_suffix(".json")
        config_path.write_text(json.dumps(config, indent=2))

        # Save model weights via pickle (subclass overrides _get_model_state / _load_model_state)
        model_path = path.with_suffix(".pkl")
        try:
            state = self._get_model_state()
            if state is not None:
                with open(model_path, "wb") as f:
                    pickle.dump(state, f)
        except Exception as e:
            logger.warning(f"Could not serialize model state for {self.name}: {e}")

        logger.info(f"Saved strategy {self.name} to {path.parent}/")

    def load(self, path: str | Path = None):
        """Load strategy model from disk."""
        path = Path(path) if path else self.model_path
        if path is None:
            raise ValueError("No path specified for loading")

        config_path = path.with_suffix(".json")
        model_path = path.with_suffix(".pkl")

        if not config_path.exists():
            raise FileNotFoundError(f"Strategy config not found: {config_path}")

        config = json.loads(config_path.read_text())
        self.name = config.get("name", self.name)
        self._params = config.get("params", {})
        self._is_trained = config.get("is_trained", False)

        if model_path.exists():
            # SECURITY: pickle.load can execute arbitrary code if the .pkl file
            # was crafted by an attacker. Mitigation: only load files from the
            # trusted strategies/ directory (not user-uploadable). Long-term:
            # migrate to torch.load(weights_only=True) or safetensors format.
            try:
                with open(model_path, "rb") as f:
                    state = pickle.load(f)
                self._load_model_state(state)
            except Exception as e:
                logger.warning(f"Could not deserialize model state for {self.name}: {e}")

        self.model_path = path
        logger.info(f"Loaded strategy {self.name} from {path.parent}/")

    def _get_model_state(self):
        """Override in subclass to return serializable model state (weights, etc.)."""
        return None

    def _load_model_state(self, state):
        """Override in subclass to restore model state from serialized data."""
        self._is_trained = True

    @property
    def is_trained(self) -> bool:
        return self._is_trained

    @property
    def params(self) -> dict:
        return self._params.copy()

    def __repr__(self):
        return (
            f"{self.__class__.__name__}("
            f"name='{self.name}', "
            f"type='{self.strategy_type}', "
            f"trained={self._is_trained}"
            f")"
        )
