"""Canonical market-data provider protocol.

A provider fetches raw data and returns the platform's bar contract. The
orchestration layer (``markets.history``) does not branch on provider keys.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

import pandas as pd


@dataclass(frozen=True)
class BarRequest:
    market: str
    symbol: str
    start: date
    end: date
    interval: str = "1d"
    exchange_id: str = ""
    meta: dict = field(default_factory=dict)


class BarProvider(Protocol):
    key: str
    markets: tuple[str, ...]
    intervals: tuple[str, ...]

    def fetch_bars(self, request: BarRequest) -> pd.DataFrame: ...

    def list_instruments(self, market: str, limit: int) -> list[dict]: ...


__all__ = ["BarProvider", "BarRequest"]
