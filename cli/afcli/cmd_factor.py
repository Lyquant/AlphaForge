"""af factor — all factor-related commands (100% mirror of frontend)."""

from __future__ import annotations

import json

import typer

from afcli.client import make_client, output, handle_http_error

app = typer.Typer(help="Factor operations — list, compute, analyze, portfolio, monitoring")
factor_pools_app = typer.Typer(help="Factor pools CRUD")
presets_app = typer.Typer(help="Filter presets CRUD")
favorites_app = typer.Typer(help="Factor favorites")
notes_app = typer.Typer(help="Research notes CRUD")
analysis_jobs_app = typer.Typer(help="Analysis jobs CRUD")


def _url(p: str) -> str:
    return typer.Option(p, "--url", help="Backend URL")


def _tok(p: str | None = None) -> str | None:
    return typer.Option(p, "--token", help="Auth token")


# ── Factor core ─────────────────────────────────────────────────────

@app.command("list")
def factor_list(
    pool: str = typer.Option("", "--pool", help="Stock pool filter"),
    limit: int = typer.Option(200, "--limit"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """List factors from registry."""
    c = make_client(url, token)
    try:
        r = c.get("/factor/", params={"limit": limit})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("detail")
def factor_detail(
    name: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get factor detail."""
    c = make_client(url, token)
    try:
        r = c.get(f"/factor/{name}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("list-ic")
def factor_list_ic(
    pool: str = typer.Option("", "--pool"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """List factors with IC metrics."""
    c = make_client(url, token)
    try:
        r = c.get("/factor/factors-with-ic", params={"stock_pool": pool or None})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("compute")
def factor_compute(
    pool: str = typer.Option("", "--pool"),
    priority: int = typer.Option(0, "--priority"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Trigger factor computation for all factors."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/compute", params={"stock_pool": pool or None, "priority": priority})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("compute-status")
def factor_compute_status(
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get current compute progress with per-phase breakdown."""
    c = make_client(url, token)
    try:
        r = c.get("/factor/compute/progress")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("compute-cancel")
def factor_compute_cancel(
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Cancel running compute job."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/compute/cancel")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("jobs")
def factor_jobs(
    status: str = typer.Option("", "--status"),
    limit: int = typer.Option(50, "--limit"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """List compute job history."""
    c = make_client(url, token)
    try:
        r = c.get("/factor/compute/jobs", params={"status": status or None, "limit": limit})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("job")
def factor_job(
    job_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get compute job detail."""
    c = make_client(url, token)
    try:
        r = c.get(f"/factor/compute/jobs/{job_id}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("status")
def factor_update_status(
    name: str,
    status: str = typer.Option(..., "--status"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Update factor status (active/inactive)."""
    c = make_client(url, token)
    try:
        r = c.patch(f"/factor/status/{name}", params={"status": status})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("delete")
def factor_delete(
    name: str,
    hard: bool = typer.Option(False, "--hard"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Delete a factor."""
    c = make_client(url, token)
    try:
        r = c.delete(f"/factor/{name}", params={"hard": str(hard).lower()})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


# ── Portfolio ──────────────────────────────────────────────────────

@app.command("portfolio")
def factor_portfolio(
    factors: str = typer.Option(..., "--factors", help="Comma-separated factor names"),
    pool: str = typer.Option("", "--pool"),
    method: str = typer.Option("equal_weight", "--method"),
    top_n: int = typer.Option(30, "--top-n"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Build factor portfolio and run backtest."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/portfolio", json={
            "factors": [f.strip() for f in factors.split(",")],
            "stock_pool": pool or None,
            "method": method,
            "top_n": top_n,
        })
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("walk-forward")
def factor_walk_forward(
    factors: str = typer.Option(..., "--factors"),
    pool: str = typer.Option("", "--pool"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Run walk-forward validation."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/portfolio/walk-forward", json={
            "factors": [f.strip() for f in factors.split(",")],
            "stock_pool": pool or None,
        })
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


# ── Custom factor ─────────────────────────────────────────────────

@app.command("custom")
def factor_custom(
    expression: str = typer.Option(..., "--expression"),
    name: str = typer.Option("", "--name"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Evaluate custom factor expression."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/custom/evaluate", json={
            "expression": expression,
            "factor_name": name,
        })
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


# ── Correlation ────────────────────────────────────────────────────

@app.command("correlation")
def factor_correlation(
    factors: str = typer.Option(..., "--factors"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Compute factor correlation matrix."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/correlation-matrix", json={
            "factors": [f.strip() for f in factors.split(",")],
        })
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


# ── Batch analysis ─────────────────────────────────────────────────

@app.command("batch-analyze")
def factor_batch_analyze(
    factors: str = typer.Option(..., "--factors"),
    pool: str = typer.Option("", "--pool"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Run batch factor analysis."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/analysis/batch", json={
            "factors": [f.strip() for f in factors.split(",")],
            "stock_pool": pool or None,
        })
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("batch-backtest")
def factor_batch_backtest(
    pool: str = typer.Option("", "--pool"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Run batch factor backtest."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/backtest/batch", params={"stock_pool": pool or None})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


# ── Advanced analysis ─────────────────────────────────────────────

@app.command("fama-macbeth")
def factor_fama_macbeth(
    factors: str = typer.Option(..., "--factors"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Run Fama-MacBeth regression."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/fama-macbeth", json={
            "factors": [f.strip() for f in factors.split(",")],
        })
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("attribution")
def factor_attribution(
    factors: str = typer.Option(..., "--factors"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Run factor attribution analysis."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/attribution", json={
            "factors": [f.strip() for f in factors.split(",")],
        })
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("rolling-ic")
def factor_rolling_ic(
    name: str,
    window: int = typer.Option(60, "--window"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Run rolling IC analysis for a factor."""
    c = make_client(url, token)
    try:
        r = c.get("/factor/rolling-ic", params={"factor_name": name, "window": window})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("regime-analysis")
def factor_regime_analysis(
    name: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Run market regime analysis for a factor."""
    c = make_client(url, token)
    try:
        r = c.get("/factor/regime-analysis", params={"factor_name": name})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("stress-test")
def factor_stress_test(
    name: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Run stress test for a factor."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/stress-test", json={"factor_name": name})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("risk")
def factor_risk(
    name: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Run risk analysis for a factor."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/risk/analysis", params={"factor_name": name})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("optimize")
def factor_optimize(
    factors: str = typer.Option(..., "--factors"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Optimize portfolio weights."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/portfolio/optimize", json={
            "factors": [f.strip() for f in factors.split(",")],
        })
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


# ── Monitoring ─────────────────────────────────────────────────────

@app.command("monitoring")
def factor_monitoring(
    pool: str = typer.Option("", "--pool"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """List factor monitoring results."""
    c = make_client(url, token)
    try:
        r = c.get("/factor/monitoring", params={"stock_pool": pool or None})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("monitoring-check")
def factor_monitoring_check(
    name: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Run monitoring check for a factor."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/monitoring/check", params={"factor_name": name})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


# ── Strategies ─────────────────────────────────────────────────────

@app.command("strategies")
def factor_strategies(
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """List factor strategies."""
    c = make_client(url, token)
    try:
        r = c.get("/factor-strategies")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("strategy-create")
def factor_strategy_create(
    name: str = typer.Option(..., "--name"),
    factors: str = typer.Option(..., "--factors"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Create a factor strategy."""
    c = make_client(url, token)
    try:
        r = c.post("/factor-strategies", json={
            "name": name,
            "factors": [f.strip() for f in factors.split(",")],
        })
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


# ── Exposure ───────────────────────────────────────────────────────

@app.command("exposure")
def factor_exposure(
    factors: str = typer.Option(..., "--factors"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Compute factor exposure (Barra-style)."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/factor-exposure", json={
            "factors": [f.strip() for f in factors.split(",")],
        })
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


# ── Industry IC ────────────────────────────────────────────────────

@app.command("industry-ic")
def factor_industry_ic(
    name: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get industry-neutral IC for a factor."""
    c = make_client(url, token)
    try:
        r = c.get("/factor/industry-ic", params={"factor_name": name})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


# ── Testing ────────────────────────────────────────────────────────

@app.command("test")
def factor_test(
    factors: str = typer.Option(..., "--factors"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Run factor test."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/testing", json={
            "factors": [f.strip() for f in factors.split(",")],
        })
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("test-jobs")
def factor_test_jobs(
    status: str = typer.Option("", "--status"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """List factor test jobs."""
    c = make_client(url, token)
    try:
        r = c.get("/factor/testing", params={"status": status or None})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


# ── Mining ─────────────────────────────────────────────────────────

@app.command("mining-jobs")
def factor_mining_jobs(
    status: str = typer.Option("", "--status"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """List factor mining jobs."""
    c = make_client(url, token)
    try:
        r = c.get("/factor/mining/jobs", params={"status": status or None})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("mining-create")
def factor_mining_create(
    name: str = typer.Option(..., "--name"),
    pool: str = typer.Option("", "--pool"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Create a factor mining job."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/mining/jobs", json={
            "name": name,
            "stock_pool": pool or None,
        })
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@app.command("mining-genetic")
def factor_mining_genetic(
    name: str = typer.Option(..., "--name"),
    factors: str = typer.Option(..., "--factors", help="Comma-separated base factors"),
    pool: str = typer.Option("", "--pool"),
    generations: int = typer.Option(20, "--generations"),
    population: int = typer.Option(50, "--population"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Create a genetic factor mining job."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/mining/jobs/genetic", json={
            "name": name,
            "base_factors": [f.strip() for f in factors.split(",")],
            "stock_pool": pool or None,
            "n_generations": generations,
            "population_size": population,
        })
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


# ═══════════════════════════════════════════════════════════════════
# Factor Pools CRUD
# ═══════════════════════════════════════════════════════════════════

@factor_pools_app.command("list")
def fp_list(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """List factor pools."""
    c = make_client(url, token)
    try:
        r = c.get("/factor/pools")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@factor_pools_app.command("create")
def fp_create(
    name: str = typer.Option(..., "--name"),
    description: str = typer.Option("", "--description"),
    factors: str = typer.Option("", "--factors", help="Comma-separated factor names"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Create a factor pool."""
    c = make_client(url, token)
    try:
        fn = json.dumps([f.strip() for f in factors.split(",")]) if factors else "[]"
        r = c.post("/factor/pools", params={"name": name, "description": description, "factor_names": fn})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@factor_pools_app.command("get")
def fp_get(
    pool_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get factor pool detail."""
    c = make_client(url, token)
    try:
        r = c.get(f"/factor/pools/{pool_id}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@factor_pools_app.command("delete")
def fp_delete(
    pool_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Delete a factor pool."""
    c = make_client(url, token)
    try:
        r = c.delete(f"/factor/pools/{pool_id}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


# ═══════════════════════════════════════════════════════════════════
# Filter Presets CRUD
# ═══════════════════════════════════════════════════════════════════

@presets_app.command("list")
def presets_list(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """List filter presets."""
    c = make_client(url, token)
    try:
        r = c.get("/factor/filter-presets")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@presets_app.command("create")
def presets_create(
    name: str = typer.Option(..., "--name"),
    filters: str = typer.Option(..., "--filters", help="JSON string of filters"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Create a filter preset."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/filter-presets", json={"name": name, "filters": json.loads(filters)})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@presets_app.command("delete")
def presets_delete(
    preset_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Delete a filter preset."""
    c = make_client(url, token)
    try:
        r = c.delete(f"/factor/filter-presets/{preset_id}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


# ═══════════════════════════════════════════════════════════════════
# Favorites
# ═══════════════════════════════════════════════════════════════════

@favorites_app.command("list")
def fav_list(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """List favorite factors."""
    c = make_client(url, token)
    try:
        r = c.get("/factor/favorites")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@favorites_app.command("add")
def fav_add(
    name: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Add a factor to favorites."""
    c = make_client(url, token)
    try:
        r = c.post(f"/factor/favorites/{name}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@favorites_app.command("remove")
def fav_remove(
    name: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Remove a factor from favorites."""
    c = make_client(url, token)
    try:
        r = c.delete(f"/factor/favorites/{name}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


# ═══════════════════════════════════════════════════════════════════
# Notes CRUD
# ═══════════════════════════════════════════════════════════════════

@notes_app.command("list")
def notes_list(url: str = _url("http://localhost:8200"), token: str | None = _tok()):
    """List research notes."""
    c = make_client(url, token)
    try:
        r = c.get("/factor/notes")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@notes_app.command("create")
def notes_create(
    name: str = typer.Option(..., "--name"),
    factors: str = typer.Option(..., "--factors"),
    notes: str = typer.Option("", "--notes"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Create a research note."""
    c = make_client(url, token)
    try:
        r = c.post("/factor/notes", json={
            "title": name,
            "factors": [f.strip() for f in factors.split(",")],
            "notes": notes,
        })
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@notes_app.command("delete")
def notes_delete(
    note_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Delete a research note."""
    c = make_client(url, token)
    try:
        r = c.delete(f"/factor/notes/{note_id}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


# ═══════════════════════════════════════════════════════════════════
# Analysis Jobs CRUD
# ═══════════════════════════════════════════════════════════════════

@analysis_jobs_app.command("list")
def aj_list(
    type: str = typer.Option("", "--type"),
    status: str = typer.Option("", "--status"),
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """List analysis jobs."""
    c = make_client(url, token)
    try:
        r = c.get("/factor/analysis-jobs", params={"type": type or None, "status": status or None})
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@analysis_jobs_app.command("get")
def aj_get(
    job_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Get analysis job detail."""
    c = make_client(url, token)
    try:
        r = c.get(f"/factor/analysis-jobs/{job_id}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)


@analysis_jobs_app.command("delete")
def aj_delete(
    job_id: str,
    url: str = _url("http://localhost:8200"),
    token: str | None = _tok(),
):
    """Delete an analysis job."""
    c = make_client(url, token)
    try:
        r = c.delete(f"/factor/analysis-jobs/{job_id}")
        r.raise_for_status()
        output(r.json())
    except Exception as e:
        handle_http_error(e)
