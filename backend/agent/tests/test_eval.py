"""The deterministic eval harness runs through the real turn loop."""

from __future__ import annotations

from backend.agent import eval as agent_eval
from backend.agent import learning
from backend.agent.tests.test_assistant import make_strategy


def test_eval_cases_pass_on_a_fresh_strategy(monkeypatch):
    # The harness patches llm.chat globally; a background reflection job would
    # call the same patched function and consume a scripted reply.
    monkeypatch.setattr(learning, "enqueue_reflection", lambda **_kwargs: None)
    strategy_id = make_strategy()["strategy_id"]
    results = agent_eval.run_all(strategy_id, project="eval-test")
    assert results
    failures = [row for row in results if not row["passed"]]
    assert not failures, failures
