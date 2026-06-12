"""af auth — authentication and user management commands."""

from __future__ import annotations

import json
import os

import typer
from pathlib import Path

from afcli.client import make_client, output, handle_http_error

app = typer.Typer(help="Authentication — login, logout, user management")


def _url(p: str) -> str:
    return typer.Option(p, "--url", help="Backend URL")


def _tok(p: str | None = None) -> str | None:
    return typer.Option(p, "--token", help="Auth token")


def _save_token(token: str):
    """Save token to credentials file."""
    cred_dir = Path.home() / ".af"
    cred_dir.mkdir(parents=True, exist_ok=True)
    cred_file = cred_dir / "credentials"
    cred_file.write_text(token)
    cred_file.chmod(0o600)


@app.command("login")
def auth_login(
    user: str = typer.Option(..., "--user"),
    password: str = typer.Option(..., "--password"),
    url: str = _url("http://localhost:8200"),
):
    """Login and save credentials."""
    c = make_client(url)
    try:
        r = c.post("/auth/login", json={"username": user, "password": password})
        r.raise_for_status()
        data = r.json()
        # Extract token from Set-Cookie header
        cookies = r.cookies
        token = cookies.get("af_token", "")
        if token:
            _save_token(token)
        output({"ok": True, "username": data.get("username"), "role": data.get("role")})
    except Exception as e:
        handle_http_error(e)


@app.command("whoami")
def auth_whoami(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """Get current user info."""
    c = make_client(url, token)
    try:
        r = c.get("/auth/me")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("logout")
def auth_logout(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """Logout and remove local credentials."""
    c = make_client(url, token)
    try:
        c.post("/auth/logout")
    except Exception:
        pass
    cred_file = Path.home() / ".af" / "credentials"
    if cred_file.exists():
        cred_file.unlink()
    output({"ok": True, "message": "Logged out, credentials removed"})


@app.command("users")
def auth_users(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """List all users (admin only)."""
    c = make_client(url, token)
    try:
        r = c.get("/auth/users")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("user-create")
def auth_user_create(
    user: str = typer.Option(..., "--user"),
    password: str = typer.Option(..., "--password"),
    role: str = typer.Option("viewer", "--role"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Create a new user (admin only)."""
    c = make_client(url, token)
    try:
        r = c.post("/auth/users", json={"username": user, "password": password, "role": role})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("user-delete")
def auth_user_delete(
    user: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Delete a user (admin only)."""
    c = make_client(url, token)
    try:
        r = c.delete(f"/auth/users/{user}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)
