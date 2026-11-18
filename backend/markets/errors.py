"""Errors shared by the market-data layer.

These live outside ``backend.factors`` because the indicator, strategy,
backtest and trading modules use the same market layer; the factor engine
re-exports them so its existing ``except MarketDataError`` clauses keep working.
"""

from __future__ import annotations


class MarketDataError(RuntimeError):
    """Market data is missing, unreachable or lacks permission."""


class UniverseError(ValueError):
    """The requested universe cannot be resolved."""


__all__ = ["MarketDataError", "UniverseError"]
