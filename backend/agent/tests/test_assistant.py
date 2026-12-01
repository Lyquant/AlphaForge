"""Assistant: one strategy's tool loop, its transcript, and its realtime signal."""

from __future__ import annotations

import json
import os
import uuid

import psycopg
import pytest

from backend.agent import (
    assistant,
    catalog,
    codecheck,
    definitions,
    discovery,
    llm,
    memory,
    settings,
    skills,
    web,
)
from backend.core import jobs, realtime
from backend.core.db import execute
from backend.strategies import service
from backend.strategies import versions as version_store
from backend.strategies.spec import StrategyError, StrategySpec


def make_strategy(**overrides) -> dict:
    payload = {
        "name": f"probe {uuid.uuid4().hex[:6]}",
        "expression": "Mean($close, 5)",
        "market": "cn_a",
        "universe": "stocks",
        "direction": "higher_is_long",
        "rebalance": "weekly",
        "selection": {"mode": "top_n", "top_n": 2},
        "weighting": "equal",
        "constraints": {"max_weight": 1.0, "max_holdings": 10},
        "cost_model": {
            "commission_bps": 0,
            "min_commission": 0,
            "stamp_duty_bps": 0,
            "slippage_bps": 0,
        },
    }
    payload.update(overrides)
    spec = StrategySpec.from_dict(payload)
    # create_strategy compiles a code engine before it validates, so let it.
    return service.create_strategy(spec, origin="ui", actor="tester")


class FakeContext:
    def __init__(self) -> None:
        self.updates: list[dict] = []
        self.status: str | None = None
        self.error: str | None = None

    def update(self, **fields) -> bool:
        self.updates.append(fields)
        return True

    def log(self, *_args, **_kwargs) -> None:
        return None

    def cancel_requested(self) -> bool:
        return False

    def finish(self, status: str = "completed", error: str | None = None) -> None:
        self.status = status
        self.error = error


def test_tool_schemas_never_expose_a_strategy_id():
    """The whole point of an in-page assistant: the scope is not a parameter."""
    for spec in assistant._tool_specs():
        properties = spec["function"]["parameters"].get("properties") or {}
        assert "strategy_id" not in properties, spec["function"]["name"]
        assert "strategy" not in properties, spec["function"]["name"]


def test_create_blank_makes_a_strategy_with_a_working_skeleton():
    row = service.create_blank(origin="ui", actor="tester")
    assert row["engine"] == "code"
    assert row["strategy_name"].startswith("Untitled ")
    assert row["market"] == "cn_a" and row["universe"] == "stocks"
    validation = service.validate_strategy_code(
        row["code"], market=row["market"], interval=row["interval"], params={}
    )
    assert validation["valid"] is True
    assert [v["version"] for v in version_store.list_versions(row["strategy_id"], 5)] == [1]

    other = service.create_blank(origin="ui", actor="tester")
    assert other["strategy_id"] != row["strategy_id"]


def test_save_source_names_and_rescopes_a_blank_strategy():
    row = service.create_blank(origin="ui", actor="tester")
    tools = assistant.build_tools(row["strategy_id"], "assistant:tester")

    code = (
        "def initialize(context):\n"
        "    context.set_universe([\"XAUUSD\"])\n"
        "    context.set_benchmark(\"XAUUSD\")\n"
        "    context.set_warmup(5)\n"
        "\n"
        "def handle_data(context, data):\n"
        "    order_target_percent(\"XAUUSD\", 1.0, reason=\"always\")\n"
    )
    result = tools["save_source"](
        {
            "code": code,
            "name": "黄金动量",
            "market": "forex",
            "universe": "all",
            "interval": "1d",
            "benchmark": "XAUUSD",
            "note": "first real version",
        }
    )
    assert result["saved"] is True, result
    after = service.get_strategy(row["strategy_id"])
    assert after["strategy_name"] == "黄金动量"
    assert after["market"] == "forex"

    # Once it has research history the structural fields move to the form.
    with pytest.raises(StrategyError):
        tools["save_source"]({"name": "另一个名字", "code": code})


def test_save_source_rejects_the_other_engines_source():
    row = service.create_blank(origin="ui", actor="tester")
    tools = assistant.build_tools(row["strategy_id"], "assistant:tester")
    with pytest.raises(StrategyError):
        tools["save_source"]({"expression": "Mean($close, 20)"})
    after = service.get_strategy(row["strategy_id"])
    assert after["engine"] == "code" and after["expression"] == ""


def test_save_source_can_switch_engine_while_still_a_stub():
    row = service.create_blank(origin="ui", actor="tester")
    tools = assistant.build_tools(row["strategy_id"], "assistant:tester")
    result = tools["save_source"](
        {"engine": "expression", "expression": "$close / Ref($close, 20) - 1", "rebalance": "weekly"}
    )
    assert result["saved"] is True, result
    after = service.get_strategy(row["strategy_id"])
    assert after["engine"] == "expression"
    assert after["code"] == ""

    # Two versions now: the engine is locked.
    with pytest.raises(StrategyError):
        tools["save_source"]({"engine": "code", "code": "def initialize(context):\n    pass\n"})


def test_save_source_appends_an_agent_version():
    row = make_strategy()
    tools = assistant.build_tools(row["strategy_id"], "assistant:tester")

    result = tools["save_source"]({"expression": "Mean($close, 10)", "note": "widen window"})
    assert result["saved"] is True

    after = service.get_strategy(row["strategy_id"])
    assert after["expression"] == "Mean($close, 10)"
    assert result["version"] >= 2

    saved = version_store.get_version(row["strategy_id"], result["version"])
    assert saved is not None
    assert saved["origin"] == "agent"
    assert saved["actor"] == "assistant:tester"


def test_save_source_refuses_code_that_does_not_compile():
    row = make_strategy(
        engine="code",
        code=(
            "def initialize(context):\n"
            "    context.set_universe(['600000.SH'])\n"
            "    context.subscribe(frequency='1d', fields=['close'])\n"
            "    context.set_warmup(5)\n"
            "\n"
            "def handle_data(context, data):\n"
            "    order_target_percent('600000.SH', 0.0)\n"
        ),
    )
    tools = assistant.build_tools(row["strategy_id"], "assistant:tester")
    result = tools["save_source"]({"code": "this is not python("})
    assert result["saved"] is False
    assert result["errors"]


def test_run_backtest_carries_the_agent_origin(monkeypatch):
    monkeypatch.setattr("backend.core.worker.submit", lambda *_a, **_k: None)
    row = make_strategy()
    tools = assistant.build_tools(row["strategy_id"], "assistant:tester")
    result = tools["run_backtest"]({"name": "assistant probe"})
    job = jobs.job_row(result["job_id"])
    assert job is not None
    params = job["params"] or {}
    assert params["origin"] == "agent"
    assert params["actor"] == "assistant:tester"
    assert params["source_id"] == row["strategy_id"]


def test_get_run_refuses_a_run_from_another_strategy():
    mine = make_strategy()
    other = make_strategy()
    run_id = f"bt-{uuid.uuid4().hex[:8]}"
    execute(
        "INSERT INTO backtest_runs (run_id, strategy_id, status) VALUES (%s, %s, 'completed')",
        (run_id, other["strategy_id"]),
    )
    tools = assistant.build_tools(mine["strategy_id"], "assistant:tester")
    with pytest.raises(StrategyError):
        tools["get_run"]({"run_id": run_id})


def test_get_job_refuses_a_job_from_another_strategy(monkeypatch):
    monkeypatch.setattr("backend.core.worker.submit", lambda *_a, **_k: None)
    from backend.backtest import runner as backtest_runner

    mine = make_strategy()
    other = make_strategy()
    queued = backtest_runner.enqueue(other["strategy_id"], origin="agent", actor="x")
    tools = assistant.build_tools(mine["strategy_id"], "assistant:tester")
    with pytest.raises(StrategyError):
        tools["job_status"]({"job_id": queued["id"]})


def test_turn_loop_runs_a_tool_then_answers(monkeypatch):
    row = make_strategy()
    strategy_id = row["strategy_id"]
    thread_id = assistant.ensure_thread(assistant.strategy_scope(strategy_id), strategy_id, "tester")
    turn_id = f"tr-{uuid.uuid4().hex[:8]}"
    execute(
        "INSERT INTO agent_turns (turn_id, thread_id, strategy_id, project, status) "
        "VALUES (%s, %s, %s, 'tester', 'queued')",
        (turn_id, thread_id, strategy_id),
    )
    assistant.append_step(
        turn_id=turn_id,
        thread_id=thread_id,
        strategy_id=strategy_id,
        seq=1,
        role="user",
        content="how many versions does this strategy have?",
    )

    replies = [
        llm.Reply(
            content="",
            tool_calls=[llm.ToolCall(id="c1", name="list_versions", arguments={"limit": 5})],
        ),
        llm.Reply(content="It has at least one saved version."),
    ]

    def fake_chat(messages, tools=None, **_kwargs):
        assert messages[0]["role"] == "system"
        assert "hard-scoped" in messages[0]["content"]
        assert any(tool["function"]["name"] == "list_versions" for tool in tools or [])
        return replies.pop(0)

    monkeypatch.setattr(llm, "chat", fake_chat)

    ctx = FakeContext()
    assistant.run_turn_job(
        {
            "params": {
                "turn_id": turn_id,
                "thread_id": thread_id,
                "strategy_id": strategy_id,
                "project": "tester",
            }
        },
        ctx,
    )

    assert ctx.status == "completed", ctx.error
    steps = assistant.list_steps(thread_id)
    kinds = [step["kind"] for step in steps]
    assert kinds == ["message", "tool_calls", "tool_result", "message"]
    assert steps[1]["payload"]["tool_calls"][0]["name"] == "list_versions"
    tool_result = json.loads(steps[2]["content"])
    assert tool_result["versions"]

    turn = assistant.list_turns(thread_id)[0]
    assert turn["status"] == "completed"


def test_turn_reports_a_provider_failure(monkeypatch):
    row = make_strategy()
    strategy_id = row["strategy_id"]
    thread_id = assistant.ensure_thread(assistant.strategy_scope(strategy_id), strategy_id, "tester")
    turn_id = f"tr-{uuid.uuid4().hex[:8]}"
    execute(
        "INSERT INTO agent_turns (turn_id, thread_id, strategy_id, project, status) "
        "VALUES (%s, %s, %s, 'tester', 'queued')",
        (turn_id, thread_id, strategy_id),
    )

    def boom(*_args, **_kwargs):
        raise llm.LLMError("provider returned 401")

    monkeypatch.setattr(llm, "chat", boom)
    ctx = FakeContext()
    assistant.run_turn_job(
        {
            "params": {
                "turn_id": turn_id,
                "thread_id": thread_id,
                "strategy_id": strategy_id,
                "project": "tester",
            }
        },
        ctx,
    )
    assert ctx.status == "failed", ctx.error
    assert "401" in (ctx.error or "")
    assert assistant.list_turns(thread_id)[0]["status"] == "failed"


def test_no_key_means_no_call(monkeypatch):
    for name in (
        "AGENT_LLM_API_KEY",
        "DEEPSEEK_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    assert llm.configured() is False
    with pytest.raises(llm.LLMError):
        llm.chat([{"role": "user", "content": "hi"}])


def test_assistant_is_a_known_stream_topic():
    assert "assistant" in realtime.TOPICS
    assert realtime.parse_topics("assistant") == frozenset({"assistant"})


@pytest.mark.skipif(not os.getenv("DATABASE_URL"), reason="needs PostgreSQL for NOTIFY")
def test_steps_are_pushed_on_the_assistant_topic():
    thread_id = f"at-{uuid.uuid4().hex[:8]}"
    turn_id = f"tr-{uuid.uuid4().hex[:8]}"
    dsn = os.environ["DATABASE_URL"]
    with psycopg.connect(dsn, autocommit=True, application_name="assistant-probe") as listener:
        listener.execute(f"LISTEN {realtime.CHANNEL}")
        assistant.append_step(
            turn_id=turn_id,
            thread_id=thread_id,
            strategy_id="st-probe",
            seq=1,
            role="assistant",
            content="hello",
        )
        seen = []
        for notify in listener.notifies(timeout=5.0):
            payload = json.loads(notify.payload)
            if payload.get("thread_id") != thread_id:
                continue
            seen.append(payload)
            break
    assert seen and seen[0]["topic"] == "assistant"
    assert seen[0]["role"] == "assistant"
    execute("DELETE FROM agent_steps WHERE thread_id=%s", (thread_id,))


def test_scope_strings_keep_tabs_apart():
    assert assistant.strategy_scope("st-1") == "strategy:st-1"
    assert assistant.chart_scope("forex", "XAUUSD") == "chart:forex:XAUUSD"
    assert assistant.parse_scope("chart:forex:XAUUSD") == ("chart", ["forex", "XAUUSD"])
    assert assistant.parse_scope("strategy:st-1") == ("strategy", ["st-1"])


def test_chart_tools_cannot_trade_or_write_server_state():
    """A chart tab's assistant must not trade or write server state.

    ``chart_action`` only returns an instruction the open chart applies; it
    has no server-side effect and cannot touch a strategy or an order.
    """
    names = {item["function"]["name"] for item in assistant._chart_tool_specs()}
    assert names == {
        "get_bars",
        "get_indicator",
        "list_indicators",
        "get_quote",
        "get_coverage",
        "search_instruments",
        "chart_action",
    }
    handlers = assistant.build_chart_tools("forex", "XAUUSD", "1d")
    assert set(handlers) == names
    for spec in assistant._chart_tool_specs():
        assert "strategy_id" not in (spec["function"]["parameters"].get("properties") or {})
    result = handlers["chart_action"]({"type": "set_range", "range": "3y"})
    assert result["chart_action"] == {"type": "set_range", "range": "3y"}


def test_a_chart_thread_is_not_a_strategy_thread():
    strategy_id = make_strategy()["strategy_id"]
    strategy_thread = assistant.ensure_thread(
        assistant.strategy_scope(strategy_id), strategy_id, "tester"
    )
    chart_thread = assistant.ensure_thread(assistant.chart_scope("forex", "XAUUSD"), "", "tester")
    assert strategy_thread and chart_thread and strategy_thread != chart_thread
    assert assistant.thread_for(assistant.chart_scope("forex", "XAUUSD"), "tester")["thread_id"] == chart_thread
    assert assistant.thread_for(assistant.strategy_scope(strategy_id), "tester")["thread_id"] == strategy_thread


def test_the_catalog_matches_the_tool_builders():
    """A tool listed in Settings but not bound, or bound but not listed, is a bug."""
    strategy_specs = {item["function"]["name"] for item in assistant._tool_specs()}
    code_specs = {item["function"]["name"] for item in assistant._code_tool_specs()}
    chart_specs = {item["function"]["name"] for item in assistant._chart_tool_specs()}
    memory_names = set(catalog.memory_tools())
    skill_names = set(catalog.skill_tools())
    web_names = {"web_search", "fetch_url"}
    shared_data = {"analyze_series", "search_knowledge", "search_sessions"}
    extra = memory_names | skill_names | web_names | shared_data
    assert set(catalog.names("strategy")) - extra == strategy_specs | code_specs
    assert set(catalog.names("chart")) - extra == chart_specs
    assert memory_names == {item["function"]["name"] for item in assistant._memory_tool_specs()}
    assert skill_names == {item["function"]["name"] for item in assistant._skill_tool_specs()}
    assert web_names == {item["function"]["name"] for item in assistant._web_tool_specs()}


def test_resolve_tools_respects_the_definition_and_keeps_memory():
    agent = {
        "tools": ["get_strategy", "run_backtest", "not_a_tool"],
        "memory_enabled": True,
    }
    assert definitions.resolve_tools(agent, "strategy") == [
        "get_strategy",
        "run_backtest",
        "remember",
        "recall",
        "forget",
        "propose_skill",
    ]
    without_memory = dict(agent, memory_enabled=False)
    assert definitions.resolve_tools(without_memory, "strategy") == [
        "get_strategy",
        "run_backtest",
        "propose_skill",
    ]


def test_model_profiles_reflect_their_own_key(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "secret")
    settings.save_model(
        "fast",
        {
            "label": "Fast",
            "provider": "openai",
            "model": "gpt-test",
            "credential_env": "DEEPSEEK_API_KEY",
            "make_default": True,
        },
    )
    effective = settings.effective()
    assert effective["model_key"] == "fast"
    assert effective["provider"] == "openai"
    assert effective["model"] == "gpt-test"
    assert effective["source"] == "db"
    assert effective["configured"] is True
    assert "api_key" not in settings.public(effective)

    settings.save_model("broken", {"provider": "anthropic", "model": "x"})
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    assert settings.effective("broken")["configured"] is False


def test_memory_is_scoped_and_reaches_the_prompt():
    scope = assistant.strategy_scope("st-memory")
    memory.remember(scope, "tester", "weekly rebalance beat monthly on XAUUSD", pinned=True)
    memory.remember(scope, "tester", "weekly rebalance beat monthly on XAUUSD", pinned=True)
    memory.remember(assistant.strategy_scope("st-other"), "tester", "another project")

    rows = memory.list_memories(scope, "tester")
    assert len(rows) == 1
    block = memory.prompt_block(
        [{"layer": "project", "scope": scope, "project": "tester", "limit": 5}]
    )
    assert "weekly rebalance" in block and "★" in block
    assert "another project" not in block
    assert memory.forget(rows[0]["id"]) is True
    assert memory.list_memories(scope, "tester") == []


def test_three_memory_layers_stay_apart():
    project_scope = assistant.strategy_scope("st-layers")
    memory.remember(project_scope, "tester", "project fact", layer="project")
    memory.remember(memory.module_scope("strategy"), "tester", "module fact", layer="module")
    memory.remember(memory.session_scope("th-1"), "tester", "session fact", layer="session")

    assert [row["content"] for row in memory.list_memories(project_scope, "tester")] == [
        "project fact"
    ]
    block = memory.prompt_block(
        [
            {
                "layer": "module",
                "scope": memory.module_scope("strategy"),
                "project": "tester",
                "limit": 5,
            },
            {"layer": "project", "scope": project_scope, "project": "tester", "limit": 5},
            {
                "layer": "session",
                "scope": memory.session_scope("th-1"),
                "project": "tester",
                "limit": 5,
            },
        ]
    )
    assert "This module:" in block and "module fact" in block
    assert "This project:" in block and "project fact" in block
    assert "This conversation:" in block and "session fact" in block
    assert (
        block.index("This module:")
        < block.index("This project:")
        < block.index("This conversation:")
    )


def test_skills_are_indexed_and_loaded_on_demand():
    skills.save(
        "probe-skill",
        {
            "name": "Probe",
            "description": "one line",
            "scope_kind": "any",
            "content": "STEP 1: do the thing",
            "enabled": True,
        },
    )
    agent = {"skills": ["probe-skill", "missing-skill"]}
    available = skills.for_agent(agent, "strategy")
    assert [item["skill_key"] for item in available] == ["probe-skill"]

    index = skills.index_block(available)
    assert "probe-skill" in index and "one line" in index
    assert "STEP 1" not in index  # the body is loaded by use_skill, not inlined

    handlers = assistant.skill_handlers(available)
    assert handlers["use_skill"]({"skill_key": "probe-skill"})["content"] == "STEP 1: do the thing"
    with pytest.raises(assistant.ToolError):
        handlers["use_skill"]({"skill_key": "missing-skill"})


def test_web_search_provider_resolution(monkeypatch):
    for name in ("AGENT_SEARCH_PROVIDER", "AGENT_SEARCH_BASE_URL", "AGENT_SEARCH_API_KEY", "TAVILY_API_KEY", "BRAVE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert web.search_config()["provider"] == "duckduckgo"
    monkeypatch.setenv("TAVILY_API_KEY", "k")
    assert web.search_config() == {"provider": "tavily", "base_url": "", "ready": True}
    monkeypatch.delenv("TAVILY_API_KEY")
    monkeypatch.setenv("AGENT_SEARCH_BASE_URL", "http://127.0.0.1:8888")
    assert web.search_config()["provider"] == "searxng"


def test_fetch_refuses_non_public_addresses():
    for url in (
        "http://127.0.0.1/admin",
        "http://localhost:8000/",
        "http://10.0.0.5/",
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
    ):
        with pytest.raises(web.WebError):
            web.fetch(url)


def test_turn_assembles_soul_skills_memory_and_web(monkeypatch):
    row = make_strategy()
    strategy_id = row["strategy_id"]
    scope = assistant.strategy_scope(strategy_id)
    thread = assistant.ensure_thread(scope, strategy_id, "tester")
    memory.remember(scope, "tester", "monthly rebalance wins on this book", layer="project")
    turn_id = f"tr-{uuid.uuid4().hex[:8]}"
    execute(
        "INSERT INTO agent_turns (turn_id, thread_id, strategy_id, scope, project, status) "
        "VALUES (%s, %s, %s, %s, 'tester', 'queued')",
        (turn_id, thread, strategy_id, scope),
    )

    seen: dict = {}

    def fake_chat(messages, tools=None, **_kwargs):
        seen["system"] = messages[0]["content"]
        seen["tools"] = {item["function"]["name"] for item in tools or []}
        return llm.Reply(content="ok")

    monkeypatch.setattr(llm, "chat", fake_chat)
    ctx = FakeContext()
    assistant.run_turn_job(
        {
            "params": {
                "turn_id": turn_id,
                "thread_id": thread,
                "strategy_id": strategy_id,
                "scope": scope,
                "project": "tester",
            }
        },
        ctx,
    )

    assert ctx.status == "completed", ctx.error
    system = seen["system"]
    assert "patient and evidence-first" in system  # soul
    assert "backtest-review" in system  # skill index, not the body
    assert "STEP 1" not in system
    assert "monthly rebalance wins" in system  # project memory
    assert "Strategy configuration" in system  # live context
    assert {"web_search", "fetch_url", "use_skill", "remember"} <= seen["tools"]


def test_check_code_flags_house_violations():
    bad = (
        "def initialize(context):\n"
        "    context.set_universe(['600000.SH'])\n"
        "\n"
        "def handle_data(context, data):\n"
        "    hist = get_history(20)\n"
        "    order_target_percent('600000.SH', 1.5)\n"
    )
    result = codecheck.lint_strategy_code(bad)
    rules = {item["rule"] for item in result["findings"]}
    assert result["valid"] is True  # it compiles; the findings are house rules
    assert {"no_warmup", "weight_range"} <= rules
    assert result["clean"] is False

    good = (
        "def initialize(context):\n"
        "    context.set_universe(['600000.SH'])\n"
        "    context.set_warmup(20)\n"
        "\n"
        "def handle_data(context, data):\n"
        "    hist = get_history(20)\n"
        "    order_target_percent('600000.SH', 0.5)\n"
    )
    clean = codecheck.lint_strategy_code(good)
    assert clean["counts"] == {"error": 0, "warning": 0, "info": 0}
    assert clean["clean"] is True


def test_check_code_reports_syntax_errors():
    result = codecheck.lint_strategy_code("def initialize(context)\n    pass")
    assert result["valid"] is False
    assert result["findings"][0]["rule"] == "syntax"


def test_code_tools_belong_to_strategy_only():
    names = {"read_contract", "list_templates", "check_code"}
    for name in names:
        tool = catalog.get(name)
        assert tool is not None and tool.scope_kind == "strategy"
    assert names == {item["function"]["name"] for item in assistant._code_tool_specs()}
    assert not names & {item["function"]["name"] for item in assistant._chart_tool_specs()}


def test_code_handlers_read_the_strategy_context():
    row = make_strategy()
    handlers = assistant.code_handlers(row["strategy_id"])
    contract = handlers["read_contract"]({})
    assert "entrypoints" in contract
    templates = handlers["list_templates"]({})["templates"]
    assert templates and "code" not in templates[0]
    full = handlers["list_templates"]({"key": templates[0]["key"]})["template"]
    assert full["code"]
    checked = handlers["check_code"]({"code": "def handle_data(context, data):\n    pass\n"})
    assert "findings" in checked and "valid" in checked


def test_a_project_can_open_many_sessions():
    strategy_id = make_strategy()["strategy_id"]
    scope = assistant.strategy_scope(strategy_id)
    first = assistant.ensure_thread(scope, strategy_id, "tester", "first task")
    second = assistant.ensure_thread(scope, strategy_id, "tester", "second task")
    assert first != second

    listed = assistant.list_threads(scope, "tester")
    assert {row["thread_id"] for row in listed} == {first, second}
    assert assistant.thread_for(scope, "tester")["thread_id"] == second

    assert assistant.rename_thread(second, "renamed")["title"] == "renamed"
    assert assistant.delete_thread(first) is True
    assert {row["thread_id"] for row in assistant.list_threads(scope, "tester")} == {second}


def test_each_session_runs_its_own_turn():
    strategy_id = make_strategy()["strategy_id"]
    scope = assistant.strategy_scope(strategy_id)
    busy = assistant.ensure_thread(scope, strategy_id, "tester")
    idle = assistant.ensure_thread(scope, strategy_id, "tester")
    execute(
        "INSERT INTO agent_turns (turn_id, thread_id, strategy_id, scope, project, status) "
        "VALUES (%s, %s, %s, %s, 'tester', 'running')",
        (f"tr-{uuid.uuid4().hex[:8]}", busy, strategy_id, scope),
    )
    assert assistant.active_turn(busy) is not None
    assert assistant.active_turn(idle) is None


def test_create_turn_rejects_a_foreign_session():
    strategy_id = make_strategy()["strategy_id"]
    other = assistant.ensure_thread(assistant.strategy_scope("st-someone-else"), "", "tester")
    with pytest.raises(ValueError):
        assistant.create_turn(
            scope=assistant.strategy_scope(strategy_id),
            project="tester",
            prompt="hi",
            strategy_id=strategy_id,
            thread_id=other,
        )


def test_provider_catalog_covers_the_wire_protocols():
    assert settings.protocol_of("anthropic") == "anthropic"
    assert settings.protocol_of("deepseek") == "openai"
    assert settings.protocol_of("ollama") == "openai"
    catalog = {item["key"] for item in settings.provider_catalog()}
    assert {
        "deepseek",
        "openai",
        "anthropic",
        "openrouter",
        "ollama",
        "opencode-go",
        "custom",
    } <= catalog


def test_discovery_builds_the_right_url_and_parses_shapes():
    assert discovery.models_url("deepseek", "") == "https://api.deepseek.com/v1/models"
    assert discovery.models_url("anthropic", "") == "https://api.anthropic.com/v1/models"
    assert (
        discovery.models_url("custom", "http://127.0.0.1:8000/v1")
        == "http://127.0.0.1:8000/v1/models"
    )
    assert [row["id"] for row in discovery._parse({"data": [{"id": "b"}, {"id": "a"}]})] == [
        "a",
        "b",
    ]
    assert discovery._parse({"models": [{"name": "qwen-plus"}]})[0]["id"] == "qwen-plus"
    assert discovery._parse({"data": [{"id": "x", "display_name": "X"}]})[0]["label"] == "X"
    with pytest.raises(discovery.DiscoverError):
        discovery.discover("nope")


def test_a_deleted_profile_falls_back_to_the_default(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k")
    settings.save_model(
        "alpha", {"provider": "deepseek", "model": "model-a", "make_default": True}
    )
    settings.save_model("beta", {"provider": "deepseek", "model": "model-b"})
    assert settings.effective("beta")["model"] == "model-b"

    settings.delete_model("beta")
    fallback = settings.effective("beta")
    assert fallback["model_key"] == "alpha"
    assert fallback["model"] == "model-a"


def test_keyless_providers_are_configured_without_a_key(monkeypatch):
    for name in ("OPENCODE_GO_API_KEY", "AGENT_LLM_API_KEY", "DEEPSEEK_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    settings.save_model(
        "opencode-go",
        {"provider": "opencode-go", "model": "opencode-go/deepseek-v4.1-flash"},
    )
    profile = settings.effective("opencode-go")
    assert settings.requires_key("opencode-go") is False
    assert profile["configured"] is True
    assert profile["base_url"] == "http://127.0.0.1:3425/v1"
    assert profile["model"] == "opencode-go/deepseek-v4.1-flash"
    assert settings.requires_key("deepseek") is True
    assert settings.effective("deepseek")["configured"] is False


def _sweep_run(strategy_id: str, batch_id: str, sharpe: float, lookback: int) -> str:
    run_id = f"bt-{uuid.uuid4().hex[:8]}"
    execute(
        "INSERT INTO backtest_runs (run_id, strategy_id, batch_id, status, metrics, params) "
        "VALUES (%s, %s, %s, 'completed', %s, %s)",
        (
            run_id,
            strategy_id,
            batch_id,
            {"sharpe": sharpe, "total_return": sharpe / 2, "max_drawdown": 0.1, "trade_count": 7},
            {"params.lookback": lookback},
        ),
    )
    return run_id


def test_get_batch_reads_one_sweep_best_first():
    row = make_strategy()
    strategy_id = row["strategy_id"]
    batch_id = f"btb-{uuid.uuid4().hex[:8]}"
    jobs.create_batch(batch_id, "backtest", total=3, params={"strategy_id": strategy_id})
    first = _sweep_run(strategy_id, batch_id, 0.5, 20)
    best = _sweep_run(strategy_id, batch_id, 1.8, 60)
    _sweep_run(strategy_id, batch_id, 0.9, 120)

    tools = assistant.build_tools(strategy_id, "assistant:tester")
    result = tools["get_batch"]({"batch_id": batch_id, "sort_by": "sharpe"})
    assert result["batch_id"] == batch_id
    assert result["param_keys"] == ["params.lookback"]
    assert [run["run_id"] for run in result["runs"]][0] == best
    assert first in [run["run_id"] for run in result["runs"]]
    assert result["runs"][0]["metrics"]["sharpe"] == 1.8
    assert result["runs"][0]["metrics"]["trade_count"] == 7


def test_get_batch_refuses_another_strategys_sweep():
    mine = make_strategy()
    other = make_strategy()
    batch_id = f"btb-{uuid.uuid4().hex[:8]}"
    jobs.create_batch(
        batch_id, "backtest", total=1, params={"strategy_id": other["strategy_id"]}
    )
    _sweep_run(other["strategy_id"], batch_id, 1.0, 20)
    tools = assistant.build_tools(mine["strategy_id"], "assistant:tester")
    with pytest.raises(StrategyError):
        tools["get_batch"]({"batch_id": batch_id})
    with pytest.raises(StrategyError):
        tools["get_batch"]({"batch_id": "btb-does-not-exist"})


def test_compare_runs_reports_deltas_against_the_first_run():
    row = make_strategy()
    strategy_id = row["strategy_id"]
    batch_id = f"btb-{uuid.uuid4().hex[:8]}"
    base = _sweep_run(strategy_id, batch_id, 0.5, 20)
    better = _sweep_run(strategy_id, batch_id, 1.5, 60)
    tools = assistant.build_tools(strategy_id, "assistant:tester")
    result = tools["compare_runs"]({"run_ids": [base, better]})
    assert result["baseline"] == base
    assert result["runs"][0]["delta"]["sharpe"] == 0
    assert round(result["runs"][1]["delta"]["sharpe"], 6) == 1.0
    with pytest.raises(StrategyError):
        tools["compare_runs"]({"run_ids": [base]})
    with pytest.raises(StrategyError):
        tools["compare_runs"]({"run_ids": [base, "bt-missing"]})


def test_compare_runs_refuses_another_strategys_run():
    mine = make_strategy()
    other = make_strategy()
    batch_id = f"btb-{uuid.uuid4().hex[:8]}"
    mine_run = _sweep_run(mine["strategy_id"], batch_id, 0.5, 20)
    other_run = _sweep_run(other["strategy_id"], batch_id, 1.0, 20)
    tools = assistant.build_tools(mine["strategy_id"], "assistant:tester")
    with pytest.raises(StrategyError):
        tools["compare_runs"]({"run_ids": [mine_run, other_run]})
