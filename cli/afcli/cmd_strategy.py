"""af strategy — strategy management commands."""

from __future__ import annotations

import typer

from afcli.client import make_client, output, handle_http_error

app = typer.Typer(help="Strategy management — list, create, deploy")


def _url(p: str) -> str:
    return typer.Option(p, "--url", help="Backend URL")


def _tok(p: str | None = None) -> str | None:
    return typer.Option(p, "--token", help="Auth token")


@app.command("list")
def strategy_list(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """List strategies."""
    c = make_client(url, token)
    try:
        r = c.get("/strategies")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("create")
def strategy_create(
    name: str = typer.Option(..., "--name"),
    strategy_type: str = typer.Option(..., "--type"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Create a strategy."""
    c = make_client(url, token)
    try:
        r = c.post("/strategies", json={"name": name, "strategy_type": strategy_type})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("delete")
def strategy_delete(
    strategy_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Delete a strategy."""
    c = make_client(url, token)
    try:
        r = c.delete(f"/strategies/{strategy_id}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("deploy")
def strategy_deploy(
    strategy_id: str,
    account: str = typer.Option(..., "--account"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Deploy a strategy to an account."""
    c = make_client(url, token)
    try:
        r = c.post(f"/strategies/{strategy_id}/deploy", json={"account_id": account})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)
