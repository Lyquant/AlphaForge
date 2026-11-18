"""Errors raised by the factor engine."""

from __future__ import annotations


class ExpressionError(ValueError):
    """The expression text is invalid or uses an unsupported operator/field."""


class MarketDataError(RuntimeError):
    """The market-data database is missing, unreachable or lacks permission."""


class UniverseError(ValueError):
    """The requested universe cannot be resolved."""


class ComputeCancelled(RuntimeError):
    """The running compute job was cancelled."""
