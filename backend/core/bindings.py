"""Account/instance ownership helpers.

Both tables historically carried the binding (``trade_accounts.instance_id``
and ``strategy_instances.account_id``). This module is the only place other
modules touch the trade-account side, so the invariant stays in one spot.
"""

from __future__ import annotations

from backend.core.db import execute, execute_one


def account(account_id: str) -> dict | None:
    return execute_one(
        "SELECT account_id, name, status, market, instance_id, strategy_id "
        "FROM trade_accounts WHERE account_id=%s",
        (account_id,),
    )


def instance_for_account(account_id: str) -> str:
    row = execute_one(
        "SELECT instance_id FROM strategy_instances WHERE account_id=%s LIMIT 1",
        (account_id,),
    )
    return str(row["instance_id"]) if row else ""


def bind_account(account_id: str, instance_id: str, strategy_id: str) -> None:
    execute(
        "UPDATE trade_accounts SET instance_id=%s, strategy_id=%s, "
        "version=version+1, updated_at=NOW() WHERE account_id=%s",
        (instance_id, strategy_id, account_id),
    )


def detach_account(instance_id: str) -> int:
    return execute(
        "UPDATE trade_accounts SET instance_id='', version=version+1, updated_at=NOW() "
        "WHERE instance_id=%s",
        (instance_id,),
    )


__all__ = ["account", "bind_account", "detach_account", "instance_for_account"]
