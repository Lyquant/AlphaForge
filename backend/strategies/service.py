"""Strategy registry: persistence, and the shared signal computation."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import uuid
from collections import OrderedDict
from dataclasses import asdict, dataclass, field
from datetime import date, datetime

import pandas as pd

from backend.core import events, jobs
from backend.core.db import execute, execute_one, query, transaction
from backend.factors.engine.ast import fields, lookback
from backend.factors.engine.errors import ExpressionError
from backend.factors.engine.evaluator import evaluate_frame
from backend.factors.engine.panel import Panel, load_panel
from backend.factors.engine.parser import compile_expression
from backend.factors.engine.processors import apply_processors
from backend.factors.pools import PoolError, combine_pool_frames, pool_snapshot
from backend.markets import bars as market_bars
from backend.markets import rules as trading_rules
from backend.markets.calendar import bar_label
from backend.strategies import activity, code_runtime, signals, versions
from backend.strategies.sandbox import CodeRuntimeError
from backend.strategies.spec import StrategyError, StrategySpec

logger = logging.getLogger(__name__)

TRADING_FIELDS = {
    "close",
    "open",
    "volume",
    "amount",
    "factor",
    "is_limit_up",
    "is_limit_down",
    "is_suspended",
    "limit_up_price",
    "limit_down_price",
}
_CODE_FIELDS = TRADING_FIELDS

_LIST_COLUMNS = (
    "strategy_id, strategy_name, description, market, universe, interval, benchmark, expression, "
    "factor_name, direction, rebalance, selection, weighting, constraints, cost_model, "
    "engine, code_hash, params, factor_pool_id, factor_pool_version, status, origin, actor, "
    "created_at, updated_at"
)

_COMPILE_CACHE_SIZE = 64
_compile_cache: OrderedDict[str, tuple[dict | None, list, list]] = OrderedDict()
_compile_lock = threading.Lock()


@dataclass
class SignalResult:
    """The panel, the raw signal values and the target weights."""

    panel: Panel
    values: pd.DataFrame
    weights: pd.DataFrame


def row_to_spec(row: dict) -> StrategySpec:
    return StrategySpec.from_dict(
        {
            "name": row["strategy_name"],
            "description": row["description"],
            "market": row["market"],
            "universe": row.get("universe") or "stocks",
            "interval": row.get("interval") or "1d",
            "benchmark": row.get("benchmark") or "",
            "expression": row["expression"],
            "factor_name": row["factor_name"],
            "direction": row["direction"],
            "rebalance": row["rebalance"],
            "selection": row.get("selection") or {},
            "weighting": row["weighting"],
            "constraints": row.get("constraints") or {},
            "cost_model": row.get("cost_model") or {},
            "engine": row.get("engine") or "expression",
            "code": row.get("code") or "",
            "code_hash": row.get("code_hash") or "",
            "manifest": row.get("manifest") or {},
            "params": row.get("params") or {},
            "factor_pool_id": row.get("factor_pool_id") or "",
            "factor_pool_version": int(row.get("factor_pool_version") or 0),
        }
    )


def blank_clause() -> tuple[str, list]:
    """SQL (over the `strategies` table) that is true for an untouched stub.

    A "new strategy" session creates a blank row up front so the assistant has
    a scope; the row is not a strategy until the assistant saves the first real
    version, so listings leave it out.
    """
    return (
        "engine='code' AND code_hash=%s AND NOT EXISTS ("
        "SELECT 1 FROM strategy_source_versions v "
        "WHERE v.strategy_id = strategies.strategy_id AND v.version > 1)",
        [BLANK_CODE_HASH],
    )


def _strategy_filters(
    status: str = "",
    q: str = "",
    market: str = "",
    engine: str = "",
    origin: str = "",
    include_blank: bool = False,
) -> tuple[str, list]:
    clauses: list[str] = []
    params: list = []
    if not include_blank:
        clause, clause_params = blank_clause()
        clauses.append(f"NOT ({clause})")
        params.extend(clause_params)
    if status:
        clauses.append("status=%s")
        params.append(status)
    if market:
        clauses.append("market=%s")
        params.append(market)
    if engine:
        clauses.append("engine=%s")
        params.append(engine)
    if origin:
        clauses.append("origin=%s")
        params.append(origin)
    if q.strip():
        like = f"%{q.strip()}%"
        clauses.append("(strategy_name ILIKE %s OR description ILIKE %s OR expression ILIKE %s)")
        params.extend([like, like, like])
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


def list_strategies(
    status: str = "",
    limit: int = 200,
    offset: int = 0,
    *,
    q: str = "",
    market: str = "",
    origin: str = "",
    engine: str = "",
    include_blank: bool = False,
) -> list[dict]:
    where, params = _strategy_filters(status, q, market, engine, origin, include_blank)
    params.extend([max(1, min(500, int(limit))), max(0, int(offset))])
    return query(
        f"SELECT {_LIST_COLUMNS} FROM strategies{where} "
        "ORDER BY updated_at DESC LIMIT %s OFFSET %s",
        tuple(params),
    )


def count_strategies(
    status: str = "",
    *,
    q: str = "",
    market: str = "",
    engine: str = "",
    origin: str = "",
    include_blank: bool = False,
) -> int:
    where, params = _strategy_filters(status, q, market, engine, origin, include_blank)
    row = execute_one(f"SELECT count(*) AS n FROM strategies{where}", tuple(params))
    return int(row["n"]) if row else 0


def get_strategy(strategy_id: str) -> dict | None:
    return execute_one("SELECT * FROM strategies WHERE strategy_id=%s", (strategy_id,))


def get_strategy_by_name(name: str) -> dict | None:
    return execute_one("SELECT * FROM strategies WHERE strategy_name=%s", (name,))


def _compile_key(code: str, market: str, interval: str, params: dict) -> str:
    payload = "\x1f".join([code, market, interval, json.dumps(params, sort_keys=True, default=str)])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _compile_cached(
    code: str, *, market: str, interval: str, params: dict
) -> tuple[dict | None, list, list]:
    """Compile a manifest once per (code, market, interval, params).

    The child process that runs ``initialize`` is expensive; the cache keeps
    saves, restores and repeated validations from spawning it again.
    """
    key = _compile_key(code, market, interval, params)
    with _compile_lock:
        hit = _compile_cache.get(key)
        if hit is not None:
            _compile_cache.move_to_end(key)
            return hit
    row = execute_one(
        "SELECT manifest, errors, warnings FROM strategy_compile_cache WHERE cache_key=%s",
        (key,),
    )
    if row:
        result = (
            row.get("manifest") or None,
            list(row.get("errors") or []),
            list(row.get("warnings") or []),
        )
    else:
        try:
            manifest = code_runtime.compile_manifest(
                code, market=market, interval=interval, params=params
            )
            result = (
                manifest,
                [],
                code_runtime.manifest_warnings(manifest, market, interval),
            )
        except CodeRuntimeError as exc:
            errors = exc.issues or [
                {
                    "line": exc.line or 0,
                    "column": 0,
                    "message": str(exc),
                    "kind": exc.kind,
                }
            ]
            result = (None, errors, [])
        # A crashed child says nothing about the code; caching it would make
        # the failure permanent for this exact source.
        transient = any(str(item.get("kind")) in ("crashed", "internal") for item in result[1])
        if not transient:
            try:
                execute(
                    "INSERT INTO strategy_compile_cache "
                    "(cache_key, code_hash, manifest, errors, warnings) "
                    "VALUES (%s, %s, %s, %s, %s) "
                    "ON CONFLICT (cache_key) DO UPDATE SET manifest=EXCLUDED.manifest, "
                    "errors=EXCLUDED.errors, warnings=EXCLUDED.warnings",
                    (
                        key,
                        code_runtime.hash_code(code),
                        result[0] or {},
                        result[1],
                        result[2],
                    ),
                )
            except Exception:  # noqa: BLE001 - the cache must not block validation
                logger.debug("compile cache write failed", exc_info=True)
    with _compile_lock:
        _compile_cache[key] = result
        _compile_cache.move_to_end(key)
        while len(_compile_cache) > _COMPILE_CACHE_SIZE:
            _compile_cache.popitem(last=False)
    return result


def _pin_code_pool_versions(spec: StrategySpec) -> None:
    """Turn use_pool(id) declarations into a pinned pool version."""
    from backend.factors import pools as factor_pools

    entries = [dict(item) for item in (spec.manifest or {}).get("pools") or []]
    if not entries:
        return
    changed = False
    for item in entries:
        if int(item.get("version") or 0):
            continue
        versions = factor_pools.list_versions(str(item.get("id") or ""))
        if not versions:
            raise StrategyError(f"factor pool '{item.get('id')}' has no versions")
        item["version"] = int(versions[0]["version"])
        changed = True
    if changed:
        spec.manifest = {**(spec.manifest or {}), "pools": entries}


def _prepare_spec(spec: StrategySpec) -> None:
    if spec.engine == "code":
        manifest, errors, _warnings = _compile_cached(
            spec.code, market=spec.market, interval=spec.interval, params=spec.params
        )
        if errors or manifest is None:
            first = errors[0] if errors else {"line": 0, "message": "compilation failed"}
            raise StrategyError(f"line {first.get('line', 0)}: {first.get('message', '')}")
        spec.manifest = manifest
        spec.code_hash = manifest["codeHash"]
        _pin_code_pool_versions(spec)
    elif spec.engine == "pool":
        from backend.factors import pools as factor_pools

        if not spec.factor_pool_id.strip():
            raise StrategyError("a pool strategy needs factor_pool_id")
        try:
            snapshot = pool_snapshot(spec.factor_pool_id, spec.factor_pool_version)
            if (
                snapshot["market"] != spec.market
                or snapshot["universe"] != spec.universe
                or snapshot["interval"] != spec.interval
            ):
                raise StrategyError("factor pool scope does not match the strategy")
            if not spec.factor_pool_version:
                pool = factor_pools.get_pool(spec.factor_pool_id)
                if pool:
                    spec.factor_pool_version = int(pool["current_version"])
        except PoolError as exc:
            raise StrategyError(str(exc)) from exc
    spec.validate()


def _record_version(
    strategy_id: str,
    spec: StrategySpec,
    note: str,
    origin: str = "ui",
    actor: str = "",
) -> None:
    execute_one(
        "SELECT strategy_id FROM strategies WHERE strategy_id=%s FOR UPDATE",
        (strategy_id,),
    )
    if spec.engine == "code":
        source = spec.code
    elif spec.engine == "pool":
        source = f"pool:{spec.factor_pool_id}@{spec.factor_pool_version}"
    else:
        source = spec.expression
    versions.save_version(
        strategy_id,
        code=source,
        code_hash=spec.code_hash,
        manifest=spec.manifest,
        params=spec.params,
        spec=asdict(spec),
        note=note,
        origin=origin,
        actor=actor,
    )
    activity.log(strategy_id, f"strategy {note}", scope="registry")
    events.emit(
        "strategy.saved",
        {
            "strategy_id": strategy_id,
            "engine": spec.engine,
            "code_hash": spec.code_hash,
            "note": note,
            "origin": origin,
            "actor": actor,
        },
    )


def create_strategy(spec: StrategySpec, *, origin: str = "ui", actor: str = "") -> dict:
    _prepare_spec(spec)
    with transaction():
        if get_strategy_by_name(spec.name):
            raise StrategyError(f"a strategy named '{spec.name}' already exists")
        strategy_id = f"st-{uuid.uuid4().hex[:10]}"
        execute(
            "INSERT INTO strategies (strategy_id, strategy_name, description, market, universe, "
            "interval, benchmark, expression, factor_name, direction, rebalance, selection, weighting, "
            "constraints, cost_model, engine, code, code_hash, manifest, params, "
            "factor_pool_id, factor_pool_version, status, origin, actor) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'active', %s, %s)",
            (
                strategy_id,
                spec.name,
                spec.description,
                spec.market,
                spec.universe,
                spec.interval,
                spec.benchmark,
                spec.expression,
                spec.factor_name,
                spec.direction,
                spec.rebalance,
                _jsonb(asdict(spec.selection)),
                spec.weighting,
                _jsonb(asdict(spec.constraints)),
                _jsonb(asdict(spec.cost_model)),
                spec.engine,
                spec.code,
                spec.code_hash,
                _jsonb(spec.manifest),
                _jsonb(spec.params),
                spec.factor_pool_id,
                spec.factor_pool_version,
                origin,
                actor,
            ),
        )
        _record_version(strategy_id, spec, "created", origin, actor)
    return get_strategy(strategy_id) or {}


BLANK_CODE = '''def initialize(context):
    """Skeleton written by AlphaForge. The research assistant replaces it."""
    context.set_universe(["600000.SH"])
    context.set_benchmark("600000.SH")
    context.set_warmup(20)


def handle_data(context, data):
    pass
'''

BLANK_CODE_HASH = code_runtime.hash_code(BLANK_CODE)


def create_blank(
    *,
    origin: str = "ui",
    actor: str = "",
    name: str = "",
    market: str = "",
    universe: str = "",
    interval: str = "",
    benchmark: str = "",
) -> dict:
    """A valid, do-nothing strategy the assistant can rewrite immediately.

    Creating the row up front means a new tab already has an id, so it gets a
    scoped assistant and a version history from its first second. A caller
    (the chart, for instance) may pin the market/interval it was looking at.
    """
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    requested = str(name or "").strip()
    base = requested or f"Untitled {stamp}"
    resolved = base
    suffix = 2
    while get_strategy_by_name(resolved):
        resolved = f"{base} ({suffix})"
        suffix += 1
    spec = StrategySpec.from_dict(
        {
            "name": resolved,
            "engine": "code",
            "code": BLANK_CODE,
            "market": str(market or "cn_a"),
            "universe": str(universe or "stocks"),
            "interval": str(interval or "1d"),
            "benchmark": str(benchmark or "600000.SH"),
        }
    )
    return create_strategy(spec, origin=origin, actor=actor)


def update_strategy(
    strategy_id: str,
    spec: StrategySpec,
    *,
    version_note: str = "updated",
    origin: str = "ui",
    actor: str = "",
) -> dict | None:
    existing = get_strategy(strategy_id)
    if not existing:
        return None
    _prepare_spec(spec)
    with transaction():
        clash = get_strategy_by_name(spec.name)
        if clash and clash["strategy_id"] != strategy_id:
            raise StrategyError(f"a strategy named '{spec.name}' already exists")
        updated = execute(
            "UPDATE strategies SET strategy_name=%s, description=%s, market=%s, universe=%s, "
            "interval=%s, benchmark=%s, expression=%s, factor_name=%s, direction=%s, rebalance=%s, selection=%s, "
            "weighting=%s, constraints=%s, cost_model=%s, engine=%s, code=%s, code_hash=%s, "
            "manifest=%s, params=%s, factor_pool_id=%s, factor_pool_version=%s, "
            "updated_at=NOW() WHERE strategy_id=%s",
            (
                spec.name,
                spec.description,
                spec.market,
                spec.universe,
                spec.interval,
                spec.benchmark,
                spec.expression,
                spec.factor_name,
                spec.direction,
                spec.rebalance,
                _jsonb(asdict(spec.selection)),
                spec.weighting,
                _jsonb(asdict(spec.constraints)),
                _jsonb(asdict(spec.cost_model)),
                spec.engine,
                spec.code,
                spec.code_hash,
                _jsonb(spec.manifest),
                _jsonb(spec.params),
                spec.factor_pool_id,
                spec.factor_pool_version,
                strategy_id,
            ),
        )
        if updated == 0:
            return None
        _record_version(strategy_id, spec, version_note, origin, actor)
    return get_strategy(strategy_id)


def delete_strategy(strategy_id: str) -> bool:
    return execute("DELETE FROM strategies WHERE strategy_id=%s", (strategy_id,)) > 0


def load_spec(strategy_id: str) -> StrategySpec:
    row = get_strategy(strategy_id)
    if not row:
        raise StrategyError(f"unknown strategy '{strategy_id}'")
    spec = row_to_spec(row)
    if (
        spec.engine == "code"
        and spec.code_hash
        and code_runtime.hash_code(spec.code) != spec.code_hash
    ):
        raise StrategyError("strategy code changed; recompile before running")
    return spec


def _jsonb(value: dict):
    from psycopg.types.json import Jsonb

    return Jsonb(value)


@dataclass
class CodeInputs:
    """Indicators/factors/pools a code strategy declared in initialize()."""

    indicators: list[dict] = field(default_factory=list)
    factors: list[dict] = field(default_factory=list)
    pools: list[dict] = field(default_factory=list)
    fields: set[str] = field(default_factory=set)
    lookback: int = 0
    formulas: dict[str, str] = field(default_factory=dict)


_INDICATOR_FIELDS = {"open", "high", "low", "close", "volume", "amount"}
_INDICATOR_LOOKBACK = 500
_derived_cache: OrderedDict[str, dict] = OrderedDict()
_derived_lock = threading.Lock()


def _code_inputs(spec: StrategySpec) -> CodeInputs:
    """Resolve manifest declarations into fields, lookback and formulas."""
    from backend.indicators import custom as custom_indicators
    from backend.markets import spec as market_spec

    manifest = spec.manifest or {}
    inputs = CodeInputs()
    indicators = [dict(item) for item in manifest.get("indicators") or [] if item.get("key")]
    if indicators:
        inputs.indicators = indicators
        inputs.fields |= _INDICATOR_FIELDS
        inputs.lookback = max(inputs.lookback, _INDICATOR_LOOKBACK)
        for item in indicators:
            key = str(item.get("key"))
            if not key.startswith("custom:"):
                continue
            row = custom_indicators.get_custom(key)
            if not row:
                raise StrategyError(f"unknown custom indicator '{key}'")
            inputs.formulas[key] = str(row.get("formula") or "")
    for name in [str(n) for n in manifest.get("factors") or [] if str(n).strip()]:
        row = execute_one(
            "SELECT expression, processors FROM factor_registry WHERE factor_name=%s",
            (name,),
        )
        if not row:
            raise StrategyError(f"unknown factor '{name}'")
        expression = str(row.get("expression") or "")
        try:
            ast = compile_expression(expression)
        except ExpressionError as exc:
            raise StrategyError(f"factor '{name}': {exc}") from exc
        inputs.factors.append(
            {
                "name": name,
                "expression": expression,
                "processors": list(row.get("processors") or []),
            }
        )
        inputs.fields |= set(fields(ast))
        inputs.lookback = max(inputs.lookback, lookback(ast))
    market_def = market_spec.get_market(spec.market)
    for item in manifest.get("pools") or []:
        pool_id = str(item.get("id") or "")
        version = int(item.get("version") or 0)
        if not pool_id:
            continue
        try:
            snapshot = pool_snapshot(pool_id, version)
        except PoolError as exc:
            raise StrategyError(str(exc)) from exc
        if str(snapshot.get("market")) != market_def.key:
            raise StrategyError(
                f"factor pool '{pool_id}' is bound to {snapshot.get('market')}, "
                f"not {market_def.key}"
            )
        if str(snapshot.get("interval") or "1d") != spec.interval:
            raise StrategyError(
                f"factor pool '{pool_id}' uses {snapshot.get('interval')}, not {spec.interval}"
            )
        for member in snapshot.get("members") or []:
            expression = str(member.get("expression") or "")
            try:
                ast = compile_expression(expression)
            except ExpressionError as exc:
                raise StrategyError(
                    f"factor pool '{pool_id}' member '{member.get('factor_name')}': {exc}"
                ) from exc
            inputs.fields |= set(fields(ast))
            inputs.lookback = max(inputs.lookback, lookback(ast))
        inputs.pools.append({"id": pool_id, "version": version, "snapshot": snapshot})
    inputs.fields &= set(market_spec.panel_fields(spec.market, spec.interval)) | {"close"}
    return inputs


def _build_code_derived(inputs: CodeInputs, panel: Panel) -> dict:
    """Precompute factor and pool signals as date x symbol frames."""
    if not inputs.factors and not inputs.pools:
        return {}
    declaration = json.dumps(
        {
            "factors": [
                [item["name"], item["expression"], item["processors"]] for item in inputs.factors
            ],
            "pools": [[item["id"], item["version"], item["snapshot"]] for item in inputs.pools],
        },
        sort_keys=True,
        default=str,
    )
    signature = ":".join(
        [
            panel.market,
            panel.universe,
            panel.interval,
            str(panel.index[0]) if len(panel.index) else "",
            str(panel.index[-1]) if len(panel.index) else "",
            str(len(panel.columns)),
            str(hash(tuple(panel.columns))),
            hashlib.sha1(declaration.encode()).hexdigest(),
        ]
    )
    with _derived_lock:
        cached = _derived_cache.get(signature)
        if cached is not None:
            _derived_cache.move_to_end(signature)
            return dict(cached)

    derived: dict = {}
    for item in inputs.factors:
        frame = evaluate_frame(compile_expression(item["expression"]), panel)
        frame = panel.slice(frame)
        if item["processors"]:
            frame = apply_processors(frame, item["processors"])
        derived[f"factor:{item['name']}"] = frame.reindex(index=panel.index, columns=panel.columns)
    for item in inputs.pools:
        derived[f"pool:{item['id']}"] = combine_pool_frames(item["snapshot"], panel)
    with _derived_lock:
        _derived_cache[signature] = dict(derived)
        while len(_derived_cache) > 8:
            _derived_cache.popitem(last=False)
    return derived


def load_code_panel(
    spec: StrategySpec, *, start=None, end=None, inputs: CodeInputs | None = None
) -> Panel:
    """Load only the symbols and fields a code strategy subscribed to."""
    from backend.markets import spec as market_spec

    manifest = spec.manifest or {}
    symbols = [str(s) for s in manifest.get("universe") or [] if s]
    available = set(market_spec.panel_fields(spec.market, spec.interval))
    wanted = (set(manifest.get("fields") or ["close"]) | _CODE_FIELDS) & available
    wanted.add("close")
    if inputs is not None:
        wanted |= inputs.fields & available
    return load_panel(
        spec.market,
        str(manifest.get("universeName") or spec.universe),
        spec.interval,
        start=start,
        end=end,
        fields=wanted,
        lookback=max(
            int(manifest.get("warmup") or 0), inputs.lookback if inputs is not None else 0
        ),
        forward=0,
        symbols=symbols or None,
    )


def load_benchmark(spec: StrategySpec, start, end) -> pd.Series | None:
    symbol = str(spec.benchmark or (spec.manifest or {}).get("benchmark") or "")
    if not symbol:
        return None
    try:
        return market_bars.index_close(spec.market, symbol, start, end, spec.interval)
    except Exception as exc:  # noqa: BLE001 - the benchmark is optional
        logger.warning("benchmark %s unavailable: %s", symbol, exc)
        return None


def validate_strategy_code(
    code: str, *, market: str = "cn_a", interval: str = "1d", params: dict | None = None
) -> dict:
    """Validate without persisting; always returns an envelope, never raises."""
    issues = code_runtime.validate_code(code)
    code_hash = code_runtime.hash_code(code)
    if issues:
        return {
            "valid": False,
            "manifest": None,
            "errors": issues,
            "warnings": [],
            "code_hash": code_hash,
        }
    manifest, errors, warnings = _compile_cached(
        code, market=market, interval=interval, params=params or {}
    )
    if errors or manifest is None:
        return {
            "valid": False,
            "manifest": None,
            "errors": errors,
            "warnings": warnings,
            "code_hash": code_hash,
        }
    return {
        "valid": True,
        "manifest": manifest,
        "errors": [],
        "warnings": warnings,
        "code_hash": manifest["codeHash"],
    }


def _positive_number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and number > 0 else None


def research_state(state, panel: Panel):
    """Express an execution-price account book in the panel's research units.

    Paper and live accounts hold raw shares at raw prices; a code strategy in
    a backtest sees adjusted shares at adjusted prices. Converting the book
    with the bar's factor keeps ``get_position()`` and ``data.current()`` in
    one price universe, so the same strategy behaves identically in both
    modes. Cash and equity are unchanged by the conversion.
    """
    from dataclasses import replace

    if state is None or state.signal_date not in panel.index:
        return state
    row = panel.close().loc[state.signal_date]
    holdings: dict[str, float] = {}
    avg_cost: dict[str, float] = {}
    prices: dict[str, float] = {}
    for symbol, shares in state.holdings.items():
        adj = _positive_number(row.get(symbol) if symbol in row.index else None)
        raw = _positive_number(state.prices.get(symbol))
        if adj is not None and raw is not None:
            ratio = adj / raw
            holdings[symbol] = float(shares) / ratio
            avg_cost[symbol] = float(state.avg_cost.get(symbol, 0.0)) * ratio
            prices[symbol] = adj
        else:
            holdings[symbol] = float(shares)
            avg_cost[symbol] = float(state.avg_cost.get(symbol, 0.0))
            if raw is not None:
                prices[symbol] = raw
    for symbol, raw_price in state.prices.items():
        if symbol in prices:
            continue
        adj = _positive_number(row.get(symbol) if symbol in row.index else None)
        raw = _positive_number(raw_price)
        if adj is not None:
            prices[symbol] = adj
        elif raw is not None:
            prices[symbol] = raw
    return replace(state, holdings=holdings, avg_cost=avg_cost, prices=prices)


def _compute_code_signal(spec: StrategySpec, *, start=None, end=None, state=None) -> SignalResult:
    from backend.backtest.engine import simulate

    inputs = _code_inputs(spec)
    panel = load_code_panel(spec, start=start, end=end, inputs=inputs)
    derived = _build_code_derived(inputs, panel)
    ruleset = trading_rules.resolve_many(spec.market, panel.columns)
    runtime = code_runtime.CodeRuntime(
        spec,
        panel,
        params=spec.params,
        derived=derived,
        formulas=inputs.formulas,
        rules=ruleset,
    )
    try:
        decisions = code_runtime.scheduled_dates(
            panel.index,
            spec.manifest,
            warmup=int((spec.manifest or {}).get("warmup") or 0),
            start=panel.analysis_start,
            end=panel.analysis_end,
            market=spec.market,
            interval=panel.interval,
        )
        if state is not None:
            from dataclasses import replace

            try:
                pos = int(panel.index.get_loc(state.signal_date))
            except KeyError:
                pos = len(panel.index) - 1
                state = replace(state, signal_date=panel.index[pos])
            state = replace(state, pos=pos)
            state = research_state(state, panel)
            callbacks = decisions.get(state.signal_date, [])
            decision = runtime.decide(state, callbacks)
            frame = pd.DataFrame([decision.weights], index=[state.signal_date])
            return SignalResult(panel=panel, values=frame, weights=frame)
        result = simulate(
            spec,
            panel,
            None,
            initial_cash=1_000_000.0,
            target_provider=runtime.decide,
            decision_dates=decisions,
            rules=ruleset,
        )
        weights = result.targets
        return SignalResult(panel=panel, values=weights, weights=weights)
    finally:
        runtime.close()


def is_rebalance_day(spec: StrategySpec, panel: Panel, day) -> bool:
    """Whether ``day`` is a scheduled decision date for this strategy.

    Paper trading schedules a tick every weekday; acting on every tick would
    make a weekly or monthly strategy trade daily. Expression strategies use
    the same calendar anchors as the backtest; code strategies use their
    compiled schedules.
    """
    stamp = pd.Timestamp(day)
    if spec.engine == "code":
        dates = code_runtime.scheduled_dates(
            panel.index,
            spec.manifest or {},
            warmup=int((spec.manifest or {}).get("warmup") or 0),
            start=panel.analysis_start,
            end=panel.analysis_end,
            market=spec.market,
            interval=panel.interval,
        )
        return stamp in dates
    anchors = signals.rebalance_dates(
        panel.index,
        spec.rebalance,
        start=panel.analysis_start,
        market=spec.market,
        interval=panel.interval,
    )
    return stamp in anchors


def compute_signal(
    spec: StrategySpec,
    *,
    start=None,
    end=None,
    fields_needed: set[str] | list[str] | None = None,
    state=None,
) -> SignalResult:
    """Evaluate the strategy source (expression, code or factor pool) into weights."""
    if spec.engine == "code":
        return _compute_code_signal(spec, start=start, end=end, state=state)

    if spec.engine == "pool":
        from backend.factors import pools as factor_pools

        try:
            snapshot = pool_snapshot(spec.factor_pool_id, spec.factor_pool_version)
            if (
                snapshot["market"] != spec.market
                or snapshot["universe"] != spec.universe
                or snapshot["interval"] != spec.interval
            ):
                raise StrategyError("factor pool scope does not match the strategy")
            panel, values = factor_pools.compute_pool_signal(
                snapshot,
                start=start,
                end=end,
                extra_fields=set(fields_needed or TRADING_FIELDS),
            )
        except PoolError as exc:
            raise StrategyError(str(exc)) from exc
    else:
        try:
            ast = compile_expression(spec.expression)
        except ExpressionError as exc:
            raise StrategyError(f"invalid expression: {exc}") from exc

        from backend.markets import spec as market_spec

        available = set(market_spec.panel_fields(spec.market, spec.interval))
        wanted = (set(fields_needed or TRADING_FIELDS) | set(fields(ast))) & available
        wanted.add("close")
        panel = load_panel(
            spec.market,
            spec.universe,
            spec.interval,
            start=start,
            end=end,
            fields=wanted,
            lookback=max(lookback(ast), 20),
            forward=0,
        )
        values = evaluate_frame(ast, panel)

    liquidity = None
    if spec.constraints.min_amount > 0 and "amount" in panel.fields:
        liquidity = signals.liquidity_filter(panel.field("amount"))
    limit_up = panel.field("is_limit_up") if "is_limit_up" in panel.fields else None
    volatility = None
    if spec.weighting == "inverse_vol":
        volatility = signals.inverse_volatility(panel.close())
    from backend.markets import sectors as sector_data
    from backend.markets import universes as market_universes

    eligible = market_universes.point_in_time_mask(
        spec.market, spec.universe, panel.index, panel.columns
    )
    weights = signals.target_weights(
        spec,
        values,
        liquidity=liquidity,
        limit_up=limit_up,
        volatility=volatility,
        sectors=sector_data.industry_map(spec.market),
        eligible=eligible,
    )
    return SignalResult(panel=panel, values=values, weights=weights)


def preview_payload(result: SignalResult, top: int = 50) -> dict:
    weights = result.weights
    holdings = weights.index
    counts = (weights > 0).sum(axis=1)
    last = weights.iloc[-1] if len(weights) else weights
    selected = last[last > 0].sort_values(ascending=False)
    return {
        "dates": [bar_label(d) for d in holdings],
        "holding_counts": [int(count) for count in counts.tolist()],
        "latest_holdings": [
            {"ts_code": code, "weight": float(weight)}
            for code, weight in selected.head(max(1, int(top))).items()
        ],
        "latest_date": bar_label(holdings[-1]) if len(holdings) else None,
    }


def run_preview_job(job: dict, ctx: jobs.JobContext) -> None:
    params = job.get("params") or {}
    strategy_id = str(params.get("strategy_id") or job.get("factor_name") or "")
    row = get_strategy(strategy_id)
    if not row:
        ctx.finish("failed", f"unknown strategy '{strategy_id}'")
        return
    spec = row_to_spec(row)
    try:
        result = compute_signal(
            spec,
            start=date.fromisoformat(str(params["start_date"]))
            if params.get("start_date")
            else None,
            end=date.fromisoformat(str(params["end_date"])) if params.get("end_date") else None,
        )
        payload = preview_payload(result, int(params.get("top") or 50))
    except Exception as exc:  # noqa: BLE001 - the failure belongs on the job
        ctx.log(f"preview failed: {exc}", "error")
        ctx.finish("failed", str(exc))
        return
    payload["strategy_id"] = strategy_id
    ctx.update(result=payload, progress=100)
    ctx.finish("completed")


__all__ = [
    "agent_activity",
    "SignalResult",
    "TRADING_FIELDS",
    "compute_signal",
    "is_rebalance_day",
    "preview_payload",
    "run_preview_job",
    "create_strategy",
    "delete_strategy",
    "get_strategy",
    "get_strategy_by_name",
    "list_strategies",
    "load_benchmark",
    "load_code_panel",
    "load_spec",
    "row_to_spec",
    "update_strategy",
    "validate_strategy_code",
]


def agent_activity(strategy_id: str = "", limit: int = 50) -> list[dict]:
    """Recent agent-driven actions across strategies, newest first.

    In-flight jobs come first-class (a run row only exists once the backtest
    finishes), then finished runs with their metrics, then strategy saves.
    """
    rows = query(
        """
        WITH activity AS (
            SELECT 'job'::text AS kind,
                   j.created_at AS ts,
                   coalesce(j.params->>'source_id', '') AS strategy_id,
                   ''::text AS run_id,
                   coalesce((j.params->>'source_version')::int, 0) AS version,
                   j.status AS status,
                   j.progress AS progress,
                   NULL::float8 AS total_return
              FROM compute_jobs j
             WHERE j.job_type = 'backtest'
               AND j.params->>'origin' = 'agent'
               -- A failed job never gets a run row, so it has to appear here
               -- or the workbench would just go quiet with no explanation.
               AND j.status IN ('queued', 'running', 'failed', 'cancelled')
               AND j.created_at > NOW() - INTERVAL '1 day'
            UNION ALL
            SELECT 'run',
                   r.created_at,
                   r.strategy_id,
                   r.run_id,
                   coalesce(r.source_version, 0),
                   r.status,
                   100,
                   (r.metrics->>'total_return')::float8
              FROM backtest_runs r
             WHERE r.origin = 'agent'
               AND r.created_at > NOW() - INTERVAL '1 day'
            UNION ALL
            SELECT 'strategy',
                   e.created_at,
                   coalesce(e.payload->>'strategy_id', ''),
                   '',
                   0,
                   'saved',
                   0,
                   NULL::float8
              FROM event_log e
             WHERE e.topic = 'strategy.saved'
               AND e.payload->>'origin' = 'agent'
               AND e.created_at > NOW() - INTERVAL '1 day'
        )
        SELECT a.kind, a.ts, a.strategy_id, s.strategy_name, a.run_id, a.version,
               a.status, a.progress, a.total_return
          FROM activity a
          LEFT JOIN strategies s ON s.strategy_id = a.strategy_id
         WHERE (%s = '' OR a.strategy_id = %s)
         ORDER BY a.ts DESC
         LIMIT %s
        """,
        (strategy_id, strategy_id, max(1, min(200, int(limit)))),
    )
    return [dict(row) for row in rows]
