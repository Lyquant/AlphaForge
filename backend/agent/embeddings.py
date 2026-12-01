"""Embedding index for research notes and memory.

pgvector is optional infrastructure: when the extension is present the table
gets an `embedding vector` column and retrieval is cosine similarity; when it
is not, callers fall back to the existing full-text search. The default
embedder is a deterministic local hashing vectorizer so the feature works with
no provider; pointing ``AGENT_EMBEDDING_PROVIDER`` at an OpenAI-compatible
endpoint (Ollama included) upgrades it to semantic embeddings without a code
change.
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import re
import time
from typing import Any

import httpx

from backend.core import db

logger = logging.getLogger(__name__)

DEFAULT_DIM = 1536
STORAGE_DIM = 1536
CHUNK_CHARS = 1200
CHUNK_OVERLAP = 200
MAX_CHUNKS = int(os.getenv("AGENT_EMBEDDING_MAX_CHUNKS", "120"))
TIMEOUT = float(os.getenv("AGENT_EMBEDDING_TIMEOUT", "20"))
HASH_MODEL = "local-hash-v1"
READY_TTL = float(os.getenv("AGENT_EMBEDDING_READY_TTL", "30"))
_READY_CACHE: tuple[float, bool] | None = None

_CJK = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
_WORD = re.compile(r"[a-z0-9_]+")


def config() -> dict:
    provider = os.getenv("AGENT_EMBEDDING_PROVIDER", "hash").strip().lower() or "hash"
    if provider not in ("hash", "openai", "ollama", "custom"):
        provider = "hash"
    default_model = {
        "hash": HASH_MODEL,
        "openai": "text-embedding-3-small",
        "ollama": "nomic-embed-text",
        "custom": "",
    }[provider]
    default_base = {
        "hash": "",
        "openai": "https://api.openai.com/v1",
        "ollama": "http://127.0.0.1:11434/v1",
        "custom": "",
    }[provider]
    base_url = (
        os.getenv("AGENT_EMBEDDING_BASE_URL", "").strip().rstrip("/")
        or default_base
    )
    model = os.getenv("AGENT_EMBEDDING_MODEL", "").strip() or default_model
    credential_env = os.getenv("AGENT_EMBEDDING_CREDENTIAL_ENV", "").strip() or (
        "OPENAI_API_KEY" if provider == "openai" else ""
    )
    api_key = os.getenv("AGENT_EMBEDDING_API_KEY", "").strip() or (
        os.getenv(credential_env, "").strip() if credential_env else ""
    )
    return {
        "provider": provider,
        "model": model,
        "base_url": base_url,
        "credential_env": credential_env,
        "api_key": api_key,
        "dimensions": STORAGE_DIM,
        "configured": provider == "hash" or bool(base_url and model),
    }


def _vector_ready() -> bool:
    global _READY_CACHE
    now = time.monotonic()
    if _READY_CACHE is not None and now - _READY_CACHE[0] < READY_TTL:
        return _READY_CACHE[1]
    try:
        rows = db.query(
            "SELECT 1 FROM pg_extension WHERE extname='vector' LIMIT 1"
        )
        if not rows:
            return False
        rows = db.query(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_name='agent_embeddings' AND column_name='embedding' LIMIT 1"
        )
        ready = bool(rows)
    except Exception:  # noqa: BLE001 - a missing table means no index yet
        ready = False
    _READY_CACHE = (now, ready)
    return ready


def ready() -> bool:
    cfg = config()
    return bool(cfg["configured"] and _vector_ready())


def status(project: str = "") -> dict:
    cfg = config()
    vector = _vector_ready()
    counts: dict[str, Any] = {}
    by_model: dict[str, Any] = {}
    if vector:
        try:
            rows = db.query(
                "SELECT model, kind, count(*) AS chunks, "
                "count(DISTINCT source_id) AS sources "
                "FROM agent_embeddings "
                "WHERE (%s = '' OR project = %s) "
                "GROUP BY model, kind",
                (str(project or ""), str(project or "")),
            )
            for row in rows:
                kind = str(row["kind"])
                current = counts.setdefault(kind, {"chunks": 0, "sources": 0})
                current["chunks"] += int(row["chunks"])
                current["sources"] += int(row["sources"])
                model_entry = by_model.setdefault(str(row["model"]), {})
                model_entry[kind] = {
                    "chunks": int(row["chunks"]),
                    "sources": int(row["sources"]),
                }
        except Exception:  # noqa: BLE001
            counts = {}
            by_model = {}
    return {
        "vector": vector,
        "enabled": bool(cfg["configured"] and vector),
        "provider": cfg["provider"],
        "model": cfg["model"],
        "base_url": cfg["base_url"],
        "dimensions": cfg["dimensions"],
        "counts": counts,
        "by_model": by_model,
    }


def _tokens(text: str) -> list[str]:
    value = str(text or "").lower()
    tokens = _WORD.findall(value)
    chars = _CJK.findall(value)
    tokens.extend(chars)
    tokens.extend(chars[index] + chars[index + 1] for index in range(len(chars) - 1))
    return tokens


def _hash_embedding(text: str, dimensions: int) -> list[float]:
    vector = [0.0] * max(64, int(dimensions))
    for token in _tokens(text):
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        value = int.from_bytes(digest, "big")
        index = value % len(vector)
        vector[index] += 1.0 if value & 1 else -1.0
    norm = math.sqrt(sum(item * item for item in vector))
    if norm > 0:
        vector = [item / norm for item in vector]
    return vector


def _remote_embed(texts: list[str], cfg: dict) -> list[list[float]]:
    url = f"{cfg['base_url']}/embeddings"
    headers = {"Content-Type": "application/json"}
    if cfg["api_key"]:
        headers["Authorization"] = f"Bearer {cfg['api_key']}"
    with httpx.Client(timeout=TIMEOUT) as client:
        response = client.post(
            url, headers=headers, json={"model": cfg["model"], "input": texts}
        )
    if response.status_code >= 400:
        raise RuntimeError(
            f"embedding provider returned {response.status_code}: {response.text[:200]}"
        )
    data = response.json()
    rows = data.get("data") or data.get("embeddings") or []
    vectors: list[list[float]] = []
    for row in rows:
        value = row.get("embedding") if isinstance(row, dict) else row
        if not isinstance(value, list) or not value:
            raise RuntimeError("embedding provider returned an unexpected body")
        vectors.append([float(item) for item in value])
    if len(vectors) != len(texts):
        raise RuntimeError("embedding provider returned the wrong number of vectors")
    return vectors


def _fit_dimension(vector: list[float]) -> list[float]:
    """Keep every row at the indexed 1536 dimensions.

    Padding zeros preserves cosine similarity; a longer vector is truncated and
    renormalised. HNSW needs one fixed dimension, so this is the bridge between
    arbitrary providers and a single index.
    """
    values = [float(item) for item in vector]
    if len(values) > STORAGE_DIM:
        values = values[:STORAGE_DIM]
    elif len(values) < STORAGE_DIM:
        values.extend([0.0] * (STORAGE_DIM - len(values)))
    norm = math.sqrt(sum(item * item for item in values))
    if norm > 0:
        values = [item / norm for item in values]
    return values


def embed_many(texts: list[str]) -> tuple[list[list[float]], str]:
    """Embed texts, falling back to the local hashing vectorizer on failure."""
    cfg = config()
    values = [str(text or "") for text in texts]
    if not values:
        return [], cfg["model"]
    if cfg["provider"] != "hash" and cfg["configured"]:
        try:
            return [_fit_dimension(vector) for vector in _remote_embed(values, cfg)], cfg["model"]
        except Exception as exc:  # noqa: BLE001 - retrieval must not fail a save
            logger.warning("embedding provider failed, using local hash: %s", exc)
    return [_fit_dimension(_hash_embedding(text, STORAGE_DIM)) for text in values], HASH_MODEL


def embed(text: str) -> tuple[list[float], str]:
    vectors, model = embed_many([text])
    return (vectors[0] if vectors else []), model


def chunks(text: str) -> list[str]:
    value = str(text or "").strip()
    if not value:
        return []
    if len(value) <= CHUNK_CHARS:
        return [value]
    pieces: list[str] = []
    position = 0
    while position < len(value):
        end = min(len(value), position + CHUNK_CHARS)
        if end < len(value):
            boundary = value.rfind("\n\n", position, end)
            if boundary < position + CHUNK_CHARS // 2:
                boundary = value.rfind(". ", position, end)
            if boundary > position + CHUNK_CHARS // 3:
                end = boundary
        pieces.append(value[position:end].strip())
        if end >= len(value):
            break
        position = max(position + 1, end - CHUNK_OVERLAP)
        if len(pieces) >= MAX_CHUNKS:
            break
    return [piece for piece in pieces if piece]


def _vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{item:.7f}" for item in vector) + "]"


def index(kind: str, source_id: int, project: str, scope: str, title: str, content: str) -> int:
    """Replace all chunks for one document or memory. Returns chunk count."""
    if not ready():
        return 0
    pieces = chunks(content)
    if not pieces:
        return 0
    vectors, model = embed_many(pieces)
    if len(vectors) != len(pieces):
        return 0
    with db.transaction():
        db.execute(
            "DELETE FROM agent_embeddings WHERE kind=%s AND source_id=%s",
            (kind, int(source_id)),
        )
        for index_number, (piece, vector) in enumerate(zip(pieces, vectors, strict=False)):
            db.execute(
                "INSERT INTO agent_embeddings "
                "(project, scope, kind, source_id, chunk_index, title, content, model, embedding) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::vector(1536))",
                (
                    str(project or ""),
                    str(scope or ""),
                    kind,
                    int(source_id),
                    index_number,
                    str(title or "")[:200],
                    piece,
                    model,
                    _vector_literal(vector),
                ),
            )
    return len(pieces)


def remove(kind: str, source_id: int) -> int:
    try:
        return db.execute(
            "DELETE FROM agent_embeddings WHERE kind=%s AND source_id=%s",
            (kind, int(source_id)),
        )
    except Exception:  # noqa: BLE001 - no table/extension is not an error
        return 0


def remove_scope(kind: str, project: str, scope: str) -> int:
    try:
        return db.execute(
            "DELETE FROM agent_embeddings WHERE kind=%s AND project=%s AND scope=%s",
            (kind, str(project or ""), str(scope or "")),
        )
    except Exception:  # noqa: BLE001
        return 0


def search(kind: str, project: str, scope: str, query: str, limit: int = 5) -> list[dict]:
    text = str(query or "").strip()
    if not text or not ready():
        return []
    cfg = config()
    vector, model = embed(text)
    if not vector:
        return []
    literal = _vector_literal(vector)
    threshold = float(os.getenv("AGENT_VECTOR_MIN_SIMILARITY", "0.2"))
    try:
        rows = db.query(
            """
            SELECT source_id, chunk_index, title, content, model,
                   1 - (embedding <=> %s::vector(1536)) AS similarity
              FROM agent_embeddings
             WHERE project=%s AND kind=%s AND model=%s
               AND (scope='' OR scope=%s)
               AND embedding IS NOT NULL
               AND 1 - (embedding <=> %s::vector(1536)) >= %s
             ORDER BY embedding <=> %s::vector(1536)
             LIMIT %s
            """,
            (
                literal,
                str(project or ""),
                kind,
                model,
                str(scope or ""),
                literal,
                threshold,
                literal,
                max(1, min(50, int(limit))),
            ),
        )
    except Exception as exc:  # noqa: BLE001 - dimension/config drift falls back
        logger.warning("vector search failed: %s", exc)
        return []
    return rows


def run_reindex_job(job: dict, ctx) -> None:
    """Worker entry point for the asynchronous index rebuild."""
    project = str((job.get("params") or {}).get("project") or "")
    ctx.update(progress=10, current="indexing")
    result = reindex_all(project)
    ctx.log(
        f"reindexed documents={result['documents']} memories={result['memories']} "
        f"chunks={result['chunks']} vector={result['ready']}"
    )
    ctx.update(progress=100, current="")
    ctx.finish("completed")


def reindex_all(project: str = "") -> dict:
    """Rebuild embeddings for existing notes and memories (current model)."""
    if not ready():
        return {"documents": 0, "memories": 0, "chunks": 0, "ready": False}
    db.execute(
        "DELETE FROM agent_embeddings e WHERE kind='document' "
        "AND NOT EXISTS (SELECT 1 FROM agent_documents d WHERE d.id=e.source_id)"
    )
    db.execute(
        "DELETE FROM agent_embeddings e WHERE kind='memory' "
        "AND NOT EXISTS (SELECT 1 FROM agent_memories m WHERE m.id=e.source_id)"
    )
    documents = db.query(
        "SELECT id, project, scope, title, content FROM agent_documents "
        "WHERE (%s = '' OR project = %s)",
        (project, project),
    )
    memories = db.query(
        "SELECT id, project, scope, content FROM agent_memories "
        "WHERE (%s = '' OR project = %s)",
        (project, project),
    )
    chunk_count = 0
    for row in documents:
        chunk_count += index(
            "document",
            int(row["id"]),
            str(row["project"]),
            str(row["scope"]),
            str(row["title"]),
            str(row["content"]),
        )
    for row in memories:
        chunk_count += index(
            "memory",
            int(row["id"]),
            str(row["project"]),
            str(row["scope"]),
            "memory",
            str(row["content"]),
        )
    return {
        "documents": len(documents),
        "memories": len(memories),
        "chunks": chunk_count,
        "ready": True,
    }


__all__ = [
    "chunks",
    "config",
    "embed",
    "embed_many",
    "index",
    "ready",
    "reindex_all",
    "remove",
    "remove_scope",
    "run_reindex_job",
    "search",
    "status",
]
