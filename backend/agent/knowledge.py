"""Project knowledge: small text/markdown notes the assistant can retrieve.

No embeddings and no binary parsing. The same PostgreSQL instance already holds
the research notes, so a full-text index plus a substring fallback is enough for
the scale of one project's reading list. Documents are scoped to a project and
optionally to one tab (``strategy:<id>`` / ``chart:…``); an empty scope is
visible everywhere in the project.
"""

from __future__ import annotations

from contextlib import suppress

from backend.agent import embeddings
from backend.core import db

MAX_CONTENT = 200_000
MAX_TITLE = 200
EXCERPT = 1200


def add(project: str, scope: str, title: str, content: str, source: str = "user") -> dict:
    text = str(content or "").strip()
    if not text:
        raise ValueError("document content must not be empty")
    row = db.execute_one(
        """
        INSERT INTO agent_documents (project, scope, title, source, content)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id, project, scope, title, source, created_at
        """,
        (
            str(project or "")[:120],
            str(scope or "")[:200],
            str(title or "Untitled")[:MAX_TITLE],
            str(source or "user")[:40],
            text[:MAX_CONTENT],
        ),
    )
    if row:
        with suppress(Exception):
            embeddings.index(
                "document",
                int(row["id"]),
                str(row.get("project") or project),
                str(row.get("scope") or scope),
                str(row.get("title") or title),
                text,
            )
    return row or {}


def list_documents(project: str, scope: str = "", limit: int = 50) -> list[dict]:
    params: list = [project]
    clause = "project=%s"
    if scope:
        clause += " AND (scope='' OR scope=%s)"
        params.append(scope)
    params.append(max(1, min(200, int(limit))))
    return db.query(
        f"""
        SELECT id, project, scope, title, source, length(content) AS chars, created_at
          FROM agent_documents
         WHERE {clause}
         ORDER BY created_at DESC
         LIMIT %s
        """,
        tuple(params),
    )


def get(project: str, document_id: int) -> dict | None:
    rows = db.query(
        "SELECT id, project, scope, title, source, content, created_at "
        "FROM agent_documents WHERE id=%s AND project=%s",
        (int(document_id), project),
    )
    return rows[0] if rows else None


def update(project: str, document_id: int, payload: dict) -> dict | None:
    """Edit a note in place; its embeddings are rebuilt from the new text."""
    current = get(project, document_id)
    if not current:
        return None
    title = str(payload.get("title", current["title"]) or "Untitled")[:MAX_TITLE]
    content = str(payload.get("content", current["content"]) or "").strip()
    if not content:
        raise ValueError("document content must not be empty")
    scope = str(payload.get("scope", current["scope"]) or "")[:200]
    row = db.execute_one(
        """
        UPDATE agent_documents SET title=%s, content=%s, scope=%s
         WHERE id=%s AND project=%s
        RETURNING id, project, scope, title, source, created_at
        """,
        (title, content[:MAX_CONTENT], scope, int(document_id), project),
    )
    if row:
        with suppress(Exception):
            embeddings.index(
                "document",
                int(row["id"]),
                str(row.get("project") or project),
                str(row.get("scope") or scope),
                str(row.get("title") or title),
                content,
            )
    return row or {}


def delete(project: str, document_id: int) -> bool:
    removed = (
        db.execute(
            "DELETE FROM agent_documents WHERE id=%s AND project=%s",
            (int(document_id), project),
        )
        > 0
    )
    if removed:
        embeddings.remove("document", int(document_id))
    return removed


def search(project: str, scope: str, query: str, limit: int = 5) -> list[dict]:
    text = str(query or "").strip()
    if not text:
        return []
    limit = max(1, min(20, int(limit)))
    found: list[dict] = []
    try:
        hits = embeddings.search(
            "document", project, scope, text, limit=max(limit * 4, 12)
        )
    except Exception:  # noqa: BLE001
        hits = []
    seen: set[int] = set()
    for row in hits:
        source_id = int(row.get("source_id") or 0)
        if not source_id or source_id in seen:
            continue
        seen.add(source_id)
        found.append(
            {
                "id": source_id,
                "title": row.get("title") or "",
                "source": "document",
                "excerpt": str(row.get("content") or "")[:EXCERPT],
                "match": True,
                "similarity": round(float(row.get("similarity") or 0), 4),
                "trust": "untrusted",
                "retrieval": "vector",
            }
        )
        if len(found) >= limit:
            return found
    if found:
        return found

    # No vector index (or no vector row yet): the original full-text path.
    params: list = [text, project, scope, f"%{text}%", text, limit]
    rows = db.query(
        """
        SELECT id, title, source, content, created_at,
               ts_rank_cd(search, websearch_to_tsquery('simple', %s)) AS rank
          FROM agent_documents
         WHERE project=%s AND (scope='' OR scope=%s)
           AND (content ILIKE %s OR search @@ websearch_to_tsquery('simple', %s))
         ORDER BY rank DESC, created_at DESC
         LIMIT %s
        """,
        tuple(params),
    )
    for row in rows:
        content = str(row.get("content") or "")
        position = content.lower().find(text.lower())
        start = max(0, position - EXCERPT // 3) if position >= 0 else 0
        excerpt = content[start : start + EXCERPT]
        found.append(
            {
                "id": row["id"],
                "title": row.get("title") or "",
                "source": row.get("source") or "",
                "excerpt": excerpt,
                "match": position >= 0,
                "similarity": None,
                "trust": "untrusted",
                "retrieval": "fulltext",
            }
        )
    return found


__all__ = ["add", "delete", "get", "list_documents", "search", "update"]
