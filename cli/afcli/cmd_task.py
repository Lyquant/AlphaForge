"""af task — task management commands."""

from __future__ import annotations

import typer

from afcli.client import make_client, output, handle_http_error

app = typer.Typer(help="Task management — list, create, cancel, retry")


def _url(p: str) -> str:
    return typer.Option(p, "--url", help="Backend URL")


def _tok(p: str | None = None) -> str | None:
    return typer.Option(p, "--token", help="Auth token")


@app.command("list")
def task_list(
    type: str = typer.Option("", "--type"),
    status: str = typer.Option("", "--status"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """List tasks."""
    c = make_client(url, token)
    try:
        r = c.get("/tasks", params={"type": type or None, "status": status or None})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("create")
def task_create(
    name: str = typer.Option(..., "--name"),
    type: str = typer.Option(..., "--type"),
    env: str = typer.Option("", "--env"),
    params: str = typer.Option("{}", "--params", help="JSON params"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Create a new task."""
    import json
    c = make_client(url, token)
    try:
        r = c.post("/tasks", json={
            "name": name,
            "type": type,
            "env": env,
            "params": json.loads(params),
        })
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("cancel")
def task_cancel(
    task_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Cancel a task."""
    c = make_client(url, token)
    try:
        r = c.post(f"/tasks/{task_id}/cancel")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("retry")
def task_retry(
    task_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Retry a failed task."""
    c = make_client(url, token)
    try:
        r = c.post(f"/tasks/{task_id}/retry")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("stats")
def task_stats(
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get task statistics."""
    c = make_client(url, token)
    try:
        r = c.get("/tasks/stats")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)
