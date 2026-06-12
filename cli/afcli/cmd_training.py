"""af training — training environment management commands."""

from __future__ import annotations

import typer

from afcli.client import make_client, output, handle_http_error

app = typer.Typer(help="Training environment management")


def _url(p: str) -> str:
    return typer.Option(p, "--url", help="Backend URL")


def _tok(p: str | None = None) -> str | None:
    return typer.Option(p, "--token", help="Auth token")


@app.command("envs")
def training_envs(
    type: str = typer.Option("", "--type"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """List training environments."""
    c = make_client(url, token)
    try:
        r = c.get("/training/envs", params={"type": type or None, "enabled_only": True})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("env")
def training_env(
    name: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get training environment detail."""
    c = make_client(url, token)
    try:
        r = c.get(f"/training/envs/{name}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("create-env")
def training_create_env(
    name: str = typer.Option(..., "--name"),
    env_type: str = typer.Option(..., "--type"),
    class_path: str = typer.Option(..., "--class-path"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Create a training environment."""
    c = make_client(url, token)
    try:
        r = c.post("/training/envs", json={
            "name": name,
            "env_type": env_type,
            "class_path": class_path,
        })
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("delete-env")
def training_delete_env(
    name: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Delete a training environment."""
    c = make_client(url, token)
    try:
        r = c.delete(f"/training/envs/{name}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("enable-env")
def training_enable_env(
    name: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Enable a training environment."""
    c = make_client(url, token)
    try:
        r = c.post(f"/training/envs/{name}/enable")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("disable-env")
def training_disable_env(
    name: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Disable a training environment."""
    c = make_client(url, token)
    try:
        r = c.post(f"/training/envs/{name}/disable")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("test-env")
def training_test_env(
    name: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Test a training environment."""
    c = make_client(url, token)
    try:
        r = c.post(f"/training/envs/{name}/test")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)
