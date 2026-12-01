"""Tests for backend.auth_tokens — token store, resolution, scope checks, middleware.

Covers:
- hash_token is deterministic and SHA-256-shaped
- TokenStore.create / lookup / revoke
- resolve_token() order: env var wins over DB wins over anonymous
- require_scope() behaves correctly under both REQUIRE_API_TOKEN=true and =false
- TokenAuthMiddleware rejects anonymous traffic when REQUIRE_API_TOKEN=true
"""

from __future__ import annotations

import hashlib
import time

import pytest

# ── Pure helpers ──


class TestHashToken:
    def test_deterministic(self):
        from backend.auth_tokens import hash_token
        assert hash_token("abc") == hash_token("abc")

    def test_sha256_shape(self):
        from backend.auth_tokens import hash_token
        h = hash_token("xyz")
        assert len(h) == 64
        assert h == hashlib.sha256(b"xyz").hexdigest()

    def test_different_inputs_differ(self):
        from backend.auth_tokens import hash_token
        assert hash_token("a") != hash_token("b")


class TestGenerateToken:
    def test_length_and_uniqueness(self):
        from backend.auth_tokens import generate_token
        tokens = {generate_token() for _ in range(50)}
        assert len(tokens) == 50, "expected no collisions across 50 generated tokens"
        assert all(len(t) >= 32 for t in tokens), "tokens must be at least 32 chars"


# ── Resolution logic (no DB needed) ──


class TestResolveToken:
    def test_no_header_returns_anonymous(self, monkeypatch):
        monkeypatch.delenv("ALPHAFORGE_API_TOKEN", raising=False)
        from backend.auth_tokens import resolve_token
        ident = resolve_token(None)
        assert ident.source == "anonymous"
        assert ident.project_name == ""

    def test_env_token_wins(self, monkeypatch):
        monkeypatch.setenv("ALPHAFORGE_API_TOKEN", "devsecret")
        from backend.auth_tokens import ALL_SCOPES, resolve_token
        ident = resolve_token("Bearer devsecret")
        assert ident.source == "env"
        assert ident.project_name == "env-token"
        assert set(ident.scopes) == set(ALL_SCOPES)

    def test_non_bearer_scheme_is_anonymous(self, monkeypatch):
        monkeypatch.setenv("ALPHAFORGE_API_TOKEN", "devsecret")
        from backend.auth_tokens import resolve_token
        ident = resolve_token("Basic dXNlcjpwYXNz")
        assert ident.source == "anonymous"

    def test_wrong_token_anonymous(self, monkeypatch):
        monkeypatch.setenv("ALPHAFORGE_API_TOKEN", "right")
        from backend.auth_tokens import resolve_token
        ident = resolve_token("Bearer wrong")
        assert ident.source == "anonymous"


# ── End-to-end: middleware + scope checks via TestClient ──


@pytest.fixture
def clean_env(monkeypatch):
    monkeypatch.delenv("REQUIRE_API_TOKEN", raising=False)
    monkeypatch.delenv("ALPHAFORGE_API_TOKEN", raising=False)


@pytest.fixture
def require_token(monkeypatch, clean_env):
    monkeypatch.setenv("REQUIRE_API_TOKEN", "true")


@pytest.fixture
def client_auth_off(clean_env):
    from fastapi.testclient import TestClient

    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


@pytest.fixture
def client_auth_on(require_token):
    from fastapi.testclient import TestClient

    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


class TestMiddlewareBehavior:
    def test_anonymous_with_auth_off_passes_middleware(self, client_auth_off):
        r = client_auth_off.get("/api/factor/")
        assert r.status_code == 200

    def test_anonymous_with_auth_on_returns_401(self, client_auth_on):
        r = client_auth_on.get("/api/factor/")
        assert r.status_code == 401
        assert "token" in r.json()["detail"].lower()

    def test_non_api_path_unaffected_by_auth(self, client_auth_on):
        r = client_auth_on.get("/health")
        assert r.status_code == 200

    def test_env_token_passes_under_auth_on(self, client_auth_on, monkeypatch):
        monkeypatch.setenv("ALPHAFORGE_API_TOKEN", "set-for-this-test")
        r = client_auth_on.get(
            "/api/factor/",
            headers={"Authorization": "Bearer set-for-this-test"},
        )
        # The fixture's env var wins here because `client_auth_on` re-imports
        # the app with `REQUIRE_API_TOKEN=true`; ALPHAFORGE_API_TOKEN=... is
        # set AFTER by monkeypatch, so the middleware decides "auth required"
        # but env-token resolution still wins for the bearer.
        assert r.status_code == 200


class TestScopeBehavior:
    def test_scope_check_permissive_when_auth_off(self, client_auth_off):
        r = client_auth_off.post("/api/factor/batch", json={
            "batch_id": f"auth-test-{int(time.time())}",
            "factors": [{"factor_name": "scope_off_a", "expression": "$close"}],
        })
        assert r.status_code == 200

    def test_scope_check_strict_when_auth_on_no_token(self, client_auth_on):
        r = client_auth_on.post("/api/factor/batch", json={
            "batch_id": "auth-test-strict",
            "factors": [{"factor_name": "scope_strict_a", "expression": "$close"}],
        })
        assert r.status_code == 401

    def test_scope_check_strict_when_auth_on_db_token_no_scope(self, client_auth_on):
        from backend.auth_tokens import _get_store

        store = _get_store()
        created = store.create("token_test_ro_bot", ["read"])
        token = created["token"]

        r = client_auth_on.post(
            "/api/factor/batch",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "batch_id": "auth-test-robot",
                "factors": [{"factor_name": "scope_ro_a", "expression": "$close"}],
            },
        )
        assert r.status_code == 403
        assert "factor:write" in r.json()["detail"]
        assert "token_test_ro_bot" in r.json()["detail"]

    def test_read_only_token_cannot_mutate_a_factor(self, client_auth_on):
        from backend.auth_tokens import _get_store
        from backend.core.db import execute

        execute(
            "INSERT INTO factor_registry (factor_id, factor_name, expression) "
            "VALUES ('FAC-RO', 'scope_ro_target', '$close')"
        )
        token = _get_store().create("token_test_ro_write", ["read"])["token"]
        headers = {"Authorization": f"Bearer {token}"}

        assert client_auth_on.delete(
            "/api/factor/scope_ro_target", headers=headers
        ).status_code == 403
        assert client_auth_on.patch(
            "/api/factor/tier/scope_ro_target",
            params={"tier": "candidate"},
            headers=headers,
        ).status_code == 403
        assert client_auth_on.post(
            "/api/factor/favorites/scope_ro_target", headers=headers
        ).status_code == 403


# ── TokenStore lifecycle (real SQLite) ──


@pytest.fixture
def fresh_token_store():
    from backend.auth_tokens import _get_store
    from backend.core.db import execute

    execute("DELETE FROM api_tokens WHERE project_name LIKE %s", ("token_test_%",))
    yield _get_store()
    execute("DELETE FROM api_tokens WHERE project_name LIKE %s", ("token_test_%",))


class TestTokenStore:
    def test_create_then_lookup(self, fresh_token_store):
        created = fresh_token_store.create("token_test_proj", ["read", "register"])
        assert created["token"]
        assert len(created["token"]) >= 32
        row = fresh_token_store.lookup(created["token"])
        assert row is not None
        assert row["project_name"] == "token_test_proj"
        assert set(row["scopes"]) == {"read", "register"}

    def test_lookup_unknown_token(self, fresh_token_store):
        assert fresh_token_store.lookup("not-a-real-token") is None

    def test_revoke_disables_token(self, fresh_token_store):
        created = fresh_token_store.create("token_test_revoke", ["read"])
        assert fresh_token_store.lookup(created["token"]) is not None

        fresh_token_store.revoke(created["token"])
        assert fresh_token_store.lookup(created["token"]) is None

    def test_touch_updates_last_used(self, fresh_token_store):
        from backend.core.db import execute_one

        created = fresh_token_store.create("token_test_touch", ["read"])
        # First touch may be throttled; bypass it for the assertion.
        fresh_token_store._last_seen.pop(created["token_hash"], None)
        fresh_token_store.touch(created["token_hash"])

        row = execute_one(
            "SELECT last_used_at FROM api_tokens WHERE token_hash = %s",
            (created["token_hash"],),
        )
        assert row is not None
        assert row["last_used_at"] is not None, "expected last_used_at to be written"
