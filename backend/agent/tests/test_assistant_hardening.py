"""Lifecycle and safety regressions for the research assistant."""

from __future__ import annotations

import uuid

import pytest

from backend.agent import assistant, definitions, llm, memory, schedule, settings, skills
from backend.agent.tests.test_assistant import FakeContext, make_strategy
from backend.core import db
from backend.core.db import execute
from backend.strategies import service


def _turn(thread_id: str, strategy_id: str, project: str = "tester", status: str = "queued") -> str:
    turn_id = f"tr-{uuid.uuid4().hex[:8]}"
    execute(
        "INSERT INTO agent_turns (turn_id, thread_id, strategy_id, project, scope, status) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (
            turn_id,
            thread_id,
            strategy_id,
            project,
            assistant.strategy_scope(strategy_id),
            status,
        ),
    )
    return turn_id


def _params(turn_id: str, thread_id: str, strategy_id: str, project: str = "tester") -> dict:
    return {
        "params": {
            "turn_id": turn_id,
            "thread_id": thread_id,
            "strategy_id": strategy_id,
            "project": project,
        }
    }


def test_chart_triggers_keep_distinct_ids_and_normalized_scope():
    first = schedule.save_trigger(
        "tester", {"scope": "chart:crypto:BTC/USDT", "prompt": "one", "interval": "1H"}
    )
    second = schedule.save_trigger(
        "tester", {"scope": "chart:crypto:ETH/USDT", "prompt": "two", "interval": "1H"}
    )
    assert first["trigger_id"] != second["trigger_id"]
    rows = schedule.list_triggers("tester")
    assert {row["trigger_id"] for row in rows} == {
        first["trigger_id"],
        second["trigger_id"],
    }
    assert first["scope"] == "chart:crypto:BTC/USDT"
    assert first["interval"] == "1H"

    normalized = schedule.save_trigger(
        "tester", {"scope": "chart:crypto:eth/usdt", "prompt": "three"}
    )
    assert normalized["scope"] == "chart:crypto:ETH/USDT"


def test_cancel_checks_project_and_scope():
    strategy_id = make_strategy()["strategy_id"]
    scope = assistant.strategy_scope(strategy_id)
    thread_id = assistant.ensure_thread(scope, strategy_id, "owner")
    turn_id = _turn(thread_id, strategy_id, project="owner")
    assert assistant.cancel_turn(turn_id, project="other", scope=scope) is False
    assert assistant.active_turn(thread_id) is not None
    assert assistant.cancel_turn(turn_id, project="owner", scope=scope) is True
    assert assistant.active_turn(thread_id) is None


def test_cancel_preserves_accumulated_usage():
    strategy_id = make_strategy()["strategy_id"]
    scope = assistant.strategy_scope(strategy_id)
    thread_id = assistant.ensure_thread(scope, strategy_id, "tester")
    turn_id = _turn(thread_id, strategy_id, status="running")
    execute(
        "UPDATE agent_turns SET usage=%s, cost_usd=0.5, latency_ms=1200 WHERE turn_id=%s",
        (db.Jsonb({"input_tokens": 100, "output_tokens": 50, "total_tokens": 150}), turn_id),
    )
    assert assistant.cancel_turn(turn_id, project="tester", scope=scope) is True
    row = db.execute_one(
        "SELECT status, usage, cost_usd FROM agent_turns WHERE turn_id=%s", (turn_id,)
    )
    assert row["status"] == "cancelled"
    assert row["usage"]["total_tokens"] == 150
    assert row["cost_usd"] == 0.5


def test_resume_continues_usage_instead_of_replacing_it(monkeypatch):
    definitions.ensure_seeded()
    strategy_id = make_strategy()["strategy_id"]
    scope = assistant.strategy_scope(strategy_id)
    thread_id = assistant.ensure_thread(scope, strategy_id, "tester")
    turn_id = _turn(thread_id, strategy_id)
    assistant.append_step(
        turn_id=turn_id,
        thread_id=thread_id,
        strategy_id=strategy_id,
        seq=1,
        role="user",
        content="continue",
    )
    execute(
        "UPDATE agent_turns SET usage=%s, cost_usd=0.25, latency_ms=700 WHERE turn_id=%s",
        (db.Jsonb({"input_tokens": 100, "output_tokens": 50, "total_tokens": 150}), turn_id),
    )

    monkeypatch.setattr(
        llm,
        "chat",
        lambda *args, **kwargs: llm.Reply(
            content="done",
            usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        ),
    )
    ctx = FakeContext()
    assistant.run_turn_job(_params(turn_id, thread_id, strategy_id), ctx)
    assert ctx.status == "completed"
    row = db.execute_one("SELECT usage, cost_usd FROM agent_turns WHERE turn_id=%s", (turn_id,))
    assert row["usage"]["total_tokens"] == 165
    assert row["cost_usd"] >= 0.25


def test_save_source_schema_exposes_engine_and_pool_fields():
    spec = next(item for item in assistant._tool_specs() if item["function"]["name"] == "save_source")
    properties = spec["function"]["parameters"]["properties"]
    for key in ("engine", "factor_pool_id", "factor_pool_version", "factor_name", "cost_model"):
        assert key in properties


def test_read_source_pages_and_edit_source_saves_a_version():
    blank = service.create_blank(origin="ui", actor="tester")
    strategy_id = blank["strategy_id"]
    tools = assistant.build_tools(strategy_id, "assistant:tester")
    code = (
        "def initialize(context):\n"
        "    context.set_universe([\"600000.SH\"])\n"
        "\n"
        "def handle_data(context, data):\n"
        "    order_target_percent(\"600000.SH\", 1.0)\n"
        "# " + "x" * 400 + "\n"
    )
    saved = tools["save_source"]({"code": code})
    assert saved["saved"] is True

    first = tools["read_source"]({"limit": 80})
    assert first["source"] and first["total_chars"] >= len(code)
    assert first["truncated"] is True
    second = tools["read_source"]({"offset": first["next_offset"], "limit": 4000})
    assert second["offset"] == first["next_offset"]

    edited = tools["edit_source"](
        {"edits": [{"old": "1.0", "new": "0.5"}], "note": "size down"}
    )
    assert edited["saved"] is True
    latest = tools["read_source"]({})
    assert "0.5" in latest["source"]


def test_list_versions_does_not_return_source_bodies():
    blank = service.create_blank(origin="ui", actor="tester")
    tools = assistant.build_tools(blank["strategy_id"], "assistant:tester")
    versions = tools["list_versions"]({"limit": 5})["versions"]
    assert versions
    assert "spec" not in versions[0]
    assert "code" not in versions[0]


def test_approval_expiry_is_refused(monkeypatch):
    strategy_id = make_strategy()["strategy_id"]
    scope = assistant.strategy_scope(strategy_id)
    thread_id = assistant.ensure_thread(scope, strategy_id, "tester")
    turn_id = _turn(thread_id, strategy_id, status="awaiting_approval")
    execute(
        "UPDATE agent_turns SET completed_at = NOW() - INTERVAL '3 hours' WHERE turn_id=%s",
        (turn_id,),
    )
    monkeypatch.setattr(assistant, "APPROVAL_TIMEOUT", 60)
    result = assistant.resolve_approval(turn_id, "tester", approve=True)
    assert result["status"] == "expired"
    row = db.execute_one("SELECT status FROM agent_turns WHERE turn_id=%s", (turn_id,))
    assert row["status"] == "cancelled"


def test_clear_removes_session_memory():
    strategy_id = make_strategy()["strategy_id"]
    scope = assistant.strategy_scope(strategy_id)
    thread_id = assistant.ensure_thread(scope, strategy_id, "tester")
    memory.remember(
        memory.session_scope(thread_id), "tester", "session only fact", layer="session"
    )
    assert memory.list_memories(memory.session_scope(thread_id), "tester")
    assistant.clear_thread_context(thread_id, "tester")
    assert memory.list_memories(memory.session_scope(thread_id), "tester") == []


def test_get_batch_sorts_zero_metrics(monkeypatch):
    strategy_id = make_strategy()["strategy_id"]
    runs = [
        {"run_id": "zero", "strategy_id": strategy_id, "metrics": {"sharpe": 0.0}, "params": {}},
        {"run_id": "bad", "strategy_id": strategy_id, "metrics": {"sharpe": -0.2}, "params": {}},
        {"run_id": "good", "strategy_id": strategy_id, "metrics": {"sharpe": 0.3}, "params": {}},
    ]
    from backend.backtest import runner
    from backend.core import jobs as job_queue

    monkeypatch.setattr(
        job_queue,
        "get_batch",
        lambda batch_id: {
            "params": {"strategy_id": strategy_id},
            "total": 3,
            "done": 3,
            "status_counts": {},
        },
    )
    monkeypatch.setattr(runner, "list_batch_runs", lambda batch_id, limit: list(runs))
    tools = assistant.build_tools(strategy_id, "assistant:tester")
    result = tools["get_batch"]({"batch_id": "b", "sort_by": "sharpe"})
    assert [row["run_id"] for row in result["runs"]] == ["good", "zero", "bad"]


def test_credential_env_allowlist_and_no_cross_provider_key(monkeypatch):
    with pytest.raises(ValueError):
        settings.validate_credential_env("DATABASE_URL")
    assert settings.validate_credential_env("AGENT_LLM_API_KEY") == "AGENT_LLM_API_KEY"

    monkeypatch.setenv("AGENT_LLM_API_KEY", "global")
    monkeypatch.setenv("OPENAI_API_KEY", "openai")
    assert settings._api_key("OPENAI_API_KEY", "openai") == "openai"
    monkeypatch.delenv("OPENAI_API_KEY")
    assert settings._api_key("OPENAI_API_KEY", "openai", allow_fallback=False) == ""
    assert settings._api_key("OPENAI_API_KEY", "openai", allow_fallback=True) == "global"


def test_deleted_agent_and_edited_tools_do_not_resurrect():
    definitions.ensure_seeded()
    definitions.create(
        {
            "agent_key": "mine",
            "name": "Mine",
            "scope_kind": "strategy",
            "system_prompt": "mine",
            "tools": ["get_strategy"],
            "enabled": True,
        },
        origin="test",
    )
    assert definitions.remove("strategy-research") is True
    definitions.ensure_seeded()
    assert definitions.get("strategy-research") is None

    definitions.save("mine", {"tools": ["get_strategy"]}, origin="test")
    definitions.ensure_seeded()
    assert definitions.get("mine")["tools"] == ["get_strategy"]


def test_deleted_skill_stays_deleted():
    skills.ensure_seeded()
    assert skills.remove("strategy-code") is True
    skills.ensure_seeded()
    assert skills.get("strategy-code") is None
    assert all(row["skill_key"] != "strategy-code" for row in skills.list_all())


def test_legacy_multi_call_history_is_folded():
    strategy_id = make_strategy()["strategy_id"]
    scope = assistant.strategy_scope(strategy_id)
    thread_id = assistant.ensure_thread(scope, strategy_id, "tester")
    turn_id = _turn(thread_id, strategy_id, status="completed")
    assistant.append_step(
        turn_id=turn_id,
        thread_id=thread_id,
        strategy_id=strategy_id,
        seq=1,
        role="user",
        content="run two reads",
    )
    for index, call_id in enumerate(("c1", "c2"), start=2):
        assistant.append_step(
            turn_id=turn_id,
            thread_id=thread_id,
            strategy_id=strategy_id,
            seq=index,
            role="assistant",
            kind="tool_call",
            tool_name="get_strategy",
            payload={"tool_call_id": call_id, "arguments": {}},
        )
    for index, call_id in enumerate(("c1", "c2"), start=4):
        assistant.append_step(
            turn_id=turn_id,
            thread_id=thread_id,
            strategy_id=strategy_id,
            seq=index,
            role="tool",
            kind="tool_result",
            content="{}",
            payload={"tool_call_id": call_id},
        )
    messages, _ = assistant._history(thread_id)
    assistant_calls = [
        message for message in messages if message["role"] == "assistant" and message.get("tool_calls")
    ]
    assert len(assistant_calls) == 1
    assert [call["id"] for call in assistant_calls[0]["tool_calls"]] == ["c1", "c2"]
    assert len([message for message in messages if message["role"] == "tool"]) == 2


def test_cancel_frees_the_session_for_an_immediate_interrupt():
    strategy_id = make_strategy()["strategy_id"]
    scope = assistant.strategy_scope(strategy_id)
    thread_id = assistant.ensure_thread(scope, strategy_id, "tester")
    first = _turn(thread_id, strategy_id, status="running")
    assert assistant.cancel_turn(first, project="tester", scope=scope) is True
    second = _turn(thread_id, strategy_id)
    assert assistant.active_turn(thread_id)["turn_id"] == second
