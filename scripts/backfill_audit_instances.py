"""Backfill trade_audit.instance_id from each account's current instance.

New audit rows derive instance_id on insert; this repairs rows written before
the column existed. Safe to re-run.
"""

from __future__ import annotations

from backend.core.db import execute, query


def main() -> int:
    changed = execute(
        "UPDATE trade_audit a SET instance_id=acc.instance_id "
        "FROM trade_accounts acc "
        "WHERE a.account_id=acc.account_id AND a.instance_id=''"
    )
    remaining = query("SELECT count(*) AS n FROM trade_audit WHERE instance_id=''")
    print(f"backfilled {changed} audit rows; remaining without instance: {remaining[0]['n']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
