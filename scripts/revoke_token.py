"""Revoke an API token. Looks up by cleartext.

    PYTHONPATH=. python scripts/revoke_token.py <token>
"""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str]) -> int:
    from backend.auth_tokens import _get_store
    from backend.core.db import close, init_pool, init_schema

    p = argparse.ArgumentParser(description="Revoke an AlphaForge API token")
    p.add_argument("token", help="The cleartext token to revoke")
    args = p.parse_args(argv)

    try:
        init_pool()
        if not init_schema():
            print("error: PostgreSQL unavailable; check DATABASE_URL", file=sys.stderr)
            return 1

        store = _get_store()
        row = store.lookup(args.token)
        if row is None:
            print("token not found or already revoked", file=sys.stderr)
            return 1

        store.revoke(args.token)
        print(f"revoked token for project '{row['project_name']}'")
        return 0
    finally:
        close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
