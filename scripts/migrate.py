"""Apply the idempotent schema and report the recorded version.

    DATABASE_URL=... PYTHONPATH=. python scripts/migrate.py

Run this as an explicit deploy step. The API also applies the schema at startup
(in dev), but production should gate on this command.
"""

from __future__ import annotations

import sys


def main() -> int:
    from backend.core.db import close, init_pool, init_schema
    from backend.core.schema_version import SCHEMA_VERSION, current_version

    init_pool()
    try:
        if not init_schema():
            print("error: schema initialization failed", file=sys.stderr)
            return 1
        version = current_version()
        print(f"schema version: {version} (expected {SCHEMA_VERSION})")
        return 0 if version == SCHEMA_VERSION else 1
    finally:
        close()


if __name__ == "__main__":
    sys.exit(main())
