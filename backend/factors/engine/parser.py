"""Tokenizer and Pratt parser for the factor expression language."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from backend.factors.engine.ast import Binary, Call, Expr, Field, Number, Unary
from backend.factors.engine.errors import ExpressionError

MAX_WINDOW = 2500
MAX_LAG = 2500
MAX_EXPRESSION_LENGTH = 4096

SUPPORTED_FIELDS = {
    "open",
    "high",
    "low",
    "close",
    "pre_close",
    "volume",
    "amount",
    "factor",
    "vwap",
    "turn",
    "pct_chg",
}

SUPPORTED_FUNCTIONS: dict[str, int] = {
    "Abs": 1,
    "Log": 1,
    "Sign": 1,
    "Ref": 2,
    "Mean": 2,
    "Std": 2,
    "Sum": 2,
    "Max": 2,
    "Min": 2,
    "Rank": 2,
    "Slope": 2,
    "Resi": 2,
    "Rsquare": 2,
    "IdxMax": 2,
    "IdxMin": 2,
    "Greater": 2,
    "Less": 2,
    "Power": 2,
    "Delta": 2,
    "Quantile": 3,
    "Corr": 3,
}

_ROLLING_WINDOW_FUNCS = {
    "Mean",
    "Std",
    "Sum",
    "Max",
    "Min",
    "Rank",
    "Slope",
    "Resi",
    "Rsquare",
    "IdxMax",
    "IdxMin",
}

_BP = {
    "||": 1,
    "&&": 2,
    ">": 3,
    "<": 3,
    ">=": 3,
    "<=": 3,
    "==": 3,
    "!=": 3,
    "+": 4,
    "-": 4,
    "*": 5,
    "/": 5,
}

_TOKEN_RE = re.compile(
    r"""
    \s*(?:
        (?P<field>\$[A-Za-z_][A-Za-z0-9_]*)
      | (?P<number>(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?)
      | (?P<ident>[A-Za-z_][A-Za-z0-9_]*)
      | (?P<op><=|>=|==|!=|&&|\|\||[+\-*/><(),!])
    )
    """,
    re.VERBOSE,
)


@dataclass(frozen=True)
class Token:
    kind: str
    value: str
    pos: int


def _tokenize(text: str) -> list[Token]:
    tokens: list[Token] = []
    pos = 0
    end = len(text)
    while pos < end:
        match = _TOKEN_RE.match(text, pos)
        if not match or match.end() == pos:
            snippet = text[pos : pos + 12]
            raise ExpressionError(f"unexpected character at {pos}: {snippet!r}")
        kind = match.lastgroup or ""
        tokens.append(Token(kind, match.group(kind), pos))
        pos = match.end()
    tokens.append(Token("eof", "", end))
    return tokens


def _literal_number(node: Expr) -> float:
    if isinstance(node, Number):
        return node.value
    if isinstance(node, Unary) and node.op == "-" and isinstance(node.operand, Number):
        return -node.operand.value
    raise ExpressionError("expected a numeric literal")


def _window(node: Expr, minimum: int = 1) -> None:
    value = _literal_number(node)
    if not float(value).is_integer() or int(value) < minimum:
        raise ExpressionError(f"window/lag must be an integer >= {minimum}, got {value!r}")
    if int(value) > MAX_WINDOW:
        raise ExpressionError(f"window {int(value)} exceeds the supported maximum {MAX_WINDOW}")


def _ref_lag(node: Expr) -> None:
    value = _literal_number(node)
    if not float(value).is_integer():
        raise ExpressionError(f"Ref lag must be an integer, got {value!r}")
    if abs(int(value)) > MAX_LAG:
        raise ExpressionError(f"Ref lag {int(value)} exceeds the supported maximum {MAX_LAG}")


def _quantile_score(node: Expr) -> None:
    value = _literal_number(node)
    if not (0 < value < 1):
        raise ExpressionError(f"Quantile score must be between 0 and 1, got {value!r}")


def _validate_call(name: str, args: list[Expr]) -> None:
    if name not in SUPPORTED_FUNCTIONS:
        allowed = ", ".join(sorted(SUPPORTED_FUNCTIONS))
        raise ExpressionError(f"unknown function '{name}'; supported: {allowed}")
    expected = SUPPORTED_FUNCTIONS[name]
    if len(args) != expected:
        raise ExpressionError(f"{name} expects {expected} argument(s), got {len(args)}")

    if name == "Ref":
        _ref_lag(args[1])
    elif name in _ROLLING_WINDOW_FUNCS:
        _window(args[1])
    elif name == "Quantile":
        _window(args[1])
        _quantile_score(args[2])
    elif name == "Corr":
        _window(args[2])
    elif name == "Delta":
        _window(args[1])
    elif name == "Power":
        pass


class _Parser:
    def __init__(self, text: str):
        self.text = text
        self.tokens = _tokenize(text)
        self.index = 0

    def peek(self) -> Token:
        return self.tokens[self.index]

    def advance(self) -> Token:
        token = self.tokens[self.index]
        self.index += 1
        return token

    def expect(self, value: str) -> Token:
        token = self.peek()
        if token.value != value:
            raise ExpressionError(f"expected '{value}' at {token.pos}, got '{token.value}'")
        return self.advance()

    def parse(self) -> Expr:
        node = self.expression(0)
        if self.peek().kind != "eof":
            token = self.peek()
            raise ExpressionError(f"unexpected token '{token.value}' at {token.pos}")
        return node

    def expression(self, min_bp: int) -> Expr:
        token = self.advance()
        if token.kind == "number":
            left: Expr = Number(float(token.value))
        elif token.kind == "field":
            name = token.value[1:]
            if name not in SUPPORTED_FIELDS:
                allowed = ", ".join(sorted(SUPPORTED_FIELDS))
                raise ExpressionError(f"unknown field '${name}'; supported: {allowed}")
            left = Field(name)
        elif token.kind == "ident":
            left = self.call(token)
        elif token.value == "(":
            left = self.expression(0)
            self.expect(")")
        elif token.value in ("+", "-", "!"):
            operand = self.expression(6)
            left = Unary(token.value, operand)
        else:
            raise ExpressionError(f"unexpected token '{token.value}' at {token.pos}")

        while True:
            op = self.peek().value
            bp = _BP.get(op)
            if bp is None or bp < min_bp:
                break
            self.advance()
            right = self.expression(bp + 1)
            left = Binary(op, left, right)
        return left

    def call(self, token: Token) -> Expr:
        name = token.value
        if self.peek().value != "(":
            raise ExpressionError(f"unexpected identifier '{name}' at {token.pos}")
        self.advance()
        args: list[Expr] = []
        if self.peek().value != ")":
            while True:
                args.append(self.expression(0))
                if self.peek().value == ",":
                    self.advance()
                    continue
                break
        self.expect(")")
        _validate_call(name, args)
        return Call(name, tuple(args))


@lru_cache(maxsize=2048)
def compile_expression(text: str) -> Expr:
    """Parse an expression string into an AST (cached)."""
    text = (text or "").strip()
    if not text:
        raise ExpressionError("expression must not be empty")
    if len(text) > MAX_EXPRESSION_LENGTH:
        raise ExpressionError(
            f"expression is too long ({len(text)} chars; max {MAX_EXPRESSION_LENGTH})"
        )
    try:
        return _Parser(text).parse()
    except ExpressionError:
        raise
    except RecursionError as exc:
        raise ExpressionError("expression is too deeply nested") from exc
    except Exception as exc:  # pragma: no cover - defensive
        raise ExpressionError(f"could not parse expression: {exc}") from exc


__all__ = [
    "SUPPORTED_FIELDS",
    "SUPPORTED_FUNCTIONS",
    "compile_expression",
]
