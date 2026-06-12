"""af ml — ML experiment and model management commands."""

from __future__ import annotations

import typer

from afcli.client import make_client, output, handle_http_error

app = typer.Typer(help="ML — experiments, runs, models")


def _url(p: str) -> str:
    return typer.Option(p, "--url", help="Backend URL")


def _tok(p: str | None = None) -> str | None:
    return typer.Option(p, "--token", help="Auth token")


@app.command("experiments")
def ml_experiments(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """List ML experiments."""
    c = make_client(url, token)
    try:
        r = c.get("/ml/experiments")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("runs")
def ml_runs(
    experiment: str = typer.Option("", "--experiment"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """List ML runs."""
    c = make_client(url, token)
    try:
        params = {"experiment_id": experiment} if experiment else {}
        r = c.get("/ml/runs", params=params)
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("run")
def ml_run(
    run_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get ML run detail."""
    c = make_client(url, token)
    try:
        r = c.get(f"/ml/runs/{run_id}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("models")
def ml_models(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """List ML models."""
    c = make_client(url, token)
    try:
        r = c.get("/ml/models")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("model")
def ml_model(
    model_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get ML model detail."""
    c = make_client(url, token)
    try:
        r = c.get(f"/ml/models/{model_id}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("active")
def ml_active(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """List active models."""
    c = make_client(url, token)
    try:
        r = c.get("/ml/models/active")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("activate")
def ml_activate(
    model_id: str,
    model_type: str = typer.Option("", "--type"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Activate a model."""
    c = make_client(url, token)
    try:
        r = c.post(f"/ml/models/{model_id}/activate")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("delete-model")
def ml_delete_model(
    model_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Delete a model."""
    c = make_client(url, token)
    try:
        r = c.delete(f"/ml/models/{model_id}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)
