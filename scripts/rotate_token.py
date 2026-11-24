"""Rotate an API token atomically.

    PYTHONPATH=. python scripts/rotate_token.py <old_token> [--days 90]

Creates a replacement with the same project and scopes, then revokes the old
token. The new cleartext is printed once.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta


def main(argv: list[str]) -> int:
    from backend.auth_tokens import _get_store
    from backend.core.db import close, init_pool, init_schema

    p = argparse.ArgumentParser(description="Rotate an AlphaForge API token")
    p.add_argument("token", help="The current cleartext token")
    p.add_argument("--days", type=int, default=90, help="Days until the new token expires (0 = never)")
    args = p.parse_args(argv)

    try:
        init_pool()
        if not init_schema():
            print("error: PostgreSQL unavailable; check DATABASE_URL", file=sys.stderr)
            return 1

        store = _get_store()
        old = store.lookup(args.token)
        if old is None:
            print("token not found, expired or already revoked", file=sys.stderr)
            return 1
        expires_at = datetime.now(UTC) + timedelta(days=args.days) if args.days > 0 else None
        created = store.create(
            old["project_name"], list(old["scopes"]), expires_at=expires_at
        )
        store.revoke(args.token)
        print(
            json.dumps(
                {
                    "project_name": created["project_name"],
                    "scopes": created["scopes"],
                    "token": created["token"],
                    "expires_at": created["expires_at"],
                },
                indent=2,
            )
        )
        print("\n*** Old token revoked. Store the new token now. ***")
        return 0
    finally:
        close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
