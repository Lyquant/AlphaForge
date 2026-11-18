"""Walk an expression AST and evaluate it against a panel."""

from __future__ import annotations

import operator
from collections.abc import Callable
from typing import TypeAlias, cast

import pandas as pd

from backend.factors.engine import ops
from backend.factors.engine.ast import (
    Binary,
    Call,
    Expr,
    Field,
    Number,
    Unary,
    literal_value,
)
from backend.factors.engine.errors import ComputeCancelled, ExpressionError
from backend.factors.engine.panel import Panel

Value: TypeAlias = pd.DataFrame | float | bool

_BINARY = {
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
    "/": operator.truediv,
    ">": operator.gt,
    "<": operator.lt,
    ">=": operator.ge,
    "<=": operator.le,
    "==": operator.eq,
    "!=": operator.ne,
    "&&": operator.and_,
    "||": operator.or_,
}


def _as_frame(value: Value, panel: Panel) -> pd.DataFrame:
    if isinstance(value, pd.DataFrame):
        return value
    return pd.DataFrame(float(value), index=panel.index, columns=panel.columns)


def _integer(node: Expr) -> int:
    return int(literal_value(node))


def _number(node: Expr) -> float:
    return float(literal_value(node))


def evaluate(
    node: Expr,
    panel: Panel,
    cancel: Callable[[], bool] | None = None,
) -> Value:
    """Evaluate an AST node. Returns a DataFrame or a scalar."""
    if cancel is not None and cancel():
        raise ComputeCancelled("compute cancelled")

    if isinstance(node, Number):
        return node.value
    if isinstance(node, Field):
        return panel.field(node.name)
    if isinstance(node, Unary):
        value = evaluate(node.operand, panel, cancel)
        if node.op == "-":
            return -value
        if node.op == "+":
            return value
        if node.op == "!":
            if isinstance(value, pd.DataFrame):
                return ~value
            return not bool(value)
        raise ExpressionError(f"unknown unary operator '{node.op}'")
    if isinstance(node, Binary):
        left = evaluate(node.left, panel, cancel)
        right = evaluate(node.right, panel, cancel)
        func = _BINARY.get(node.op)
        if func is None:
            raise ExpressionError(f"unknown binary operator '{node.op}'")
        return cast(Value, func(left, right))
    if isinstance(node, Call):
        args = [evaluate(arg, panel, cancel) for arg in node.args]
        return _call(node.name, args, panel)
    raise ExpressionError(f"unsupported expression node: {type(node).__name__}")


def _call(name: str, args: list[Value], panel: Panel) -> Value:
    first = args[0]
    frame = _as_frame(first, panel) if not isinstance(first, pd.DataFrame) else first

    if name == "Ref":
        return ops.ref(first, _integer_arg(args[1]))
    if name == "Mean":
        return ops.mean(frame, _integer_arg(args[1]))
    if name == "Std":
        return ops.std(frame, _integer_arg(args[1]))
    if name == "Sum":
        return ops.total(frame, _integer_arg(args[1]))
    if name == "Max":
        return ops.maximum(frame, _integer_arg(args[1]))
    if name == "Min":
        return ops.minimum(frame, _integer_arg(args[1]))
    if name == "Quantile":
        return ops.quantile(frame, _integer_arg(args[1]), _number_arg(args[2]))
    if name == "Rank":
        return ops.rank(frame, _integer_arg(args[1]))
    if name == "Slope":
        return ops.slope(frame, _integer_arg(args[1]))
    if name == "Resi":
        return ops.resi(frame, _integer_arg(args[1]))
    if name == "Rsquare":
        return ops.rsquare(frame, _integer_arg(args[1]))
    if name == "IdxMax":
        return ops.idxmax(frame, _integer_arg(args[1]))
    if name == "IdxMin":
        return ops.idxmin(frame, _integer_arg(args[1]))
    if name == "Corr":
        right = args[1]
        right_frame = right if isinstance(right, pd.DataFrame) else _as_frame(right, panel)
        return ops.corr(frame, right_frame, _integer_arg(args[2]))
    if name == "Abs":
        return ops.absolute(first)
    if name == "Log":
        return ops.log(first)
    if name == "Sign":
        return ops.sign(first)
    if name == "Power":
        return ops.power(first, args[1])
    if name == "Delta":
        return ops.delta(first, _integer_arg(args[1]))
    if name == "Greater":
        return ops.greater(first, args[1])
    if name == "Less":
        return ops.less(first, args[1])
    raise ExpressionError(f"unknown function '{name}'")


def _integer_arg(value: Value) -> int:
    if isinstance(value, pd.DataFrame):
        raise ExpressionError("window/lag argument must be a literal")
    return int(value)


def _number_arg(value: Value) -> float:
    if isinstance(value, pd.DataFrame):
        raise ExpressionError("numeric argument must be a literal")
    return float(value)


def evaluate_frame(
    node: Expr,
    panel: Panel,
    cancel: Callable[[], bool] | None = None,
) -> pd.DataFrame:
    value = evaluate(node, panel, cancel)
    if isinstance(value, pd.DataFrame):
        return value
    return pd.DataFrame(float(value), index=panel.index, columns=panel.columns)


__all__ = ["evaluate", "evaluate_frame"]
