"""Strategies — strategy research framework.

Directory structure:
- framework/: Base classes, RL environments, trainers
- user/: User-created strategies (each .py file = one strategy)
"""

from backend.strategies.framework.base import BaseStrategy, StrategyResult, BacktestResult

__all__ = ["BaseStrategy", "StrategyResult", "BacktestResult"]
