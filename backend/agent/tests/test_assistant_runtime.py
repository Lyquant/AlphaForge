"""Runtime hardening: history repair, approvals, usage and versioned agents."""

from __future__ import annotations

import json
import os
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.agent import (
    assistant,
    definitions,
    discovery,
    embeddings,
    knowledge,
    llm,
    schedule,
)
from backend.agent import settings as agent_settings
from backend.agent.tests.test_assistant import FakeContext, make_strategy
from backend.core.db import execute


def _turn(
    thread_id: str, strategy_id: str, project: str = "tester", status: str = "queued"
) -> str:
    turn_id = f"tr-{uuid.uuid4().hex[:8]}"
    execute(
        "INSERT INTO agent_turns (turn_id, thread_id, strategy_id, project, status) "
        "VALUES (%s, %s, %s, %s, %s)",
        (turn_id, thread_id, strategy_id, project, status),
    )
    return turn_id


def _run(turn_id: str, thread_id: str, strategy_id: str, project: str = "tester"):
    ctx = FakeContext()
    assistant.run_turn_job(
        {
            "params": {
                "turn_id": turn_id,
                "thread_id": thread_id,
                "strategy_id": strategy_id,
                "project": project,
            }
        },
        ctx,  # type: ignore[arg-type]
    )
    return ctx


def test_a_second_turn_replays_a_complete_tool_exchange(monkeypatch):
    row = make_strategy()
    strategy_id = row["strategy_id"]
    thread_id = assistant.ensure_thread(
        assistant.strategy_scope(strategy_id), strategy_id, "tester"
    )
    first = _turn(thread_id, strategy_id)
    assistant.append_step(
        turn_id=first,
        thread_id=thread_id,
        strategy_id=strategy_id,
        seq=1,
        role="user",
        content="how many versions?",
    )
    replies = [
        llm.Reply(
            content="",
            tool_calls=[llm.ToolCall(id="c1", name="list_versions", arguments={})],
        ),
        llm.Reply(content="one or more"),
    ]
    monkeypatch.setattr(llm, "chat", lambda *a, **k: replies.pop(0))
    assert _run(first, thread_id, strategy_id).status == "completed"

    seen: list[dict] = []
    second = _turn(thread_id, strategy_id)
    assistant.append_step(
        turn_id=second,
        thread_id=thread_id,
        strategy_id=strategy_id,
        seq=1,
        role="user",
        content="and now?",
    )

    def fake_chat(messages, tools=None, **_kwargs):
        seen.extend(messages)
        return llm.Reply(content="still one or more")

    monkeypatch.setattr(llm, "chat", fake_chat)
    assert _run(second, thread_id, strategy_id).status == "completed"

    tool_calls = [
        message
        for message in seen
        if message.get("role") == "assistant" and message.get("tool_calls")
    ]
    tool_messages = [message for message in seen if message.get("role") == "tool"]
    assert tool_calls and tool_calls[0]["tool_calls"][0]["id"] == "c1"
    assert tool_messages and tool_messages[0]["tool_call_id"] == "c1"
    # No tool message may appear before the assistant call that owns it.
    first_tool = seen.index(tool_messages[0])
    assert seen[first_tool - 1].get("tool_calls")


def test_turn_usage_and_latency_are_persisted(monkeypatch):
    row = make_strategy()
    strategy_id = row["strategy_id"]
    thread_id = assistant.ensure_thread(
        assistant.strategy_scope(strategy_id), strategy_id, "tester"
    )
    turn_id = _turn(thread_id, strategy_id)
    assistant.append_step(
        turn_id=turn_id,
        thread_id=thread_id,
        strategy_id=strategy_id,
        seq=1,
        role="user",
        content="hello",
    )

    monkeypatch.setattr(
        llm,
        "chat",
        lambda *a, **k: llm.Reply(
            content="hi",
            usage={"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150},
        ),
    )
    assert _run(turn_id, thread_id, strategy_id).status == "completed"
    turn = assistant.list_turns(thread_id)[0]
    assert turn["usage"]["total_tokens"] == 150
    assert turn["usage"]["input_tokens"] == 120
    assert turn["latency_ms"] >= 0
    context = assistant.context_stats(
        thread_id,
        {"context_window": 128000, "max_tokens": 2048, "model": "m", "model_key": "k"},
    )
    assert context["used"] == 120
    assert context["window"] == 128000
    assert context["session_tokens"] == 150
    assert context["turns"] == 1


def test_write_tools_pause_for_approval_and_denial_resumes(monkeypatch):
    row = make_strategy()
    strategy_id = row["strategy_id"]
    definitions.ensure_seeded()
    agent = definitions.get("strategy-research")
    definitions.save(
        "strategy-research",
        {**agent, "approval_mode": "writes", "max_writes": 5},
        origin="test",
    )
    thread_id = assistant.ensure_thread(
        assistant.strategy_scope(strategy_id), strategy_id, "tester"
    )
    turn_id = _turn(thread_id, strategy_id)
    assistant.append_step(
        turn_id=turn_id,
        thread_id=thread_id,
        strategy_id=strategy_id,
        seq=1,
        role="user",
        content="save a version",
    )
    replies = [
        llm.Reply(
            content="",
            tool_calls=[
                llm.ToolCall(
                    id="w1",
                    name="save_source",
                    arguments={"code": "def initialize(context):\n    pass\n"},
                )
            ],
        ),
        llm.Reply(content="I did not save it."),
    ]
    monkeypatch.setattr(llm, "chat", lambda *a, **k: replies.pop(0))
    assert _run(turn_id, thread_id, strategy_id).status == "completed"
    turn = assistant.list_turns(thread_id)[0]
    assert turn["status"] == "awaiting_approval"
    assert assistant.active_turn(thread_id)["status"] == "awaiting_approval"

    resumed = assistant.resolve_approval(turn_id, "tester", approve=False, actor="tester")
    assert resumed["status"] == "resumed"
    with pytest.raises(ValueError):
        assistant.resolve_approval(turn_id, "tester", approve=False, actor="tester")
    # The inline worker may already have run the resume; drain it and assert
    # the denial reached the transcript either way.
    from backend.core import worker

    worker.wait_idle(timeout=30)
    kinds = [step["kind"] for step in assistant.list_steps(thread_id)]
    assert "approval_request" in kinds
    denied = [
        json.loads(step["content"])
        for step in assistant.list_steps(thread_id)
        if step["kind"] == "tool_result" and step["payload"].get("tool_call_id") == "w1"
    ]
    assert denied and denied[0].get("denied") is True
    assert assistant.list_turns(thread_id)[0]["status"] == "completed"


def test_a_turn_cannot_start_twice_on_one_session():
    row = make_strategy()
    strategy_id = row["strategy_id"]
    thread_id = assistant.ensure_thread(
        assistant.strategy_scope(strategy_id), strategy_id, "tester"
    )
    _turn(thread_id, strategy_id)
    with pytest.raises(assistant.TurnBusy):
        assistant.create_turn(
            scope=assistant.strategy_scope(strategy_id),
            project="tester",
            prompt="second",
            thread_id=thread_id,
            strategy_id=strategy_id,
        )


def test_agent_definition_versions_and_restore():
    definitions.ensure_seeded()
    original = definitions.get("chart-research")
    first_prompt = original["system_prompt"] + "\n\nFIRST"
    second_prompt = original["system_prompt"] + "\n\nSECOND"
    definitions.save("chart-research", {"system_prompt": first_prompt}, origin="test")
    definitions.save("chart-research", {"system_prompt": second_prompt}, origin="test")
    versions = definitions.list_versions("chart-research")
    assert len(versions) >= 2
    oldest = versions[-1]["version"]
    definitions.restore_version("chart-research", oldest, origin="test")
    restored = definitions.get("chart-research")
    assert "FIRST" in restored["system_prompt"]
    assert "SECOND" not in restored["system_prompt"]


def test_agents_can_be_created_duplicated_and_activated():
    definitions.ensure_seeded()
    created = definitions.create(
        {
            "agent_key": "probe-agent",
            "name": "Probe",
            "scope_kind": "strategy",
            "system_prompt": "probe",
            "tools": ["get_strategy"],
        },
        origin="test",
    )
    assert created["enabled"] is False
    assert created["approval_mode"] == "auto"
    assert definitions.list_versions("probe-agent")

    activated = definitions.activate("probe-agent")
    assert activated["enabled"] is True
    assert definitions.get("strategy-research")["enabled"] is False

    copy = definitions.duplicate("probe-agent", "probe-copy", "Probe copy", origin="test")
    assert copy["agent_key"] == "probe-copy"
    assert copy["enabled"] is False
    assert copy["system_prompt"] == "probe"


def test_knowledge_search_is_project_scoped():
    knowledge.add("proj-a", "", "Gold note", "Central banks bought gold in 2025.")
    knowledge.add("proj-b", "", "Other", "Nothing here.")
    found = knowledge.search("proj-a", "", "gold")
    assert found and found[0]["title"] == "Gold note"
    assert knowledge.search("proj-b", "", "gold") == []


def test_embeddings_index_documents_and_memories():
    from backend.agent import embeddings, memory

    if not embeddings.ready():
        pytest.skip("pgvector is not installed in this database")
    doc = knowledge.add(
        "proj-v", "", "Real yields", "Falling real yields support gold prices."
    )
    hits = embeddings.search("document", "proj-v", "", "real yields gold", 5)
    assert hits and hits[0]["source_id"] == doc["id"]
    assert hits[0]["similarity"] > 0.2

    row = memory.remember(
        "strategy:vec", "proj-v", "Weekly rebalancing was too noisy", layer="project"
    )
    recalled = memory.list_memories("strategy:vec", "proj-v", "noisy weekly", 5)
    assert recalled and recalled[0]["id"] == row["id"]
    assert embeddings.search("memory", "proj-v", "strategy:vec", "noisy weekly", 5)

    knowledge.delete("proj-v", doc["id"])
    assert embeddings.search("document", "proj-v", "", "real yields gold", 5) == []
    memory.forget(row["id"])
    assert embeddings.search("memory", "proj-v", "strategy:vec", "noisy weekly", 5) == []


def test_reindex_rebuilds_existing_notes():
    from backend.agent import embeddings

    if not embeddings.ready():
        pytest.skip("pgvector is not installed in this database")
    doc = knowledge.add("proj-r", "", "Macro", "The dollar and real rates drive gold.")
    embeddings.remove("document", doc["id"])
    assert embeddings.search("document", "proj-r", "", "gold dollar", 5) == []
    result = embeddings.reindex_all("proj-r")
    assert result["documents"] >= 1 and result["chunks"] >= 1
    assert embeddings.search("document", "proj-r", "", "gold dollar", 5)


def test_compact_folds_the_session_into_a_summary():
    row = make_strategy()
    strategy_id = row["strategy_id"]
    thread_id = assistant.ensure_thread(
        assistant.strategy_scope(strategy_id), strategy_id, "tester"
    )
    turn_id = _turn(thread_id, strategy_id, status="completed")
    history = [
        ("user", "alpha question"),
        ("assistant", "alpha answer"),
        ("user", "beta question"),
        ("assistant", "beta answer"),
    ]
    for seq, (role, text) in enumerate(history, start=1):
        assistant.append_step(
            turn_id=turn_id,
            thread_id=thread_id,
            strategy_id=strategy_id,
            seq=seq,
            role=role,
            kind="message",
            content=text,
        )
    before, _ = assistant._history(thread_id)
    assert [message["content"] for message in before] == [text for _r, text in history]

    result = assistant.compact_thread(thread_id, "tester")
    assert result["compacted"] is True
    assert "alpha question" in result["summary"]
    assert "beta answer" in result["summary"]

    thread = assistant.get_thread(thread_id)
    watermark = int(thread["compacted_through_id"])
    assert watermark == result["through_id"] > 0
    assert thread["summary"]

    # The folded steps are no longer replayed, and the summary carries them.
    after, summary = assistant._history(
        thread_id, after_id=watermark, existing_summary=str(thread["summary"])
    )
    assert after == []
    assert "alpha question" in summary

    # The user still sees the whole transcript plus a compaction marker.
    steps = assistant.list_steps(thread_id)
    assert any(step["kind"] == "compaction" for step in steps)
    assert any(step["content"] == "alpha question" for step in steps)

    # Until another turn runs, the ring reports the summary, not the old usage.
    stats = assistant.context_stats(
        thread_id,
        {"context_window": 128000, "max_tokens": 2048, "model": "m", "model_key": "k"},
    )
    assert stats["compacted"] is True
    assert stats["used"] == assistant.tokens.estimate_tokens(str(thread["summary"]))

    # Anything after the boundary is replayed normally.
    assistant.append_step(
        turn_id=turn_id,
        thread_id=thread_id,
        strategy_id=strategy_id,
        seq=9,
        role="user",
        kind="message",
        content="gamma question",
    )
    replay, _ = assistant._history(thread_id, after_id=watermark)
    assert [message["content"] for message in replay] == ["gamma question"]


def test_an_inactive_agent_can_be_deleted_but_the_active_one_cannot():
    definitions.ensure_seeded()
    definitions.create(
        {
            "agent_key": "delete-probe",
            "name": "Delete probe",
            "scope_kind": "strategy",
            "system_prompt": "probe",
            "tools": ["get_strategy"],
        },
        origin="test",
    )
    definitions.save("delete-probe", {"system_prompt": "second edit"}, origin="test")
    assert definitions.list_versions("delete-probe")
    assert definitions.remove("delete-probe") is True
    assert definitions.get("delete-probe") is None
    assert definitions.list_versions("delete-probe") == []
    assert definitions.remove("delete-probe") is False

    active = definitions.for_scope("strategy")
    with pytest.raises(ValueError):
        definitions.remove(str(active["agent_key"]))


def test_a_knowledge_note_can_be_edited_in_place():
    from backend.agent import embeddings

    doc = knowledge.add("proj-edit", "", "Draft", "first version of the note")
    updated = knowledge.update(
        "proj-edit", int(doc["id"]), {"title": "Final", "content": "semantic text about inflation"}
    )
    assert updated and updated["title"] == "Final"
    fetched = knowledge.get("proj-edit", int(doc["id"]))
    assert fetched["content"] == "semantic text about inflation"
    if embeddings.ready():
        hits = embeddings.search("document", "proj-edit", "", "inflation", 5)
        assert hits and hits[0]["source_id"] == int(doc["id"])
        assert "first version" not in hits[0]["content"]
    knowledge.delete("proj-edit", int(doc["id"]))


def test_approving_an_unknown_turn_reports_not_found():
    with pytest.raises(assistant.TurnNotFound):
        assistant.resolve_approval("tr-does-not-exist", "tester", approve=True, actor="tester")


def test_compact_is_refused_while_a_turn_runs():
    row = make_strategy()
    strategy_id = row["strategy_id"]
    thread_id = assistant.ensure_thread(
        assistant.strategy_scope(strategy_id), strategy_id, "tester"
    )
    _turn(thread_id, strategy_id)
    with pytest.raises(assistant.TurnBusy):
        assistant.compact_thread(thread_id, "tester")


def test_compact_keeps_the_earlier_summary():
    row = make_strategy()
    strategy_id = row["strategy_id"]
    thread_id = assistant.ensure_thread(
        assistant.strategy_scope(strategy_id), strategy_id, "tester"
    )
    execute(
        "UPDATE agent_threads SET summary=%s WHERE thread_id=%s",
        ("earlier notes", thread_id),
    )
    turn_id = _turn(thread_id, strategy_id, status="completed")
    assistant.append_step(
        turn_id=turn_id,
        thread_id=thread_id,
        strategy_id=strategy_id,
        seq=1,
        role="user",
        kind="message",
        content="new question",
    )
    result = assistant.compact_thread(thread_id, "tester")
    assert "earlier notes" in result["summary"]
    assert "new question" in result["summary"]


def test_clear_drops_the_transcript_and_keeps_the_session():
    row = make_strategy()
    strategy_id = row["strategy_id"]
    thread_id = assistant.ensure_thread(
        assistant.strategy_scope(strategy_id), strategy_id, "tester"
    )
    turn_id = _turn(thread_id, strategy_id, status="completed")
    assistant.append_step(
        turn_id=turn_id,
        thread_id=thread_id,
        strategy_id=strategy_id,
        seq=1,
        role="user",
        kind="message",
        content="old question",
    )
    execute(
        "UPDATE agent_threads SET summary=%s, compacted_through_id=7, title=%s "
        "WHERE thread_id=%s",
        ("old summary", "old title", thread_id),
    )

    result = assistant.clear_thread_context(thread_id, "tester")
    assert result["cleared"] is True
    assert result["steps"] >= 1 and result["turns"] >= 1

    thread = assistant.get_thread(thread_id)
    assert thread is not None
    assert thread["summary"] == ""
    assert int(thread["compacted_through_id"]) == 0
    assert thread["title"] == ""
    assert assistant.list_steps(thread_id) == []
    assert assistant.list_turns(thread_id) == []
    history, summary = assistant._history(thread_id)
    assert history == [] and summary == ""


def test_clear_is_refused_while_a_turn_runs():
    row = make_strategy()
    strategy_id = row["strategy_id"]
    thread_id = assistant.ensure_thread(
        assistant.strategy_scope(strategy_id), strategy_id, "tester"
    )
    _turn(thread_id, strategy_id)
    with pytest.raises(assistant.TurnBusy):
        assistant.clear_thread_context(thread_id, "tester")


def test_openai_payload_carries_temperature(monkeypatch):
    captured: dict = {}

    def fake_post(url, headers, payload, timeout):
        captured.update(payload)
        return {
            "choices": [{"message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
        }

    monkeypatch.setattr(llm, "_post_json", fake_post)
    profile = {
        "model": "gpt-test",
        "max_tokens": 100,
        "temperature": 0.3,
        "base_url": "https://example.test/v1",
        "api_key": "k",
        "timeout": 5,
        "provider": "openai",
        "protocol": "openai",
        "configured": True,
    }
    llm._chat_openai(profile, [{"role": "user", "content": "hi"}], [], None)
    assert captured["temperature"] == 0.3


def test_agent_body_accepts_the_management_fields():
    os.environ.pop("REQUIRE_API_TOKEN", None)
    os.environ.pop("ALPHAFORGE_API_TOKEN", None)
    from backend.dashboard.app import app

    definitions.ensure_seeded()
    with TestClient(app) as client:
        current = definitions.get("strategy-research")
        response = client.put(
            "/api/agent/definitions/strategy-research",
            json={
                "tools": ["get_strategy", "list_versions"],
                "max_steps": 7,
                "temperature": 0.4,
                "memory_enabled": False,
                "memory_limit": 3,
                "approval_mode": "read_only",
                "max_writes": 1,
                "enabled": True,
            },
        )
        assert response.status_code == 200, response.text
        row = definitions.get("strategy-research")
        assert row["tools"] == ["get_strategy", "list_versions"]
        assert row["max_steps"] == 7
        assert row["temperature"] == 0.4
        assert row["memory_enabled"] is False
        assert row["memory_limit"] == 3
        assert row["approval_mode"] == "read_only"
        assert row["max_writes"] == 1
        definitions.save("strategy-research", current, origin="test")

def test_an_early_failure_marks_the_turn_failed(monkeypatch):
    thread_id = assistant.ensure_thread("strategy:missing", "missing", "tester")
    turn_id = _turn(thread_id, "missing")
    ctx = _run(turn_id, thread_id, "missing")
    assert ctx.status == "failed", ctx.error
    turn = assistant.list_turns(thread_id)[0]
    assert turn["status"] == "failed"
    assert "unknown strategy" in (turn["error"] or "")
    assert any(step["kind"] == "error" for step in assistant.list_steps(thread_id))


def test_disabling_every_agent_stops_the_module(monkeypatch):
    definitions.ensure_seeded()
    definitions.save("strategy-research", {"enabled": False}, origin="test")
    strategy_id = make_strategy()["strategy_id"]
    thread_id = assistant.ensure_thread(
        assistant.strategy_scope(strategy_id), strategy_id, "tester"
    )
    turn_id = _turn(thread_id, strategy_id)
    ctx = _run(turn_id, thread_id, strategy_id)
    assert ctx.status == "failed", ctx.error
    assert "no enabled agent" in (ctx.error or "")
    definitions.save("strategy-research", {"enabled": True}, origin="test")


def test_embedding_status_is_project_scoped():
    if not embeddings.ready():
        pytest.skip("pgvector is not installed in this database")
    knowledge.add("status-a", "", "A note", "gold and real yields")
    knowledge.add("status-b", "", "B note", "silver and industrial demand")
    a = embeddings.status("status-a")["counts"].get("document", {})
    b = embeddings.status("status-b")["counts"].get("document", {})
    assert a.get("chunks") == 1
    assert b.get("chunks") == 1


def test_discovery_rejects_an_insecure_cloud_base_url():
    with pytest.raises(discovery.DiscoverError):
        discovery.discover("openai", "http://127.0.0.1:8080/v1")


def test_schedule_rejects_an_invalid_scope():
    with pytest.raises(ValueError):
        schedule.save_trigger("proj", {"scope": "bad", "prompt": "x"})


def test_reasoning_effort_is_dropped_when_the_provider_rejects_it(monkeypatch):
    import json as _json

    seen: list = []

    def fake_stream(url, headers, payload, timeout, consume):
        seen.append(payload.get("reasoning_effort"))
        if payload.get("reasoning_effort"):
            raise llm.LLMError("provider returned 400: unknown field reasoning_effort")
        consume("", _json.dumps({"choices": [{"delta": {"content": "ok"}}]}), True)
        return True

    monkeypatch.setattr(llm, "_stream_lines", fake_stream)
    profile = {
        "model": "m",
        "max_tokens": 100,
        "base_url": "https://example.test/v1",
        "api_key": "k",
        "timeout": 5,
        "provider": "openai",
        "protocol": "openai",
        "configured": True,
    }
    reply = llm.chat(
        [{"role": "user", "content": "hi"}],
        profile=profile,
        reasoning="high",
        on_delta=lambda _text: None,
    )
    assert reply.content == "ok"
    # Every attempt before the retry carried the effort; the final one dropped it.
    assert set(seen[:-1]) == {"high"}
    assert seen[-1] is None


def test_reasoning_effort_reaches_the_openai_payload(monkeypatch):
    import json as _json

    captured: dict = {}

    def fake_stream(url, headers, payload, timeout, consume):
        captured.update(payload)
        consume("", _json.dumps({"choices": [{"delta": {"content": "ok"}}]}), True)
        return True

    monkeypatch.setattr(llm, "_stream_lines", fake_stream)
    profile = {
        "model": "m",
        "max_tokens": 100,
        "base_url": "https://example.test/v1",
        "api_key": "k",
        "timeout": 5,
        "provider": "openai",
        "protocol": "openai",
        "configured": True,
    }
    llm.chat(
        [{"role": "user", "content": "hi"}],
        profile=profile,
        reasoning="low",
        on_delta=lambda _text: None,
    )
    assert captured["reasoning_effort"] == "low"


def test_anthropic_effort_becomes_a_thinking_budget(monkeypatch):
    captured: dict = {}

    def fake_post(url, headers, payload, timeout):
        captured.update(payload)
        return {"content": [{"type": "text", "text": "ok"}], "usage": {}}

    monkeypatch.setattr(llm, "_post_json", fake_post)
    profile = {
        "model": "claude-sonnet-5-5",
        "max_tokens": 2048,
        "base_url": "https://api.anthropic.test",
        "api_key": "k",
        "timeout": 5,
        "provider": "anthropic",
        "protocol": "anthropic",
        "configured": True,
    }
    llm.chat([{"role": "user", "content": "hi"}], profile=profile, reasoning="medium")
    assert captured["thinking"] == {"type": "enabled", "budget_tokens": 8192}
    assert captured["max_tokens"] > 8192

def test_openai_stream_retries_without_stream_options(monkeypatch):
    import json as _json

    calls: list[bool] = []

    def fake_stream(url, headers, payload, timeout, consume):
        calls.append("stream_options" in payload)
        if len(calls) == 1:
            raise llm.LLMError("provider returned 400: stream_options unsupported")
        consume("", _json.dumps({"choices": [{"delta": {"content": "hello"}}]}), True)
        return True

    monkeypatch.setattr(llm, "_stream_lines", fake_stream)
    profile = {
        "model": "m",
        "max_tokens": 100,
        "base_url": "https://example.test/v1",
        "api_key": "k",
        "timeout": 5,
        "provider": "openai",
        "protocol": "openai",
        "configured": True,
    }
    reply = llm._chat_openai(
        profile, [{"role": "user", "content": "hi"}], [], lambda _text: None
    )
    assert reply.content == "hello"
    assert calls == [True, False]


def test_the_model_catalog_lists_every_provider_model():
    from backend.agent import model_catalog

    definitions.ensure_seeded()
    agent_settings.save_model(
        "catalog-probe",
        {
            "label": "Probe",
            "provider": "opencode-go",
            "model": "opencode-go/probe",
            "base_url": "",
            "credential_env": "OPENCODE_GO_API_KEY",
            "enabled": True,
        },
    )
    try:
        result = model_catalog.catalog()
    finally:
        agent_settings.delete_model("catalog-probe")
    assert result["providers"]
    assert all(group["models"] for group in result["providers"])
    for entry in result["models"]:
        assert entry["value"] == f"{entry['model_key']}::{entry['model']}"
        assert entry["context_window"] > 0
        assert entry["provider_label"]
        assert entry["short_label"] == model_catalog.display_model(
            entry["provider"], entry["model"]
        )


def test_a_redundant_provider_prefix_is_hidden_in_the_picker():
    from backend.agent import model_catalog

    assert (
        model_catalog.display_model("opencode-go", "opencode-go/deepseek-v4.1-flash")
        == "deepseek-v4.1-flash"
    )
    assert (
        model_catalog.display_model("openrouter", "anthropic/claude-sonnet-4")
        == "anthropic/claude-sonnet-4"
    )


def test_a_model_override_switches_the_model_of_a_turn(monkeypatch):
    row = make_strategy()
    strategy_id = row["strategy_id"]
    thread_id = assistant.ensure_thread(
        assistant.strategy_scope(strategy_id), strategy_id, "tester"
    )

    seen: dict = {}

    def fake_chat(messages, tools=None, profile=None, **_kwargs):
        seen["model"] = (profile or {}).get("model")
        return llm.Reply(content="hi")

    monkeypatch.setattr(llm, "chat", fake_chat)
    runtime = assistant._build_runtime(
        kind="strategy",
        scope=assistant.strategy_scope(strategy_id),
        strategy_id=strategy_id,
        market="",
        symbol="",
        interval="1d",
        context="",
        project="tester",
        thread_id=thread_id,
        agent=definitions.for_scope("strategy"),
        model_key="",
        model_override="gpt-4o",
        actor="tester",
    )
    assert runtime["settings"]["model"] == "gpt-4o"


def test_apply_model_keeps_explicit_limits():
    profile = {
        "model": "small",
        "context_window": 200_000,
        "context_window_explicit": True,
        "price_in": 1.0,
        "price_out": 2.0,
        "price_explicit": True,
    }
    updated = agent_settings.apply_model(profile, "gpt-4o")
    assert updated["model"] == "gpt-4o"
    assert updated["context_window"] == 200_000
    assert updated["price_in"] == 1.0


def test_a_model_from_another_provider_is_rejected(monkeypatch):
    from backend.agent import model_catalog

    definitions.ensure_seeded()
    agent_settings.save_model(
        "selector-probe",
        {
            "label": "Probe",
            "provider": "opencode-go",
            "model": "opencode-go/probe",
            "base_url": "",
            "credential_env": "OPENCODE_GO_API_KEY",
            "enabled": True,
        },
    )
    try:
        monkeypatch.setattr(
            model_catalog.discovery,
            "cached_discover",
            lambda *a, **k: ([{"id": "opencode-go/probe"}, {"id": "opencode-go/other"}], ""),
        )
        assert model_catalog.resolve_selection("no-such-profile", "gpt-4o") == ""
        assert model_catalog.resolve_selection("selector-probe", "opencode-go/other") == (
            "opencode-go/other"
        )
        assert model_catalog.resolve_selection("selector-probe", "gpt-4o") == ""

        # An unreachable provider must not block a selection the composer
        # already offered; the provider itself gives the clearer error.
        monkeypatch.setattr(
            model_catalog.discovery,
            "cached_discover",
            lambda *a, **k: ([], "connection refused"),
        )
        assert model_catalog.resolve_selection("selector-probe", "opencode-go/other") == (
            "opencode-go/other"
        )
    finally:
        agent_settings.delete_model("selector-probe")

