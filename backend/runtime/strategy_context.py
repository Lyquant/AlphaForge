"""Cross-sectional context for user-authored Python strategies.

A strategy runs once per rebalance date and returns target weights. It sees the
panel up to that date only, so there is no lookahead.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


class StrategyContext:
    def __init__(
        self,
        panels: dict[str, Any],
        dates: list[str],
        symbols: list[str],
        index: int,
        inputs: dict[str, Any],
    ):
        self._panels = panels
        self._dates = dates
        self._symbols = list(symbols)
        self._index = index
        self.inputs = inputs
        self.logs: list[str] = []
        self._frames: dict[str, pd.DataFrame] = {}

    @property
    def date(self) -> str:
        return self._dates[self._index]

    @property
    def symbols(self) -> list[str]:
        return list(self._symbols)

    @property
    def length(self) -> int:
        return self._index + 1

    def panel(self, field: str = "close") -> pd.DataFrame:
        """The cross-section of one field up to the current date, dates × symbols."""
        frame = self._frames.get(field)
        if frame is None:
            array = self._panels.get(field)
            if array is None:
                raise ValueError(
                    f"field '{field}' was not provided; declare requires=['panel:{field}']"
                )
            frame = pd.DataFrame(array, columns=self._symbols, index=pd.to_datetime(self._dates))
            self._frames[field] = frame
        return frame.iloc[: self._index + 1]

    def history(self, field: str = "close", bars: int | None = None) -> pd.DataFrame:
        frame = self.panel(field)
        return frame if bars is None else frame.iloc[-max(1, int(bars)) :]

    def normalize(
        self,
        weights: dict[str, Any] | pd.Series,
        *,
        max_weight: float | None = None,
        max_holdings: int | None = None,
    ) -> dict[str, float]:
        """Drop non-positive names, cap weights and keep the largest holdings."""
        if isinstance(weights, pd.Series):
            items = {str(key): float(value) for key, value in weights.items()}
        else:
            items = {str(key): float(value) for key, value in (weights or {}).items()}
        positive = {key: value for key, value in items.items() if np.isfinite(value) and value > 0}
        ordered = sorted(positive.items(), key=lambda pair: pair[1], reverse=True)
        if max_holdings is not None and int(max_holdings) > 0:
            ordered = ordered[: int(max_holdings)]
        if max_weight is not None and float(max_weight) > 0:
            ordered = [(key, min(value, float(max_weight))) for key, value in ordered]
        return dict(ordered)

    def log(self, message: Any) -> None:
        if len(self.logs) < 200:
            self.logs.append(str(message)[:500])


__all__ = ["StrategyContext"]
