"""Portfolio plans — a rebalance across several accounts/instances.

A portfolio plan is a header with one leg per account. Each leg is an ordinary
account-level `rebalance_plan`; the header owns approval and best-effort
execution across legs. This mirrors QuantDinger's portfolio rebalance plan
without pretending cross-account execution is atomic.
"""

from __future__ import annotations

import contextlib
import uuid

from backend.core.db import execute, execute_one, query
from backend.trading import plans, service

MODES = ("notify_only", "paper", "paper_pending")


class PortfolioPlanError(ValueError):
    pass


def create(
    name: str,
    account_ids: list[str],
    *,
    execution_mode: str = "notify_only",
    note: str = "",
) -> dict:
    title = (name or "").strip()
    if not title:
        raise PortfolioPlanError("portfolio plan name must not be empty")
    if execution_mode not in MODES:
        raise PortfolioPlanError(f"execution_mode must be one of {list(MODES)}")
    ids = list(dict.fromkeys(str(a) for a in account_ids if a))
    if not ids:
        raise PortfolioPlanError("select at least one account")
    for account_id in ids:
        if not service.get_account(account_id):
            raise PortfolioPlanError(f"unknown account '{account_id}'")

    plan_id = f"pplan-{uuid.uuid4().hex[:10]}"
    execute(
        "INSERT INTO portfolio_plans (portfolio_plan_id, name, execution_mode, note) "
        "VALUES (%s, %s, %s, %s)",
        (plan_id, title, execution_mode, note),
    )
    created: list[tuple[str, str]] = []
    try:
        for account_id in ids:
            child = plans.create(account_id, note=note, execution_mode=execution_mode)
            child_id = child["plan_id"]
            execute(
                "UPDATE rebalance_plans SET portfolio_plan_id=%s WHERE plan_id=%s",
                (plan_id, child_id),
            )
            execute(
                "INSERT INTO portfolio_plan_legs "
                "(portfolio_plan_id, account_id, plan_id, status) "
                "VALUES (%s, %s, %s, 'planned')",
                (plan_id, account_id, child_id),
            )
            created.append((account_id, child_id))
    except Exception as exc:
        for account_id, child_id in created:
            with contextlib.suppress(Exception):
                plans.cancel(child_id)
            execute(
                "UPDATE portfolio_plan_legs SET status='failed', error=%s "
                "WHERE portfolio_plan_id=%s AND account_id=%s",
                (str(exc), plan_id, account_id),
            )
        execute(
            "UPDATE portfolio_plans SET status='failed', updated_at=NOW() "
            "WHERE portfolio_plan_id=%s",
            (plan_id,),
        )
        raise PortfolioPlanError(str(exc)) from exc
    return get(plan_id) or {}


def get(plan_id: str) -> dict | None:
    row = execute_one(
        "SELECT * FROM portfolio_plans WHERE portfolio_plan_id=%s", (plan_id,)
    )
    if not row:
        return None
    row["legs"] = query(
        "SELECT l.account_id, l.plan_id, l.status, l.error, "
        "r.status AS plan_status, r.execution_mode "
        "FROM portfolio_plan_legs l "
        "LEFT JOIN rebalance_plans r ON r.plan_id = l.plan_id "
        "WHERE l.portfolio_plan_id=%s ORDER BY l.account_id",
        (plan_id,),
    )
    return row


def list_plans(limit: int = 50, offset: int = 0) -> list[dict]:
    return query(
        "SELECT p.*, (SELECT count(*) FROM portfolio_plan_legs l "
        "WHERE l.portfolio_plan_id = p.portfolio_plan_id) AS leg_count "
        "FROM portfolio_plans p ORDER BY p.created_at DESC LIMIT %s OFFSET %s",
        (int(limit), int(offset)),
    )


def approve(plan_id: str) -> dict:
    header = execute_one(
        "UPDATE portfolio_plans SET status='approved', updated_at=NOW() "
        "WHERE portfolio_plan_id=%s AND status='planned' RETURNING *",
        (plan_id,),
    )
    if not header:
        current = get(plan_id)
        if not current:
            raise PortfolioPlanError(f"unknown portfolio plan '{plan_id}'")
        raise PortfolioPlanError(f"portfolio plan is {current['status']}")
    snapshot = get(plan_id) or {}
    for leg in snapshot.get("legs") or []:
        if leg["status"] != "planned" or not leg["plan_id"]:
            continue
        try:
            plans.approve(leg["plan_id"])
            _set_leg(plan_id, leg["account_id"], "approved", "")
        except plans.PlanError as exc:
            _set_leg(plan_id, leg["account_id"], "failed", str(exc))
    return get(plan_id) or {}


def execute_plan(plan_id: str) -> dict:
    header = execute_one(
        "UPDATE portfolio_plans SET status='executing', updated_at=NOW() "
        "WHERE portfolio_plan_id=%s AND status='approved' RETURNING *",
        (plan_id,),
    )
    if not header:
        current = get(plan_id)
        if not current:
            raise PortfolioPlanError(f"unknown portfolio plan '{plan_id}'")
        raise PortfolioPlanError(f"portfolio plan is {current['status']}")

    legs = (get(plan_id) or {}).get("legs") or []
    executed = 0
    failed = 0
    for leg in legs:
        if leg["status"] != "approved" or not leg["plan_id"]:
            failed += 1
            continue
        try:
            plans.execute_plan(leg["plan_id"])
            _set_leg(plan_id, leg["account_id"], "executed", "")
            executed += 1
        except plans.PlanError as exc:
            _set_leg(plan_id, leg["account_id"], "failed", str(exc))
            failed += 1

    status = "executed" if failed == 0 else ("partial" if executed else "failed")
    execute(
        "UPDATE portfolio_plans SET status=%s, updated_at=NOW() "
        "WHERE portfolio_plan_id=%s",
        (status, plan_id),
    )
    return get(plan_id) or {}


def cancel(plan_id: str) -> dict:
    header = execute_one(
        "UPDATE portfolio_plans SET status='cancelled', updated_at=NOW() "
        "WHERE portfolio_plan_id=%s AND status IN ('planned','approved') RETURNING *",
        (plan_id,),
    )
    if not header:
        current = get(plan_id)
        if not current:
            raise PortfolioPlanError(f"unknown portfolio plan '{plan_id}'")
        raise PortfolioPlanError(f"portfolio plan is {current['status']}")
    snapshot = get(plan_id) or {}
    for leg in snapshot.get("legs") or []:
        if not leg["plan_id"]:
            continue
        try:
            plans.cancel(leg["plan_id"])
            _set_leg(plan_id, leg["account_id"], "cancelled", "")
        except plans.PlanError as exc:
            _set_leg(plan_id, leg["account_id"], "failed", str(exc))
    return get(plan_id) or {}


def _set_leg(plan_id: str, account_id: str, status: str, error: str) -> None:
    execute(
        "UPDATE portfolio_plan_legs SET status=%s, error=%s, updated_at=NOW() "
        "WHERE portfolio_plan_id=%s AND account_id=%s",
        (status, error, plan_id, account_id),
    )


__all__ = [
    "MODES",
    "PortfolioPlanError",
    "approve",
    "cancel",
    "create",
    "execute_plan",
    "get",
    "list_plans",
]
