"""RSI: feedback, reflection, lessons/proposals and durable long tasks."""

from __future__ import annotations

import json
import uuid

from backend.agent import assistant, definitions, learning, llm, tasks
from backend.agent.tests.test_assistant import FakeContext, make_strategy
from backend.core import db
from backend.core.db import execute


def _thread(strategy_id: str, project: str = "tester") -> str:
    return assistant.ensure_thread(
        assistant.strategy_scope(strategy_id), strategy_id, project
    )


def _turn(
    thread_id: str,
    strategy_id: str,
    *,
    project: str = "tester",
    status: str = "completed",
    params: dict | None = None,
) -> str:
    turn_id = f"tr-{uuid.uuid4().hex[:8]}"
    execute(
        "INSERT INTO agent_turns "
        "(turn_id, thread_id, strategy_id, project, scope, status, params, model_key) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, '')",
        (
            turn_id,
            thread_id,
            strategy_id,
            project,
            assistant.strategy_scope(strategy_id),
            status,
            db.Jsonb(params or {}),
        ),
    )
    return turn_id


def _step(turn_id: str, thread_id: str, strategy_id: str, role: str, content: str, seq: int):
    assistant.append_step(
        turn_id=turn_id,
        thread_id=thread_id,
        strategy_id=strategy_id,
        seq=seq,
        role=role,
        content=content,
    )


def test_feedback_updates_the_turn_and_episode(monkeypatch):
    strategy_id = make_strategy()["strategy_id"]
    thread_id = _thread(strategy_id)
    turn_id = _turn(thread_id, strategy_id)
    _step(turn_id, thread_id, strategy_id, "user", "rank by momentum", 1)
    _step(turn_id, thread_id, strategy_id, "assistant", "done", 2)
    seen: list[str] = []
    monkeypatch.setattr(
        learning, "enqueue_reflection", lambda **kwargs: seen.append(kwargs.get("turn_id", ""))
    )
    episode = learning.feedback(turn_id, "tester", "down", "wrong factor")
    assert episode["feedback"] == "down"
    assert episode["outcome"] == "partial"
    row = db.execute_one(
        "SELECT feedback, feedback_note, outcome FROM agent_turns WHERE turn_id=%s",
        (turn_id,),
    )
    assert row["feedback"] == "down"
    assert row["outcome"] == "partial"
    assert seen == [turn_id]


def test_reflection_stores_lessons_and_a_proposal(monkeypatch):
    definitions.ensure_seeded()
    strategy_id = make_strategy()["strategy_id"]
    thread_id = _thread(strategy_id)
    turn_id = _turn(thread_id, strategy_id, status="failed")
    _step(turn_id, thread_id, strategy_id, "user", "write a gold strategy", 1)
    _step(turn_id, thread_id, strategy_id, "assistant", "I could not compile it", 2)

    monkeypatch.setattr(
        learning.llm,
        "config",
        lambda *args, **kwargs: {
            "configured": True,
            "model_key": "default",
            "model": "test",
            "max_tokens": 2048,
            "price_in": 0,
            "price_out": 0,
        },
    )
    payload = {
        "outcome": "failure",
        "summary": "the first compile failed because the universe was missing",
        "lessons": [
            {
                "kind": "lesson",
                "content": "Set a universe before ordering in gold strategies.",
                "confidence": 0.8,
                "scope": "project",
            }
        ],
        "proposals": [
            {
                "kind": "prompt_patch",
                "target": "strategy-research",
                "content": "Always call check_code before save_source.",
                "rationale": "repeated compile failures",
                "confidence": 0.9,
            }
        ],
    }
    monkeypatch.setattr(
        learning.llm, "chat", lambda *args, **kwargs: llm.Reply(content=json.dumps(payload))
    )
    ctx = FakeContext()
    learning.run_reflect_job(
        {"params": {"turn_id": turn_id, "project": "tester"}}, ctx
    )
    assert ctx.status == "completed"
    lessons = learning.list_lessons("tester")
    assert any(row["kind"] == "lesson" and "universe" in row["content"] for row in lessons)
    proposals = [row for row in lessons if row["kind"] == "prompt_patch"]
    assert proposals and proposals[0]["status"] == "proposed"
    block = learning.lesson_block(
        "tester", assistant.strategy_scope(strategy_id), "strategy"
    )
    assert "universe" in block
    assert "check_code" not in block
    episode = learning.episode_for_turn(turn_id)
    assert episode["outcome"] == "failure"
    assert "compile" in episode["summary"]


def test_approving_a_prompt_patch_versions_the_agent(monkeypatch):
    definitions.ensure_seeded()
    before = len(definitions.list_versions("strategy-research"))
    row = learning.remember_lesson(
        "tester",
        scope="strategy:any",
        kind="prompt_patch",
        content=json.dumps(
            {"text": "Always cite the run id.", "agent_key": "strategy-research"}
        ),
        confidence=0.9,
        evidence={"agent_key": "strategy-research"},
    )
    assert row["status"] == "proposed"
    applied = learning.decide_lesson(int(row["id"]), "tester", approve=True, actor="test")
    assert applied["status"] == "applied"
    agent = definitions.get("strategy-research")
    assert "Always cite the run id." in agent["system_prompt"]
    assert len(definitions.list_versions("strategy-research")) == before + 1


def test_user_correction_marks_the_previous_turn(monkeypatch):
    strategy_id = make_strategy()["strategy_id"]
    thread_id = _thread(strategy_id)
    turn_id = _turn(thread_id, strategy_id)
    _step(turn_id, thread_id, strategy_id, "user", "rank by momentum", 1)
    _step(turn_id, thread_id, strategy_id, "assistant", "done", 2)
    seen: list[str] = []
    monkeypatch.setattr(
        learning, "enqueue_reflection", lambda **kwargs: seen.append(kwargs.get("reason", ""))
    )
    learning.observe_user_prompt(thread_id, "tester", "不对，改成月度调仓")
    episode = learning.episode_for_turn(turn_id)
    assert episode["outcome"] == "partial"
    assert "correction" in (episode["feedback_note"] or "")
    assert seen == ["correction"]


def test_task_plans_runs_steps_and_completes(monkeypatch):
    definitions.ensure_seeded()
    strategy_id = make_strategy()["strategy_id"]
    thread_id = _thread(strategy_id)
    scope = assistant.strategy_scope(strategy_id)
    monkeypatch.setattr(tasks, "enqueue_tick", lambda task_id: None)
    monkeypatch.setattr(learning, "enqueue_reflection", lambda **kwargs: None)
    task = tasks.create_task(
        project="tester",
        scope=scope,
        strategy_id=strategy_id,
        thread_id=thread_id,
        goal="test a gold momentum strategy and report the best version",
        max_steps=2,
    )
    task_id = task["task_id"]
    monkeypatch.setattr(
        tasks.llm,
        "config",
        lambda *args, **kwargs: {
            "configured": True,
            "model_key": "default",
            "model": "test",
            "max_tokens": 2048,
            "price_in": 0,
            "price_out": 0,
        },
    )
    monkeypatch.setattr(
        tasks.llm,
        "chat",
        lambda *args, **kwargs: llm.Reply(
            content=json.dumps(
                {
                    "steps": [
                        {"title": "read", "prompt": "read the current strategy"},
                        {"title": "report", "prompt": "run a backtest and report"},
                    ]
                }
            )
        ),
    )
    planned = tasks.plan_task(tasks.get_task(task_id))
    assert len(planned["plan"]) == 2
    assert [step["status"] for step in planned["steps"]] == ["pending", "pending"]

    started: list[dict] = []
    monkeypatch.setattr(tasks.assistant, "active_turn", lambda thread_id: None)
    monkeypatch.setattr(
        tasks.assistant,
        "create_turn",
        lambda **kwargs: started.append(kwargs) or {"turn_id": "tr-step"},
    )
    result = tasks.tick_task(task_id)
    assert result["status"] == "started"
    assert started and started[0]["task_id"] == task_id
    running = tasks.get_task(task_id)
    assert running["steps"][0]["status"] == "running"

    execute(
        "INSERT INTO agent_turns (turn_id, thread_id, strategy_id, project, scope, status, params) "
        "VALUES ('tr-step', %s, %s, 'tester', %s, 'completed', %s)",
        (
            thread_id,
            strategy_id,
            scope,
            db.Jsonb({"task_id": task_id, "task_step": 0}),
        ),
    )
    tasks.on_turn_finished("tr-step", "completed", {"total_tokens": 100})
    after = tasks.get_task(task_id)
    assert after["step_index"] == 1
    assert after["used_tokens"] == 100
    assert after["steps"][0]["status"] == "completed"
    assert after["status"] == "running"

    monkeypatch.setattr(
        tasks.assistant,
        "create_turn",
        lambda **kwargs: started.append(kwargs) or {"turn_id": "tr-step-2"},
    )
    tasks.tick_task(task_id)
    execute(
        "INSERT INTO agent_turns (turn_id, thread_id, strategy_id, project, scope, status, params) "
        "VALUES ('tr-step-2', %s, %s, 'tester', %s, 'completed', %s)",
        (
            thread_id,
            strategy_id,
            scope,
            db.Jsonb({"task_id": task_id, "task_step": 1}),
        ),
    )
    tasks.on_turn_finished("tr-step-2", "completed", {"total_tokens": 50})
    final = tasks.get_task(task_id)
    assert final["status"] == "completed"
    assert final["step_index"] == 2
    assert final["used_tokens"] == 150


def test_propose_skill_is_a_proposal_and_approval_creates_it():
    definitions.ensure_seeded()
    strategy_id = make_strategy()["strategy_id"]
    scope = assistant.strategy_scope(strategy_id)
    handlers = assistant.skill_handlers([], "tester", scope)
    result = handlers["propose_skill"](
        {
            "skill_key": "gold-momentum-check",
            "name": "Gold momentum check",
            "description": "Check gold momentum before a backtest.",
            "scope_kind": "strategy",
            "content": "1. Read the bars.\n2. Run a 60-day momentum backtest.",
        }
    )
    assert result["proposed"] is True
    row = learning.list_lessons("tester", kind="skill_patch")[0]
    assert row["status"] == "proposed"
    assert "from backend.agent import skills" not in row["content"]
    from backend.agent import skills

    assert skills.get("gold-momentum-check") is None
    learning.decide_lesson(int(row["id"]), "tester", approve=True, actor="test")
    skill = skills.get("gold-momentum-check")
    assert skill and "60-day momentum" in skill["content"]


def test_search_sessions_recalls_past_messages():
    strategy_id = make_strategy()["strategy_id"]
    scope = assistant.strategy_scope(strategy_id)
    thread_id = _thread(strategy_id)
    turn_id = _turn(thread_id, strategy_id)
    _step(turn_id, thread_id, strategy_id, "user", "test gold momentum", 1)
    _step(turn_id, thread_id, strategy_id, "assistant", "the gold momentum test passed", 2)
    result = assistant.session_handlers("tester", scope)["search_sessions"](
        {"query": "gold momentum"}
    )
    assert result["results"]
    assert any("gold momentum" in row["content"] for row in result["results"])


def test_periodic_and_session_end_reflections(monkeypatch):
    strategy_id = make_strategy()["strategy_id"]
    thread_id = _thread(strategy_id)
    seen: list[str] = []
    monkeypatch.setattr(
        learning, "enqueue_reflection", lambda **kwargs: seen.append(kwargs.get("reason", ""))
    )
    monkeypatch.setattr(learning, "REFLECT_EVERY", 2)
    for _ in range(2):
        turn_id = _turn(thread_id, strategy_id)
        _step(turn_id, thread_id, strategy_id, "user", "work", 1)
        _step(turn_id, thread_id, strategy_id, "assistant", "done", 2)
        learning.on_turn_finished(turn_id, "completed", {"total_tokens": 10})
    assert "periodic" in seen
    learning.on_session_end(thread_id, "tester")
    assert "session_end" in seen
