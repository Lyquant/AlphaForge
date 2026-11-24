"""Universe resolution for the factor engine.

The single implementation lives in ``backend.markets.universes`` (market,
universe, interval aware). This module keeps the old engine-facing signature
and maps it onto that resolver so the two cannot drift apart again.
"""

from __future__ import annotations

from datetime import date

from backend.markets import universes


def resolve_universe(market: str, start: date, end: date) -> list[str]:
    """Resolve the legacy ``all`` / ``stocks`` / ``csi300`` names for cn_a."""
    name = "csi300" if market == "csi300" else "stocks"
    return universes.resolve("cn_a", name, "1d", start, end)


def clear_cache() -> None:
    universes.clear_cache()


__all__ = ["clear_cache", "resolve_universe"]
