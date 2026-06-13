#!/usr/bin/env python3
"""AlphaForge — Admin account setup.

Usage:
    python setup_admin.py                          # uses env vars or prompts
    python setup_admin.py --username admin --password <pwd>
    ALPHAFORGE_ADMIN_USER=admin ALPHAFORGE_ADMIN_PASSWORD=secret python setup_admin.py
"""

import sys
from pathlib import Path

# Add project root to path
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import os
from backend.auth import create_user, count_users, ROLE_ADMIN


def setup_admin(username=None, password=None):
    """Create admin account if none exists."""
    # Get credentials from env or args
    username = username or os.environ.get("ALPHAFORGE_ADMIN_USER")
    password = password or os.environ.get("ALPHAFORGE_ADMIN_PASSWORD")

    if not username and not password:
        # Interactive mode
        username = input("Admin username [admin]: ").strip() or "admin"
        password = input("Admin password: ").strip()

    if not username or not password:
        print("ERROR: username and password are required")
        sys.exit(1)

    existing = count_users()
    if existing == 0:
        # First user — auto-create admin with no prompt
        try:
            user = create_user(username, password, role=ROLE_ADMIN)
            print(f"Admin account created successfully:")
            print(f"  Username: {user.username}")
            print(f"  Role:     {user.role}")
            print(f"  Created:  {user.created_at}")
        except ValueError as e:
            print(f"ERROR: {e}")
            sys.exit(1)
        return

    # Users exist — only create if explicitly requested
    from backend.auth import get_user
    if get_user(username):
        print(f"User '{username}' already exists. Skipping.")
        return
    answer = input(f"Create '{username}' as admin? [y/N]: ").strip().lower()
    if answer != "y":
        print("Aborted.")
        return

    try:
        user = create_user(username, password, role=ROLE_ADMIN)
        print(f"Admin account created successfully:")
        print(f"  Username: {user.username}")
        print(f"  Role:     {user.role}")
        print(f"  Created:  {user.created_at}")
    except ValueError as e:
        print(f"ERROR: {e}")
        sys.exit(1)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Create admin account for AlphaForge")
    parser.add_argument("--username", default=None)
    parser.add_argument("--password", default=None)
    args = parser.parse_args()
    setup_admin(username=args.username, password=args.password)
