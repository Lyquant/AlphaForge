"""Core — shared infrastructure.

Modules:
- db.py: PostgreSQL pool, transactions and query helpers
"""
from backend.core.db import (
    DBError,
    close,
    ensure_available,
    execute,
    execute_one,
    execute_values,
    init_pool,
    init_schema,
    is_available,
    query,
    transaction,
)

__all__ = [
    "DBError",
    "is_available",
    "ensure_available",
    "init_pool",
    "init_schema",
    "close",
    "query",
    "execute",
    "execute_one",
    "execute_values",
    "transaction",
]
