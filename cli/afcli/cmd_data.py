"""af data — data sync, catalog, stock pools, financial commands."""

from __future__ import annotations

import typer

from afcli.client import make_client, output, handle_http_error

app = typer.Typer(help="Data management — sync, catalog, settings, financial")
pools_app = typer.Typer(help="Data stock pools CRUD")


def _url(p: str) -> str:
    return typer.Option(p, "--url", help="Backend URL")


def _tok(p: str | None = None) -> str | None:
    return typer.Option(p, "--token", help="Auth token")


@app.command("catalog")
def data_catalog(
    type: str = typer.Option("", "--type"),
    limit: int = typer.Option(50, "--limit"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """List data catalog."""
    c = make_client(url, token)
    try:
        r = c.get("/data/catalog", params={"type": type or None, "limit": limit})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("catalog-summary")
def data_catalog_summary(
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get data catalog summary."""
    c = make_client(url, token)
    try:
        r = c.get("/data/catalog/summary")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("stats")
def data_stats(
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get data catalog statistics."""
    c = make_client(url, token)
    try:
        r = c.get("/data/catalog/stats")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("sync")
def data_sync(
    frequency: str = typer.Option(..., "--frequency"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Trigger data sync (daily/minute/tick)."""
    c = make_client(url, token)
    try:
        r = c.post("/data/sync", json={"frequency": frequency})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("sync-status")
def data_sync_status(
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get sync status."""
    c = make_client(url, token)
    try:
        r = c.get("/data/sync-status")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("sync-history")
def data_sync_history(
    frequency: str = typer.Option("", "--frequency"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get sync history."""
    c = make_client(url, token)
    try:
        r = c.get("/data/sync-history", params={"frequency": frequency or None})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("settings")
def data_settings(
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get data settings."""
    c = make_client(url, token)
    try:
        r = c.get("/data/settings")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("daily")
def data_daily(
    symbol: str,
    limit: int = typer.Option(500, "--limit"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get daily bar data for a symbol."""
    c = make_client(url, token)
    try:
        r = c.get("/data/history/daily", params={"symbol": symbol, "limit": limit})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("financial")
def data_financial(
    code: str,
    type: str = typer.Option(..., "--type", help="balance/income/cashflow/indicators/valuation"),
    limit: int = typer.Option(10, "--limit"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get financial data for a stock."""
    c = make_client(url, token)
    endpoint_map = {
        "balance": "/data/financial/balance",
        "income": "/data/financial/income",
        "cashflow": "/data/financial/cashflow",
        "indicators": "/data/financial/indicators",
        "valuation": "/data/financial/valuation",
    }
    if type not in endpoint_map:
        output({"ok": False, "error": f"Unknown type: {type}. Use: {','.join(endpoint_map.keys())}"})
        raise SystemExit(1)
    try:
        r = c.get(endpoint_map[type], params={"code": code, "limit": limit})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("financial-sync")
def data_financial_sync(
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Trigger financial data sync."""
    c = make_client(url, token)
    try:
        r = c.post("/data/sync/financial", json={"report_type": "annual"})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("financial-sync-status")
def data_financial_sync_status(
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get financial sync status."""
    c = make_client(url, token)
    try:
        r = c.get("/data/sync/financial/status")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("stock-info")
def data_stock_info(
    code: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get stock basic info."""
    c = make_client(url, token)
    try:
        r = c.get("/data/financial/stock-info", params={"code": code})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


# ═══════════════════════════════════════════════════════════════════
# Data Pools CRUD
# ═══════════════════════════════════════════════════════════════════

@pools_app.command("list")
def dp_list(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """List data stock pools."""
    c = make_client(url, token)
    try:
        r = c.get("/data/pools/")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@pools_app.command("create")
def dp_create(
    name: str = typer.Option(..., "--name"),
    description: str = typer.Option("", "--description"),
    symbols: str = typer.Option("", "--symbols", help="Comma-separated symbols"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Create a data stock pool."""
    c = make_client(url, token)
    try:
        syms = [s.strip() for s in symbols.split(",")] if symbols else []
        r = c.post("/data/pools/", json={"name": name, "description": description, "symbols": syms})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@pools_app.command("get")
def dp_get(
    pool_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get data stock pool detail."""
    c = make_client(url, token)
    try:
        r = c.get(f"/data/pools/{pool_id}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@pools_app.command("delete")
def dp_delete(
    pool_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Delete a data stock pool."""
    c = make_client(url, token)
    try:
        r = c.delete(f"/data/pools/{pool_id}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)
