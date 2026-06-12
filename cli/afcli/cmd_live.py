"""af live — live trading monitoring commands."""

from __future__ import annotations

import typer

from afcli.client import make_client, output, handle_http_error

app = typer.Typer(help="Live trading — accounts, orders, positions, P&L")


def _url(p: str) -> str:
    return typer.Option(p, "--url", help="Backend URL")


def _tok(p: str | None = None) -> str | None:
    return typer.Option(p, "--token", help="Auth token")


@app.command("status")
def live_status(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """List live trading accounts."""
    c = make_client(url, token)
    try:
        r = c.get("/live/trading/accounts")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("orders")
def live_orders(
    account_id: str = typer.Option("", "--account-id"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """List live orders."""
    c = make_client(url, token)
    try:
        r = c.get("/live/orders", params={"account_id": account_id or None})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("positions")
def live_positions(
    account_id: str = typer.Option("", "--account-id"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """List live positions."""
    c = make_client(url, token)
    try:
        r = c.get("/live/positions", params={"account_id": account_id or None})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("pnl")
def live_pnl(
    account_id: str = typer.Option("", "--account-id"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get live P&L."""
    c = make_client(url, token)
    try:
        r = c.get("/live/pnl", params={"account_id": account_id or None})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)
