"""Output collection for a sandboxed script run.

A run returns series, plot metadata, drawings and alerts. Everything is bounded:
a runaway script fails its run instead of growing the response without limit.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

PANELS = ("overlay", "subpanel")


class OutputError(ValueError):
    """Raised when a script exceeds an output limit or writes a bad value."""


@dataclass(frozen=True)
class OutputLimits:
    max_series: int = 32
    max_points: int = 20_000
    max_drawings: int = 2_000
    max_alerts: int = 1_000


def _number(value: Any) -> float:
    if value is None:
        return math.nan
    number = float(value)
    if math.isinf(number):
        return math.nan
    return number


class OutputCollector:
    def __init__(self, size: int, limits: OutputLimits | None = None):
        self.size = size
        self.limits = limits or OutputLimits()
        self.index = 0
        self.series: dict[str, list[float]] = {}
        self.plots: dict[str, dict[str, Any]] = {}
        self.objects: dict[str, dict[str, Any]] = {}
        self._order: list[str] = []
        self._counters: dict[str, int] = {}
        self.alerts: list[dict[str, Any]] = []
        self.truncated = False

    def plot(
        self,
        name: str,
        value: Any,
        *,
        panel: str = "overlay",
        color: str | None = None,
        style: str = "line",
        width: int = 1,
    ) -> None:
        if not isinstance(name, str) or not name.strip() or len(name) > 64:
            raise OutputError("plot name must be a non-empty string of at most 64 characters")
        if panel not in PANELS:
            raise OutputError(f"panel must be one of {', '.join(PANELS)}")
        if name not in self.series:
            if len(self.series) >= self.limits.max_series:
                raise OutputError(f"at most {self.limits.max_series} series per run")
            self.series[name] = [math.nan] * self.size
            self.plots[name] = {
                "name": name,
                "panel": panel,
                "color": color,
                "style": style,
                "width": width,
            }
        self.series[name][self.index] = _number(value)

    def alert(self, message: str, when: Any = True) -> None:
        if not when:
            return
        if len(self.alerts) >= self.limits.max_alerts:
            self.truncated = True
            return
        self.alerts.append({"index": self.index, "message": str(message)[:500]})

    def add_object(self, kind: str, payload: dict[str, Any]) -> str:
        while len(self.objects) >= self.limits.max_drawings and self._order:
            oldest = self._order.pop(0)
            self.objects.pop(oldest, None)
            self.truncated = True
        counter = self._counters.get(kind, 0) + 1
        self._counters[kind] = counter
        object_id = f"{kind}_{counter}"
        self.objects[object_id] = {"kind": kind, "id": object_id, **payload}
        self._order.append(object_id)
        return object_id

    def update_object(self, object_id: str, payload: dict[str, Any]) -> None:
        if object_id not in self.objects:
            raise OutputError(f"unknown drawing '{object_id}'")
        self.objects[object_id].update(payload)

    def delete_object(self, object_id: str) -> None:
        if object_id in self.objects:
            self.objects.pop(object_id, None)
            self._order.remove(object_id)

    def table_cell(
        self,
        table_id: str,
        row: int,
        column: int,
        text: Any = "",
        **style: Any,
    ) -> None:
        table = self.objects.get(table_id)
        if table is None or table.get("kind") != "table":
            raise OutputError(f"'{table_id}' is not a table")
        cells = table.setdefault("cells", {})
        cells[f"{int(row)},{int(column)}"] = {"text": str(text)[:200], **style}

    def result(self) -> dict[str, Any]:
        series = {
            name: [None if math.isnan(value) else value for value in values]
            for name, values in self.series.items()
        }
        return {
            "series": series,
            "plots": list(self.plots.values()),
            "drawings": list(self.objects.values()),
            "alerts": self.alerts,
            "truncated": self.truncated,
        }


__all__ = ["OutputCollector", "OutputError", "OutputLimits", "PANELS"]
