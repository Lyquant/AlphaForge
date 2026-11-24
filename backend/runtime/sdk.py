"""The Python SDK injected into the sandboxed worker.

User code sees `indicator`, `strategy`, `Input`, `Bar` and `Context` as if it
imported them from `alphaforge.runtime`; the real objects live here so the
worker can register and run the class.
"""

from __future__ import annotations

import builtins
import math
import sys
import types
from typing import Any

from backend.runtime import inputs as inputs_module
from backend.runtime.context import Bar, Context
from backend.runtime.outputs import OutputLimits
from backend.runtime.strategy_context import StrategyContext
from backend.runtime.validator import ALLOWED_IMPORTS

_META_ATTR = "_af_meta"
_REGISTRY: list[type] = []
_REAL_IMPORT = builtins.__import__

_SAFE_BUILTIN_NAMES = (
    "abs",
    "all",
    "any",
    "bool",
    "classmethod",
    "dict",
    "divmod",
    "enumerate",
    "filter",
    "float",
    "frozenset",
    "int",
    "isinstance",
    "issubclass",
    "iter",
    "len",
    "list",
    "map",
    "max",
    "min",
    "next",
    "object",
    "pow",
    "property",
    "range",
    "reversed",
    "round",
    "set",
    "slice",
    "sorted",
    "staticmethod",
    "str",
    "sum",
    "super",
    "tuple",
    "type",
    "zip",
    "Exception",
    "ArithmeticError",
    "ValueError",
    "TypeError",
    "KeyError",
    "IndexError",
    "ZeroDivisionError",
    "RuntimeError",
    "NotImplementedError",
    "StopIteration",
)


def _safe_import(
    name: str,
    globals: Any = None,
    locals: Any = None,
    fromlist: tuple[str, ...] = (),
    level: int = 0,
) -> Any:
    root = name.split(".", 1)[0]
    if root not in ALLOWED_IMPORTS:
        raise ImportError(f"import of '{name}' is not allowed in user scripts")
    return _REAL_IMPORT(name, globals, locals, fromlist, level)


def safe_builtins() -> dict[str, Any]:
    mapping = {name: getattr(builtins, name) for name in _SAFE_BUILTIN_NAMES}
    mapping["__build_class__"] = builtins.__build_class__
    mapping["__import__"] = _safe_import
    return mapping


def indicator(**meta: Any) -> Any:
    def decorate(cls: type) -> type:
        setattr(cls, _META_ATTR, {**meta, "kind": "indicator"})
        _REGISTRY.append(cls)
        return cls

    return decorate


def strategy(**meta: Any) -> Any:
    def decorate(cls: type) -> type:
        setattr(cls, _META_ATTR, {**meta, "kind": "strategy"})
        _REGISTRY.append(cls)
        return cls

    return decorate


def install_sdk_module() -> None:
    import backend.runtime as runtime

    package = types.ModuleType("alphaforge")
    package.__path__ = []  # type: ignore[attr-defined]
    module = types.ModuleType("alphaforge.runtime")
    for name in ("indicator", "strategy", "Input", "Bar", "Context"):
        setattr(module, name, getattr(runtime, name))
    package.runtime = module  # type: ignore[attr-defined]
    sys.modules["alphaforge"] = package
    sys.modules["alphaforge.runtime"] = module


def _load(source: str) -> tuple[type, dict[str, Any]]:
    _REGISTRY.clear()
    install_sdk_module()
    namespace: dict[str, Any] = {"__name__": "__user__", "__builtins__": safe_builtins()}
    code = compile(source, "<user-script>", "exec")
    exec(code, namespace)
    if not _REGISTRY:
        raise RuntimeError(
            "the script must define one class decorated with @indicator or @strategy"
        )
    if len(_REGISTRY) > 1:
        raise RuntimeError("define exactly one decorated class per script")
    cls = _REGISTRY[0]
    meta = getattr(cls, _META_ATTR)
    if not isinstance(meta, dict):
        raise RuntimeError("invalid script metadata")
    return cls, meta


def _meta_payload(meta: dict[str, Any]) -> dict[str, Any]:
    kind = str(meta.get("kind") or "indicator")
    specs = list(meta.get("inputs") or [])
    payload = {
        "key": str(meta.get("key") or ""),
        "label": str(meta.get("label") or meta.get("key") or ""),
        "kind": kind,
        "category": str(meta.get("category") or "custom"),
        "description": str(meta.get("description") or ""),
        "overlay": bool(meta.get("overlay")),
        "bars_back": int(meta.get("bars_back") or 250),
        "inputs": inputs_module.schema(specs),
        "outputs": [str(name) for name in (meta.get("outputs") or [])],
        "requires": [str(item) for item in (meta.get("requires") or [])],
    }
    if kind == "strategy":
        constraints = meta.get("constraints") or {}
        payload.update(
            {
                "market": str(meta.get("market") or "cn_a"),
                "universe": str(meta.get("universe") or "stocks"),
                "rebalance": str(meta.get("rebalance") or "weekly"),
                "constraints": {
                    "max_weight": float(constraints.get("max_weight") or 1.0),
                    "max_holdings": int(constraints.get("max_holdings") or 0),
                },
            }
        )
    return payload


def describe(source: str) -> dict[str, Any]:
    _cls, meta = _load(source)
    return _meta_payload(meta)


def _instantiate(
    cls: type, meta: dict[str, Any], input_values: dict[str, Any] | None
) -> tuple[Any, dict[str, Any]]:
    specs = list(meta.get("inputs") or [])
    resolved = inputs_module.resolve(specs, input_values)
    instance = cls()
    for name, value in resolved.items():
        setattr(instance, name, value)
    init = getattr(instance, "init", None)
    if callable(init):
        init()
    return instance, resolved


def run_script(
    *,
    source: str,
    fields: dict[str, Any],
    timestamps: list[str],
    symbol: str,
    timeframe: str,
    input_values: dict[str, Any] | None = None,
    security: dict[str, Any] | None = None,
    syminfo: dict[str, Any] | None = None,
    limits: OutputLimits | None = None,
) -> dict[str, Any]:
    """Compile and run one indicator inside the current (sandboxed) process."""
    cls, meta = _load(source)
    if str(meta.get("kind") or "indicator") != "indicator":
        raise RuntimeError("this is a strategy; use the strategy backtest endpoint")
    instance, resolved = _instantiate(cls, meta, input_values)
    on_bar = getattr(instance, "on_bar", None)
    if not callable(on_bar):
        raise RuntimeError("the class must define on_bar(self, bar, ctx)")

    ctx = Context(
        fields,
        timestamps,
        symbol=symbol,
        timeframe=timeframe,
        inputs=resolved,
        security=security,
        syminfo=syminfo,
        limits=limits,
    )
    for index in range(len(timestamps)):
        ctx.index = index
        ctx.outputs.index = index
        on_bar(ctx.bar(), ctx)

    result = ctx.outputs.result()
    result["meta"] = _meta_payload(meta)
    result["inputs"] = resolved
    result["logs"] = ctx.logs
    return result


def run_strategy(
    *,
    source: str,
    panels: dict[str, Any],
    dates: list[str],
    symbols: list[str],
    rebalance_dates: list[str],
    input_values: dict[str, Any] | None = None,
    limits: OutputLimits | None = None,
) -> dict[str, Any]:
    """Run one strategy over a panel, once per rebalance date."""
    cls, meta = _load(source)
    if str(meta.get("kind") or "") != "strategy":
        raise RuntimeError("this is an indicator; use the indicator endpoint")
    instance, resolved = _instantiate(cls, meta, input_values)
    on_rebalance = getattr(instance, "on_rebalance", None)
    if not callable(on_rebalance):
        raise RuntimeError("the class must define on_rebalance(self, date, ctx)")

    index_of = {str(date): position for position, date in enumerate(dates)}
    weights: dict[str, dict[str, float]] = {}
    logs: list[str] = []
    for date in rebalance_dates:
        position = index_of.get(str(date))
        if position is None:
            continue
        ctx = StrategyContext(panels, dates, symbols, position, resolved)
        answer = on_rebalance(str(date), ctx)
        if answer is None:
            answer = {}
        if hasattr(answer, "to_dict"):
            answer = answer.to_dict()
        if not isinstance(answer, dict):
            raise RuntimeError("on_rebalance must return a dict of symbol -> weight")
        clean: dict[str, float] = {}
        for symbol, weight in answer.items():
            value = float(weight)
            if not math.isfinite(value) or value < 0:
                raise RuntimeError(f"invalid weight for '{symbol}': {weight}")
            if value > 0:
                clean[str(symbol)] = value
        weights[str(date)] = clean
        logs.extend(ctx.logs)

    return {
        "weights": weights,
        "meta": _meta_payload(meta),
        "inputs": resolved,
        "logs": logs,
    }


__all__ = [
    "Bar",
    "Context",
    "describe",
    "indicator",
    "install_sdk_module",
    "run_script",
    "run_strategy",
    "safe_builtins",
    "strategy",
]
