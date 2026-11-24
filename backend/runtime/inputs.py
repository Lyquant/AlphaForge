"""Typed inputs for user-authored Python indicators.

The schema is serialized to the API and drives the frontend form, so adding an
input never requires a frontend change.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SOURCES = ("open", "high", "low", "close", "hl2", "hlc3", "ohlc4", "volume")
KINDS = (
    "int",
    "float",
    "bool",
    "string",
    "source",
    "color",
    "enum",
    "symbol",
    "timeframe",
    "session",
)


class InputError(ValueError):
    """Raised when a declared input or a supplied value is invalid."""


@dataclass(frozen=True)
class Input:
    name: str
    kind: str
    label: str
    default: Any
    minimum: float | None = None
    maximum: float | None = None
    step: float | None = None
    options: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "label": self.label,
            "default": self.default,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "step": self.step,
            "options": list(self.options),
        }

    def coerce(self, value: Any) -> Any:
        if value is None:
            value = self.default
        try:
            if self.kind == "int":
                integer = int(float(value))
                if self.minimum is not None:
                    integer = max(int(self.minimum), integer)
                if self.maximum is not None:
                    integer = min(int(self.maximum), integer)
                return integer
            if self.kind == "float":
                decimal = float(value)
                if self.minimum is not None:
                    decimal = max(float(self.minimum), decimal)
                if self.maximum is not None:
                    decimal = min(float(self.maximum), decimal)
                return decimal
            if self.kind == "bool":
                return bool(value)
        except (TypeError, ValueError):
            raise InputError(f"input '{self.name}' must be a number") from None
        text = str(value)
        if self.kind == "source" and text not in SOURCES:
            raise InputError(f"input '{self.name}' must be one of {', '.join(SOURCES)}")
        if self.kind == "enum" and text not in self.options:
            raise InputError(f"input '{self.name}' must be one of {', '.join(self.options)}")
        return text

    @classmethod
    def int(
        cls,
        name: str,
        label: str,
        default: int,
        minimum: int | None = None,
        maximum: int | None = None,
        step: int = 1,
    ) -> Input:
        return cls(name, "int", label, default, minimum, maximum, step)

    @classmethod
    def float(
        cls,
        name: str,
        label: str,
        default: float,
        minimum: float | None = None,
        maximum: float | None = None,
        step: float = 0.1,
    ) -> Input:
        return cls(name, "float", label, default, minimum, maximum, step)

    @classmethod
    def bool(cls, name: str, label: str, default: bool = False) -> Input:
        return cls(name, "bool", label, default)

    @classmethod
    def string(cls, name: str, label: str, default: str = "") -> Input:
        return cls(name, "string", label, default)

    @classmethod
    def source(cls, name: str, label: str, default: str = "close") -> Input:
        return cls(name, "source", label, default)

    @classmethod
    def color(cls, name: str, label: str, default: str = "#3b82f6") -> Input:
        return cls(name, "color", label, default)

    @classmethod
    def enum(cls, name: str, label: str, default: str, options: tuple[str, ...]) -> Input:
        return cls(name, "enum", label, default, options=options)

    @classmethod
    def symbol(cls, name: str, label: str, default: str = "") -> Input:
        return cls(name, "symbol", label, default)

    @classmethod
    def timeframe(cls, name: str, label: str, default: str = "1d") -> Input:
        return cls(name, "timeframe", label, default)

    @classmethod
    def session(cls, name: str, label: str, default: str = "") -> Input:
        return cls(name, "session", label, default)


def resolve(inputs: list[Input], values: dict[str, Any] | None) -> dict[str, Any]:
    supplied = values or {}
    resolved: dict[str, Any] = {}
    for spec in inputs:
        if not isinstance(spec, Input):
            raise InputError("inputs must be Input.* declarations")
        if spec.kind not in KINDS:
            raise InputError(f"input '{spec.name}' has an unknown kind '{spec.kind}'")
        resolved[spec.name] = spec.coerce(supplied.get(spec.name))
    return resolved


def schema(inputs: list[Input]) -> list[dict[str, Any]]:
    return [spec.as_dict() for spec in inputs]


__all__ = ["Input", "InputError", "KINDS", "SOURCES", "resolve", "schema"]
