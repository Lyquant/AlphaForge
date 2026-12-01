"""Factor management routes — filter presets, favorites, change log, custom factors."""

import contextlib
import logging
import uuid

from fastapi import APIRouter, Depends

from backend.auth_tokens import SCOPE_FACTOR_WRITE, SCOPE_READ, require_scope

logger = logging.getLogger(__name__)
router = APIRouter()


# ── Research Notes ─────────────────────────────────────────────────

# ── Factor Combinations ─────────────────────────────────────────────

# ── Filter Presets ──────────────────────────────────────────────────

@router.post("/filter-presets")
def create_filter_preset(
    name: str,
    filters: dict,
    _=Depends(require_scope(SCOPE_FACTOR_WRITE)),
):
    from backend.core.db import execute
    pid = str(uuid.uuid4())[:8]
    execute("INSERT INTO factor_filter_presets (id, name, filters) VALUES (%s, %s, %s)", (pid, name, filters))
    return {"id": pid, "name": name, "status": "created"}


@router.get("/filter-presets")
def list_filter_presets(_=Depends(require_scope(SCOPE_READ))):
    from backend.core.db import query
    rows = query("SELECT * FROM factor_filter_presets ORDER BY created_at DESC")
    presets = []
    for r in rows or []:
        presets.append({
            "id": r["id"], "name": r["name"],
            "filters": r["filters"] or {},
            "created_at": str(r["created_at"]) if r.get("created_at") else None,
        })
    return {"presets": presets}


@router.delete("/filter-presets/{pid}")
def delete_filter_preset(
    pid: str,
    _=Depends(require_scope(SCOPE_FACTOR_WRITE)),
):
    from backend.core.db import execute
    execute("DELETE FROM factor_filter_presets WHERE id = %s", (pid,))
    return {"id": pid, "status": "deleted"}


@router.get("/{factor_name}/change-log")
def get_factor_change_log(
    factor_name: str,
    limit: int = 50,
    _=Depends(require_scope(SCOPE_READ)),
):
    """Get change history for a factor."""
    from backend.core.db import query

    rows = query(
        "SELECT id, factor_name, change_type, old_value, new_value, changed_by, created_at "
        "FROM factor_change_log WHERE factor_name = %s "
        "ORDER BY created_at DESC LIMIT %s",
        (factor_name, limit),
    )
    changes = []
    for r in (rows or []):
        changes.append({
            "id": r["id"],
            "change_type": r["change_type"],
            "old_value": r["old_value"] if isinstance(r["old_value"], dict) else {},
            "new_value": r["new_value"] if isinstance(r["new_value"], dict) else {},
            "changed_by": r.get("changed_by", "system"),
            "created_at": str(r["created_at"]) if r.get("created_at") else None,
        })
    return {"factor_name": factor_name, "changes": changes, "total": len(changes)}


# ── Factor Favorites ────────────────────────────────────────────────

@router.post("/favorites/{factor_name}")
def add_favorite(
    factor_name: str,
    user_id: str = "default",
    _=Depends(require_scope(SCOPE_FACTOR_WRITE)),
):
    from backend.core.db import execute
    with contextlib.suppress(Exception):
        execute("INSERT INTO factor_favorites (factor_name, user_id) VALUES (%s, %s)", (factor_name, user_id))
    return {"factor_name": factor_name, "status": "added"}


@router.get("/favorites")
def list_favorites(
    user_id: str = "default",
    _=Depends(require_scope(SCOPE_READ)),
):
    from backend.core.db import query
    rows = query("SELECT factor_name FROM factor_favorites WHERE user_id = %s ORDER BY created_at DESC", (user_id,))
    return {"favorites": [r["factor_name"] for r in (rows or [])]}


@router.delete("/favorites/{factor_name}")
def remove_favorite(
    factor_name: str,
    user_id: str = "default",
    _=Depends(require_scope(SCOPE_FACTOR_WRITE)),
):
    from backend.core.db import execute
    execute("DELETE FROM factor_favorites WHERE factor_name = %s AND user_id = %s", (factor_name, user_id))
    return {"factor_name": factor_name, "status": "removed"}


# (factor delete moved to routes_core.py)
