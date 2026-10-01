"""Core — shared infrastructure.

Modules:
- db.py: SQLite layer (keeps a psycopg2-compatible API so callers' SQL is unchanged)
"""
from backend.core.db import (
    close,
    ensure_available,
    execute,
    execute_one,
    get_conn,
    init_schema,
    is_available,
    query,
)

__all__ = [
    "is_available",
    "get_conn",
    "ensure_available",
    "init_schema",
    "close",
    "query",
    "execute",
    "execute_one",
]
