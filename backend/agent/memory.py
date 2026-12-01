"""Three-layer memory.

    session  scope = thread:<thread_id>        this conversation only
    project  scope = strategy:<id> | chart:…   this project
    module   scope = module:<scope_kind>       everything the module researched

The turn injects the module layer (shared know-how), the project layer (what
this strategy/instrument taught us) and the session layer (notes written during
this conversation), each capped and labelled, so the agent can tell "I learned
this here" from "this held across the whole module".
"""

from __future__ import annotations

from contextlib import suppress

from backend.agent import embeddings, tokens
from backend.core import db

LAYERS = ("session", "project", "module")
LAYER_LABELS = {
    "session": "This conversation",
    "project": "This project",
    "module": "This module",
}
MAX_PROMPT_ENTRIES = 12
MAX_CONTENT = 2000


def session_scope(thread_id: str) -> str:
    return f"thread:{thread_id}"


def module_scope(scope_kind: str) -> str:
    return f"module:{scope_kind}"


def _check_layer(layer: str) -> str:
    value = str(layer or "project").strip().lower()
    if value not in LAYERS:
        raise ValueError(f"layer must be one of {list(LAYERS)}")
    return value


def _index(row: dict | None) -> None:
    if not row:
        return
    with suppress(Exception):
        embeddings.index(
            "memory",
            int(row["id"]),
            str(row.get("project") or ""),
            str(row.get("scope") or ""),
            "memory",
            str(row.get("content") or ""),
        )


def remember(
    scope: str,
    project: str,
    content: str,
    *,
    layer: str = "project",
    source: str = "agent",
    pinned: bool = False,
    expires_at=None,
) -> dict:
    text = str(content or "").strip()[:MAX_CONTENT]
    if not text:
        raise ValueError("memory content must not be empty")
    layer = _check_layer(layer)
    existing = db.query(
        "SELECT * FROM agent_memories WHERE layer=%s AND scope=%s AND project=%s "
        "AND content=%s LIMIT 1",
        (layer, scope, project, text),
    )
    if existing:
        row = db.execute_one(
            "UPDATE agent_memories SET updated_at=NOW(), pinned = pinned OR %s, "
            "expires_at = COALESCE(%s, expires_at) WHERE id=%s RETURNING *",
            (pinned, expires_at, existing[0]["id"]),
        )
        _index(row or existing[0])
        return row or existing[0]
    row = db.execute_one(
        """
        INSERT INTO agent_memories (layer, scope, project, content, source, pinned, expires_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING *
        """,
        (layer, scope, project, text, source, pinned, expires_at),
    )
    _index(row)
    return row or {}


def list_memories(
    scope: str,
    project: str,
    query: str = "",
    limit: int = 50,
    layer: str = "",
) -> list[dict]:
    limit = max(1, min(200, int(limit)))
    text = str(query or "").strip()
    if text and embeddings.ready():
        try:
            hits = embeddings.search(
                "memory", project, scope, text, limit=max(limit * 3, 12)
            )
        except Exception:  # noqa: BLE001
            hits = []
        ids: list[int] = []
        seen: set[int] = set()
        for hit in hits:
            source_id = int(hit.get("source_id") or 0)
            if source_id and source_id not in seen:
                seen.add(source_id)
                ids.append(source_id)
        if ids:
            clauses = [
                "id = ANY(%s::bigint[])",
                "scope=%s",
                "project=%s",
                "(expires_at IS NULL OR expires_at > NOW())",
            ]
            id_array = "{" + ",".join(str(item) for item in ids) + "}"
            vector_params: list = [id_array, scope, project]
            if layer:
                clauses.append("layer=%s")
                vector_params.append(_check_layer(layer))
            rows = db.query(
                f"SELECT * FROM agent_memories WHERE {' AND '.join(clauses)}",
                tuple(vector_params),
            )
            by_id = {int(row["id"]): row for row in rows}
            ordered = [by_id[source_id] for source_id in ids if source_id in by_id]
            ordered.sort(key=lambda row: 0 if row.get("pinned") else 1)
            if ordered:
                return ordered[:limit]

    clauses = ["scope=%s", "project=%s", "(expires_at IS NULL OR expires_at > NOW())"]
    params: list = [scope, project]
    if layer:
        clauses.append("layer=%s")
        params.append(_check_layer(layer))
    if text:
        clauses.append(
            "(content ILIKE %s OR search @@ websearch_to_tsquery('simple', %s))"
        )
        params.extend([f"%{text}%", text])
    order = "pinned DESC, updated_at DESC"
    if text:
        order = (
            "pinned DESC, "
            "ts_rank_cd(search, websearch_to_tsquery('simple', %s)) DESC, "
            "updated_at DESC"
        )
        params.append(text)
    params.append(limit)
    return db.query(
        f"""
        SELECT * FROM agent_memories
        WHERE {' AND '.join(clauses)}
        ORDER BY {order}
        LIMIT %s
        """,
        tuple(params),
    )


def purge_expired() -> int:
    with suppress(Exception):
        db.execute(
            "DELETE FROM agent_embeddings WHERE kind='memory' AND source_id IN ("
            "SELECT id FROM agent_memories "
            "WHERE expires_at IS NOT NULL AND expires_at < NOW())"
        )
    return db.execute(
        "DELETE FROM agent_memories WHERE expires_at IS NOT NULL AND expires_at < NOW()"
    )


def get(memory_id: int) -> dict | None:
    rows = db.query("SELECT * FROM agent_memories WHERE id=%s", (int(memory_id),))
    return rows[0] if rows else None


def update(memory_id: int, payload: dict) -> dict | None:
    row = get(memory_id)
    if not row:
        return None
    content = str(payload.get("content", row["content"])).strip()[:MAX_CONTENT]
    if not content:
        raise ValueError("memory content must not be empty")
    pinned = bool(payload.get("pinned", row["pinned"]))
    updated = db.execute_one(
        "UPDATE agent_memories SET content=%s, pinned=%s, updated_at=NOW() WHERE id=%s RETURNING *",
        (content, pinned, int(memory_id)),
    )
    _index(updated)
    return updated


def forget(memory_id: int) -> bool:
    embeddings.remove("memory", int(memory_id))
    return db.execute("DELETE FROM agent_memories WHERE id=%s", (int(memory_id),)) > 0


def prompt_block(groups: list[dict], max_tokens: int = 0) -> str:
    """Format the layers for the system prompt.

    ``groups`` is ordered from broadest to narrowest: module, project, session.
    ``max_tokens`` caps the injected block; entries that do not fit are dropped
    whole so the model never sees a half-written fact.
    """
    sections: list[str] = []
    used = 0
    omitted = False
    for group in groups:
        limit = int(group.get("limit") or 0)
        if limit <= 0 or omitted:
            continue
        rows = list_memories(
            str(group.get("scope") or ""),
            str(group.get("project") or ""),
            limit=limit,
            layer=str(group.get("layer") or ""),
        )
        if not rows:
            continue
        label = LAYER_LABELS.get(str(group.get("layer") or ""), "Memory")
        lines: list[str] = []
        for row in rows:
            line = f"{'★ ' if row.get('pinned') else '- '}{row['content']}"
            cost = tokens.estimate_tokens(line)
            if max_tokens > 0 and used + cost > max_tokens:
                omitted = True
                break
            lines.append(line)
            used += cost
        if lines:
            sections.append(f"{label}:\n" + "\n".join(lines))
    if not sections:
        return ""
    suffix = "\n\n(some memories were omitted to fit the context budget)" if omitted else ""
    return "What you already know:\n\n" + "\n\n".join(sections) + suffix


__all__ = [
    "LAYERS",
    "LAYER_LABELS",
    "MAX_PROMPT_ENTRIES",
    "forget",
    "get",
    "list_memories",
    "module_scope",
    "prompt_block",
    "purge_expired",
    "remember",
    "session_scope",
    "update",
]
