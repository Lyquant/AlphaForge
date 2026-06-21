"""AlphaForge Auth — User management and password handling.

PostgreSQL + TimescaleDB only.
"""

import json
import os
import secrets
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

import bcrypt
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from backend.core.db import execute, query

ROOT = Path(__file__).resolve().parent.parent
TOKEN_SECRET_ENV = "ALPHAFORGE_AUTH_SECRET"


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


# Token expiration (seconds) — reads from settings at module load time
TOKEN_EXPIRY = int(_get_auth_setting("token_expiry_hours", 24) * 3600)
TOKEN_EXPIRY_REMEMBER = int(_get_auth_setting("token_expiry_remember_days", 7) * 24 * 3600)

# Roles
ROLE_ADMIN = "admin"
ROLE_VIEWER = "viewer"
DEFAULT_ROLES = [ROLE_ADMIN, ROLE_VIEWER]

# Available modules for permission system
AVAILABLE_MODULES = ["factor", "data", "ml", "live", "paper", "system"]


def _ensure_permissions_table():
    """Ensure role_permissions table exists (idempotent migration)."""
    from pathlib import Path
    sql_file = Path(__file__).parent / "migrations" / "001_permissions.sql"
    if sql_file.exists():
        sql = sql_file.read_text()
        try:
            execute(sql)
        except Exception:
            pass  # Table may already exist


# Module-level singletons
_secret_key: str | None = None
_token_serializer: URLSafeTimedSerializer | None = None


def _get_secret_key() -> str:
    global _secret_key
    if _secret_key is None:
        _secret_key = os.environ.get(TOKEN_SECRET_ENV)
        if not _secret_key:
            ROOT.parent.mkdir(parents=True, exist_ok=True)
            key_file = ROOT / "data" / "metadata" / ".auth_secret"
            if key_file.exists():
                _secret_key = key_file.read_text().strip()
            else:
                key_file.parent.mkdir(parents=True, exist_ok=True)
                _secret_key = secrets.token_hex(32)
                key_file.write_text(_secret_key)
            os.environ[TOKEN_SECRET_ENV] = _secret_key
    return _secret_key


def _get_token_serializer() -> URLSafeTimedSerializer:
    global _token_serializer
    if _token_serializer is None:
        _token_serializer = URLSafeTimedSerializer(
            _get_secret_key(), salt="alphaforge-auth-token"
        )
    return _token_serializer


@dataclass
class User:
    username: str
    password_hash: str
    role: str
    created_at: str
    last_login: str = ""

    def to_dict(self) -> dict:
        return {
            "username": self.username,
            "role": self.role,
            "created_at": self.created_at,
            "last_login": self.last_login,
        }


def _hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()


def _verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode(), password_hash.encode())


# --- User data access (PostgreSQL only) ---

def _get_user_row(username: str) -> dict | None:
    """Get raw user dict including password_hash."""
    rows = query("SELECT * FROM users WHERE username = %s", (username,))
    return rows[0] if rows else None


def _update_last_login(username: str, value: str):
    execute("UPDATE users SET last_login = %s WHERE username = %s", (value, username))


# --- Public API ---


def get_user(username: str) -> User | None:
    """Look up a user by username."""
    u = _get_user_row(username)
    return User(**u) if u else None


def authenticate(username: str, password: str) -> User | None:
    """Validate credentials. Returns user on success, None on failure."""
    user = get_user(username)
    if user and _verify_password(password, user.password_hash):
        now = datetime.now().isoformat()
        try:
            execute("UPDATE users SET last_login = %s WHERE username = %s", (now, username))
        except Exception:
            pass  # Non-critical — don't fail login if this fails
        user.last_login = now
        return user
    return None


def create_user(username: str, password: str, role: str = ROLE_VIEWER) -> User:
    """Create a new user. Raises ValueError if username exists."""
    existing = query("SELECT username FROM users WHERE username = %s", (username,))
    if existing:
        raise ValueError(f"User '{username}' already exists")
    now = datetime.now().isoformat()
    password_hash = _hash_password(password)
    execute(
        "INSERT INTO users (username, password_hash, role, created_at, last_login) VALUES (%s,%s,%s,%s,%s)",
        (username, password_hash, role, now, now),
    )
    return User(username=username, password_hash=password_hash, role=role, created_at=now, last_login=now)


def delete_user(username: str):
    """Delete a user."""
    execute("DELETE FROM users WHERE username = %s", (username,))


def list_users() -> list:
    """Return all users (without password hashes)."""
    rows = query("SELECT username, role, created_at, last_login FROM users")
    return [
        {
            "username": r["username"],
            "role": r["role"],
            "created_at": str(r["created_at"]),
            "last_login": r.get("last_login", ""),
        }
        for r in rows
    ]


def update_password(username: str, new_password: str):
    """Update a user's password."""
    existing = query("SELECT username FROM users WHERE username = %s", (username,))
    if not existing:
        raise ValueError(f"User '{username}' not found")
    execute("UPDATE users SET password_hash = %s WHERE username = %s", (_hash_password(new_password), username))


def count_users() -> int:
    """Return total number of users."""
    rows = query("SELECT COUNT(*) as c FROM users")
    return rows[0]["c"] if rows else 0


# --- Role-based permission management ---

# In-memory cache for role permissions
_role_perm_cache: dict = {}  # role -> {module: access}


def get_role_permissions(role: str) -> dict:
    """Get permissions for a role. Returns {module: access}."""
    if role in _role_perm_cache:
        return _role_perm_cache[role]

    rows = query(
        "SELECT module, can_access FROM role_permissions WHERE role = %s",
        (role,),
    )
    perms = {}
    for r in rows:
        perms[r["module"]] = bool(r["can_access"])
    _role_perm_cache[role] = perms
    return perms


def has_permission(role: str, module: str) -> bool:
    """Check if a role has access to a module."""
    perms = get_role_permissions(role)
    return perms.get(module, False)


def set_role_permission(role: str, module: str, can_access: bool):
    """Set or update a role's permission for a module."""
    if module not in AVAILABLE_MODULES:
        raise ValueError(f"Invalid module '{module}'. Available: {AVAILABLE_MODULES}")
    execute(
        """INSERT INTO role_permissions (role, module, can_access)
           VALUES (%s, %s, %s)
           ON CONFLICT (role, module)
           DO UPDATE SET can_access = EXCLUDED.can_access""",
        (role, module, can_access),
    )
    _role_perm_cache.pop(role, None)


def create_role(role: str, description: str = ""):
    """Create a new role with default read-only permissions."""
    existing = query("SELECT role FROM role_permissions WHERE role = %s LIMIT 1", (role,))
    if existing:
        raise ValueError(f"Role '{role}' already exists")
    for mod in AVAILABLE_MODULES:
        execute(
            "INSERT INTO role_permissions (role, module, can_access) VALUES (%s,%s,%s)",
            (role, mod, True),
        )
    _role_perm_cache.pop(role, None)


def delete_role(role: str):
    """Delete a role. Cannot delete built-in roles."""
    if role in DEFAULT_ROLES:
        raise ValueError(f"Cannot delete built-in role '{role}'")
    rows = query("SELECT username FROM users WHERE role = %s", (role,))
    if rows:
        users = ", ".join(r["username"] for r in rows)
        raise ValueError(f"Cannot delete role: {len(rows)} user(s) still assigned: {users}")
    execute("DELETE FROM role_permissions WHERE role = %s", (role,))
    _role_perm_cache.pop(role, None)


def list_roles() -> list:
    """Return list of all roles with user count."""
    rows = query(
        """SELECT rp.role
           FROM role_permissions rp
           GROUP BY rp.role
           ORDER BY rp.role"""
    )
    result = []
    for r in rows:
        role = r["role"]
        urows = query("SELECT COUNT(*) as c FROM users WHERE role = %s", (role,))
        user_count = urows[0]["c"] if urows else 0
        result.append({"role": role, "user_count": user_count, "built_in": role in DEFAULT_ROLES})
    return result


def list_role_permissions() -> list:
    """Return all role permissions."""
    rows = query(
        """SELECT role, module, can_access
           FROM role_permissions
           ORDER BY role, module"""
    )
    result = {}
    for r in rows:
        role = r["role"]
        if role not in result:
            result[role] = {"role": role, "permissions": {}}
        result[role]["permissions"][r["module"]] = bool(r["can_access"])
    return list(result.values())


def invalidate_role_cache(role: str | None = None):
    """Invalidate role permission cache."""
    if role:
        _role_perm_cache.pop(role, None)
    else:
        _role_perm_cache.clear()


def list_users_with_permissions() -> list:
    """Return all users with their role (permissions come from role)."""
    rows = query("SELECT username, role, created_at, last_login FROM users")
    return [
        {
            "username": r["username"],
            "role": r["role"],
            "created_at": str(r["created_at"]),
            "last_login": r.get("last_login", ""),
            "permissions": get_role_permissions(r["role"]),
        }
        for r in rows
    ]


# --- Token helpers ---


def create_token(username: str, remember: bool = False) -> str:
    """Create a signed token for the given username, including role permissions."""
    s = _get_token_serializer()
    max_age = TOKEN_EXPIRY_REMEMBER if remember else TOKEN_EXPIRY
    import time

    user = get_user(username)
    role = user.role if user else ROLE_VIEWER
    role_perms = get_role_permissions(role)

    perms = {mod: role_perms.get(mod, False) for mod in AVAILABLE_MODULES}

    payload = {
        "u": username,
        "r": role,
        "exp": int(time.time()) + max_age,
        "perms": perms,
    }
    return s.dumps(payload)


def verify_token(token: str) -> str | None:
    """Verify a token and return the username, or None if invalid/expired."""
    import time
    s = _get_token_serializer()
    try:
        payload = s.loads(token, max_age=TOKEN_EXPIRY_REMEMBER)
        if payload.get("exp", 0) < time.time():
            return None
        return payload.get("u")
    except (BadSignature, SignatureExpired):
        return None


def get_token_permissions(token: str) -> dict | None:
    """Extract permissions from a token. Returns {module: access}."""
    import time
    s = _get_token_serializer()
    try:
        payload = s.loads(token, max_age=TOKEN_EXPIRY_REMEMBER)
        if payload.get("exp", 0) < time.time():
            return None
        return payload.get("perms")
    except (BadSignature, SignatureExpired):
        return None


# --- Worker token helpers ---

WORKER_ROLE = "worker"


def create_worker_token(node_id: str, node_name: str) -> str:
    """Create a JWT token for a training worker. Valid for 24 hours."""
    s = _get_token_serializer()
    import time
    max_age = 24 * 3600  # 24 hours

    payload = {
        "u": f"worker:{node_id}",
        "r": WORKER_ROLE,
        "n": node_name,
        "exp": int(time.time()) + max_age,
    }
    return s.dumps(payload)


def verify_worker_token(token: str) -> dict | None:
    """Verify a worker token. Returns {node_id, node_name} or None."""
    import time
    s = _get_token_serializer()
    try:
        payload = s.loads(token, max_age=TOKEN_EXPIRY_REMEMBER)
        if payload.get("exp", 0) < time.time():
            return None
        if payload.get("r") != WORKER_ROLE:
            return None
        username = payload.get("u", "")
        if not username.startswith("worker:"):
            return None
        return {
            "node_id": username.split(":", 1)[1],
            "node_name": payload.get("n", ""),
        }
    except (BadSignature, SignatureExpired):
        return None


# --- Trading terminal token ---

TRADING_ROLE = "trading"


def create_trading_token(node_id: str, node_name: str) -> str:
    """Create a JWT token for the trading terminal. Valid for 24 hours."""
    s = _get_token_serializer()
    import time
    max_age = 24 * 3600  # 24 hours

    payload = {
        "u": f"trading:{node_id}",
        "r": TRADING_ROLE,
        "n": node_name,
        "exp": int(time.time()) + max_age,
    }
    return s.dumps(payload)


def verify_trading_token(token: str) -> dict | None:
    """Verify a trading terminal token. Returns {node_id, node_name} or None."""
    import time
    s = _get_token_serializer()
    try:
        payload = s.loads(token, max_age=TOKEN_EXPIRY_REMEMBER)
        if payload.get("exp", 0) < time.time():
            return None
        if payload.get("r") != TRADING_ROLE:
            return None
        username = payload.get("u", "")
        if not username.startswith("trading:"):
            return None
        return {
            "node_id": username.split(":", 1)[1],
            "node_name": payload.get("n", ""),
        }
    except (BadSignature, SignatureExpired):
        return None
