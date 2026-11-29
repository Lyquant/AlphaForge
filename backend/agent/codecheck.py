"""Lint for agent-written strategy code.

`service.validate_strategy_code` answers "does this compile and is it safe to
run". This adds the house rules an author would otherwise only learn by having
a backtest fail: warmup before history, a universe before orders, weights
inside [0, 1], globals that do not survive a step, bare excepts, and the
project's formatting conventions.

Findings never block a save — errors from the validator do. A finding is a
review note the model can choose to act on.
"""

from __future__ import annotations

import ast

MAX_LINE = 100
MAX_FUNCTION_LINES = 80
LEVELS = ("error", "warning", "info")


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Attribute):
            return func.attr
        if isinstance(func, ast.Name):
            return func.id
    return ""


def _bare_calls(tree: ast.AST) -> set[str]:
    """Plain function calls: get_history, order_target_percent, ..."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            names.add(node.func.id)
    return names


def _context_calls(tree: ast.AST) -> set[str]:
    calls: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            target = node.func.value
            if isinstance(target, ast.Name) and target.id == "context":
                calls.add(node.func.attr)
    return calls


def _finding(rule: str, level: str, line: int, message: str, hint: str = "") -> dict:
    return {"rule": rule, "level": level, "line": line, "message": message, "hint": hint}


def lint_strategy_code(
    code: str,
    *,
    market: str = "cn_a",
    interval: str = "1d",
    params: dict | None = None,
) -> dict:
    from backend.strategies import service

    base = service.validate_strategy_code(code, market=market, interval=interval, params=params or {})
    findings: list[dict] = []
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return {
            **base,
            "findings": [
                _finding("syntax", "error", int(exc.lineno or 0), str(exc.msg or "syntax error"))
            ],
        }

    calls = _context_calls(tree) | _bare_calls(tree)
    functions = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]

    if "order_target_percent" in calls and "set_universe" not in calls:
        findings.append(
            _finding(
                "no_universe",
                "warning",
                0,
                "orders are placed but the universe is never set",
                "call context.set_universe([...]) in initialize so the symbols exist",
            )
        )

    if ("get_history" in calls or "get_indicator" in calls) and "set_warmup" not in calls:
        findings.append(
            _finding(
                "no_warmup",
                "warning",
                0,
                "history/indicator lookups without a declared warmup",
                "call context.set_warmup(n) so the first bars are not empty",
            )
        )

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node)
        if name == "order_target_percent" and len(node.args) >= 2:
            weight = node.args[1]
            if isinstance(weight, ast.Constant) and isinstance(weight.value, (int, float)):
                value = float(weight.value)
                if value < 0 or value > 1:
                    findings.append(
                        _finding(
                            "weight_range",
                            "warning",
                            int(getattr(node, "lineno", 0)),
                            f"target weight {value} is outside [0, 1]",
                            "the engine is long-only; weights must be between 0 and 1",
                        )
                    )
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            findings.append(
                _finding(
                    "bare_except",
                    "warning",
                    int(getattr(node, "lineno", 0)),
                    "bare 'except:' hides the failure",
                    "catch a specific exception, or let it fail so the job log shows it",
                )
            )

    for function in functions:
        length = int(getattr(function, "end_lineno", function.lineno) or function.lineno) - function.lineno
        if length > MAX_FUNCTION_LINES:
            findings.append(
                _finding(
                    "long_function",
                    "info",
                    function.lineno,
                    f"{function.name}() is {length} lines",
                    "split the decision logic into named helpers",
                )
            )
        if function.name != "initialize":
            for node in ast.walk(function):
                targets = []
                if isinstance(node, ast.Assign):
                    targets = node.targets
                elif isinstance(node, ast.AnnAssign):
                    targets = [node.target]
                for target in targets:
                    if (
                        isinstance(target, ast.Attribute)
                        and isinstance(target.value, ast.Name)
                        and target.value.id == "g"
                    ):
                        findings.append(
                            _finding(
                                "global_state",
                                "warning",
                                int(getattr(node, "lineno", 0)),
                                f"'{function.name}' writes g.{target.attr}",
                                "g does not persist between steps; rebuild state from context "
                                "or get_position instead",
                            )
                        )

    for index, line in enumerate(code.splitlines(), start=1):
        if len(line) > MAX_LINE:
            findings.append(
                _finding(
                    "line_length",
                    "info",
                    index,
                    f"line is {len(line)} characters",
                    f"the project formats at {MAX_LINE}",
                )
            )
        upper = line.upper()
        if "TODO" in upper or "FIXME" in upper:
            findings.append(
                _finding("todo", "info", index, "unfinished marker", "resolve it or remove it")
            )
        if line.strip().startswith("print("):
            findings.append(
                _finding(
                    "print",
                    "info",
                    index,
                    "print() goes to the job log",
                    "fine while iterating; drop it before saving the version",
                )
            )

    counts = {level: sum(1 for item in findings if item["level"] == level) for level in LEVELS}
    return {
        **base,
        "findings": findings[:60],
        "counts": counts,
        "clean": base.get("valid", False) and counts["error"] == 0 and counts["warning"] == 0,
    }


__all__ = ["lint_strategy_code"]
