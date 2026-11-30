"""Machine-readable authoring contract for strategies and indicators.

The editor renders this; an agent can fetch the same document to discover the
API without reading this repository.
"""

from __future__ import annotations

from backend.indicators import catalog
from backend.markets import spec as market_spec

STRATEGY_CONTRACT: dict = {
    "apiVersion": 1,
    "entrypoints": {
        "initialize": "def initialize(context): ...",
        "handle_data": "def handle_data(context, data): ...",
    },
    "context": {
        "params": "dict of strategy parameters (JSON object edited in the UI)",
        "set_universe": "set_universe(symbols: list[str]) — required, max 500",
        "set_benchmark": "set_benchmark(symbol: str) — e.g. '000300.SH'",
        "subscribe": "subscribe(frequency='1d', fields=['close'])",
        "set_warmup": "set_warmup(bars: int) — 0..2500 leading bars skipped",
        "set_metadata": "set_metadata(direction_mode='long_only', strategy_family=...)",
        "run_daily": "run_daily(callback, time='')",
        "run_weekly": "run_weekly(callback, weekday=0, time='') — Monday=0",
        "run_monthly": "run_monthly(callback, day=1, time='')",
        "use_indicator": "use_indicator(key, params=None) — declare an indicator from the library",
        "use_factor": "use_factor(name) — declare a registered factor expression",
        "use_pool": "use_pool(pool_id, version=0) — declare a factor pool version",
        "pool": "pool(pool_id, symbol=None) -> Series or date x symbol DataFrame",
    },
    "functions": {
        "get_history": (
            "get_history(n, frequency='1d', field='close', symbol='') -> DataFrame; "
            "omit symbol to get every subscribed symbol as columns"
        ),
        "get_indicator": "get_indicator(key, symbol=None, params=None) -> DataFrame of indicator outputs",
        "get_factor": "get_factor(name, symbol=None) -> Series (symbol) or date x symbol DataFrame",
        "get_position": "get_position(symbol) -> Position(amount, shares, avg_cost, last_price, market_value)",
        "order_target_percent": "order_target_percent(symbol, percent, reason='') — [-max_short_exposure, 1]; Σ|w| <= max_gross_exposure; negative weights need allow_short and a shortable instrument",
    },
    "inputs": {
        "indicators": "Built-in keys come from GET /api/indicator/catalog; custom:<key> uses the current formula.",
        "factors": "A registered factor name; its expression and processors are evaluated over the strategy panel.",
        "pools": "A factor pool at a pinned version; the combined signal is computed over the strategy symbols.",
        "declarations": "Declare inputs in initialize(); undeclared calls log a warning and return empty frames.",
    },
    "globals": {"g": "per-run namespace for strategy state", "print": "captured to the run log"},
    "limits": {
        "intervals": list(market_spec.INTERVALS),
        "direction": ["long_only", "long_short"],
        "max_symbols": 500,
        "max_code_bytes": 200000,
        "max_warmup": 2500,
        "target_weight": "0..1, sum <= 1",
    },
    "example_indicator": """def initialize(context):
    g.universe = ["600000.SH", "000001.SZ"]
    context.set_universe(g.universe)
    context.subscribe(frequency="1d", fields=["close", "high", "low", "volume"])
    context.use_indicator("macd", {"fast": 12, "slow": 26, "signal": 9})
    context.set_warmup(60)

def handle_data(context, data):
    for symbol in g.universe:
        macd = get_indicator("macd", symbol)
        if len(macd) == 0:
            continue
        hist = float(macd["macd"].iloc[-1])
        order_target_percent(symbol, 0.5 if hist > 0 else 0.0, reason="macd_hist")
""",
    "example": """def initialize(context):
    g.universe = ["600000.SH", "000001.SZ"]
    context.set_universe(g.universe)
    context.subscribe(frequency="1d", fields=["close"])
    context.set_warmup(20)

def handle_data(context, data):
    bars = get_history(21, "1d", "close", "600000.SH")
    if len(bars) < 21:
        return
    score = float(bars["close"].iloc[-1]) / float(bars["close"].iloc[0]) - 1
    order_target_percent("600000.SH", 0.5 if score > 0 else 0.0, reason="momentum")
""",
}


def indicator_contract() -> dict:
    definitions = list(catalog.all_indicators())
    return {
        "apiVersion": 1,
        "indicators": definitions,
        "functions": {
            "list": "GET /api/indicator/catalog",
            "values": "GET /api/indicator/values?indicator=&symbol=&market=&params=",
            "custom": "custom:<key> formulas use OPEN/HIGH/LOW/CLOSE/VOL/AMOUNT",
        },
    }


__all__ = ["STRATEGY_CONTRACT", "indicator_contract"]
