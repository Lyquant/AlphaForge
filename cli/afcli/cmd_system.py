"""af system — system status and health commands."""

from __future__ import annotations

import typer

from afcli.client import make_client, output, handle_http_error

app = typer.Typer(help="System status, health, resources")


def _url(p: str) -> str:
    return typer.Option(p, "--url", help="Backend URL")


def _tok(p: str | None = None) -> str | None:
    return typer.Option(p, "--token", help="Auth token")


@app.command("info")
def system_info(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """Get system info."""
    c = make_client(url, token)
    try:
        r = c.get("/system/info")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("health")
def system_health(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """Get system health status."""
    c = make_client(url, token)
    try:
        r = c.get("/system/health")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("gpus")
def system_gpus(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """Get GPU status."""
    c = make_client(url, token)
    try:
        r = c.get("/system/gpus")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("resources")
def system_resources(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """Get resource usage."""
    c = make_client(url, token)
    try:
        r = c.get("/system/resources")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("running-tasks")
def system_running_tasks(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """List currently running tasks."""
    c = make_client(url, token)
    try:
        r = c.get("/system/running-tasks")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("queued-tasks")
def system_queued_tasks(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """List queued tasks."""
    c = make_client(url, token)
    try:
        r = c.get("/system/queued-tasks")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)
