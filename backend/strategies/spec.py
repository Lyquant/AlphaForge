"""Strategy specification: what a strategy is, and what is allowed.

A strategy is the bridge between research and execution: it turns a factor
expression into a position rule (which names to hold, how much, when to
rebalance, what the costs are). The same specification is replayed by the
backtest engine and consumed by the paper-trading runner, so it is stored
once in the registry with its parameters versioned.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace

from backend.factors.engine.errors import ExpressionError
from backend.factors.engine.parser import compile_expression

DIRECTIONS = ("higher_is_long", "lower_is_long")
REBALANCES = ("daily", "weekly", "monthly")
SELECTION_MODES = ("top_n", "quantile")
WEIGHTINGS = ("equal", "score", "inverse_vol")
ENGINES = ("expression", "code", "pool")

LOT_SIZE = 100


class StrategyError(ValueError):
    """Raised when a strategy specification is invalid."""


def _int_or(value, default: int) -> int:
    """Coerce to int, keeping an explicit 0 so validation can reject it."""
    if value is None or value == "":
        return default
    return int(value)


def _float_or(value, default: float) -> float:
    """Coerce to float, keeping an explicit 0 so validation can reject it."""
    if value is None or value == "":
        return default
    return float(value)


def _market_costs(market: str) -> dict:
    """Cost defaults follow the market; A-share costs are not universal."""
    from backend.markets.spec import MarketError, get_market

    try:
        return dict(get_market(market).default_cost_model)
    except MarketError:
        return {
            "commission_bps": 2.5,
            "min_commission": 5.0,
            "stamp_duty_bps": 5.0,
            "slippage_bps": 10.0,
        }


@dataclass
class Selection:
    """How names are picked from the cross-section."""

    mode: str = "top_n"
    top_n: int = 50
    quantile: float = 0.2

    def validate(self) -> None:
        if self.mode not in SELECTION_MODES:
            raise StrategyError(f"selection mode must be one of {list(SELECTION_MODES)}")
        if self.mode == "top_n" and int(self.top_n) < 1:
            raise StrategyError("selection.top_n must be at least 1")
        if self.mode == "quantile" and not 0 < float(self.quantile) <= 1:
            raise StrategyError("selection.quantile must be within (0, 1]")

    @property
    def count(self) -> int:
        """Number of names selected when the mode is ``top_n``."""
        return max(1, int(self.top_n))


@dataclass
class Constraints:
    """Portfolio constraints applied to the target weights."""

    max_weight: float = 0.1
    max_holdings: int = 50
    min_amount: float = 0.0
    max_sector_weight: float = 1.0
    skip_limit_moved: bool = True
    allow_short: bool = False
    max_gross_exposure: float = 1.0
    max_short_exposure: float = 0.0

    def validate(self) -> None:
        if not 0 < float(self.max_weight) <= 1:
            raise StrategyError("constraints.max_weight must be within (0, 1]")
        if int(self.max_holdings) < 1:
            raise StrategyError("constraints.max_holdings must be at least 1")
        if float(self.min_amount) < 0:
            raise StrategyError("constraints.min_amount must not be negative")
        if not 0 < float(self.max_sector_weight) <= 1:
            raise StrategyError("constraints.max_sector_weight must be within (0, 1]")
        if float(self.max_gross_exposure) <= 0:
            raise StrategyError("constraints.max_gross_exposure must be positive")
        if not 0 <= float(self.max_short_exposure) <= float(self.max_gross_exposure):
            raise StrategyError(
                "constraints.max_short_exposure must be within [0, max_gross_exposure]"
            )


@dataclass
class CostModel:
    """Trading costs in basis points."""

    commission_bps: float = 2.5
    min_commission: float = 5.0
    stamp_duty_bps: float = 5.0
    slippage_bps: float = 10.0
    # Annualised carry, charged per bar in the backtest.
    borrow_bps: float = 0.0
    financing_bps: float = 0.0
    # Hong Kong charges stamp duty on both sides; A-shares and US do not.
    stamp_duty_both_sides: bool = False

    def validate(self) -> None:
        for name in (
            "commission_bps",
            "min_commission",
            "stamp_duty_bps",
            "slippage_bps",
            "borrow_bps",
            "financing_bps",
        ):
            if float(getattr(self, name)) < 0:
                raise StrategyError(f"cost_model.{name} must not be negative")

    def buy_cost(self, amount: float) -> float:
        cost = max(self.min_commission, amount * self.commission_bps / 10_000.0)
        if self.stamp_duty_both_sides:
            cost += amount * self.stamp_duty_bps / 10_000.0
        return cost

    def sell_cost(self, amount: float) -> float:
        return max(self.min_commission, amount * self.commission_bps / 10_000.0) + (
            amount * self.stamp_duty_bps / 10_000.0
        )


@dataclass
class StrategySpec:
    """A complete strategy definition."""

    name: str
    expression: str
    description: str = ""
    market: str = "cn_a"
    universe: str = "stocks"
    interval: str = "1d"
    benchmark: str = ""
    factor_name: str = ""
    direction: str = "higher_is_long"
    rebalance: str = "weekly"
    selection: Selection = field(default_factory=Selection)
    weighting: str = "equal"
    constraints: Constraints = field(default_factory=Constraints)
    cost_model: CostModel = field(default_factory=CostModel)
    engine: str = "expression"
    code: str = ""
    code_hash: str = ""
    manifest: dict = field(default_factory=dict)
    params: dict = field(default_factory=dict)
    factor_pool_id: str = ""
    factor_pool_version: int = 0

    def validate(self) -> None:
        if not self.name.strip():
            raise StrategyError("strategy name must not be empty")
        if self.engine not in ENGINES:
            raise StrategyError(f"engine must be one of {list(ENGINES)}")
        if self.engine == "code":
            from backend.strategies.code_runtime import validate_code

            if not self.code.strip():
                raise StrategyError("strategy code must not be empty")
            issues = validate_code(self.code)
            if issues:
                first = issues[0]
                raise StrategyError(f"line {first['line']}: {first['message']}")
            if not self.manifest:
                raise StrategyError("strategy code has not been compiled")
        elif self.engine == "pool":
            if not self.factor_pool_id.strip():
                raise StrategyError("a pool strategy needs factor_pool_id")
        else:
            if not self.expression.strip():
                raise StrategyError("strategy expression must not be empty")
            try:
                compile_expression(self.expression)
            except ExpressionError as exc:
                raise StrategyError(f"invalid expression: {exc}") from exc
        if self.direction not in DIRECTIONS:
            raise StrategyError(f"direction must be one of {list(DIRECTIONS)}")
        if self.rebalance not in REBALANCES:
            raise StrategyError(f"rebalance must be one of {list(REBALANCES)}")
        if self.weighting not in WEIGHTINGS:
            raise StrategyError(f"weighting must be one of {list(WEIGHTINGS)}")
        if self.constraints.allow_short and self.engine in ("expression", "pool"):
            raise StrategyError(
                "allow_short is only supported by code strategies; "
                "expression and pool selection stay long-only"
            )
        from backend.markets import spec as market_spec
        from backend.markets import universes

        try:
            market_spec.check_interval(market_spec.get_market(self.market).key, self.interval)
        except market_spec.MarketError as exc:
            raise StrategyError(str(exc)) from exc
        if not universes.is_valid(self.market, self.universe):
            raise StrategyError(f"unknown universe '{self.universe}' for {self.market}")
        self.selection.validate()
        self.constraints.validate()
        self.cost_model.validate()

    def with_overrides(self, overrides: dict | None) -> StrategySpec:
        """Return a validated copy with grid/parameter overrides applied.

        Supported keys: ``top_n``, ``quantile``, ``selection_mode``,
        ``weighting``, ``direction``, ``rebalance``, ``max_weight``,
        ``max_holdings``, ``min_amount``, ``skip_limit_moved``,
        ``factor_pool_version`` for pool strategies, and ``params.<name>`` for
        code strategies.
        """
        overrides = dict(overrides or {})
        if not overrides:
            return self
        if self.engine == "code":
            invalid = [key for key in overrides if not key.startswith("params.")]
            if invalid:
                raise StrategyError(
                    f"code strategies only accept 'params.<name>' overrides; got {invalid}"
                )
        selection = replace(self.selection)
        constraints = replace(self.constraints)
        params = dict(self.params)
        simple: dict = {}
        for key, value in overrides.items():
            if key.startswith("params."):
                params[key[len("params.") :]] = value
            elif key == "top_n":
                selection.top_n = int(value)
            elif key == "quantile":
                selection.quantile = float(value)
            elif key == "selection_mode":
                selection.mode = str(value)
            elif key == "weighting":
                simple["weighting"] = str(value)
            elif key == "direction":
                simple["direction"] = str(value)
            elif key == "rebalance":
                simple["rebalance"] = str(value)
            elif key == "max_weight":
                constraints.max_weight = float(value)
            elif key == "max_holdings":
                constraints.max_holdings = int(value)
            elif key == "min_amount":
                constraints.min_amount = float(value)
            elif key == "skip_limit_moved":
                constraints.skip_limit_moved = bool(value)
            elif key == "factor_pool_version":
                if self.engine != "pool":
                    raise StrategyError(
                        "factor_pool_version is only valid for pool strategies"
                    )
                simple["factor_pool_version"] = int(value)
            else:
                raise StrategyError(f"unknown override '{key}'")
        spec = replace(
            self,
            selection=selection,
            constraints=constraints,
            params=params,
            **simple,
        )
        spec.validate()
        return spec

    # ── serialization ────────────────────────────────────────────────

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "market": self.market,
            "universe": self.universe,
            "interval": self.interval,
            "expression": self.expression,
            "factor_name": self.factor_name,
            "direction": self.direction,
            "rebalance": self.rebalance,
            "selection": asdict(self.selection),
            "weighting": self.weighting,
            "constraints": asdict(self.constraints),
            "cost_model": asdict(self.cost_model),
            "engine": self.engine,
            "code": self.code,
            "code_hash": self.code_hash,
            "manifest": self.manifest,
            "params": self.params,
            "factor_pool_id": self.factor_pool_id,
            "factor_pool_version": self.factor_pool_version,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> StrategySpec:
        selection = payload.get("selection") or {}
        constraints = payload.get("constraints") or {}
        cost_model = payload.get("cost_model") or {}
        market = str(payload.get("market") or "cn_a")
        costs = _market_costs(market)
        return cls(
            name=str(payload.get("name") or "").strip(),
            expression=str(payload.get("expression") or "").strip(),
            description=str(payload.get("description") or ""),
            market=market,
            universe=str(payload.get("universe") or "stocks"),
            interval=str(payload.get("interval") or "1d"),
            benchmark=str(payload.get("benchmark") or "").strip(),
            factor_name=str(payload.get("factor_name") or ""),
            direction=str(payload.get("direction") or "higher_is_long"),
            rebalance=str(payload.get("rebalance") or "weekly"),
            selection=Selection(
                mode=str(selection.get("mode") or "top_n"),
                top_n=_int_or(selection.get("top_n"), 50),
                quantile=_float_or(selection.get("quantile"), 0.2),
            ),
            weighting=str(payload.get("weighting") or "equal"),
            constraints=Constraints(
                max_weight=_float_or(constraints.get("max_weight"), 0.1),
                max_holdings=_int_or(constraints.get("max_holdings"), 50),
                min_amount=_float_or(constraints.get("min_amount"), 0.0),
                max_sector_weight=_float_or(constraints.get("max_sector_weight"), 1.0),
                skip_limit_moved=bool(constraints.get("skip_limit_moved", True)),
                allow_short=bool(constraints.get("allow_short", False)),
                max_gross_exposure=_float_or(constraints.get("max_gross_exposure"), 1.0),
                max_short_exposure=_float_or(constraints.get("max_short_exposure"), 0.0),
            ),
            cost_model=CostModel(
                commission_bps=_float_or(cost_model.get("commission_bps"), costs["commission_bps"]),
                min_commission=_float_or(cost_model.get("min_commission"), costs["min_commission"]),
                stamp_duty_bps=_float_or(cost_model.get("stamp_duty_bps"), costs["stamp_duty_bps"]),
                slippage_bps=_float_or(cost_model.get("slippage_bps"), costs["slippage_bps"]),
                borrow_bps=_float_or(cost_model.get("borrow_bps"), 0.0),
                financing_bps=_float_or(cost_model.get("financing_bps"), 0.0),
                stamp_duty_both_sides=bool(
                    cost_model.get(
                        "stamp_duty_both_sides", costs.get("stamp_duty_both_sides", False)
                    )
                ),
            ),
            engine=str(payload.get("engine") or "expression"),
            code=str(payload.get("code") or ""),
            code_hash=str(payload.get("code_hash") or ""),
            manifest=dict(payload.get("manifest") or {}),
            params=dict(payload.get("params") or {}),
            factor_pool_id=str(payload.get("factor_pool_id") or ""),
            factor_pool_version=_int_or(payload.get("factor_pool_version"), 0),
        )


SPEC_SCHEMA: dict = {
    "directions": list(DIRECTIONS),
    "rebalances": list(REBALANCES),
    "selection_modes": list(SELECTION_MODES),
    "weightings": list(WEIGHTINGS),
    "engines": list(ENGINES),
    "defaults": StrategySpec(name="", expression="").to_dict(),
    "cost_model": {
        "commission_bps": 2.5,
        "min_commission": 5.0,
        "stamp_duty_bps": 5.0,
        "slippage_bps": 10.0,
    },
}


__all__ = [
    "DIRECTIONS",
    "ENGINES",
    "LOT_SIZE",
    "REBALANCES",
    "SELECTION_MODES",
    "SPEC_SCHEMA",
    "WEIGHTINGS",
    "Constraints",
    "CostModel",
    "Selection",
    "StrategyError",
    "StrategySpec",
]
