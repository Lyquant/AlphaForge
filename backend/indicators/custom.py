"""User-defined indicators: a small TDX-flavoured formula language.

Built-in indicators are declarative Python in ``catalog.py``. A custom one is a
formula string saved in the database, evaluated over one instrument's bars with
the same field names the built-ins use (OPEN/HIGH/LOW/CLOSE/VOL) and the TDX
conventions the module already follows — recursive ``SMA`` and ``EMA`` with
``adjust=False`` smoothing, ``min_periods=1`` rolling windows.

The language is deliberately tiny: arithmetic, parentheses and the functions
below. It is not the factor engine's language — that one is pinned to Qlib
semantics by the parity gate, and mixing the two would break it.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

import numpy as np
import pandas as pd

from backend.core.db import execute, execute_returning, query
from backend.indicators.compute import IndicatorError

FIELDS = {
    "OPEN": "open",
    "HIGH": "high",
    "LOW": "low",
    "CLOSE": "close",
    "VOL": "volume",
    "VOLUME": "volume",
    "AMOUNT": "amount",
}

MAX_FORMULA_LENGTH = 400
MAX_WINDOW = 500
MAX_OUTPUTS = 4
PANELS = ("overlay", "subpanel")

_WINDOWED = {"MA", "EMA", "SMA", "REF", "SUM", "STD", "MAX", "MIN", "HHV", "LLV", "COUNT"}
_PLAIN = {"ABS", "SQRT", "LOG"}

_TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d+)?)|([A-Za-z_][A-Za-z_0-9]*)|(.))")


@dataclass(frozen=True)
class Token:
    kind: str  # number | ident | op
    value: str


def _tokenize(formula: str) -> list[Token]:
    tokens: list[Token] = []
    for number, ident, other in _TOKEN.findall(formula):
        if number:
            tokens.append(Token("number", number))
        elif ident:
            tokens.append(Token("ident", ident.upper()))
        elif other.strip():
            if other not in "+-*/(),":
                raise IndicatorError(f"unexpected character '{other}' in formula")
            tokens.append(Token("op", other))
    if not tokens:
        raise IndicatorError("the formula is empty")
    return tokens


class _Parser:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.pos = 0

    def peek(self) -> Token | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def take(self, value: str | None = None) -> Token:
        token = self.peek()
        if token is None:
            raise IndicatorError("the formula ends too early")
        if value is not None and token.value != value:
            raise IndicatorError(f"expected '{value}' but found '{token.value}'")
        self.pos += 1
        return token

    def parse(self):
        node = self.expr()
        if self.peek() is not None:
            raise IndicatorError(f"unexpected '{self.peek().value}' in formula")
        return node

    def expr(self):
        node = self.term()
        while self.peek() is not None and self.peek().value in "+-":
            op = self.take().value
            node = ("bin", op, node, self.term())
        return node

    def term(self):
        node = self.factor()
        while self.peek() is not None and self.peek().value in "*/":
            op = self.take().value
            node = ("bin", op, node, self.factor())
        return node

    def factor(self):
        token = self.peek()
        if token is None:
            raise IndicatorError("the formula ends too early")
        if token.value == "-":
            self.take()
            return ("neg", self.factor())
        if token.value == "+":
            self.take()
            return self.factor()
        if token.value == "(":
            self.take()
            node = self.expr()
            self.take(")")
            return node
        if token.kind == "number":
            self.take()
            return ("num", float(token.value))
        if token.kind == "ident":
            self.take()
            if self.peek() is not None and self.peek().value == "(":
                return self.call(token.value)
            if token.value not in FIELDS:
                raise IndicatorError(f"unknown field '{token.value}'")
            return ("field", FIELDS[token.value])
        raise IndicatorError(f"unexpected '{token.value}' in formula")

    def call(self, name: str):
        self.take("(")
        args = [self.expr()]
        while (token := self.peek()) is not None and token.value == ",":
            self.take()
            args.append(self.expr())
        self.take(")")
        if name in _WINDOWED:
            if name == "SMA":
                if len(args) != 3:
                    raise IndicatorError("SMA takes a series, a window and a smoothing factor")
            elif len(args) != 2:
                raise IndicatorError(f"{name} takes a series and a window")
            window = args[-1]
            if window[0] != "num" or window[1] < 1 or window[1] > MAX_WINDOW:
                raise IndicatorError(f"{name}: the window must be a number from 1 to {MAX_WINDOW}")
        elif name in _PLAIN:
            if len(args) != 1:
                raise IndicatorError(f"{name} takes exactly one argument")
        else:
            known = ", ".join(sorted(_WINDOWED | _PLAIN))
            raise IndicatorError(f"unknown function '{name}' (known: {known})")
        return ("call", name, args)


def parse(formula: str):
    """Validate a formula and return its syntax tree."""
    if not formula or not formula.strip():
        raise IndicatorError("the formula is empty")
    if len(formula) > MAX_FORMULA_LENGTH:
        raise IndicatorError(f"the formula is longer than {MAX_FORMULA_LENGTH} characters")
    return _Parser(_tokenize(formula)).parse()


def _window(node) -> int:
    if node[0] == "call" and node[1] == "SMA" and len(node[2]) == 3:
        return int(node[2][1][1])
    return int(node[-1][1][1])


def _eval(node, frame: pd.DataFrame) -> pd.Series:
    kind = node[0]
    if kind == "num":
        return pd.Series(float(node[1]), index=frame.index)
    if kind == "field":
        column = node[1]
        if column not in frame:
            return pd.Series(float("nan"), index=frame.index)
        return frame[column].astype(float)
    if kind == "neg":
        return -_eval(node[1], frame)
    if kind == "bin":
        left = _eval(node[2], frame)
        right = _eval(node[3], frame)
        op = node[1]
        if op == "+":
            return left + right
        if op == "-":
            return left - right
        if op == "*":
            return left * right
        return left / right.replace(0, float("nan"))

    _, name, args = node
    series = _eval(args[0], frame)
    if name in _PLAIN:
        if name == "ABS":
            return series.abs()
        if name == "SQRT":
            return series.clip(lower=0).pow(0.5)
        return pd.Series(np.log(series.where(series > 0)), index=series.index)
    window = _window(node)
    if name == "SMA":
        n, m = int(args[1][1]), int(args[2][1])
        if m < 1 or m > n:
            raise IndicatorError("SMA(X,N,M) needs 1 <= M <= N")
        return series.ewm(alpha=m / n, adjust=False).mean()
    if name == "EMA":
        return series.ewm(span=window, adjust=False).mean()
    if name == "REF":
        return series.shift(window)
    if name in ("MA",):
        return series.rolling(window, min_periods=1).mean()
    if name == "SUM":
        return series.rolling(window, min_periods=1).sum()
    if name == "STD":
        return series.rolling(window, min_periods=1).std(ddof=0)
    if name in ("MAX", "HHV"):
        return series.rolling(window, min_periods=1).max()
    if name in ("MIN", "LLV"):
        return series.rolling(window, min_periods=1).min()
    if name == "COUNT":
        return (series > 0).rolling(window, min_periods=1).sum()
    raise IndicatorError(f"unknown function '{name}'")


def evaluate(formula: str, frame: pd.DataFrame) -> pd.Series:
    """Compute a custom formula over one instrument's bars."""
    try:
        result = _eval(parse(formula), frame)
    except IndicatorError:
        raise
    except Exception as exc:  # pragma: no cover - defensive
        raise IndicatorError(f"the formula could not be computed: {exc}") from exc
    if not isinstance(result, pd.Series):
        result = pd.Series(float(result), index=frame.index)
    return result.astype(float)


# ── storage ────────────────────────────────────────────────────────────


def list_custom(limit: int = 500, offset: int = 0, q: str = "") -> list[dict]:
    where = ""
    params: list = []
    if q.strip():
        like = f"%{q.strip()}%"
        where = " WHERE name ILIKE %s OR indicator_key ILIKE %s"
        params.extend([like, like])
    params.extend([max(1, min(1000, int(limit))), max(0, int(offset))])
    return query(
        "SELECT indicator_key, name, formula, panel, description, created_at "
        f"FROM custom_indicators{where} ORDER BY created_at DESC LIMIT %s OFFSET %s",
        tuple(params),
    )


def count_custom(q: str = "") -> int:
    where = ""
    params: list = []
    if q.strip():
        like = f"%{q.strip()}%"
        where = " WHERE name ILIKE %s OR indicator_key ILIKE %s"
        params.extend([like, like])
    rows = query(f"SELECT count(*) AS n FROM custom_indicators{where}", tuple(params))
    return int(rows[0]["n"]) if rows else 0


def get_custom(key: str) -> dict | None:
    rows = query(
        "SELECT indicator_key, name, formula, panel, description FROM custom_indicators "
        "WHERE indicator_key = %s",
        (key,),
    )
    return rows[0] if rows else None


def _slug(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    return cleaned[:28] or "indicator"


def create_custom(
    name: str, formula: str, *, panel: str = "subpanel", description: str = ""
) -> dict:
    title = (name or "").strip()
    if not title:
        raise IndicatorError("give the indicator a name")
    if panel not in PANELS:
        raise IndicatorError(f"panel must be one of {', '.join(PANELS)}")
    parse(formula)
    key = f"custom:{_slug(title)}"
    if get_custom(key):
        key = f"custom:{_slug(title)}_{uuid.uuid4().hex[:4]}"
    execute(
        "INSERT INTO custom_indicators (indicator_key, name, formula, panel, description) "
        "VALUES (%s, %s, %s, %s, %s)",
        (key, title, formula.strip(), panel, (description or "").strip()),
    )
    _save_version(key, formula, "created")
    return get_custom(key) or {}


def update_custom(key: str, formula: str, *, note: str = "") -> dict | None:
    if not get_custom(key):
        return None
    parse(formula)
    execute(
        "UPDATE custom_indicators SET formula=%s, updated_at=NOW() WHERE indicator_key=%s",
        (formula.strip(), key),
    )
    _save_version(key, formula, note or "updated")
    return get_custom(key)


def _save_version(key: str, formula: str, note: str) -> int:
    rows = execute_returning(
        "INSERT INTO custom_indicator_versions (indicator_key, version, formula, note) "
        "SELECT %s, COALESCE(MAX(version), 0) + 1, %s, %s "
        "FROM custom_indicator_versions WHERE indicator_key=%s RETURNING version",
        (key, formula.strip(), note, key),
    )
    return int(rows[0]["version"]) if rows else 0


def list_versions(key: str, limit: int = 200, offset: int = 0) -> list[dict]:
    return query(
        "SELECT indicator_key, version, formula, note, created_at "
        "FROM custom_indicator_versions WHERE indicator_key=%s ORDER BY version DESC "
        "LIMIT %s OFFSET %s",
        (key, max(1, min(500, int(limit))), max(0, int(offset))),
    )


def count_versions(key: str) -> int:
    rows = query(
        "SELECT count(*) AS n FROM custom_indicator_versions WHERE indicator_key=%s",
        (key,),
    )
    return int(rows[0]["n"]) if rows else 0


def get_version(key: str, version: int) -> dict | None:
    rows = query(
        "SELECT indicator_key, version, formula, note, created_at "
        "FROM custom_indicator_versions WHERE indicator_key=%s AND version=%s",
        (key, version),
    )
    return rows[0] if rows else None


def latest_version(key: str) -> int:
    rows = query(
        "SELECT MAX(version) AS version FROM custom_indicator_versions WHERE indicator_key=%s",
        (key,),
    )
    value = rows[0]["version"] if rows else None
    return int(value) if value else 0


def delete_custom(key: str) -> bool:
    return execute("DELETE FROM custom_indicators WHERE indicator_key = %s", (key,)) > 0


def as_definition(row: dict) -> dict:
    """The catalog shape the UI already understands, with no parameters."""
    return {
        "key": row["indicator_key"],
        "label": row["name"],
        "category": "custom",
        "description": row.get("description") or "Custom formula",
        "params": [],
        "outputs": [row["indicator_key"].split(":", 1)[-1]],
        "panel": row.get("panel") or "subpanel",
        "formula": row["formula"],
        "defaults": {},
        "custom": True,
    }
