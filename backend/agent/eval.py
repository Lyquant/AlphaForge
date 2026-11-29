"""Deterministic agent evaluation.

The harness replays scripted model replies through the real turn loop, real
tools and the real transcript, then checks what the agent actually did. It is a
regression gate for tool choice and turn mechanics, not a quality benchmark
against a live model — that is what the experiment ledger and human review are
for.

Run it against any strategy:

    PYTHONPATH=. .venv/bin/python scripts/run_agent_eval.py --strategy <id>
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from unittest.mock import patch

from backend.agent import assistant, llm
from backend.core.db import execute


@dataclass
class Case:
    key: str
    prompt: str
    replies: list[dict]
    expect_tools: list[str] = field(default_factory=list)
    expect_final: str = ""


CASES: tuple[Case, ...] = (
    Case(
        key="read-before-answer",
        prompt="How many saved versions does this strategy have?",
        replies=[
            {"tool": "list_versions", "arguments": {}},
            {"content": "I read the version list before answering."},
        ],
        expect_tools=["list_versions"],
        expect_final="version",
    ),
    Case(
        key="check-then-save",
        prompt="Rename the description to 'momentum probe'.",
        replies=[
            {"tool": "check_code", "arguments": {"code": "def initialize(context):\n    pass\n"}},
            {
                "tool": "save_source",
                "arguments": {"description": "momentum probe"},
            },
            {"content": "Saved version with the new description."},
        ],
        expect_tools=["check_code", "save_source"],
        expect_final="Saved",
    ),
    Case(
        key="read-only-tool-set",
        prompt="What is the latest close?",
        replies=[
            {"tool": "get_strategy", "arguments": {}},
            {"content": "I read the strategy metadata."},
        ],
        expect_tools=["get_strategy"],
    ),
)


def _replies(case: Case):
    queue = list(case.replies)

    def fake_chat(messages, tools=None, **_kwargs):
        item = queue.pop(0) if queue else {"content": "done"}
        if item.get("tool"):
            return llm.Reply(
                content=item.get("content", ""),
                tool_calls=[
                    llm.ToolCall(
                        id=f"eval-{uuid.uuid4().hex[:6]}",
                        name=str(item["tool"]),
                        arguments=item.get("arguments") or {},
                    )
                ],
                usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            )
        return llm.Reply(
            content=str(item.get("content") or ""),
            usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        )

    return fake_chat


def run_case(case: Case, strategy_id: str, project: str = "eval") -> dict:
    scope = assistant.strategy_scope(strategy_id)
    thread_id = assistant.ensure_thread(scope, strategy_id, project, f"eval {case.key}")
    turn_id = f"tr-{uuid.uuid4().hex[:8]}"
    execute(
        "INSERT INTO agent_turns (turn_id, thread_id, strategy_id, project, status) "
        "VALUES (%s, %s, %s, %s, 'queued')",
        (turn_id, thread_id, strategy_id, project),
    )
    assistant.append_step(
        turn_id=turn_id,
        thread_id=thread_id,
        strategy_id=strategy_id,
        seq=1,
        role="user",
        content=case.prompt,
    )

    class _Context:
        status = None
        error = None

        def update(self, **_fields):
            return True

        def log(self, *_args, **_kwargs):
            return None

        def cancel_requested(self):
            return False

        def finish(self, status="completed", error=None):
            self.status = status
            self.error = error

    ctx = _Context()
    with patch.object(llm, "chat", _replies(case)):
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

    steps = assistant.list_steps(thread_id)
    used = [
        step["tool_name"]
        for step in steps
        if step["kind"] in ("tool_call",) or step["kind"] == "tool_result"
    ]
    messages = [step["content"] for step in steps if step["kind"] == "message"]
    failures: list[str] = []
    if ctx.status != "completed":
        failures.append(f"turn status {ctx.status}: {ctx.error}")
    for tool in case.expect_tools:
        if tool not in used:
            failures.append(f"tool {tool} was not used")
    if case.expect_final and not any(case.expect_final.lower() in text.lower() for text in messages):
        failures.append(f"final answer did not contain {case.expect_final!r}")
    return {
        "case": case.key,
        "passed": not failures,
        "failures": failures,
        "tools": used,
        "turn": assistant.list_turns(thread_id)[0] if assistant.list_turns(thread_id) else {},
    }


def run_all(strategy_id: str, project: str = "eval") -> list[dict]:
    return [run_case(case, strategy_id, project) for case in CASES]


__all__ = ["CASES", "Case", "run_all", "run_case"]
