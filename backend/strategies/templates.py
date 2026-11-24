"""Strategy templates for the code editor."""

from __future__ import annotations

TEMPLATES: list[dict] = [
    {
        "key": "momentum",
        "name": "Cross-sectional momentum",
        "description": "Hold the strongest 20-day movers, rebalance daily.",
        "tags": ["momentum", "rotation"],
        "params": {"lookback": 20, "top_n": 2, "weight": 0.5},
        "code": '''def initialize(context):
    g.universe = ["600000.SH", "000001.SZ", "600519.SH", "000858.SZ"]
    context.set_universe(g.universe)
    context.set_benchmark("000300.SH")
    context.subscribe(frequency="1d", fields=["close"])
    context.set_warmup(30)


def handle_data(context, data):
    lookback = int(context.params.get("lookback", 20))
    top_n = int(context.params.get("top_n", 2))
    weight = float(context.params.get("weight", 0.5))
    scores = {}
    for symbol in g.universe:
        bars = get_history(lookback + 1, "1d", "close", symbol)
        if len(bars) < lookback + 1:
            continue
        scores[symbol] = float(bars["close"].iloc[-1]) / float(bars["close"].iloc[0]) - 1
    ranked = sorted(scores, key=scores.get, reverse=True)[:top_n]
    for symbol in g.universe:
        order_target_percent(symbol, weight if symbol in ranked else 0.0, reason="momentum")
''',
    },
    {
        "key": "reversal",
        "name": "Short-term reversal",
        "description": "Buy the largest 5-day losers, exit after the bounce.",
        "tags": ["reversal", "mean-reversion"],
        "params": {"lookback": 5, "top_n": 2, "weight": 0.5},
        "code": '''def initialize(context):
    g.universe = ["600000.SH", "000001.SZ", "600519.SH", "000858.SZ"]
    context.set_universe(g.universe)
    context.subscribe(frequency="1d", fields=["close"])
    context.set_warmup(10)


def handle_data(context, data):
    lookback = int(context.params.get("lookback", 5))
    top_n = int(context.params.get("top_n", 2))
    weight = float(context.params.get("weight", 0.5))
    scores = {}
    for symbol in g.universe:
        bars = get_history(lookback + 1, "1d", "close", symbol)
        if len(bars) < lookback + 1:
            continue
        scores[symbol] = float(bars["close"].iloc[-1]) / float(bars["close"].iloc[0]) - 1
    ranked = sorted(scores, key=scores.get)[:top_n]
    for symbol in g.universe:
        order_target_percent(symbol, weight if symbol in ranked else 0.0, reason="reversal")
''',
    },
    {
        "key": "ma_cross",
        "name": "Moving-average crossover",
        "description": "Long when the fast MA is above the slow MA.",
        "tags": ["trend", "ma"],
        "params": {"fast": 5, "slow": 20, "weight": 1.0},
        "code": '''def initialize(context):
    g.symbol = "600000.SH"
    context.set_universe([g.symbol])
    context.subscribe(frequency="1d", fields=["close"])
    context.set_warmup(30)


def handle_data(context, data):
    fast = int(context.params.get("fast", 5))
    slow = int(context.params.get("slow", 20))
    weight = float(context.params.get("weight", 1.0))
    bars = get_history(slow + 1, "1d", "close", g.symbol)
    if len(bars) < slow + 1:
        return
    close = bars["close"]
    fast_ma = float(close.tail(fast).mean())
    slow_ma = float(close.tail(slow).mean())
    order_target_percent(g.symbol, weight if fast_ma > slow_ma else 0.0, reason="ma_cross")
''',
    },
    {
        "key": "breakout",
        "name": "Donchian breakout",
        "description": "Buy a new N-day high, exit on the M-day low.",
        "tags": ["breakout", "trend"],
        "params": {"entry": 20, "exit": 10, "weight": 1.0},
        "code": '''def initialize(context):
    g.symbol = "600000.SH"
    context.set_universe([g.symbol])
    context.subscribe(frequency="1d", fields=["high", "low", "close"])
    context.set_warmup(30)


def handle_data(context, data):
    entry = int(context.params.get("entry", 20))
    exit_len = int(context.params.get("exit", 10))
    weight = float(context.params.get("weight", 1.0))
    bars = get_history(max(entry, exit_len) + 1, "1d", ["high", "low", "close"], g.symbol)
    if len(bars) < max(entry, exit_len) + 1:
        return
    price = float(bars["close"].iloc[-1])
    upper = float(bars["high"].tail(entry).max())
    lower = float(bars["low"].tail(exit_len).min())
    position = get_position(g.symbol)
    held = float(position.amount or 0.0) > 0
    if not held and price >= upper:
        order_target_percent(g.symbol, weight, reason="breakout")
    elif held and price <= lower:
        order_target_percent(g.symbol, 0.0, reason="breakout_exit")
''',
    },
    {
        "key": "macd_indicator",
        "name": "MACD via indicator API",
        "description": "Use the indicator library inside a code strategy.",
        "tags": ["macd", "indicator"],
        "params": {"weight": 0.5},
        "code": '''def initialize(context):
    g.universe = ["600000.SH", "000001.SZ", "600519.SH"]
    context.set_universe(g.universe)
    context.subscribe(frequency="1d", fields=["close", "high", "low", "volume"])
    context.use_indicator("macd", {"fast": 12, "slow": 26, "signal": 9})
    context.set_warmup(60)


def handle_data(context, data):
    weight = float(context.params.get("weight", 0.5))
    for symbol in g.universe:
        macd = get_indicator("macd", symbol)
        if len(macd) == 0:
            continue
        histogram = float(macd["macd"].iloc[-1])
        order_target_percent(symbol, weight if histogram > 0 else 0.0, reason="macd_hist")
''',
    },
    {
        "key": "rsi_reversion",
        "name": "RSI mean reversion",
        "description": "Buy oversold RSI, exit when it recovers.",
        "tags": ["rsi", "mean-reversion"],
        "params": {"period": 14, "entry": 30, "exit": 55, "weight": 1.0},
        "code": '''def initialize(context):
    g.symbol = "600000.SH"
    context.set_universe([g.symbol])
    context.subscribe(frequency="1d", fields=["close"])
    context.set_warmup(40)


def handle_data(context, data):
    period = int(context.params.get("period", 14))
    entry = float(context.params.get("entry", 30))
    exit_level = float(context.params.get("exit", 55))
    weight = float(context.params.get("weight", 1.0))
    bars = get_history(period * 3, "1d", "close", g.symbol)
    if len(bars) < period + 1:
        return
    close = bars["close"]
    delta = close.diff()
    up = delta.clip(lower=0.0).ewm(alpha=1.0 / period, adjust=False).mean()
    down = (-delta.clip(upper=0.0)).ewm(alpha=1.0 / period, adjust=False).mean()
    rs = up / down.replace(0.0, 1e-12)
    rsi = 100.0 - 100.0 / (1.0 + rs)
    value = float(rsi.iloc[-1])
    held = float(get_position(g.symbol).amount or 0.0) > 0
    if not held and value < entry:
        order_target_percent(g.symbol, weight, reason="rsi_entry")
    elif held and value > exit_level:
        order_target_percent(g.symbol, 0.0, reason="rsi_exit")
''',
    },
]


def list_templates() -> list[dict]:
    return [dict(item) for item in TEMPLATES]


__all__ = ["TEMPLATES", "list_templates"]
