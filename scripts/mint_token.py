"""Mint a new API token for cross-project ingest.

Usage:
    PYTHONPATH=. python scripts/mint_token.py <project_name> [--scopes read,register,ingest]

The cleartext token is printed exactly once. Store it in your secret manager
immediately; it cannot be recovered later (only the SHA-256 hash is persisted).

Run inside the AlphaForge environment so it can talk to the same SQLite the
app uses:

    # local
    PYTHONPATH=. python scripts/mint_token.py research-bot

    # cloud (inside the running container, with the data volume mounted)
    docker exec alphaforge-cloud python scripts/mint_token.py research-bot

To revoke a token, see scripts/revoke_token.py.
"""

from __future__ import annotations

import argparse
import json
import sys


def main(argv: list[str]) -> int:
    from backend.auth_tokens import ALL_SCOPES, _get_store
    from backend.core.db import init_schema

    p = argparse.ArgumentParser(description="Mint an AlphaForge API token")
    p.add_argument("project_name", help="Caller identity stored with the token")
    p.add_argument(
        "--scopes",
        default=",".join(ALL_SCOPES),
        help=f"Comma-separated scopes (default: {','.join(ALL_SCOPES)})",
    )
    p.add_argument("--token", default=None, help="Custom token (default: random)")
    args = p.parse_args(argv)

    scopes = [s.strip() for s in args.scopes.split(",") if s.strip()]
    invalid = [s for s in scopes if s not in ALL_SCOPES]
    if invalid:
        print(f"invalid scope(s): {invalid}; valid: {list(ALL_SCOPES)}", file=sys.stderr)
        return 2

    if not init_schema():
        print("error: SQLite not available; check DATA_ROOT and DB permissions", file=sys.stderr)
        return 1

    created = _get_store().create(args.project_name, scopes, token_cleartext=args.token)

    payload = {
        "project_name": created["project_name"],
        "scopes": created["scopes"],
        "token": created["token"],
        "created_at": created["created_at"],
    }
    print(json.dumps(payload, indent=2))
    print(
        "\n*** Save this token now. It cannot be recovered. ***",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
