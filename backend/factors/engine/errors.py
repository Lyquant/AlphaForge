"""Errors raised by the factor engine.

Market-level errors are defined in ``backend.markets.errors`` and re-exported
here so every existing ``except MarketDataError`` / ``except UniverseError``
clause keeps working unchanged.
"""

from __future__ import annotations

from backend.markets.errors import MarketDataError, UniverseError


class ExpressionError(ValueError):
    """The expression text is invalid or uses an unsupported operator/field."""


class ComputeCancelled(RuntimeError):
    """The running compute job was cancelled."""


__all__ = ["ComputeCancelled", "ExpressionError", "MarketDataError", "UniverseError"]
