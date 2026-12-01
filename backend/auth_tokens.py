"""API token authentication — lightweight per-project caller identity.

Each in-house project that wants to register factors or push IC summaries
holds an API token. Tokens are stored as SHA-256 hashes; the cleartext is
returned exactly once at creation time and never persisted.

Auth is gated behind REQUIRE_API_TOKEN (default off for local dev):
- off: middleware is a no-op, every request is anonymous (current_user()
  falls back to ALPHAFORGE_USER / $USER)
- on: missing/invalid token returns 401; insufficient scope returns 403

A single ALPHAFORGE_API_TOKEN env var bypasses the DB and grants all scopes —
convenient for one-shot dev or CI; not intended for production where multiple
projects need distinct identities.

Scopes:
- read: list, detail, change-log, health
- register: single register, batch register
- ingest: IC summary push
- data: trigger data syncs and backfills (Data module)
- trade: create accounts and place orders (Trading module)
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger(__name__)

SCOPE_READ = "read"
SCOPE_REGISTER = "register"
SCOPE_INGEST = "ingest"
SCOPE_DATA = "data"
SCOPE_TRADE = "trade"
SCOPE_FACTOR_WRITE = "factor:write"
SCOPE_STRATEGY_WRITE = "strategy:write"
SCOPE_BACKTEST_RUN = "backtest:run"
SCOPE_INDICATOR_WRITE = "indicator:write"
SCOPE_AGENT_ADMIN = "agent:admin"

# EventSource cannot send an Authorization header, so these two paths (and only
# these) also accept ?token= / ?access_token=.
STREAM_PATHS = ("/api/events/stream", "/api/markets/quotes/stream")
ALL_SCOPES = (
    SCOPE_READ,
    SCOPE_REGISTER,
    SCOPE_INGEST,
    SCOPE_DATA,
    SCOPE_TRADE,
    SCOPE_FACTOR_WRITE,
    SCOPE_STRATEGY_WRITE,
    SCOPE_BACKTEST_RUN,
    SCOPE_INDICATOR_WRITE,
    SCOPE_AGENT_ADMIN,
)
# Older tokens carry the coarse ``register`` scope. New module scopes fall
# back to it so rotating token definitions is not a flag day.
LEGACY_SCOPE_FALLBACK = {
    SCOPE_FACTOR_WRITE: SCOPE_REGISTER,
    SCOPE_STRATEGY_WRITE: SCOPE_REGISTER,
    SCOPE_BACKTEST_RUN: SCOPE_REGISTER,
    SCOPE_INDICATOR_WRITE: SCOPE_REGISTER,
    SCOPE_AGENT_ADMIN: SCOPE_REGISTER,
}


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_token() -> str:
    """Generate a fresh API token. Returns the cleartext — caller must store it.

    The `af_` prefix keeps the token from starting with `-`, which a shell
    argument parser would otherwise treat as a flag.
    """
    return "af_" + secrets.token_urlsafe(32)


def is_required() -> bool:
    """Whether the middleware actively rejects anonymous requests.

    Any configured token path (``REQUIRE_API_TOKEN`` or a non-empty
    ``ALPHAFORGE_API_TOKEN``) fails closed; leaving a token in the environment
    must never silently disable authentication.
    """
    flag = os.environ.get("REQUIRE_API_TOKEN", "false").lower() in ("true", "1", "yes")
    return flag or bool(dev_token_from_env())


def is_enabled() -> bool:
    """Whether any auth path is active (REQUIRE_API_TOKEN on OR ALPHAFORGE_API_TOKEN set)."""
    return is_required() or bool(dev_token_from_env())


def dev_token_from_env() -> tuple[str, list[str]] | None:
    """Resolve the single-token env var (or a mounted secret file), if set."""
    token = os.environ.get("ALPHAFORGE_API_TOKEN", "").strip()
    if not token:
        path = os.environ.get("ALPHAFORGE_API_TOKEN_FILE", "").strip()
        if path:
            try:
                token = Path(path).read_text(encoding="utf-8").strip()
            except OSError:
                token = ""
    if not token:
        return None
    return token, list(ALL_SCOPES)


# ── Token store ────────────────────────────────────────────────────────────


class TokenStore:
    """DB-backed API token store with throttled last_used_at updates."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_seen: dict[str, float] = {}  # token_hash -> ts last written

    def create(
        self,
        project_name: str,
        scopes: list[str],
        token_cleartext: str | None = None,
        *,
        expires_at: datetime | None = None,
    ) -> dict:
        """Insert a token. Returns the row including the cleartext (only chance to see it)."""
        from backend.core.db import execute

        cleartext = token_cleartext or generate_token()
        token_hash = hash_token(cleartext)
        now = datetime.now(UTC)
        execute(
            "INSERT INTO api_tokens "
            "(token_hash, project_name, scopes, enabled, created_at, expires_at) "
            "VALUES (%s, %s, %s, TRUE, %s, %s)",
            (token_hash, project_name, scopes, now, expires_at),
        )
        return {
            "token": cleartext,
            "token_hash": token_hash,
            "project_name": project_name,
            "scopes": scopes,
            "created_at": now.isoformat(),
            "expires_at": expires_at.isoformat() if expires_at else None,
        }

    def lookup(self, token_cleartext: str) -> dict | None:
        """Return the token row if the cleartext matches an enabled, unexpired token."""
        from backend.core.db import execute_one

        token_hash = hash_token(token_cleartext)
        row = execute_one(
            "SELECT token_hash, project_name, scopes, enabled, expires_at FROM api_tokens "
            "WHERE token_hash = %s AND enabled = TRUE",
            (token_hash,),
        )
        if not row:
            return None
        expires_at = row.get("expires_at")
        if expires_at is not None and expires_at <= datetime.now(UTC):
            return None
        if isinstance(row.get("scopes"), str):
            try:
                row["scopes"] = json.loads(row["scopes"])
            except (ValueError, TypeError):
                row["scopes"] = []
        return row

    def touch(self, token_hash: str) -> None:
        """Update last_used_at, throttled to once every 60s per token to avoid write amplification."""
        now = time.time()
        with self._lock:
            last = self._last_seen.get(token_hash, 0.0)
            if now - last < 60.0:
                return
            self._last_seen[token_hash] = now

        from backend.core.db import execute

        try:
            execute(
                "UPDATE api_tokens SET last_used_at = %s WHERE token_hash = %s",
                (datetime.now(UTC), token_hash),
            )
        except Exception as e:
            logger.debug("token touch skipped: %s", e)

    def revoke(self, token_cleartext: str) -> bool:
        """Disable a token. Returns True if it existed and was enabled."""
        from backend.core.db import execute

        changed = execute(
            "UPDATE api_tokens SET enabled = FALSE WHERE token_hash = %s",
            (hash_token(token_cleartext),),
        )
        return changed > 0


_store: TokenStore | None = None


def _get_store() -> TokenStore:
    global _store
    if _store is None:
        _store = TokenStore()
    return _store


# ── Resolution ─────────────────────────────────────────────────────────────


class TokenIdentity:
    """Result of token resolution. project_name == "" means anonymous."""

    def __init__(self, project_name: str, scopes: list[str], source: str):
        self.project_name = project_name
        self.scopes = scopes
        self.source = source  # "env" | "db" | "anonymous"

    def has_scope(self, scope: str) -> bool:
        if scope in self.scopes:
            return True
        legacy = LEGACY_SCOPE_FALLBACK.get(scope)
        return bool(legacy and legacy in self.scopes)


def resolve_token(authorization: str | None) -> TokenIdentity:
    """Resolve the bearer token from the Authorization header.

    Order:
    1. ALPHAFORGE_API_TOKEN env var (grants all scopes)
    2. DB lookup
    3. Anonymous fallback (only valid when REQUIRE_API_TOKEN=false)
    """
    if not authorization:
        return TokenIdentity("", [], "anonymous")

    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return TokenIdentity("", [], "anonymous")
    token = token.strip()

    dev = dev_token_from_env()
    if dev and secrets.compare_digest(token, dev[0]):
        return TokenIdentity("env-token", dev[1], "env")

    row = _get_store().lookup(token)
    if row:
        return TokenIdentity(row["project_name"], list(row.get("scopes") or []), "db")

    return TokenIdentity("", [], "anonymous")


def request_identity(request: Request) -> TokenIdentity:
    """Pull the identity stashed by TokenAuthMiddleware, or resolve on the fly."""
    cached = getattr(request.state, "auth_identity", None)
    if isinstance(cached, TokenIdentity):
        return cached
    ident = resolve_token(request.headers.get("authorization"))
    request.state.auth_identity = ident
    return ident


def current_project(request: Request) -> str:
    """The project_name of the caller, or empty string for anonymous."""
    return request_identity(request).project_name


def require_scope(scope: str):
    """FastAPI dependency: 401 if no token, 403 if token lacks the scope.

    When REQUIRE_API_TOKEN is false, the scope check is permissive: anonymous
    callers pass through. Setting REQUIRE_API_TOKEN=true flips the same
    endpoints to fail closed: missing token -> 401, insufficient scope -> 403.

    Use as: `def endpoint(..., _user = Depends(require_scope(SCOPE_REGISTER))):`
    """

    async def _dep(request: Request) -> TokenIdentity:
        if not is_required():
            # Auth off — every scope passes. Useful for local dev where the
            # operator is the only caller and SHOULD be able to register
            # factors without minting a token first.
            return request_identity(request)

        ident = request_identity(request)
        if ident.source == "anonymous":
            raise HTTPException(
                status_code=401,
                detail="Missing or invalid API token. Set Authorization: Bearer <token>.",
            )
        if not ident.has_scope(scope):
            raise HTTPException(
                status_code=403,
                detail=f"Token for project '{ident.project_name}' lacks scope '{scope}'",
            )
        if ident.source == "db":
            _get_store().touch(hash_token(request.headers.get("authorization", "").split(" ", 1)[-1]))
        return ident

    return _dep


# ── Middleware ─────────────────────────────────────────────────────────────


class TokenAuthMiddleware(BaseHTTPMiddleware):
    """Validate Authorization: Bearer <token> on every request.

    When REQUIRE_API_TOKEN=false, the middleware is permissive — it still
    resolves the token (so scope checks downstream see a real identity) but
    doesn't reject anonymous traffic. When REQUIRE_API_TOKEN=true, missing
    or invalid tokens get 401 on /api/* paths; non-API paths (the SPA
    fallback) are unaffected.

    Auth failures (401) and scope failures (403) emit a structured audit
    log entry so operators can search for abuse patterns.
    """

    async def dispatch(self, request: Request, call_next):
        # Skip non-API paths entirely (static assets, SPA fallback).
        if not request.url.path.startswith("/api/"):
            return await call_next(request)

        authorization = request.headers.get("authorization")
        if not authorization and request.url.path in STREAM_PATHS:
            # EventSource cannot set headers; only the streaming endpoints
            # accept the token in the query so it cannot leak into the access
            # log of an ordinary request.
            query_token = (
                request.query_params.get("token")
                or request.query_params.get("access_token")
                or ""
            ).strip()
            if query_token:
                authorization = f"Bearer {query_token}"
        ident = resolve_token(authorization)
        request.state.auth_identity = ident

        if ident.source == "anonymous" and is_required():
            logger.warning(
                "auth.deny path=%s method=%s reason=missing_token remote=%s",
                request.url.path, request.method,
                request.client.host if request.client else "unknown",
            )
            return _unauthorized_response()

        response = await call_next(request)

        # Surface 403 from scope-protected endpoints for audit.
        if response.status_code == 403 and ident.project_name:
            logger.warning(
                "auth.deny path=%s method=%s reason=insufficient_scope project=%s",
                request.url.path, request.method, ident.project_name,
            )

        return response


def _unauthorized_response():
    from starlette.responses import JSONResponse

    return JSONResponse(
        status_code=401,
        content={"detail": "Missing or invalid API token. Set Authorization: Bearer <token>."},
    )
