"""Run the retention policies once.

    DATABASE_URL=... PYTHONPATH=. python scripts/purge.py

The API starts the same job daily; this script is for an operator or a systemd
timer when the process is not running.
"""

from __future__ import annotations

import json
import sys


def main() -> int:
    from backend.core.db import close, init_pool
    from backend.core.retention import purge

    init_pool()
    try:
        removed = purge()
        print(json.dumps(removed, indent=2))
        return 0
    finally:
        close()


if __name__ == "__main__":
    sys.exit(main())
