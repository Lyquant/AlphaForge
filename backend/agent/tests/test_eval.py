"""The deterministic eval harness runs through the real turn loop."""

from __future__ import annotations

from backend.agent import eval as agent_eval
from backend.agent.tests.test_assistant import make_strategy


def test_eval_cases_pass_on_a_fresh_strategy():
    strategy_id = make_strategy()["strategy_id"]
    results = agent_eval.run_all(strategy_id, project="eval-test")
    assert results
    failures = [row for row in results if not row["passed"]]
    assert not failures, failures
