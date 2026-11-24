"""Tests for the user-script runtime: validation, sandbox, inputs."""

from __future__ import annotations

import numpy as np
import pytest

from backend.runtime import inputs, sandbox, validator

MA_SOURCE = """
from alphaforge.runtime import indicator, Input

@indicator(
    key="user_ma",
    label="User MA",
    overlay=True,
    bars_back=50,
    inputs=[Input.int("window", "Window", 20, 1, 200)],
    outputs=["ma"],
)
class UserMA:
    def on_bar(self, bar, ctx):
        ctx.plot("ma", ctx.ta.sma(self.window), color="#3b82f6")
"""


def _bars(count: int = 60) -> tuple[dict[str, np.ndarray], list[str]]:
    rng = np.random.default_rng(1)
    close = np.linspace(10, 12, count) + rng.normal(0, 0.05, count)
    fields = {
        "open": close,
        "high": close + 0.1,
        "low": close - 0.1,
        "close": close,
        "volume": np.full(count, 1000.0),
        "amount": np.full(count, 10_000.0),
    }
    return fields, [f"2025-01-{index + 1:02d}" for index in range(count)]


def test_validator_accepts_an_indicator():
    assert validator.validate(MA_SOURCE) == []


@pytest.mark.parametrize(
    "source",
    [
        "import os\n",
        "from subprocess import run\n",
        "open('/etc/passwd')\n",
        "__import__('os')\n",
        "class X:\n    def __reduce__(self):\n        pass\n",
        "exec('print(1)')\n",
    ],
)
def test_validator_rejects_escapes(source):
    assert validator.validate(source)


def test_inputs_clamp_and_validate():
    spec = inputs.Input.int("window", "Window", 20, 1, 30)
    assert spec.coerce(5) == 5
    assert spec.coerce(999) == 30
    assert spec.coerce(-5) == 1
    source = inputs.Input.source("src", "Source", "close")
    assert source.coerce("hl2") == "hl2"
    with pytest.raises(inputs.InputError):
        source.coerce("nope")


def test_sandbox_runs_a_user_indicator():
    fields, timestamps = _bars()
    result = sandbox.run_script(
        source=MA_SOURCE,
        fields=fields,
        timestamps=timestamps,
        symbol="TEST",
        timeframe="1d",
        input_values={"window": 10},
    )
    assert result["meta"]["key"] == "user_ma"
    assert result["inputs"] == {"window": 10}
    assert result["series"]["ma"][-1] == pytest.approx(
        float(np.mean(fields["close"][-10:])), rel=1e-9
    )
    assert result["plots"][0]["color"] == "#3b82f6"


def test_sandbox_times_out():
    source = """
from alphaforge.runtime import indicator

@indicator(key="spin", label="Spin")
class Spin:
    def on_bar(self, bar, ctx):
        while True:
            pass
"""
    fields, timestamps = _bars(2)
    with pytest.raises(sandbox.SandboxError, match="did not finish"):
        sandbox.run_script(
            source=source,
            fields=fields,
            timestamps=timestamps,
            symbol="TEST",
            timeframe="1d",
            timeout=2,
        )


def test_audit_hook_blocks_files_and_network():
    with pytest.raises(PermissionError):
        sandbox._audit_hook("open", ("/etc/passwd", "r", 0))
    with pytest.raises(PermissionError):
        sandbox._audit_hook("socket.connect", ("127.0.0.1", 80))
    with pytest.raises(PermissionError):
        sandbox._audit_hook("open", ("/tmp/x", "w", 0))


def test_describe_source_returns_metadata():
    meta = sandbox.describe_source(MA_SOURCE)
    assert meta["key"] == "user_ma"
    assert meta["inputs"][0]["kind"] == "int"


FLEX_SOURCE = """
from alphaforge.runtime import indicator, Input

@indicator(
    key="user_flex",
    label="Flex",
    inputs=[
        Input.int("window", "Window", 20, 1, 200),
        Input.source("src", "Source", "close"),
        Input.bool("show", "Show", True),
        Input.enum("style", "Style", "line", ("line", "area")),
    ],
)
class Flex:
    def on_bar(self, bar, ctx):
        if self.show:
            ctx.plot("ma", ctx.ta.sma(self.window, self.src), style=self.style)
"""


def test_non_numeric_inputs_resolve_and_run():
    fields, timestamps = _bars()
    result = sandbox.run_script(
        source=FLEX_SOURCE,
        fields=fields,
        timestamps=timestamps,
        symbol="TEST",
        timeframe="1d",
        input_values={"window": 5, "src": "hl2", "show": True, "style": "area"},
    )
    assert result["inputs"] == {"window": 5, "src": "hl2", "show": True, "style": "area"}
    assert result["plots"][0]["style"] == "area"
    hl2 = (fields["high"] + fields["low"]) / 2.0
    expected = float(np.mean(hl2[-5:]))
    assert result["series"]["ma"][-1] == pytest.approx(expected, rel=1e-9)


def test_bool_input_can_suppress_output():
    fields, timestamps = _bars()
    result = sandbox.run_script(
        source=FLEX_SOURCE,
        fields=fields,
        timestamps=timestamps,
        symbol="TEST",
        timeframe="1d",
        input_values={"window": 5, "show": False},
    )
    assert result["series"] == {}


# ── multi-timeframe (M3) ──────────────────────────────────────────────


def _daily_frame(count: int = 15):
    import pandas as pd

    index = pd.bdate_range("2025-01-06", periods=count)
    close = np.arange(1.0, count + 1.0)
    return pd.DataFrame(
        {
            "open": close,
            "high": close + 0.5,
            "low": close - 0.5,
            "close": close,
            "volume": np.full(count, 100.0),
            "amount": close * 100.0,
        },
        index=index,
    )


def test_weekly_security_has_no_lookahead():
    from backend.runtime import data as runtime_data

    frame = _daily_frame()
    values = runtime_data.security_series(frame, "1w", "close")
    assert values[0] is None
    assert values[3] is None
    assert values[4] == pytest.approx(5.0)
    assert values[5] == pytest.approx(5.0)
    assert values[8] == pytest.approx(5.0)
    assert values[9] == pytest.approx(10.0)
    assert values[10] == pytest.approx(10.0)


HTF_SOURCE = """
from alphaforge.runtime import indicator

@indicator(
    key="user_htf",
    label="HTF",
    requires=["security:1w"],
    outputs=["weekly", "close"],
)
class HTF:
    def on_bar(self, bar, ctx):
        weekly = ctx.security("1w", "close")
        ctx.plot("weekly", weekly[-1], panel="subpanel")
        ctx.plot("close", bar.close, panel="subpanel")
        ctx.log(ctx.syminfo.currency)
        ctx.log(ctx.session)
        if weekly[-1] is not None and bar.close > weekly[-1]:
            ctx.alert("above weekly close")
"""


def test_security_and_syminfo_are_available():
    from backend.runtime import data as runtime_data

    frame = _daily_frame()
    fields = {name: frame[name].to_numpy(dtype=float) for name in frame.columns}
    timestamps = [stamp.strftime("%Y-%m-%d") for stamp in frame.index]
    security = {"1w": runtime_data.security_fields(frame, "1w")}
    result = sandbox.run_script(
        source=HTF_SOURCE,
        fields=fields,
        timestamps=timestamps,
        symbol="TEST",
        timeframe="1d",
        security=security,
        syminfo={"currency": "CNY", "session": "09:30-15:00"},
    )
    assert result["meta"]["requires"] == ["security:1w"]
    assert result["series"]["weekly"][-1] == pytest.approx(15.0)
    assert "CNY" in result["logs"]
    assert "09:30-15:00" in result["logs"]
    assert result["alerts"]


def test_undeclared_security_raises_a_clear_error():
    source = """
from alphaforge.runtime import indicator

@indicator(key="user_htf_bad", label="Bad")
class Bad:
    def on_bar(self, bar, ctx):
        ctx.security("1h", "close")
"""
    fields, timestamps = _bars(5)
    with pytest.raises(sandbox.SandboxError, match="declare"):
        sandbox.run_script(
            source=source,
            fields=fields,
            timestamps=timestamps,
            symbol="TEST",
            timeframe="1d",
        )


# ── drawings, tables and alerts (M4) ─────────────────────────────────


def test_drawing_object_lifecycle_and_limit():
    from backend.runtime.outputs import OutputCollector, OutputLimits

    collector = OutputCollector(10, OutputLimits(max_drawings=2))
    line = collector.add_object("line", {"x1": 0, "y1": 1, "x2": 2, "y2": 3})
    box = collector.add_object("box", {"left": 0, "top": 5, "right": 1, "bottom": 4})
    assert [item["id"] for item in collector.result()["drawings"]] == [line, box]

    collector.update_object(line, {"color": "#fff"})
    assert collector.result()["drawings"][0]["color"] == "#fff"
    collector.delete_object(box)
    assert len(collector.result()["drawings"]) == 1

    collector.add_object("label", {"x": 1, "y": 2, "text": "a"})
    collector.add_object("label", {"x": 3, "y": 4, "text": "b"})
    result = collector.result()
    assert len(result["drawings"]) == 2
    assert result["truncated"] is True


def test_table_cells_are_collected():
    from backend.runtime.outputs import OutputCollector

    collector = OutputCollector(1)
    table = collector.add_object("table", {"rows": 2, "columns": 2})
    collector.table_cell(table, 0, 1, "hi", text_color="#ffffff")
    cell = collector.result()["drawings"][0]["cells"]["0,1"]
    assert cell["text"] == "hi"
    assert cell["text_color"] == "#ffffff"


def test_payload_enriches_alerts_with_dates():
    from backend.runtime import service

    frame = _daily_frame(3)
    script = {
        "script_key": "user_test",
        "name": "Test",
        "meta": {},
        "inputs_schema": [],
        "outputs_schema": [],
    }
    result = {"series": {}, "alerts": [{"index": 1, "message": "m"}]}
    payload = service.payload(script, frame, result, market="cn_a", symbol="TEST", interval="1d")
    assert payload["alerts"][0]["date"] == frame.index[1].strftime("%Y-%m-%d")


# ── strategies (M5) ───────────────────────────────────────────────────

STRATEGY_SOURCE = """
from alphaforge.runtime import strategy, Input

@strategy(
    key="user_momentum",
    label="Momentum",
    market="cn_a",
    universe="csi300",
    rebalance="weekly",
    inputs=[Input.int("lookback", "Lookback", 5, 2, 250)],
    requires=["panel:close"],
    constraints={"max_weight": 0.5, "max_holdings": 2},
)
class Momentum:
    def on_rebalance(self, date, ctx):
        close = ctx.panel("close")
        if len(close) <= self.lookback:
            return {}
        scores = close.iloc[-1] / close.iloc[-1 - self.lookback] - 1.0
        chosen = scores.dropna().sort_values(ascending=False).head(2)
        return ctx.normalize(chosen, max_weight=0.5, max_holdings=2)
"""


def test_describe_reads_strategy_metadata():
    meta = sandbox.describe_source(STRATEGY_SOURCE)
    assert meta["kind"] == "strategy"
    assert meta["market"] == "cn_a"
    assert meta["universe"] == "csi300"
    assert meta["rebalance"] == "weekly"
    assert meta["constraints"] == {"max_weight": 0.5, "max_holdings": 2}
    assert meta["requires"] == ["panel:close"]


def test_strategy_context_normalize():
    from backend.runtime.strategy_context import StrategyContext

    ctx = StrategyContext({}, ["2025-01-01"], ["A"], 0, {})
    assert ctx.normalize({"A": 0.8, "B": 0.2, "C": -1}, max_weight=0.5, max_holdings=2) == {
        "A": 0.5,
        "B": 0.2,
    }


def test_sandbox_runs_a_strategy():
    import pandas as pd

    dates = [stamp.strftime("%Y-%m-%d") for stamp in pd.bdate_range("2025-01-06", periods=30)]
    close = np.column_stack(
        [
            np.linspace(10, 20, 30),
            np.linspace(20, 10, 30),
            np.linspace(10, 15, 30),
        ]
    )
    result = sandbox.run_strategy(
        source=STRATEGY_SOURCE,
        panels={"close": close},
        dates=dates,
        symbols=["A", "B", "C"],
        rebalance_dates=[dates[10], dates[20]],
    )
    assert set(result["weights"]) == {dates[10], dates[20]}
    first = result["weights"][dates[10]]
    assert set(first) == {"A", "C"}
    assert max(first.values()) <= 0.5


# ── hardening (M6) ────────────────────────────────────────────────────


def test_sandbox_info_defaults_to_process(monkeypatch):
    monkeypatch.delenv("SCRIPT_SANDBOX", raising=False)
    info = sandbox.info()
    assert info["requested"] == "process"
    assert info["effective"] == "process"
    assert info["limits"]["cpu_seconds"] == 5
    assert info["timeouts"]["strategy"] >= info["timeouts"]["indicator"]


def test_worker_command_process_mode(monkeypatch):
    import sys

    monkeypatch.setenv("SCRIPT_SANDBOX", "process")
    command = sandbox._worker_command()
    assert command[0] == sys.executable
    assert command[-2:] == ["-m", "backend.runtime.worker"]


@pytest.mark.parametrize(
    "source",
    [
        "import socket\n",
        "import subprocess\n",
        "from urllib.request import urlopen\n",
        "import ctypes\n",
        "__builtins__\n",
        "import importlib\n",
    ],
)
def test_validator_rejects_more_escapes(source):
    assert validator.validate(source)


def test_audit_hook_blocks_processes_and_native_calls():
    with pytest.raises(PermissionError):
        sandbox._audit_hook("subprocess.Popen", (["id"],))
    with pytest.raises(PermissionError):
        sandbox._audit_hook("os.system", ("id",))
    with pytest.raises(PermissionError):
        sandbox._audit_hook("ctypes.dlopen", ("libc.so",))


def test_ta_golden_values():
    count = 20
    close = np.arange(1.0, count + 1.0)
    fields = {
        "open": close,
        "high": close + 0.5,
        "low": close - 0.5,
        "close": close,
        "volume": np.full(count, 100.0),
        "amount": close * 100.0,
    }
    timestamps = [f"2025-02-{index + 1:02d}" for index in range(count)]
    source = """
from alphaforge.runtime import indicator

@indicator(key="golden", label="Golden")
class Golden:
    def on_bar(self, bar, ctx):
        ctx.plot("sma", ctx.ta.sma(5))
        ctx.plot("rsi", ctx.ta.rsi(3))
"""
    result = sandbox.run_script(
        source=source,
        fields=fields,
        timestamps=timestamps,
        symbol="TEST",
        timeframe="1d",
    )
    assert result["series"]["sma"][-1] == pytest.approx(18.0)
    assert result["series"]["rsi"][-1] == pytest.approx(100.0)


def test_bwrap_command_when_available(monkeypatch):
    import sys

    monkeypatch.setenv("SCRIPT_SANDBOX", "bwrap")
    monkeypatch.setattr(sandbox.shutil, "which", lambda name: "/usr/bin/bwrap")
    command = sandbox._worker_command()
    assert command[0] == "bwrap"
    assert "--unshare-all" in command
    assert "--die-with-parent" in command
    assert "--cap-drop" in command
    assert str(sandbox.ROOT) in command
    assert command[-3:] == ["--", sys.executable, "-m"] or command[-1] == "backend.runtime.worker"
    info = sandbox.info()
    assert info["effective"] == "bwrap"
    assert info["warning"] is None


def test_bwrap_falls_back_when_missing(monkeypatch):
    monkeypatch.setenv("SCRIPT_SANDBOX", "bwrap")
    monkeypatch.setattr(sandbox.shutil, "which", lambda name: None)
    assert sandbox.effective_mode() == "process"
    assert sandbox.info()["warning"]


def test_limiter_is_configurable_and_probe_runs_through_it():
    try:
        sandbox.configure(max_concurrency=2, queue_timeout=1)
        info = sandbox.info()
        assert info["max_concurrency"] == 2
        assert info["queue_timeout_seconds"] == 1
        result = sandbox.benchmark(workers=2, bars=60)
        assert result["workers"] == 2
        assert result["max_concurrency"] == 2
        assert result["active_after"] == 0
        assert result["wall_ms"] >= 0
    finally:
        sandbox.configure(max_concurrency=6, queue_timeout=15)
