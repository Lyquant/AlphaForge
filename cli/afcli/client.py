"""afcli — HTTP client layer.

Unified HTTP client for all CLI commands. Handles:
- Authentication (token from env/arg/file)
- Base URL resolution
- Error mapping to exit codes
- JSON output
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import httpx

# Exit codes
EXIT_OK = 0
EXIT_ARG_ERROR = 1
EXIT_API_ERROR = 2
EXIT_BUSINESS_ERROR = 3


def _resolve_url(url: str | None) -> str:
    """Resolve base URL from arg → env → default."""
    if url:
        return url.rstrip("/")
    env = os.environ.get("AF_URL")
    if env:
        return env.rstrip("/")
    return "http://localhost:8200"


def _resolve_token(token: str | None) -> str:
    """Resolve auth token from arg → env → file."""
    if token:
        return token
    env = os.environ.get("AF_TOKEN")
    if env:
        return env
    cred_file = Path.home() / ".af" / "credentials"
    if cred_file.exists():
        return cred_file.read_text().strip()
    return ""


def make_client(url: str | None = None, token: str | None = None) -> httpx.Client:
    """Create a configured HTTP client."""
    base = _resolve_url(url)
    auth_token = _resolve_token(token)

    headers = {"Content-Type": "application/json"}
    if auth_token:
        headers["Cookie"] = f"af_token={auth_token}"

    return httpx.Client(
        base_url=f"{base}/api",
        headers=headers,
        timeout=30,
    )


def output(data: object, pretty: bool = False):
    """Print data as JSON to stdout."""
    indent = 2 if pretty else None
    sys.stdout.write(json.dumps(data, indent=indent, ensure_ascii=False, default=str))
    sys.stdout.write("\n")
    sys.stdout.flush()


def api_error(detail: str):
    """Print error JSON to stderr and exit."""
    output({"ok": False, "error": detail})
    sys.exit(EXIT_API_ERROR)


def business_error(code: str, detail: str, suggestion: str = ""):
    """Print business error JSON to stderr and exit."""
    result = {"ok": False, "code": code, "detail": detail}
    if suggestion:
        result["suggestion"] = suggestion
    output(result)
    sys.exit(EXIT_BUSINESS_ERROR)


def handle_http_error(e: Exception):
    """Categorize HTTP error and exit with appropriate code."""
    if isinstance(e, httpx.ConnectError):
        api_error(f"Cannot connect to server: {e}")
    elif isinstance(e, httpx.TimeoutException):
        api_error(f"Request timed out: {e}")
    elif isinstance(e, httpx.HTTPStatusError):
        status = e.response.status_code
        try:
            body = e.response.json()
            detail = body.get("detail", e.response.text)
        except Exception:
            detail = e.response.text
        if status == 401:
            api_error("Authentication required. Run: af auth login")
        elif status == 403:
            api_error("Admin access required")
        elif status == 404:
            business_error("NOT_FOUND", detail)
        elif status == 422:
            business_error("VALIDATION_ERROR", detail)
        else:
            api_error(f"HTTP {status}: {detail}")
    else:
        api_error(f"Unexpected error: {e}")
