"""AlphaForge Auth — API routes for authentication."""

import hmac
import os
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
    get_user,
    ROLE_ADMIN,
    ROLE_VIEWER,
    count_users,
    AVAILABLE_MODULES,
    get_role_permissions,
    set_role_permission,
    list_role_permissions,
    invalidate_role_cache,
    list_users_with_permissions,
    get_token_permissions,
    create_role,
    delete_role,
    list_roles,
)

logger = logging.getLogger(__name__)

# Simple in-memory rate limiter — reads from settings at module load
_rate_limit = defaultdict(list)  # ip -> [timestamps]


def _get_auth_setting(key: str, default=None):
    """Read an auth setting from DB, falling back to code default."""
    try:
        from backend.system.settings import get_auth_settings
        auth = get_auth_settings()
        parts = key.split(".")
        cur = auth
        for p in parts:
            if isinstance(cur, dict) and p in cur:
                cur = cur[p]
            else:
                return default
        return cur
    except Exception:
        return default


_RATE_LIMIT_MAX = int(_get_auth_setting("rate_limit_max", 10))
_RATE_LIMIT_WINDOW = int(_get_auth_setting("rate_limit_window_seconds", 60))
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


@router.post("/worker-login")
async def worker_login(request: Request):
    """Authenticate a training worker with WORKER_SECRET and return a JWT token.

    The token is valid for 24 hours and identifies the worker by node_id.
    """
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    secret = body.get("secret", "").strip()
    node_name = body.get("node_name", "").strip()
    node_id = body.get("node_id", "").strip()

    if not secret:
        raise HTTPException(status_code=400, detail="Secret required")

    expected = os.environ.get("WORKER_SECRET")
    if not expected or not secret or not hmac.compare_digest(secret, expected):
        raise HTTPException(status_code=401, detail="Invalid worker secret")

    from backend.auth import create_worker_token
    token = create_worker_token(node_id, node_name)
    logger.info(f"Worker '{node_name}' ({node_id}) authenticated")
    return {"token": token}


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
    """List all users with their role and permissions (admin only)."""
    require_admin(request)
    return {"users": list_users_with_permissions()}


@router.get("/users/simple")
async def api_list_users_simple(request: Request):
    """List all users without permissions (admin only)."""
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


# --- Role Permission Management ---

@router.get("/modules")
async def api_list_modules():
    """List available permission modules (public)."""
    return {"modules": AVAILABLE_MODULES}


@router.get("/permissions")
async def api_list_role_permissions(request: Request):
    """List all roles and their permissions (admin only)."""
    require_admin(request)
    return {"roles": list_role_permissions()}


@router.get("/permissions/me")
async def api_get_my_permissions(request: Request):
    """Get current user's permissions (from role)."""
    current = get_current_user(request)
    token = request.cookies.get("af_token")
    return {
        "username": current["username"],
        "role": current["role"],
        "permissions": get_token_permissions(token) or get_role_permissions(current["role"]),
    }


@router.get("/permissions/{role}")
async def api_get_role_permissions(role: str, request: Request):
    """Get a role's permissions (admin only)."""
    require_admin(request)
    return {"role": role, "permissions": get_role_permissions(role)}


@router.put("/permissions/{role}/{module}")
async def api_set_role_permission(role: str, module: str, request: Request):
    """Set a role's permission for a module (admin only)."""
    require_admin(request)
    body = await request.json()
    can_access = body.get("can_access", True)
    try:
        set_role_permission(role, module, can_access)
        invalidate_role_cache(role)
        logger.info(
            f"Role permission set: {role}/{module} access={can_access} "
            f"by '{get_current_user(request)['username']}'"
        )
        return {"ok": True}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/roles")
async def api_list_roles(request: Request):
    """List all roles (admin only)."""
    require_admin(request)
    return {"roles": list_roles()}


@router.post("/roles")
async def api_create_role(request: Request):
    """Create a new role (admin only)."""
    require_admin(request)
    body = await request.json()
    role = body.get("role", "").strip().lower().replace(" ", "_")
    description = body.get("description", "")
    if not role:
        raise HTTPException(status_code=400, detail="Role name required")
    try:
        create_role(role, description)
        logger.info(f"Role '{role}' created by '{get_current_user(request)['username']}'")
        return {"ok": True, "role": role}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/roles/{role}")
async def api_delete_role(role: str, request: Request):
    """Delete a role (admin only)."""
    require_admin(request)
    try:
        delete_role(role)
        logger.info(f"Role '{role}' deleted by '{get_current_user(request)['username']}'")
        return {"ok": True}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
