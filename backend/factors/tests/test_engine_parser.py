"""Parser tests for the factor expression engine."""

from __future__ import annotations

import pytest

from backend.factors.engine.ast import Binary, Call, Number, Unary, lookback
from backend.factors.engine.errors import ExpressionError
from backend.factors.engine.parser import compile_expression
from backend.factors.seed import ALPHA158_FACTORS


def test_all_seed_expressions_parse():
    for name, expression in ALPHA158_FACTORS:
        ast = compile_expression(expression)
        assert lookback(ast) >= 0, name


def test_precedence_and_nesting():
    ast = compile_expression("1+2*3")
    assert ast == Binary("+", Number(1), Binary("*", Number(2), Number(3)))

    ast = compile_expression("Mean($close>Ref($close,1),5)")
    assert isinstance(ast, Call)
    assert ast.name == "Mean"
    assert ast.args[1] == Number(5)


def test_unknown_function_and_field():
    with pytest.raises(ExpressionError, match="unknown function"):
        compile_expression("Nope($close, 5)")
    with pytest.raises(ExpressionError, match="unknown field"):
        compile_expression("$nope")


def test_window_must_be_literal():
    with pytest.raises(ExpressionError, match="numeric literal"):
        compile_expression("Mean($close, Ref($close,1))")


def test_negative_ref_lag_and_unary_minus():
    ast = compile_expression("Ref($close,-5)/$close-1")
    assert isinstance(ast, Binary)
    left = ast.left
    assert isinstance(left, Binary)
    ref = left.left
    assert isinstance(ref, Call)
    assert ref.args[1] == Unary("-", Number(5))


def test_lookback():
    assert lookback(compile_expression("Ref($close,5)")) == 5
    assert lookback(compile_expression("Mean($close,5)")) == 4
    assert lookback(compile_expression("Corr($close,$volume,5)")) == 4
    assert lookback(compile_expression("Ref(Mean($close,5),2)")) == 6


def test_window_and_lag_caps():
    from backend.factors.engine.parser import MAX_LAG, MAX_WINDOW

    with pytest.raises(ExpressionError, match="exceeds"):
        compile_expression(f"Mean($close, {MAX_WINDOW + 1})")
    with pytest.raises(ExpressionError, match="exceeds"):
        compile_expression(f"Ref($close, {MAX_LAG + 1})")


def test_expression_length_cap():
    from backend.factors.engine.parser import MAX_EXPRESSION_LENGTH

    with pytest.raises(ExpressionError, match="too long"):
        compile_expression("$close+" * (MAX_EXPRESSION_LENGTH // 6 + 1) + "$close")
