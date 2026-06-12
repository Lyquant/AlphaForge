"""AlphaForge Auth — API routes for authentication."""

import time
from collections import defaultdict
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import JSONResponse
import logging

from backend.auth import (
    authenticate,
    create_token,
    verify_token,
    create_user,
    list_users,
    delete_user,
    update_password,
    ROLE_ADMIN,
    ROLE_VIEWER,
    count_users,
)

logger = logging.getLogger(__name__)

# Simple in-memory rate limiter: 10 attempts per IP per 60s window
_rate_limit = defaultdict(list)  # ip -> [timestamps]
_RATE_LIMIT_MAX = 10
_RATE_LIMIT_WINDOW = 60  # seconds
_RATE_LIMIT_MAX_IPS = 5_000  # Cap memory usage


def _check_rate_limit(ip: str) -> None:
    now = time.time()
    cutoff = now - _RATE_LIMIT_WINDOW
    _rate_limit[ip] = [t for t in _rate_limit[ip] if t > cutoff]
    if len(_rate_limit[ip]) >= _RATE_LIMIT_MAX:
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts. Please try again later.",
        )
    _rate_limit[ip].append(now)

    # Periodic cleanup to cap memory
    if len(_rate_limit) > _RATE_LIMIT_MAX_IPS:
        expired = [k for k, v in _rate_limit.items() if not v or max(v) < cutoff]
        for k in expired:
            del _rate_limit[k]


def _get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"

router = APIRouter(prefix="/api/auth", tags=["authentication"])

# Endpoints that don't require auth
_PUBLIC_PATHS = {"/api/auth/login", "/api/auth/health"}


def get_current_user(request: Request) -> dict:
    """Extract current user from request cookie. Returns {username, role} or raises 401."""
    token = request.cookies.get("af_token")
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    from backend.auth import verify_token, get_user

    username = verify_token(token)
    if not username:
        raise HTTPException(status_code=401, detail="Token expired or invalid")
    user = get_user(username)
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return {"username": user.username, "role": user.role}


def require_admin(request: Request):
    """Require admin role. Raises 403 if not admin."""
    user = get_current_user(request)
    if user["role"] != ROLE_ADMIN:
        raise HTTPException(
            status_code=403, detail="Admin access required"
        )
    return user


@router.post("/login")
async def login(request: Request):
    """Authenticate and return a token cookie."""
    _check_rate_limit(_get_client_ip(request))

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    username = body.get("username", "").strip()
    password = body.get("password", "")
    remember = body.get("remember", False)

    if not username or not password:
        raise HTTPException(status_code=400, detail="Username and password required")

    user = authenticate(username, password)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid username or password")

    token = create_token(username, remember=remember)
    response = JSONResponse(
        content={
            "ok": True,
            "username": user.username,
            "role": user.role,
        }
    )
    max_age = 7 * 24 * 3600 if remember else 24 * 3600
    response.set_cookie(
        key="af_token",
        value=token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        path="/",
    )
    logger.info(f"User '{username}' logged in")
    return response


@router.post("/logout")
async def logout():
    """Invalidate the session cookie."""
    response = JSONResponse(content={"ok": True})
    response.delete_cookie(key="af_token", path="/", samesite="lax")
    return response


@router.get("/me")
async def current_user(request: Request):
    """Get current authenticated user info."""
    user = get_current_user(request)
    return user


@router.get("/health")
async def auth_health():
    """Auth module health check."""
    from backend.auth import count_users
    return {
        "auth_enabled": True,
        "user_count": count_users(),
    }


# --- Admin-only user management ---


@router.get("/users")
async def api_list_users(request: Request):
    """List all users (admin only)."""
    require_admin(request)
    return {"users": list_users()}


@router.post("/users")
async def api_create_user(request: Request):
    """Create a new user (admin only)."""
    require_admin(request)
    body = await request.json()
    username = body.get("username", "").strip()
    password = body.get("password", "")
    role = body.get("role", ROLE_VIEWER)

    if not username or not password:
        raise HTTPException(status_code=400, detail="Username and password required")
    if role not in (ROLE_ADMIN, ROLE_VIEWER):
        raise HTTPException(status_code=400, detail=f"Invalid role: {role}")

    try:
        user = create_user(username, password, role=role)
        logger.info(f"User '{user.username}' created with role '{role}'")
        return {"ok": True, "user": user.to_dict()}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/users/{username}")
async def api_delete_user(username: str, request: Request):
    """Delete a user (admin only)."""
    require_admin(request)
    current = get_current_user(request)
    if username == current["username"]:
        raise HTTPException(status_code=400, detail="Cannot delete yourself")
    delete_user(username)
    logger.info(f"User '{username}' deleted by '{current['username']}'")
    return {"ok": True}


@router.post("/users/{username}/password")
async def api_update_user_password(username: str, request: Request):
    """Update a user's password (admin only, or own account)."""
    current = get_current_user(request)
    if current["role"] != ROLE_ADMIN and current["username"] != username:
        raise HTTPException(status_code=403, detail="Forbidden")
    body = await request.json()
    new_password = body.get("password", "")
    if not new_password:
        raise HTTPException(status_code=400, detail="Password required")
    update_password(username, new_password)
    logger.info(f"Password updated for user '{username}' by '{current['username']}'")
    return {"ok": True}
