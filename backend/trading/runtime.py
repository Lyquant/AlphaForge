"""Paper runtime: match pending orders, then plan due instances.

The scheduled loop (``scripts/run_trader.py``) only enqueues a ``trading_tick``
job; workers execute it, so the API never blocks on trading. Instances are
claimed with a lease, so two traders cannot plan the same instance twice.
"""

from __future__ import annotations

import logging
import os

from backend.core import jobs
from backend.strategies import instances
from backend.trading import matcher, plans, service

logger = logging.getLogger(__name__)

DEFAULT_PLAN_MODE = os.getenv("AUTO_PLAN_MODE", "paper_pending").strip() or "paper_pending"


class RuntimeError_(ValueError):
    pass


def run_instance_plan(instance_id: str, *, mode: str | None = None) -> dict:
    """Create, approve and execute one plan for a running instance."""
    instance = instances.get(instance_id)
    if not instance:
        raise RuntimeError_(f"unknown instance '{instance_id}'")
    if instance["status"] != "running":
        raise RuntimeError_(f"instance is {instance['status']}, not running")
    account_id = instance.get("account_id") or ""
    if not account_id:
        raise RuntimeError_("instance has no account attached")
    account = service.get_account(account_id)
    if not account:
        raise RuntimeError_(f"unknown account '{account_id}'")
    if account["status"] != "active":
        instances.record_run(instance_id)
        return {"instance_id": instance_id, "skipped": f"account is {account['status']}"}
    if not account.get("executable"):
        instances.record_run(instance_id)
        return {
            "instance_id": instance_id,
            "skipped": "account's broker connection is not executable",
        }
    plan_mode = mode or DEFAULT_PLAN_MODE
    try:
        plan = plans.create(
            account_id,
            execution_mode=plan_mode,
            note=f"auto plan for {instance_id}",
            require_rebalance=True,
        )
    except plans.NotRebalanceDay as exc:
        instances.record_run(instance_id)
        return {"instance_id": instance_id, "skipped": str(exc)}
    except plans.PlanExists as exc:
        instances.record_run(instance_id)
        return {"instance_id": instance_id, "skipped": str(exc)}
    plans.approve(plan["plan_id"])
    result = plans.execute_plan(plan["plan_id"])
    instances.record_run(instance_id)
    return {"instance_id": instance_id, "plan_id": plan["plan_id"], "result": result}


def tick(*, mode: str | None = None, limit: int = 20, progress=None) -> dict:
    """One runtime pass: reconcile brokers, match fills, then plan due instances."""
    from backend.trading import reconcile

    for account in service.list_accounts():
        if account.get("ledger_source") != "broker" or not account.get("executable"):
            continue
        try:
            reconcile.reconcile_account(account["account_id"], apply=True)
        except Exception as exc:  # noqa: BLE001 - one venue must not stop the tick
            logger.warning("reconcile failed for %s: %s", account["account_id"], exc)
    matched = matcher.match_all()
    due = instances.claim_due(limit)
    created: list[dict] = []
    total = len(due)
    for index, instance in enumerate(due, start=1):
        try:
            created.append(run_instance_plan(instance["instance_id"], mode=mode))
        except Exception as exc:  # noqa: BLE001 - one instance must not stop the loop
            logger.exception("auto plan failed for %s", instance["instance_id"])
            instances.record_run(instance["instance_id"], retry_minutes=5)
            created.append({"instance_id": instance["instance_id"], "error": str(exc)})
        if progress is not None:
            progress(index, total, str(instance["instance_id"]))
    return {"matched": matched, "plans": created}


def _finish_result(ctx: jobs.JobContext, result: dict) -> None:
    ctx.update(result=result, progress=100)
    ctx.finish("completed")


def run_tick_job(job: dict, ctx: jobs.JobContext) -> None:
    params = job.get("params") or {}
    mode = str(params.get("mode") or DEFAULT_PLAN_MODE)

    def progress(done: int, total: int, name: str) -> None:
        ctx.update(
            progress=int(95 * done / max(total, 1)), computed=done, total=total, current=name
        )

    try:
        result = tick(mode=mode, progress=progress)
    except Exception as exc:  # noqa: BLE001 - report on the job
        ctx.log(f"tick failed: {exc}", "error")
        ctx.finish("failed", str(exc))
        return
    _finish_result(ctx, result)


def run_step_job(job: dict, ctx: jobs.JobContext) -> None:
    from backend.trading import runner

    params = job.get("params") or {}
    account_id = str(params.get("account_id") or "")
    try:
        result = runner.step(account_id)
    except Exception as exc:  # noqa: BLE001
        ctx.log(f"step failed: {exc}", "error")
        ctx.finish("failed", str(exc))
        return
    _finish_result(ctx, result)


def run_match_job(job: dict, ctx: jobs.JobContext) -> None:
    params = job.get("params") or {}
    account_id = str(params.get("account_id") or "")
    try:
        result = matcher.match_account(account_id) if account_id else matcher.match_all()
    except Exception as exc:  # noqa: BLE001
        ctx.log(f"match failed: {exc}", "error")
        ctx.finish("failed", str(exc))
        return
    _finish_result(ctx, result)


def run_plan_job(job: dict, ctx: jobs.JobContext) -> None:
    params = job.get("params") or {}
    plan_id = str(params.get("plan_id") or "")
    try:
        result = plans.execute_plan(plan_id)
    except Exception as exc:  # noqa: BLE001
        ctx.log(f"plan execution failed: {exc}", "error")
        ctx.finish("failed", str(exc))
        return
    _finish_result(ctx, result)


__all__ = [
    "DEFAULT_PLAN_MODE",
    "RuntimeError_",
    "run_instance_plan",
    "run_match_job",
    "run_plan_job",
    "run_step_job",
    "run_tick_job",
    "tick",
]
