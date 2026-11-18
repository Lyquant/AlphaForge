"""Expression AST nodes and static analysis helpers."""

from __future__ import annotations

from dataclasses import dataclass


class Expr:
    """Base class for expression nodes."""


@dataclass(frozen=True)
class Number(Expr):
    value: float


@dataclass(frozen=True)
class Field(Expr):
    name: str


@dataclass(frozen=True)
class Unary(Expr):
    op: str
    operand: Expr


@dataclass(frozen=True)
class Binary(Expr):
    op: str
    left: Expr
    right: Expr


@dataclass(frozen=True)
class Call(Expr):
    name: str
    args: tuple[Expr, ...]


_ROLLING = {"Mean", "Std", "Sum", "Max", "Min", "Rank", "Slope", "Resi", "Rsquare", "IdxMax", "IdxMin"}


def fields(node: Expr) -> list[str]:
    """Field names in first-seen order."""
    seen: list[str] = []

    def _walk(n: Expr) -> None:
        if isinstance(n, Field):
            if n.name not in seen:
                seen.append(n.name)
        elif isinstance(n, Unary):
            _walk(n.operand)
        elif isinstance(n, Binary):
            _walk(n.left)
            _walk(n.right)
        elif isinstance(n, Call):
            for arg in n.args:
                _walk(arg)

    _walk(node)
    return seen


def literal_value(node: Expr) -> float:
    if isinstance(node, Number):
        return node.value
    if isinstance(node, Unary) and node.op == "-" and isinstance(node.operand, Number):
        return -node.operand.value
    raise ValueError("expected a numeric literal")


_literal = literal_value


def lookback(node: Expr) -> int:
    """Trading days of history needed before the first analysis date."""
    if isinstance(node, (Number, Field)):
        return 0
    if isinstance(node, Unary):
        return lookback(node.operand)
    if isinstance(node, Binary):
        return max(lookback(node.left), lookback(node.right))
    if isinstance(node, Call):
        name = node.name
        if name == "Ref":
            return lookback(node.args[0]) + max(int(_literal(node.args[1])), 0)
        if name in _ROLLING:
            return lookback(node.args[0]) + int(_literal(node.args[1])) - 1
        if name == "Quantile":
            return lookback(node.args[0]) + int(_literal(node.args[1])) - 1
        if name == "Corr":
            return max(lookback(node.args[0]), lookback(node.args[1])) + int(_literal(node.args[2])) - 1
        if name == "Delta":
            return lookback(node.args[0]) + int(_literal(node.args[1]))
        return max((lookback(arg) for arg in node.args), default=0)
    return 0


def forward_lookahead(node: Expr) -> int:
    """Trading days of future data needed by negative Ref calls."""
    if isinstance(node, (Number, Field)):
        return 0
    if isinstance(node, Unary):
        return forward_lookahead(node.operand)
    if isinstance(node, Binary):
        return max(forward_lookahead(node.left), forward_lookahead(node.right))
    if isinstance(node, Call):
        if node.name == "Ref":
            return forward_lookahead(node.args[0]) + max(-int(_literal(node.args[1])), 0)
        return max((forward_lookahead(arg) for arg in node.args), default=0)
    return 0


__all__ = [
    "Binary",
    "Call",
    "Expr",
    "Field",
    "Number",
    "Unary",
    "fields",
    "forward_lookahead",
    "literal_value",
    "lookback",
]
