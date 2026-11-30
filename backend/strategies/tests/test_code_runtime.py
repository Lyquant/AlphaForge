"""Unit tests for code-authored strategies: AST, manifest, scheduler, runtime."""

from __future__ import annotations

import os

import pandas as pd
import pytest

from backend.factors.engine.panel import Panel
from backend.strategies import code_runtime, sandbox
from backend.strategies.sandbox import CodeRuntimeError, start_worker

CODE = """
def initialize(context):
    g.universe = ["600000.SH", "600001.SH"]
    context.set_universe(g.universe)
    context.set_benchmark("000300.SH")
    context.subscribe(frequency="1d", fields=["close"])
    context.set_warmup(5)

def handle_data(context, data):
    for symbol in g.universe:
        bars = get_history(4, "1d", "close", symbol)
        if len(bars) < 4:
            continue
        score = float(bars["close"].iloc[-1]) / float(bars["close"].iloc[0]) - 1
        order_target_percent(symbol, 0.5 if score > 0 else 0.0, reason="momentum")
"""


class _Spec:
    market = "cn_a"
    interval = "1d"
    params: dict = {}
    manifest: dict = {}

    def __init__(self, code: str) -> None:
        self.code = code


def _panel(days: int = 12) -> Panel:
    index = pd.date_range("2024-01-01", periods=days, freq="B")
    columns = ["600000.SH", "600001.SH"]
    close = pd.DataFrame(
        {
            "600000.SH": [10 + i for i in range(days)],
            "600001.SH": [20 - i for i in range(days)],
        },
        index=index,
    )
    return Panel(
        market="cn_a",
        fields={
            "close": close,
            "open": close.copy(),
            "high": close + 1,
            "low": close - 1,
        },
        index=index,
        columns=columns,
        analysis_start=index[0],
        analysis_end=index[-1],
        universe="stocks",
        interval="1d",
    )


# ── validation ─────────────────────────────────────────────────────────


def test_validate_code_accepts_the_api_surface():
    assert code_runtime.validate_code(CODE) == []


def test_validate_code_reports_syntax_errors():
    issues = code_runtime.validate_code("def initialize(context)\n    pass")
    assert issues and issues[0]["kind"] == "syntax"
    assert issues[0]["line"] == 1


@pytest.mark.parametrize(
    "snippet",
    [
        "import os\ndef initialize(context): pass",
        "from subprocess import run\ndef initialize(context): pass",
        "import pandas\ndef initialize(context): pass",
        "import pandas.io.clipboard as cb\ndef initialize(context): pass",
        "import numpy.ctypeslib as ct\ndef initialize(context): pass",
        "def initialize(context):\n    eval('1')",
        "def initialize(context):\n    getattr(context, 'params')",
        "def initialize(context):\n    return pd.read_csv('x')",
        "def initialize(context):\n    return (1).__class__",
        "def initialize(context):\n    return bars.compat.os.getenv('X')",
        "def initialize(context):\n    return bars.get_handle('x')",
    ],
)
def test_validate_code_rejects_dangerous_constructs(snippet):
    assert code_runtime.validate_code(snippet)


def test_child_environment_is_scrubbed(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://secret")
    monkeypatch.setenv("ALPHAFORGE_API_TOKEN", "secret-token")
    saved = dict(os.environ)
    try:
        sandbox._scrub_env()
        assert "DATABASE_URL" not in os.environ
        assert "ALPHAFORGE_API_TOKEN" not in os.environ
        assert os.environ.get("HOME") == "/nonexistent"
    finally:
        os.environ.clear()
        os.environ.update(saved)


def test_validate_code_rejects_top_level_execution():
    issues = code_runtime.validate_code("initialize = lambda context: None\nprint('hi')")
    assert issues


# ── manifest ───────────────────────────────────────────────────────────


def test_compile_manifest_records_the_declarations():
    manifest = code_runtime.compile_manifest(CODE, market="cn_a", interval="1d")
    assert manifest["universe"] == ["600000.SH", "600001.SH"]
    assert manifest["benchmark"] == "000300.SH"
    assert manifest["fields"] == ["close"]
    assert manifest["warmup"] == 5
    assert manifest["entrypoints"] == {"initialize": True, "handle_data": True}
    assert manifest["codeHash"].startswith("sha256:")
    assert manifest["codeHash"] == code_runtime.hash_code(CODE)


def test_compile_manifest_rejects_a_missing_universe():
    code = "def handle_data(context, data):\n    pass\n"
    with pytest.raises(CodeRuntimeError):
        code_runtime.compile_manifest(code)


def test_compile_manifest_rejects_an_interval_the_market_does_not_serve():
    with pytest.raises(CodeRuntimeError):
        # 4H is valid for crypto, not for the A-share session.
        code_runtime.compile_manifest(CODE, interval="4H")


def test_compile_manifest_accepts_an_intraday_interval():
    manifest = code_runtime.compile_manifest(CODE, interval="5m")
    assert manifest["frequency"] == "5m"


# ── scheduling ─────────────────────────────────────────────────────────


def _business_days(start: str, end: str) -> pd.DatetimeIndex:
    return pd.bdate_range(start, end)


def test_scheduled_dates_handle_data_runs_every_day_after_warmup():
    index = _business_days("2024-01-01", "2024-01-12")
    manifest = {"entrypoints": {"handle_data": True}, "schedules": []}
    dates = code_runtime.scheduled_dates(index, manifest, warmup=3, start=index[0], end=index[-1])
    assert list(dates) == list(index[3:])
    assert all(names == ["handle_data"] for names in dates.values())


def test_scheduled_dates_weekly_falls_on_the_first_trading_day_on_or_after():
    index = _business_days("2024-01-01", "2024-01-31")
    manifest = {
        "entrypoints": {"handle_data": False},
        "schedules": [{"kind": "weekly", "weekday": 2, "callback": "rebalance"}],
    }
    dates = code_runtime.scheduled_dates(index, manifest, warmup=0, start=index[0], end=index[-1])
    assert len(dates) == 5
    for stamp in dates:
        assert stamp.weekday() >= 2 or stamp == index[0]
        assert dates[stamp] == ["rebalance"]


def test_scheduled_dates_monthly_falls_back_to_the_last_trading_day():
    index = _business_days("2024-01-01", "2024-02-29")
    manifest = {
        "entrypoints": {"handle_data": False},
        "schedules": [{"kind": "monthly", "day": 31, "callback": "rebalance"}],
    }
    dates = code_runtime.scheduled_dates(index, manifest, warmup=0, start=index[0], end=index[-1])
    assert list(dates) == [pd.Timestamp("2024-01-31"), pd.Timestamp("2024-02-29")]


# ── runtime ────────────────────────────────────────────────────────────


def test_runtime_orders_against_real_positions():
    manifest = code_runtime.compile_manifest(CODE, market="cn_a", interval="1d")
    spec = _Spec(CODE)
    spec.manifest = manifest
    panel = _panel()
    runtime = code_runtime.CodeRuntime(spec, panel)
    try:
        stamp = panel.index[6]
        state = code_runtime.PortfolioState(
            signal_date=stamp,
            pos=6,
            cash=50000.0,
            holdings={"600001.SH": 100.0},
            avg_cost={"600001.SH": 18.0},
            prices={"600001.SH": 19.0},
            portfolio_value=51900.0,
        )
        decision = runtime.decide(state, ["handle_data"])
        assert decision.weights["600000.SH"] == pytest.approx(0.5)
        assert decision.weights["600001.SH"] == pytest.approx(0.0)
        assert decision.reasons["600001.SH"] == "momentum"
    finally:
        runtime.close()


def test_runtime_rejects_targets_above_one():
    code = """
def initialize(context):
    context.set_universe(["600000.SH", "600001.SH"])

def handle_data(context, data):
    order_target_percent("600000.SH", 0.8)
    order_target_percent("600001.SH", 0.8)
"""
    manifest = code_runtime.compile_manifest(code, market="cn_a", interval="1d")
    spec = _Spec(code)
    spec.manifest = manifest
    panel = _panel()
    runtime = code_runtime.CodeRuntime(spec, panel)
    try:
        state = code_runtime.PortfolioState(
            signal_date=panel.index[-1],
            pos=len(panel.index) - 1,
            cash=100000.0,
            holdings={},
            avg_cost={},
            prices={},
            portfolio_value=100000.0,
        )
        with pytest.raises(CodeRuntimeError):
            runtime.decide(state, ["handle_data"])
    finally:
        runtime.close()


def test_get_position_exposes_shares_and_market_value():
    code = """
def initialize(context):
    context.set_universe(["600000.SH"])

def handle_data(context, data):
    position = get_position("600000.SH")
    print("shares", position.amount, "value", position.market_value)
    order_target_percent("600000.SH", 0.0, reason="checked")
"""
    manifest = code_runtime.compile_manifest(code, market="cn_a", interval="1d")
    spec = _Spec(code)
    spec.manifest = manifest
    panel = _panel()
    runtime = code_runtime.CodeRuntime(spec, panel)
    try:
        state = code_runtime.PortfolioState(
            signal_date=panel.index[-1],
            pos=len(panel.index) - 1,
            cash=1000.0,
            holdings={"600000.SH": 200.0},
            avg_cost={"600000.SH": 10.0},
            prices={"600000.SH": 15.0},
            portfolio_value=4000.0,
        )
        decision = runtime.decide(state, ["handle_data"])
        assert decision.reasons["600000.SH"] == "checked"
    finally:
        runtime.close()


def test_get_history_accepts_multiple_fields():
    code = """
def initialize(context):
    context.set_universe(["600000.SH"])

def handle_data(context, data):
    bars = get_history(5, "1d", ["high", "low", "close"], "600000.SH")
    print("columns", ",".join(bars.columns))
    order_target_percent("600000.SH", 0.5, reason="multi")
"""
    manifest = code_runtime.compile_manifest(code, market="cn_a", interval="1d")
    spec = _Spec(code)
    spec.manifest = manifest
    panel = _panel()
    runtime = code_runtime.CodeRuntime(spec, panel)
    try:
        state = code_runtime.PortfolioState(
            signal_date=panel.index[-1],
            pos=len(panel.index) - 1,
            cash=1000.0,
            holdings={},
            avg_cost={},
            prices={},
            portfolio_value=1000.0,
        )
        decision = runtime.decide(state, ["handle_data"])
        assert decision.weights["600000.SH"] == pytest.approx(0.5)
    finally:
        runtime.close()


def test_timeout_kills_a_runaway_strategy():
    worker = start_worker(timeout=1.5, total_timeout=10.0)
    try:
        with pytest.raises(CodeRuntimeError) as excinfo:
            worker.request(
                {
                    "op": "init",
                    "code": "def initialize(context):\n    while True:\n        pass\n",
                    "market": "cn_a",
                    "interval": "1d",
                    "params": {},
                    "mode": "compile",
                },
                timeout=1.5,
            )
        assert excinfo.value.kind == "timeout"
    finally:
        worker.kill()


# ── declared inputs: indicators, factors and pools ─────────────────────


INPUT_CODE = """
def initialize(context):
    g.universe = ["600000.SH", "600001.SH"]
    context.set_universe(g.universe)
    context.subscribe(frequency="1d", fields=["close", "high", "low", "volume"])
    context.use_indicator("macd", {"fast": 3, "slow": 6, "signal": 2})
    context.use_factor("demo_factor")
    context.use_pool("pool-demo", version=2)
    context.set_warmup(5)

def handle_data(context, data):
    for symbol in g.universe:
        macd = get_indicator("macd", symbol)
        factor = get_factor("demo_factor", symbol)
        pool = context.pool("pool-demo", symbol)
        if len(macd) and len(factor) and len(pool):
            order_target_percent(symbol, 0.5, reason="all inputs")
"""


def test_manifest_records_input_declarations():
    manifest = code_runtime.compile_manifest(INPUT_CODE)
    assert manifest["indicators"] == [
        {"key": "macd", "params": {"fast": 3, "slow": 6, "signal": 2}}
    ]
    assert manifest["factors"] == ["demo_factor"]
    assert manifest["pools"] == [{"id": "pool-demo", "version": 2}]


def test_indicator_factor_and_pool_helpers_slice_the_panel():
    import numpy as np

    days = 30
    panel = _panel(days)
    index = panel.index
    symbols = panel.columns
    panel.fields["volume"] = pd.DataFrame(
        {symbol: 1000.0 + np.arange(days) for symbol in symbols}, index=index
    )
    derived = {
        "factor:demo_factor": pd.DataFrame(
            {symbol: np.linspace(0, 1, days) for symbol in symbols}, index=index
        ),
        "pool:pool-demo": pd.DataFrame(
            {symbol: np.linspace(1, 0, days) for symbol in symbols}, index=index
        ),
    }
    runtime = code_runtime.CodeRuntime(_Spec(INPUT_CODE), panel, derived=derived)
    try:
        state = code_runtime.PortfolioState(
            signal_date=index[-1],
            pos=days - 1,
            cash=1_000_000.0,
            holdings={},
            avg_cost={},
            prices={symbol: 10.0 for symbol in symbols},
            portfolio_value=1_000_000.0,
        )
        decision = runtime.decide(state, ["handle_data"])
    finally:
        runtime.close()
    assert decision.weights.to_dict() == {symbol: 0.5 for symbol in symbols}
    assert set(decision.reasons.values()) == {"all inputs"}


def test_custom_indicator_formula_is_evaluated_in_the_child():
    code = """
def initialize(context):
    context.set_universe(["600000.SH"])
    context.subscribe(frequency="1d", fields=["close"])
    context.use_indicator("custom:ma3")
    context.set_warmup(5)

def handle_data(context, data):
    ma = get_indicator("custom:ma3", "600000.SH")
    if len(ma):
        order_target_percent("600000.SH", 0.5, reason="custom")
"""
    panel = _panel(12)
    runtime = code_runtime.CodeRuntime(_Spec(code), panel, formulas={"custom:ma3": "MA(CLOSE,3)"})
    try:
        state = code_runtime.PortfolioState(
            signal_date=panel.index[-1],
            pos=11,
            cash=1_000_000.0,
            holdings={},
            avg_cost={},
            prices={"600000.SH": 10.0},
            portfolio_value=1_000_000.0,
        )
        decision = runtime.decide(state, ["handle_data"])
    finally:
        runtime.close()
    assert decision.weights.to_dict() == {"600000.SH": 0.5}
    assert decision.reasons == {"600000.SH": "custom"}


def test_undeclared_input_returns_empty_without_stopping_the_run():
    code = """
def initialize(context):
    context.set_universe(["600000.SH"])
    context.subscribe(frequency="1d", fields=["close"])
    context.set_warmup(5)

def handle_data(context, data):
    macd = get_indicator("macd", "600000.SH")
    if len(macd) == 0:
        order_target_percent("600000.SH", 0.0, reason="no_indicator")
"""
    panel = _panel(12)
    spec = _Spec(code)
    spec.manifest = {"universe": ["600000.SH"]}
    runtime = code_runtime.CodeRuntime(spec, panel)
    try:
        state = code_runtime.PortfolioState(
            signal_date=panel.index[-1],
            pos=11,
            cash=1_000_000.0,
            holdings={},
            avg_cost={},
            prices={"600000.SH": 10.0},
            portfolio_value=1_000_000.0,
        )
        decision = runtime.decide(state, ["handle_data"])
    finally:
        runtime.close()
    assert decision.weights.to_dict() == {"600000.SH": 0.0}
    assert decision.reasons == {"600000.SH": "no_indicator"}


def test_get_history_without_symbol_returns_the_universe():
    code = """
def initialize(context):
    context.set_universe(["600000.SH", "600001.SH"])
    context.subscribe(frequency="1d", fields=["close"])
    context.set_warmup(2)


def handle_data(context, data):
    bars = get_history(3, "1d", "close")
    order_target_percent("600000.SH", 1.0, reason="cols=%d rows=%d" % (len(bars.columns), len(bars)))
"""
    panel = _panel(12)
    spec = _Spec(code)
    spec.manifest = {"universe": ["600000.SH", "600001.SH"]}
    runtime = code_runtime.CodeRuntime(spec, panel)
    try:
        state = code_runtime.PortfolioState(
            signal_date=panel.index[-1],
            pos=11,
            cash=1_000_000.0,
            holdings={},
            avg_cost={},
            prices={"600000.SH": 10.0},
            portfolio_value=1_000_000.0,
        )
        decision = runtime.decide(state, ["handle_data"])
    finally:
        runtime.close()
    assert decision.reasons["600000.SH"] == "cols=2 rows=3"
