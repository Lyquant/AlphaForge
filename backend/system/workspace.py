"""Server-side workspace: the open strategy/chart sessions follow the project.

The browser and a desktop shell both read and write this record, so opening a
strategy on one and continuing on the other keeps the same session list. The
record is small (tabs and their active ids); document data stays in its own
tables.

Writes are conditional on `rev` so two windows that both think they are editing
the same workspace cannot silently overwrite each other; the loser gets a 409
and re-reads.
"""

from __future__ import annotations

import json
from datetime import datetime

from backend.core.db import execute, execute_one, transaction

MAX_STATE_BYTES = 256 * 1024
DEFAULT_SCOPE = "default"


class WorkspaceConflict(Exception):
    """The caller's `rev` is stale; `rev` is the current value."""

    def __init__(self, rev: int):
        super().__init__(f"workspace changed (rev {rev})")
        self.rev = rev


def get_workspace(project: str) -> dict:
    row = execute_one(
        "SELECT state, rev, updated_at FROM workspace_state WHERE project_name=%s",
        (project or DEFAULT_SCOPE,),
    )
    if not row:
        return {"state": {}, "rev": 0, "updated_at": None}
    updated = row.get("updated_at")
    return {
        "state": row.get("state") or {},
        "rev": int(row.get("rev") or 0),
        "updated_at": updated.isoformat() if isinstance(updated, datetime) else updated,
    }


def put_workspace(project: str, state: dict, rev: int | None = None) -> dict:
    project = project or DEFAULT_SCOPE
    if not isinstance(state, dict):
        raise ValueError("workspace state must be an object")
    size = len(json.dumps(state, default=str).encode("utf-8"))
    if size > MAX_STATE_BYTES:
        raise ValueError(f"workspace state is {size} bytes; the limit is {MAX_STATE_BYTES}")

    with transaction():
        row = execute_one(
            "SELECT rev FROM workspace_state WHERE project_name=%s FOR UPDATE",
            (project,),
        )
        current = int(row["rev"]) if row else 0
        if rev is not None and int(rev) != current:
            raise WorkspaceConflict(current)
        next_rev = current + 1
        execute(
            "INSERT INTO workspace_state (project_name, state, rev, updated_at) "
            "VALUES (%s, %s, %s, NOW()) "
            "ON CONFLICT (project_name) DO UPDATE SET "
            "state=EXCLUDED.state, rev=EXCLUDED.rev, updated_at=NOW()",
            (project, state, next_rev),
        )
    return get_workspace(project)


__all__ = ["DEFAULT_SCOPE", "MAX_STATE_BYTES", "WorkspaceConflict", "get_workspace", "put_workspace"]
