"""Core — shared infrastructure.

Modules:
- config.py: Unified configuration
- db.py: PostgreSQL + TimescaleDB connection manager
"""

from backend.core.config import DATA_ROOT
from backend.core.db import is_available, get_conn, ensure_available, init_schema, close, query, execute, execute_one

__all__ = [
    "DATA_ROOT",
    "is_available",
    "get_conn",
    "ensure_available",
    "init_schema",
    "close",
    "query",
    "execute",
    "execute_one",
]
