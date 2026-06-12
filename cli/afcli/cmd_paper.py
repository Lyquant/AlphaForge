"""af paper — paper trading management commands."""

from __future__ import annotations

import typer

from afcli.client import make_client, output, handle_http_error

app = typer.Typer(help="Paper trading — accounts, strategies, orders")


def _url(p: str) -> str:
    return typer.Option(p, "--url", help="Backend URL")


def _tok(p: str | None = None) -> str | None:
    return typer.Option(p, "--token", help="Auth token")


@app.command("accounts")
def paper_accounts(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """List paper trading accounts."""
    c = make_client(url, token)
    try:
        r = c.get("/paper/accounts")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("create")
def paper_create(
    name: str = typer.Option(..., "--name"),
    initial_capital: float = typer.Option(1000000, "--initial-capital"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Create a paper trading account."""
    c = make_client(url, token)
    try:
        r = c.post("/paper/accounts", json={"name": name, "initial_capital": initial_capital})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("delete")
def paper_delete(
    account_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Delete a paper trading account."""
    c = make_client(url, token)
    try:
        r = c.delete(f"/paper/accounts/{account_id}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("start")
def paper_start(
    account_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Start a paper trading account."""
    c = make_client(url, token)
    try:
        r = c.post(f"/paper/accounts/{account_id}/start")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("stop")
def paper_stop(
    account_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Stop a paper trading account."""
    c = make_client(url, token)
    try:
        r = c.post(f"/paper/accounts/{account_id}/stop")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("deploy-factor")
def paper_deploy_factor(
    account_id: str,
    factors: str = typer.Option(..., "--factors"),
    method: str = typer.Option("equal_weight", "--method"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Deploy a factor strategy to paper account."""
    c = make_client(url, token)
    try:
        r = c.post(f"/paper/accounts/{account_id}/deploy", json={
            "factors": [f.strip() for f in factors.split(",")],
            "method": method,
        })
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("positions")
def paper_positions(
    account_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get paper account positions."""
    c = make_client(url, token)
    try:
        r = c.get(f"/paper/accounts/{account_id}/positions")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("orders")
def paper_orders(
    account_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get paper account orders."""
    c = make_client(url, token)
    try:
        r = c.get(f"/paper/accounts/{account_id}/orders")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)
