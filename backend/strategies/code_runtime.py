"""QuantDinger-style strategy code: validation, manifest and child runtime.

The public entry points are:

- :func:`validate_code` — static AST checks, no execution;
- :func:`compile_manifest` — run ``initialize`` in an isolated child and
  return the manifest (universe, benchmark, fields, warmup, schedules);
- :class:`CodeRuntime` — one child process per backtest/paper decision,
  exposing ``g``, ``context``, ``get_history``, ``get_position`` and
  ``order_target_percent`` to user code.

Strategies run on the panel's own bar interval; long-only unless the instance
allows shorts.
"""

from __future__ import annotations

import ast
import builtins
import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from datetime import timedelta
from types import SimpleNamespace

import numpy as np
import pandas as pd

from backend.markets import rules as trading_rules
from backend.markets.calendar import session_index
from backend.markets.rules import RuleSet
from backend.strategies.sandbox import CodeRuntimeError, start_worker

CODE_MAX_BYTES = 200_000
MAX_SYMBOLS = 500
MAX_WARMUP = 2500
MAX_LOG_LINES = 200

# Only pure modules are importable. numpy/pandas are deliberately excluded:
# they re-export os/subprocess/ctypes (e.g. pandas.io.clipboard), which turns a
# root-module allowlist into arbitrary command execution. User code still gets
# a pandas DataFrame from get_history() and can call its methods.
ALLOWED_MODULES = frozenset(
    {
        "array",
        "bisect",
        "collections",
        "copy",
        "dataclasses",
        "datetime",
        "decimal",
        "enum",
        "fractions",
        "functools",
        "heapq",
        "itertools",
        "json",
        "math",
        "numbers",
        "operator",
        "re",
        "statistics",
        "string",
        "textwrap",
        "typing",
    }
)

BANNED_CALLS = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "open",
        "input",
        "breakpoint",
        "globals",
        "locals",
        "vars",
        "getattr",
        "setattr",
        "delattr",
        "memoryview",
        "object",
        "super",
        "type",
        "staticmethod",
        "classmethod",
        "property",
        "__import__",
        "getenv",
        "getenvb",
        "system",
        "popen",
        "fork",
        "spawn",
        "spawnl",
        "spawnv",
        "execv",
        "execve",
        "execl",
        "execle",
        "import_module",
        "reload",
    }
)

BANNED_ATTRS = frozenset(
    {
        "read_csv",
        "read_excel",
        "read_parquet",
        "read_pickle",
        "read_json",
        "read_sql",
        "read_html",
        "read_table",
        "read_clipboard",
        "read_fwf",
        "read_orc",
        "read_feather",
        "read_hdf",
        "read_stata",
        "read_sas",
        "to_csv",
        "to_excel",
        "to_parquet",
        "to_pickle",
        "to_sql",
        "to_json",
        "to_clipboard",
        "to_hdf",
        "to_stata",
        "to_feather",
        "save",
        "load",
        "dump",
        "system",
        "popen",
        "spawn",
        "fork",
        "environ",
        "getenv",
        "getenvb",
        "os",
        "sys",
        "subprocess",
        "ctypes",
        "ctypeslib",
        "importlib",
        "socket",
        "compat",
        "clipboard",
        "common",
        "get_handle",
        "builtins",
        "gc",
        "inspect",
        "signal",
        "resource",
        "platform",
        "sysconfig",
        "multiprocessing",
        "threading",
        "asyncio",
        "concurrent",
        "logging",
        "warnings",
        "traceback",
        "linecache",
        "code",
        "pty",
        "tty",
        "termios",
        "fcntl",
        "mmap",
        "select",
        "ssl",
        "hashlib",
        "hmac",
        "secrets",
        "uuid",
        "time",
        "calendar",
        "zoneinfo",
        "sqlite3",
        "dbm",
        "shelve",
        "csv",
        "configparser",
        "netrc",
        "webbrowser",
        "requests",
        "urllib",
        "http",
        "ftplib",
        "smtplib",
        "telnetlib",
        "xmlrpc",
        "shutil",
        "pathlib",
        "glob",
        "tempfile",
        "pickle",
        "marshal",
    }
)

_TOP_LEVEL_ALLOWED = (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.Assign, ast.AnnAssign)


def _is_dunder(name: str) -> bool:
    return name.startswith("__") or name.endswith("__")


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def hash_code(code: str) -> str:
    """Stable content hash used to detect stale compiled manifests."""
    return "sha256:" + hashlib.sha256(code.encode("utf-8")).hexdigest()


def validate_code(code: str) -> list[dict]:
    """Return structured issues; an empty list means the code is acceptable."""
    issues: list[dict] = []

    def add(node: ast.AST, message: str, kind: str = "validation") -> None:
        issues.append(
            {
                "line": getattr(node, "lineno", 0) or 0,
                "column": getattr(node, "col_offset", 0) or 0,
                "message": message,
                "kind": kind,
            }
        )

    if len(code.encode("utf-8")) > CODE_MAX_BYTES:
        return [
            {
                "line": 0,
                "column": 0,
                "message": f"strategy code exceeds {CODE_MAX_BYTES} bytes",
                "kind": "validation",
            }
        ]
    try:
        tree = ast.parse(code, filename="<strategy>")
    except SyntaxError as exc:
        return [
            {
                "line": exc.lineno or 0,
                "column": exc.offset or 0,
                "message": exc.msg,
                "kind": "syntax",
            }
        ]

    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue
        if not isinstance(node, _TOP_LEVEL_ALLOWED):
            add(
                node,
                "module level may only contain imports, function definitions and constants",
            )

    for child in ast.walk(tree):
        if isinstance(child, ast.Import):
            for alias in child.names:
                if alias.name not in ALLOWED_MODULES:
                    add(
                        child,
                        f"import of '{alias.name}' is not allowed; "
                        f"available: {', '.join(sorted(ALLOWED_MODULES))}",
                    )
        elif isinstance(child, ast.ImportFrom):
            module = child.module or ""
            if child.level:
                add(child, "relative imports are not allowed")
            elif module not in ALLOWED_MODULES:
                add(
                    child,
                    f"import of '{module}' is not allowed; "
                    f"available: {', '.join(sorted(ALLOWED_MODULES))}",
                )
        elif isinstance(child, (ast.AsyncFunctionDef, ast.Await, ast.AsyncFor, ast.AsyncWith)):
            add(child, "async constructs are not supported")
        elif isinstance(child, ast.ClassDef):
            add(child, "class definitions are not supported")
        elif isinstance(child, ast.Name):
            if _is_dunder(child.id):
                add(child, f"name '{child.id}' is not allowed")
        elif isinstance(child, ast.Attribute):
            if _is_dunder(child.attr) or child.attr in BANNED_ATTRS:
                add(child, f"attribute '{child.attr}' is not allowed")
        elif isinstance(child, ast.Call):
            name = _call_name(child.func)
            if name in BANNED_CALLS:
                add(child, f"call to '{name}' is not allowed")

    return issues


# ── child-side runtime ─────────────────────────────────────────────────


_SAFE_BUILTIN_NAMES = (
    "abs",
    "all",
    "any",
    "bool",
    "dict",
    "divmod",
    "enumerate",
    "filter",
    "float",
    "format",
    "frozenset",
    "int",
    "isinstance",
    "iter",
    "len",
    "list",
    "map",
    "max",
    "min",
    "next",
    "pow",
    "range",
    "reversed",
    "round",
    "set",
    "slice",
    "sorted",
    "str",
    "sum",
    "tuple",
    "zip",
    "ArithmeticError",
    "AssertionError",
    "AttributeError",
    "Exception",
    "IndexError",
    "KeyError",
    "NameError",
    "RuntimeError",
    "StopIteration",
    "TypeError",
    "ValueError",
    "ZeroDivisionError",
)


class Position:
    """The slice of position state exposed to user code."""

    def __init__(
        self,
        symbol: str,
        shares: float,
        avg_cost: float,
        last_price: float,
        multiplier: float = 1.0,
    ) -> None:
        self.symbol = symbol
        self.shares = float(shares)
        self.amount = self.shares
        self.avg_cost = float(avg_cost)
        self.last_price = float(last_price)
        self.multiplier = float(multiplier)
        self.market_value = (
            self.shares * self.last_price * self.multiplier
            if math.isfinite(self.last_price)
            else 0.0
        )

    def __repr__(self) -> str:
        return (
            f"Position({self.symbol!r}, amount={self.amount}, "
            f"avg_cost={self.avg_cost}, market_value={self.market_value})"
        )


class DataView:
    """The ``data`` argument passed to ``handle_data`` and schedules."""

    def __init__(self, session: ChildSession) -> None:
        self._session = session

    @property
    def now(self) -> pd.Timestamp:
        return self._session.now

    @property
    def symbols(self) -> list[str]:
        return list(self._session.universe)

    def current(self, symbol: str, field: str = "close") -> float:
        return self._session._current_value(symbol, field)

    def history(self, symbol: str, field: str = "close", n: int | None = None) -> pd.DataFrame:
        count = int(n) if n is not None else self._session._now_pos + 1
        return self._session._history(count, self._session._interval, field, symbol)

    def indicator(self, key: str, symbol: str | None = None, params: dict | None = None):
        return self._session._indicator(key, symbol, params)

    def factor(self, name: str, symbol: str | None = None):
        return self._session._factor(name, symbol)

    def pool(self, pool_id: str, symbol: str | None = None):
        return self._session._pool(pool_id, symbol)


class ChildSession:
    """State of one strategy inside the spawned child process."""

    def __init__(self) -> None:
        self._reset()

    def _reset(self) -> None:
        self._code = ""
        self._market = "cn_a"
        self._interval = "1d"
        self._params: dict = {}
        self._mode = "compile"
        self._dates: pd.DatetimeIndex | None = None
        self._columns: list[str] = []
        self._col_pos: dict[str, int] = {}
        self._arrays: dict[str, np.ndarray] = {}
        self._now_pos = 0
        self._universe: list[str] = []
        self._universe_name = ""
        self._benchmark = ""
        self._fields: list[str] = []
        self._warmup = 0
        self._metadata: dict = {}
        self._schedules: list[dict] = []
        self._callbacks: dict[str, object] = {}
        self._entrypoints: dict[str, bool] = {}
        self._namespace: dict = {}
        self._g = SimpleNamespace()
        self._context: _Context | None = None
        self._targets: dict[str, float] = {}
        self._last_targets: dict[str, float] = {}
        self._reasons: dict[str, str] = {}
        self._positions: dict[str, dict] = {}
        self._prices: dict[str, float] = {}
        self._cash = 0.0
        self._allow_short = False
        self._max_gross_exposure = 1.0
        self._max_short_exposure = 0.0
        self._shortable: dict[str, bool] = {}
        self._multipliers: dict[str, float] = {}
        self._logs: list[str] = []
        self._indicators: list[dict] = []
        self._factors: list[str] = []
        self._pools: list[dict] = []
        self._formulas: dict[str, str] = {}

    # ── setup ───────────────────────────────────────────────────────

    def init(self, message: dict) -> dict:
        global _ACTIVE_SESSION
        self._reset()
        self._code = str(message.get("code") or "")
        self._market = str(message.get("market") or "cn_a")
        self._interval = str(message.get("interval") or "1d")
        self._params = dict(message.get("params") or {})
        self._mode = str(message.get("mode") or "compile")
        self._allow_short = bool(message.get("allow_short", False))
        self._max_gross_exposure = float(message.get("max_gross_exposure") or 1.0)
        self._max_short_exposure = float(message.get("max_short_exposure") or 0.0)
        self._shortable = {
            str(key): bool(value) for key, value in (message.get("shortable") or {}).items()
        }
        self._multipliers = {
            str(key): float(value) for key, value in (message.get("multipliers") or {}).items()
        }
        self._formulas = {str(k): str(v) for k, v in (message.get("formulas") or {}).items()}

        issues = validate_code(self._code)
        if issues:
            first = issues[0]
            raise CodeRuntimeError(
                f"line {first['line']}: {first['message']}",
                kind="validation",
                line=first.get("line"),
                issues=issues,
            )

        self._context = _Context(self)
        _ACTIVE_SESSION = self
        namespace = self._build_namespace()
        self._namespace = namespace
        exec(compile(self._code, "<strategy>", "exec"), namespace)  # noqa: S102

        initialize = namespace.get("initialize")
        if callable(initialize):
            initialize(self._context)

        self._entrypoints = {
            "initialize": callable(initialize),
            "handle_data": callable(namespace.get("handle_data")),
        }
        if not self._entrypoints.get("handle_data") and not self._schedules:
            raise CodeRuntimeError(
                "strategy defines neither handle_data nor a scheduled callback",
                kind="validation",
            )
        if not self._universe and not self._universe_name:
            raise CodeRuntimeError(
                "context.set_universe() must be called in initialize", kind="validation"
            )

        if self._mode == "run":
            self._load_panel(message)
        return {"manifest": self.manifest()}

    def _build_namespace(self) -> dict:
        b = {name: getattr(builtins, name) for name in _SAFE_BUILTIN_NAMES}
        b["print"] = self._print
        b["__import__"] = _restricted_import
        return {
            "__builtins__": b,
            "__name__": "strategy",
            "g": self._g,
            "context": self._context,
            "get_history": _get_history,
            "get_indicator": _get_indicator,
            "get_factor": _get_factor,
            "get_position": _get_position,
            "order_target_percent": _order_target_percent,
            "run_daily": _run_daily,
            "run_weekly": _run_weekly,
            "run_monthly": _run_monthly,
        }

    def _load_panel(self, message: dict) -> None:
        raw_index = message.get("index")
        index = [] if raw_index is None else raw_index
        self._dates = pd.DatetimeIndex(pd.to_datetime(np.asarray(index, dtype="int64")))
        fields = message.get("fields") or {}
        for name, payload in fields.items():
            columns = [str(c) for c in payload.get("columns") or []]
            if not self._columns:
                self._columns = columns
                self._col_pos = {c: i for i, c in enumerate(columns)}
            values = np.asarray(payload.get("values"))
            if values.ndim != 2 or values.shape[0] != len(self._dates):
                raise CodeRuntimeError(
                    f"panel field '{name}' has an unexpected shape", kind="internal"
                )
            if values.shape[1] != len(self._columns):
                raise CodeRuntimeError(
                    f"panel field '{name}' has an unexpected column count", kind="internal"
                )
            self._arrays[name] = values.astype("float32", copy=False)
        self._now_pos = 0
        if not self._universe:
            self._universe = list(self._columns)

    def manifest(self) -> dict:
        return {
            "apiVersion": 1,
            "engine": "code",
            "universe": list(self._universe),
            "universe_name": self._universe_name,
            "benchmark": self._benchmark,
            "frequency": self._interval,
            "fields": list(self._fields) or ["close"],
            "warmup": int(self._warmup),
            "metadata": dict(self._metadata),
            "schedules": list(self._schedules),
            "entrypoints": dict(self._entrypoints),
            "indicators": [dict(item) for item in self._indicators],
            "factors": list(self._factors),
            "pools": [dict(item) for item in self._pools],
            "codeHash": hash_code(self._code),
        }

    # ── decisions ───────────────────────────────────────────────────

    def decide(self, message: dict) -> dict:
        state = message.get("state") or {}
        if self._dates is None:
            raise CodeRuntimeError("strategy panel is not loaded", kind="internal")
        pos = int(state.get("pos") or 0)
        if pos < 0 or pos >= len(self._dates):
            raise CodeRuntimeError("decision date is outside the panel", kind="internal")
        self._now_pos = pos
        self._positions = dict(state.get("positions") or {})
        self._prices = {str(k): float(v) for k, v in (state.get("prices") or {}).items()}
        self._cash = float(state.get("cash") or 0.0)
        self._targets = dict(self._last_targets)
        self._reasons = {}
        self._logs = []

        view = DataView(self)
        callbacks = message.get("callbacks") or []
        for name in callbacks:
            if name == "handle_data":
                fn = self._namespace.get("handle_data")
            else:
                fn = self._callbacks.get(name)
            if not callable(fn):
                continue
            fn(self._context, view)

        self._last_targets = dict(self._targets)
        return {
            "weights": dict(self._targets),
            "reasons": dict(self._reasons),
            "logs": list(self._logs),
        }

    # ── API used by user code ───────────────────────────────────────

    @property
    def now(self) -> pd.Timestamp:
        if self._dates is None:
            raise CodeRuntimeError("no market data available", kind="validation")
        return self._dates[self._now_pos]

    @property
    def universe(self) -> list[str]:
        return list(self._universe)

    def _print(self, *args, sep: str = " ", end: str = "\n") -> None:
        if len(self._logs) < MAX_LOG_LINES:
            self._logs.append(sep.join(str(arg) for arg in args))

    def _history(self, n: int, frequency: str, field, symbol: str) -> pd.DataFrame:
        frequency = str(frequency or self._interval)
        if frequency not in ("1d", self._interval):
            raise ValueError(
                f"get_history() runs on the strategy's {self._interval} bars, not '{frequency}'"
            )
        if self._dates is None:
            raise RuntimeError("get_history() is not available during initialize")
        fields = [field] if isinstance(field, str) else [str(f) for f in field]
        n = int(n)
        if n <= 0:
            return pd.DataFrame(columns=fields)
        end = self._now_pos + 1
        start = max(0, end - n)
        if not symbol:
            # The documented default returns the whole universe; without this
            # every strategy that omitted symbol= silently saw an empty frame.
            if len(fields) != 1:
                raise ValueError("get_history() needs symbol=... when several fields are requested")
            name = fields[0]
            if name not in self._arrays:
                return pd.DataFrame(columns=[name])
            data = {
                code: self._arrays[name][start:end, pos].astype("float64")
                for code, pos in self._col_pos.items()
            }
            return pd.DataFrame(data, index=self._dates[start:end])
        if symbol not in self._col_pos:
            self._print(f"get_history(): '{symbol}' is not in the strategy universe")
            return pd.DataFrame(columns=fields)
        columns: dict[str, np.ndarray] = {}
        for name in fields:
            if name not in self._arrays:
                continue
            columns[name] = self._arrays[name][start:end, self._col_pos[symbol]].astype("float64")
        if not columns:
            return pd.DataFrame(columns=fields)
        return pd.DataFrame(columns, index=self._dates[start:end])

    def _indicator_frame(self, symbol: str) -> pd.DataFrame:
        if self._dates is None or symbol not in self._col_pos:
            return pd.DataFrame()
        end = self._now_pos + 1
        wanted = [
            name
            for name in ("open", "high", "low", "close", "volume", "amount")
            if name in self._arrays
        ]
        data = {
            name: self._arrays[name][:end, self._col_pos[symbol]].astype("float64")
            for name in wanted
        }
        if not data:
            return pd.DataFrame()
        return pd.DataFrame(data, index=self._dates[:end])

    def _declared_indicator(self, key: str, params) -> dict | None:
        entries = [item for item in self._indicators if item.get("key") == key]
        if not entries:
            self._print(
                f"indicator '{key}' is not declared; call "
                f"context.use_indicator('{key}') in initialize()"
            )
            return None
        resolved = dict(entries[0].get("params") or {})
        if params:
            resolved.update({str(k): v for k, v in dict(params).items()})
        return resolved

    def _indicator(self, key, symbol=None, params=None) -> pd.DataFrame | pd.Series:
        key = str(key or "").strip()
        if not key:
            raise ValueError("indicator key is required")
        resolved = self._declared_indicator(key, params)
        if resolved is None:
            return pd.DataFrame()
        if self._dates is None:
            raise RuntimeError("get_indicator() is not available during initialize")
        try:
            if key.startswith("custom:"):
                formula = self._formulas.get(key)
                if not formula:
                    self._print(f"custom indicator '{key}' has no stored formula")
                    return pd.DataFrame()
                from backend.indicators import custom as custom_indicators

                def one(name: str):
                    frame = self._indicator_frame(name)
                    if frame.empty:
                        return None
                    return custom_indicators.evaluate(formula, frame).to_frame(key)

            else:
                from backend.indicators import compute as indicator_compute

                def one(name: str):
                    frame = self._indicator_frame(name)
                    if frame.empty:
                        return None
                    return pd.DataFrame(
                        indicator_compute.compute(key, frame, resolved), index=frame.index
                    )

            if symbol:
                frame = one(str(symbol))
                return frame if frame is not None else pd.DataFrame()
            columns: dict[str, pd.Series] = {}
            for name in self._columns:
                frame = one(name)
                if frame is not None and len(frame.columns):
                    columns[name] = frame.iloc[:, 0]
            if not columns:
                return pd.DataFrame()
            return pd.DataFrame(columns, index=self._dates[: self._now_pos + 1])
        except Exception as exc:  # noqa: BLE001 - one bad call must not stop the run
            self._print(f"indicator '{key}' could not be computed: {exc}")
            return pd.DataFrame()

    def _derived(self, prefix: str, name: str, symbol=None):
        if self._dates is None:
            raise RuntimeError("market data is not available during initialize")
        key = f"{prefix}:{name}"
        if key not in self._arrays:
            self._print(f"'{prefix}' input '{name}' is not available")
            return pd.DataFrame() if symbol is None else pd.Series(dtype=float)
        end = self._now_pos + 1
        if symbol:
            symbol = str(symbol)
            if symbol not in self._col_pos:
                return pd.Series(dtype=float)
            return pd.Series(
                self._arrays[key][:end, self._col_pos[symbol]].astype("float64"),
                index=self._dates[:end],
                name=str(name),
            )
        return pd.DataFrame(self._arrays[key][:end], index=self._dates[:end], columns=self._columns)

    def _factor(self, name, symbol=None):
        name = str(name or "").strip()
        if name not in self._factors:
            self._print(
                f"factor '{name}' is not declared; call context.use_factor('{name}') "
                "in initialize()"
            )
            return pd.DataFrame() if symbol is None else pd.Series(dtype=float)
        return self._derived("factor", name, symbol)

    def _pool(self, pool_id, symbol=None):
        pool_id = str(pool_id or "").strip()
        if not any(str(item.get("id")) == pool_id for item in self._pools):
            self._print(
                f"factor pool '{pool_id}' is not declared; call context.use_pool('{pool_id}') "
                "in initialize()"
            )
            return pd.DataFrame() if symbol is None else pd.Series(dtype=float)
        return self._derived("pool", pool_id, symbol)

    def _current_value(self, symbol: str, field: str) -> float:
        if self._dates is None:
            raise RuntimeError("data.current() is not available during initialize")
        if symbol not in self._col_pos or field not in self._arrays:
            return float("nan")
        return float(self._arrays[field][self._now_pos, self._col_pos[symbol]])

    def _get_position(self, symbol: str) -> Position:
        row = self._positions.get(symbol) or {}
        shares = float(row.get("shares") or 0.0)
        avg_cost = float(row.get("avg_cost") or 0.0)
        last = float(self._prices.get(symbol, float("nan")))
        return Position(
            symbol,
            shares,
            avg_cost,
            last,
            float(self._multipliers.get(symbol, 1.0)),
        )

    def _order_target_percent(self, symbol: str, percent: float, reason: str = "") -> None:
        symbol = str(symbol)
        if symbol not in self._col_pos and symbol not in self._universe:
            raise ValueError(f"'{symbol}' is not in the strategy universe")
        try:
            value = float(percent)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"invalid target percent for {symbol}") from exc
        lower = -self._max_short_exposure if self._allow_short else 0.0
        if not math.isfinite(value) or value < lower - 1e-12 or value > 1:
            raise ValueError(f"target percent for {symbol} must be within [{lower:g}, 1]")
        if value < 0 and (not self._allow_short or not self._shortable.get(symbol, False)):
            raise ValueError(f"'{symbol}' is not shortable in this strategy")
        proposed = dict(self._targets)
        proposed[symbol] = value
        gross = sum(abs(item) for item in proposed.values())
        short = sum(min(0.0, item) for item in proposed.values())
        if gross > self._max_gross_exposure + 1e-6:
            raise ValueError(
                f"target gross exposure {gross:g} exceeds "
                f"max_gross_exposure {self._max_gross_exposure:g}"
            )
        if short < -self._max_short_exposure - 1e-6:
            raise ValueError(
                f"short exposure {short:g} exceeds max_short_exposure {self._max_short_exposure:g}"
            )
        self._targets = proposed
        if reason:
            self._reasons[symbol] = str(reason)[:200]

    def _set_universe(self, symbols) -> None:
        if isinstance(symbols, (str, bytes)):
            # A named universe (csi300, all, …) is resolved by the parent at
            # load time, so membership keeps moving with the market data.
            name = str(symbols).strip()
            if not name:
                raise ValueError("set_universe() needs a symbol list or a universe name")
            self._universe_name = name
            self._universe = []
            return
        cleaned: list[str] = []
        seen: set[str] = set()
        for symbol in symbols or []:
            text = str(symbol).strip()
            if not text or text in seen:
                continue
            seen.add(text)
            cleaned.append(text)
        if not cleaned:
            raise ValueError("set_universe() requires at least one symbol")
        if len(cleaned) > MAX_SYMBOLS:
            raise ValueError(f"at most {MAX_SYMBOLS} symbols are supported")
        self._universe = cleaned

    def _set_benchmark(self, symbol: str) -> None:
        self._benchmark = str(symbol or "").strip()

    def _subscribe(self, frequency: str = "1d", fields=None) -> None:
        frequency = str(frequency or self._interval)
        if frequency not in ("1d", self._interval):
            raise ValueError(
                f"subscribe() runs on the strategy's {self._interval} bars, not '{frequency}'"
            )
        wanted = [str(f) for f in (fields or ["close"])]
        for name in wanted:
            if name not in self._fields:
                self._fields.append(name)

    def _use_indicator(self, key, params=None) -> None:
        key = str(key or "").strip()
        if not key:
            raise ValueError("use_indicator() needs an indicator key")
        clean: dict[str, int | float] = {}
        for name, value in dict(params or {}).items():
            try:
                number = float(value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"indicator parameter '{name}' must be numeric") from exc
            clean[str(name)] = int(number) if number.is_integer() else number
        entry = {"key": key, "params": clean}
        if entry not in self._indicators:
            self._indicators.append(entry)

    def _use_factor(self, name) -> None:
        name = str(name or "").strip()
        if not name:
            raise ValueError("use_factor() needs a factor name")
        if name not in self._factors:
            self._factors.append(name)

    def _use_pool(self, pool_id, version=0) -> None:
        pool_id = str(pool_id or "").strip()
        if not pool_id:
            raise ValueError("use_pool() needs a factor pool id")
        entry = {"id": pool_id, "version": int(version or 0)}
        if entry not in self._pools:
            self._pools.append(entry)

    def _set_warmup(self, bars) -> None:
        value = int(bars)
        if value < 0 or value > MAX_WARMUP:
            raise ValueError(f"warmup must be within 0..{MAX_WARMUP}")
        self._warmup = value

    def _set_metadata(self, **kwargs) -> None:
        payload = kwargs.pop("metadata", None)
        if isinstance(payload, dict):
            kwargs = {**payload, **kwargs}
        try:
            json.dumps(kwargs)
        except (TypeError, ValueError) as exc:
            raise ValueError("metadata must be JSON-serialisable") from exc
        self._metadata = {**self._metadata, **kwargs}

    def _register_schedule(self, kind: str, callback, **options) -> None:
        if not callable(callback):
            raise ValueError("schedule callback must be callable")
        name = getattr(callback, "__name__", "")
        if not name or name.startswith("<"):
            raise ValueError("schedule callbacks must be named functions")
        self._callbacks[name] = callback
        entry = {"kind": kind, "callback": name}
        entry.update({k: v for k, v in options.items() if v not in (None, "")})
        self._schedules.append(entry)


class _Context:
    """The ``context`` object passed to initialize and callbacks."""

    def __init__(self, session: ChildSession) -> None:
        self._session = session

    @property
    def params(self) -> dict:
        return self._session._params

    @property
    def now(self) -> pd.Timestamp:
        return self._session.now

    def set_universe(self, symbols) -> None:
        self._session._set_universe(symbols)

    def set_benchmark(self, symbol: str) -> None:
        self._session._set_benchmark(symbol)

    def subscribe(self, frequency: str = "1d", fields=None) -> None:
        self._session._subscribe(frequency, fields)

    def set_warmup(self, bars) -> None:
        self._session._set_warmup(bars)

    def set_metadata(self, **kwargs) -> None:
        self._session._set_metadata(**kwargs)

    def run_daily(self, callback, time: str = "") -> None:
        self._session._register_schedule("daily", callback, time=time)

    def run_weekly(self, callback, weekday: int = 0, time: str = "") -> None:
        self._session._register_schedule("weekly", callback, weekday=int(weekday), time=time)

    def run_monthly(self, callback, day: int = 1, time: str = "") -> None:
        self._session._register_schedule("monthly", callback, day=int(day), time=time)

    def use_indicator(self, key: str, params: dict | None = None) -> None:
        self._session._use_indicator(key, params)

    def use_factor(self, name: str) -> None:
        self._session._use_factor(name)

    def use_pool(self, pool_id: str, version: int = 0) -> None:
        self._session._use_pool(pool_id, version)

    def pool(self, pool_id: str, symbol: str | None = None):
        return self._session._pool(pool_id, symbol)


_ACTIVE_SESSION: ChildSession | None = None


def _restricted_import(name, globals=None, locals=None, fromlist=(), level=0):
    if level or name not in ALLOWED_MODULES:
        raise ImportError(f"import of '{name}' is not allowed")
    return builtins.__import__(name, globals, locals, fromlist, level)


def _get_history(n, frequency="1d", field="close", symbol=""):
    if _ACTIVE_SESSION is None:
        raise RuntimeError("get_history() is not available here")
    return _ACTIVE_SESSION._history(int(n), str(frequency), field, str(symbol))


def _get_indicator(key, symbol=None, params=None):
    if _ACTIVE_SESSION is None:
        raise RuntimeError("get_indicator() is not available here")
    return _ACTIVE_SESSION._indicator(key, symbol, params)


def _get_factor(name, symbol=None):
    if _ACTIVE_SESSION is None:
        raise RuntimeError("get_factor() is not available here")
    return _ACTIVE_SESSION._factor(name, symbol)


def _get_position(symbol):
    if _ACTIVE_SESSION is None:
        raise RuntimeError("get_position() is not available here")
    return _ACTIVE_SESSION._get_position(str(symbol))


def _order_target_percent(symbol, percent, reason=""):
    if _ACTIVE_SESSION is None:
        raise RuntimeError("order_target_percent() is not available here")
    _ACTIVE_SESSION._order_target_percent(str(symbol), percent, str(reason))


def _run_daily(callback, time=""):
    if _ACTIVE_SESSION is None:
        raise RuntimeError("run_daily() is not available here")
    _ACTIVE_SESSION._register_schedule("daily", callback, time=time)


def _run_weekly(callback, weekday=0, time=""):
    if _ACTIVE_SESSION is None:
        raise RuntimeError("run_weekly() is not available here")
    _ACTIVE_SESSION._register_schedule("weekly", callback, weekday=int(weekday), time=time)


def _run_monthly(callback, day=1, time=""):
    if _ACTIVE_SESSION is None:
        raise RuntimeError("run_monthly() is not available here")
    _ACTIVE_SESSION._register_schedule("monthly", callback, day=int(day), time=time)


# ── parent-side runtime ────────────────────────────────────────────────


@dataclass
class PortfolioState:
    """Portfolio snapshot handed to the runtime at a decision date."""

    signal_date: pd.Timestamp
    pos: int
    cash: float
    holdings: dict[str, float]
    avg_cost: dict[str, float]
    prices: dict[str, float]
    portfolio_value: float


@dataclass
class TargetDecision:
    """Target weights and their audit reasons."""

    weights: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    reasons: dict[str, str] = field(default_factory=dict)


def _panel_payload(panel, derived: dict | None = None) -> dict:
    fields: dict[str, dict] = {}
    for name, frame in panel.fields.items():
        fields[name] = {
            "columns": [str(c) for c in frame.columns],
            "values": frame.to_numpy(dtype="float32", copy=False),
        }
    for name, frame in (derived or {}).items():
        if frame is None or frame.empty:
            continue
        aligned = frame.reindex(index=panel.index, columns=panel.columns)
        fields[str(name)] = {
            "columns": [str(c) for c in aligned.columns],
            "values": aligned.to_numpy(dtype="float32", copy=False),
        }
    return {"index": panel.index.asi8, "fields": fields}


class CodeRuntime:
    """One spawned child per strategy run, reused across decisions."""

    def __init__(
        self,
        spec,
        panel,
        *,
        params: dict | None = None,
        derived: dict | None = None,
        formulas: dict | None = None,
        rules: RuleSet | None = None,
    ) -> None:
        self._worker = start_worker()
        try:
            ruleset = rules or trading_rules.resolve_many(spec.market, panel.columns)
            constraints = getattr(spec, "constraints", None)
            payload = {
                "op": "init",
                "code": spec.code,
                "market": spec.market,
                "interval": spec.interval,
                "params": dict(params if params is not None else spec.params),
                "mode": "run",
                "formulas": dict(formulas or {}),
                "allow_short": bool(getattr(constraints, "allow_short", False)),
                "max_gross_exposure": float(getattr(constraints, "max_gross_exposure", 1.0)),
                "max_short_exposure": float(getattr(constraints, "max_short_exposure", 0.0)),
                "shortable": {
                    str(symbol): ruleset.for_symbol(str(symbol)).shortable
                    for symbol in panel.columns
                },
                "multipliers": {
                    str(symbol): ruleset.for_symbol(str(symbol)).multiplier
                    for symbol in panel.columns
                },
                **_panel_payload(panel, derived),
            }
            reply = self._worker.request(payload, timeout=30.0)
        except Exception:
            self._worker.kill()
            raise
        self.manifest: dict = reply.get("manifest") or {}

    def decide(
        self,
        state: PortfolioState,
        callbacks: list[str] | None = None,
        log_sink=None,
    ) -> TargetDecision:
        positions = {
            symbol: {"shares": float(shares), "avg_cost": float(state.avg_cost.get(symbol, 0.0))}
            for symbol, shares in state.holdings.items()
        }
        reply = self._worker.request(
            {
                "op": "decide",
                "state": {
                    "pos": int(state.pos),
                    "cash": float(state.cash),
                    "positions": positions,
                    "prices": {k: float(v) for k, v in state.prices.items() if _finite(v)},
                },
                "callbacks": list(callbacks or []),
            }
        )
        weights = pd.Series(reply.get("weights") or {}, dtype=float)
        if log_sink is not None:
            for line in reply.get("logs") or []:
                log_sink(str(line))
        return TargetDecision(weights=weights, reasons=dict(reply.get("reasons") or {}))

    def close(self) -> None:
        self._worker.close()


def _finite(value) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def compile_manifest(
    code: str,
    *,
    market: str = "cn_a",
    interval: str = "1d",
    params: dict | None = None,
    timeout: float | None = None,
) -> dict:
    """Run ``initialize`` in a child and return the validated manifest."""
    issues = validate_code(code)
    if issues:
        first = issues[0]
        raise CodeRuntimeError(
            f"line {first['line']}: {first['message']}",
            kind="validation",
            line=first.get("line"),
            issues=issues,
        )
    worker = start_worker(timeout=timeout or 10.0)
    try:
        reply = worker.request(
            {
                "op": "init",
                "code": code,
                "market": market,
                "interval": interval,
                "params": dict(params or {}),
                "mode": "compile",
            },
            timeout=timeout,
        )
    finally:
        worker.close()
    return _validate_manifest(reply.get("manifest") or {}, market, interval, code)


def _validate_manifest(manifest: dict, market: str, interval: str, code: str) -> dict:
    from backend.markets import spec as market_spec

    market_key = market_spec.get_market(market).key
    market_def = market_spec.get_market(market_key)
    try:
        market_spec.check_interval(market_key, interval)
    except market_spec.MarketError as exc:
        raise CodeRuntimeError(str(exc), kind="validation") from exc

    universe = [str(s) for s in manifest.get("universe") or []]
    universe_name = str(manifest.get("universe_name") or "").strip()
    if universe_name:
        from backend.markets import universes as market_universes

        if not market_universes.is_valid(market_key, universe_name):
            raise CodeRuntimeError(
                f"unknown universe '{universe_name}' for {market_def.label}",
                kind="validation",
            )
    elif not universe:
        raise CodeRuntimeError(
            "context.set_universe() must be called in initialize", kind="validation"
        )
    if len(universe) > MAX_SYMBOLS:
        raise CodeRuntimeError(f"at most {MAX_SYMBOLS} symbols are supported", kind="validation")
    pattern = re.compile(market_def.symbol_regex)
    invalid = [s for s in universe if not pattern.fullmatch(s)]
    if invalid:
        raise CodeRuntimeError(
            f"invalid {market_def.label} symbol(s): {', '.join(invalid[:3])}",
            kind="validation",
        )

    available = set(market_def.fields)
    fields = [str(f) for f in manifest.get("fields") or ["close"]]
    unknown = [f for f in fields if f not in available]
    if unknown:
        raise CodeRuntimeError(
            f"field(s) {sorted(unknown)} are not available for {market_def.label}",
            kind="validation",
        )

    metadata = manifest.get("metadata") or {}
    if str(metadata.get("direction_mode") or "long_only") != "long_only":
        raise CodeRuntimeError("only long-only strategies are supported", kind="validation")

    warmup = int(manifest.get("warmup") or 0)
    if warmup < 0 or warmup > MAX_WARMUP:
        raise CodeRuntimeError(f"warmup must be within 0..{MAX_WARMUP}", kind="validation")

    entrypoints = manifest.get("entrypoints") or {}
    schedules = manifest.get("schedules") or []
    if not entrypoints.get("handle_data") and not schedules and not entrypoints.get("initialize"):
        raise CodeRuntimeError(
            "strategy defines neither handle_data nor a scheduled callback", kind="validation"
        )
    if not entrypoints.get("handle_data") and not schedules:
        raise CodeRuntimeError(
            "strategy defines neither handle_data nor a scheduled callback", kind="validation"
        )

    indicators = [dict(item) for item in (manifest.get("indicators") or []) if item.get("key")]
    factors = [str(item) for item in (manifest.get("factors") or []) if str(item).strip()]
    pools = [
        {"id": str(item.get("id")), "version": int(item.get("version") or 0)}
        for item in (manifest.get("pools") or [])
        if item.get("id")
    ]

    result = {
        "apiVersion": 1,
        "engine": "code",
        "universe": universe,
        "universeName": universe_name,
        "benchmark": str(manifest.get("benchmark") or ""),
        "frequency": interval,
        "fields": fields,
        "warmup": warmup,
        "metadata": metadata,
        "schedules": schedules,
        "entrypoints": entrypoints,
        "indicators": indicators,
        "factors": factors,
        "pools": pools,
        "codeHash": hash_code(code),
        "warnings": [],
    }
    result["warnings"] = manifest_warnings(result, market, interval)
    return result


def scheduled_dates(
    index: pd.DatetimeIndex,
    manifest: dict,
    *,
    warmup: int = 0,
    start: pd.Timestamp | None = None,
    end: pd.Timestamp | None = None,
    market: str = "cn_a",
    interval: str = "1d",
) -> dict[pd.Timestamp, list[str]]:
    """Map each decision bar to the callbacks that should run on it.

    ``daily`` means the first bar of each trading day, so a run_daily callback
    fires once per day whether the panel is daily or hourly. ``handle_data``
    is per bar by definition.
    """
    if len(index) == 0:
        return {}
    warmup = max(0, int(warmup or 0))
    lo = int(index.searchsorted(start, side="left")) if start is not None else 0
    hi = int(index.searchsorted(end, side="right")) if end is not None else len(index)
    lo = max(lo, warmup)
    hi = max(hi, lo)
    if lo >= hi:
        return {}
    positions = list(range(lo, hi))
    local = session_index(index, market, interval)

    entrypoints = manifest.get("entrypoints") or {}
    schedules = list(manifest.get("schedules") or [])
    decision: dict[pd.Timestamp, list[str]] = {}

    def add(position: int, name: str) -> None:
        stamp = index[position]
        decision.setdefault(stamp, [])
        if name not in decision[stamp]:
            decision[stamp].append(name)

    if entrypoints.get("handle_data"):
        for position in positions:
            add(position, "handle_data")

    by_day: dict = {}
    weekly: dict = {}
    monthly: dict = {}
    for position in positions:
        stamp = local[position]
        by_day.setdefault(stamp.date(), []).append(position)
        iso = stamp.isocalendar()
        weekly.setdefault((int(iso.year), int(iso.week)), []).append(position)
        monthly.setdefault((stamp.year, stamp.month), []).append(position)

    for schedule in schedules:
        kind = str(schedule.get("kind") or "")
        name = str(schedule.get("callback") or "")
        if not name:
            continue
        if kind == "daily":
            for group in by_day.values():
                add(group[0], name)
        elif kind == "weekly":
            weekday = int(schedule.get("weekday") or 0) % 7
            for group in weekly.values():
                first = local[group[0]]
                target = first.date() - timedelta(days=first.weekday()) + timedelta(days=weekday)
                chosen = next((p for p in group if local[p].date() >= target), group[-1])
                add(chosen, name)
        elif kind == "monthly":
            day = int(schedule.get("day") or 1)
            for group in monthly.values():
                last_day = local[group[-1]].day
                target = min(max(day, 1), last_day)
                chosen = next((p for p in group if local[p].day >= target), group[-1])
                add(chosen, name)

    return dict(sorted(decision.items()))


def manifest_warnings(manifest: dict, market: str, interval: str = "1d") -> list[str]:
    from backend.markets import spec as market_spec

    warnings: list[str] = []
    available = set(market_spec.available_fields(market, interval))
    benchmark = str(manifest.get("benchmark") or "")
    if not benchmark:
        warnings.append("no benchmark declared; the equal-weight universe is used")
    for field_name in manifest.get("fields") or []:
        if field_name not in available:
            warnings.append(f"field '{field_name}' is not available for {market}")
    return warnings


__all__ = [
    "CodeRuntime",
    "CodeRuntimeError",
    "PortfolioState",
    "TargetDecision",
    "compile_manifest",
    "hash_code",
    "scheduled_dates",
    "validate_code",
]
