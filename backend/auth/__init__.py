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

# Token expiration (seconds)
TOKEN_EXPIRY = 24 * 3600  # 24 hours
TOKEN_EXPIRY_REMEMBER = 7 * 24 * 3600  # 7 days

# Roles
ROLE_ADMIN = "admin"
ROLE_VIEWER = "viewer"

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
        # Merge last_login update into the same operation (avoids separate transaction race)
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
    execute(
        "INSERT INTO users (username, password_hash, role, created_at, last_login) VALUES (%s,%s,%s,%s,%s)",
        (username, _hash_password(password), role, now, now),
    )
    return User(username=username, password_hash=_hash_password(password), role=role, created_at=now, last_login=now)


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


# --- Token helpers ---


def create_token(username: str, remember: bool = False) -> str:
    """Create a signed token for the given username."""
    s = _get_token_serializer()
    max_age = TOKEN_EXPIRY_REMEMBER if remember else TOKEN_EXPIRY
    import time
    payload = {
        "u": username,
        "exp": int(time.time()) + max_age,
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
