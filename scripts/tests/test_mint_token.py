"""Tests for scripts/mint_token.py and scripts/revoke_token.py.

Run via subprocess because the scripts are designed to be invoked from the
shell with `python scripts/mint_token.py ...`. They share the project's
SQLite, so we clean up tokens before and after to avoid leaking rows.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]
PYTHON = "/Users/lx/quant/Qlib/.venv/bin/python"


def _run_script(name: str, args: list[str]) -> subprocess.CompletedProcess:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PYTHONPATH": ".",
    }
    return subprocess.run(
        [PYTHON, f"scripts/{name}", *args],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        env=env,
        timeout=30,
    )


def _cleanup_tokens(prefix: str) -> None:
    import sqlite3
    db = REPO_ROOT / "data" / "alphaforge.db"
    if not db.exists():
        return
    conn = sqlite3.connect(str(db))
    cur = conn.cursor()
    cur.execute(
        "DELETE FROM api_tokens WHERE project_name LIKE ?",
        (f"{prefix}%",),
    )
    conn.commit()
    conn.close()


@pytest.fixture(autouse=True)
def cleanup():
    _cleanup_tokens("mint_test_")
    yield
    _cleanup_tokens("mint_test_")


class TestMintToken:
    def test_creates_token_with_default_scopes(self):
        r = _run_script("mint_token.py", ["mint_test_default"])
        assert r.returncode == 0, r.stderr
        payload = json.loads(r.stdout)
        assert payload["project_name"] == "mint_test_default"
        assert set(payload["scopes"]) == {"read", "register", "ingest"}
        assert len(payload["token"]) >= 32
        assert "created_at" in payload

    def test_creates_token_with_custom_scopes(self):
        r = _run_script("mint_token.py", ["mint_test_ro", "--scopes", "read"])
        assert r.returncode == 0, r.stderr
        payload = json.loads(r.stdout)
        assert payload["scopes"] == ["read"]

    def test_rejects_invalid_scope(self):
        r = _run_script("mint_token.py", ["mint_test_bad", "--scopes", "read,hacker"])
        assert r.returncode != 0
        assert "invalid scope" in r.stderr.lower()

    def test_warns_token_cannot_be_recovered(self):
        r = _run_script("mint_token.py", ["mint_test_warn"])
        assert "cannot be recovered" in r.stderr.lower()


class TestRevokeToken:
    def test_revokes_existing_token(self):
        # Mint first
        r = _run_script("mint_token.py", ["mint_test_revoke_me"])
        token = json.loads(r.stdout)["token"]

        # Revoke
        r2 = _run_script("revoke_token.py", [token])
        assert r2.returncode == 0, r2.stderr
        assert "revoked" in r2.stdout.lower()

        # Verify lookup fails
        from backend.auth_tokens import _get_store
        from backend.core.db import init_schema

        init_schema()
        assert _get_store().lookup(token) is None

    def test_revoke_unknown_token_fails(self):
        r = _run_script("revoke_token.py", ["not-a-real-token"])
        assert r.returncode != 0
        assert "not found" in r.stderr.lower() or "revoked" in r.stderr.lower()
