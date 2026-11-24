"""Static validation for user-authored Python.

This is defence in depth, not the security boundary: the worker process and its
OS-level limits are. The validator rejects the obvious escape hatches and keeps
the language surface small enough to reason about.
"""

from __future__ import annotations

import ast

MAX_SOURCE = 200_000
MAX_NODES = 20_000
MAX_DEPTH = 100

ALLOWED_IMPORTS = {
    "numpy",
    "pandas",
    "math",
    "statistics",
    "datetime",
    "json",
    "alphaforge",
    "alphaforge.runtime",
}

BLOCKED_NAMES = {
    "__import__",
    "breakpoint",
    "compile",
    "delattr",
    "eval",
    "exec",
    "getattr",
    "globals",
    "help",
    "input",
    "locals",
    "memoryview",
    "open",
    "setattr",
    "vars",
}

BLOCKED_NODE_TYPES = {
    ast.AsyncFunctionDef,
    ast.AsyncFor,
    ast.AsyncWith,
    ast.Await,
    ast.Delete,
    ast.Global,
    ast.Nonlocal,
    ast.With,
    ast.Yield,
    ast.YieldFrom,
}


class ValidationError(ValueError):
    """Raised when a script fails static validation."""

    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def _module_root(name: str) -> str:
    return name.split(".", 1)[0]


def validate(source: str) -> list[str]:
    """Return every problem found in the source, empty when it is acceptable."""
    errors: list[str] = []
    if not isinstance(source, str) or not source.strip():
        return ["the script is empty"]
    if len(source) > MAX_SOURCE:
        return [f"the script is longer than {MAX_SOURCE} characters"]
    try:
        tree = ast.parse(source, filename="<user-script>")
    except SyntaxError as exc:
        return [f"syntax error on line {exc.lineno}: {exc.msg}"]

    nodes = 0
    stack: list[tuple[ast.AST, int]] = [(tree, 0)]
    while stack:
        node, depth = stack.pop()
        nodes += 1
        if nodes > MAX_NODES:
            errors.append(f"the script has more than {MAX_NODES} syntax nodes")
            break
        if depth > MAX_DEPTH:
            errors.append(f"the script nests deeper than {MAX_DEPTH} levels")
            break
        if type(node) in BLOCKED_NODE_TYPES:
            errors.append(
                f"line {getattr(node, 'lineno', '?')}: {type(node).__name__} is not allowed"
            )
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = node.names
            if isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if _module_root(module) not in ALLOWED_IMPORTS:
                    errors.append(f"line {node.lineno}: import of '{module}' is not allowed")
            else:
                for alias in names:
                    if _module_root(alias.name) not in ALLOWED_IMPORTS:
                        errors.append(
                            f"line {node.lineno}: import of '{alias.name}' is not allowed"
                        )
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name.startswith("__"):
            errors.append(f"line {node.lineno}: defining '{node.name}' is not allowed")
        if isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            errors.append(f"line {node.lineno}: access to '{node.attr}' is not allowed")
        if isinstance(node, ast.Name):
            blocked = node.id in BLOCKED_NAMES or (
                node.id.startswith("__") and node.id != "__name__"
            )
            if blocked:
                errors.append(f"line {node.lineno}: '{node.id}' is not allowed")
        for child in ast.iter_child_nodes(node):
            stack.append((child, depth + 1))
    return errors


def assert_valid(source: str) -> None:
    errors = validate(source)
    if errors:
        raise ValidationError(errors)


__all__ = ["ALLOWED_IMPORTS", "ValidationError", "assert_valid", "validate"]
