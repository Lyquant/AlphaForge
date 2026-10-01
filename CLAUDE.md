# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

AlphaForge is a **cross-project factor registry and management UI**, fronting Qlib, for A-share equities. It serves as the **shared registration point** for factors mined by Qlib, AlphaGPT, AlphaGen and other in-house projects.

The codebase ships as **two deployment modes** of the same image:

- **Local**: full Qlib compute (registration, IC, monitoring, on-demand analysis)
- **Cloud**: metadata + management UI only — Qlib is not installed; factors and IC summaries are pushed in via the REST batch ingest API

```
┌─────────────────────────────────────────────────────────┐
│   Miners: Qlib · AlphaGPT · AlphaGen · …                │
│   All emit Qlib expression strings                       │
└─────────────────────────┬───────────────────────────────┘
                          │ POST /api/factor/batch
                          │ PUT  /api/factor/{name}/ic
                          ▼
┌─────────────────────────────────────────────────────────┐
│   AlphaForge  (cloud: metadata + UI)                    │
│   Vue 3 + TS + ECharts  (frontend)                       │
│   FastAPI + SQLite (backend)                            │
│   Bearer-token auth, per-project                        │
└─────────────────────────────────────────────────────────┘
```

## Core design principles

1. **A factor is a Qlib expression string**, nothing else. Mining-side complexity (AlphaGPT/AlphaGen trees, etc.) is translated into a valid Qlib expression at the source; the registry only sees the string.
2. **An expression is not self-contained.** It is only meaningful against a field set, engine version and calendar. Registration validates the expression's `$fields` against the store the registry is connected to (cloud has no store, so validation is skipped there; the local compute layer re-validates).
3. **Qlib is the only evaluation engine.** "Independent" means deployment-independent, not compute-independent — there is no sandboxing, no per-factor dependency management, no blob storage. Dedup and health are both bounded recomputations of the same expression.
4. **Factor values are never stored.** They are a pure function of (expression + Qlib store), recomputed on demand.
5. **Metadata is portable.** `data/alphaforge.db` is gitignored and disposable; the whole registry can be rebuilt by re-running ingest.
6. **Universe = Qlib market group** (`all` / `stocks` / `csi300`). Daily frequency only. A-share: T+1, lot 100, ±10% limit.

## Architecture

```
┌────────────────────────────────────┐
│   Frontend (Vue 3 + TS + ECharts)   │  3 pages: Factors, Health, Settings
│   localhost:3001 (dev)              │
└────────────────┬───────────────────┘
                 │ REST /api/* (Bearer-token)
┌────────────────▼───────────────────┐
│   backend/ (FastAPI, :8200)         │  storage + API + (optional) Qlib
│   SQLite: data/alphaforge.db        │
└────────────────┬───────────────────┘
                 │ (local only) in-process Python API
┌────────────────▼───────────────────┐
│   Qlib (provider_uri: data/qlib_cn)│  expressions, IC, backtest
│   2430 trading days, 5469 symbols   │
└────────────────────────────────────┘
```

## Commands

### Local (with Qlib compute)

```bash
export QLIB_PROVIDER_URI=/path/to/qlib_cn   # required for Qlib to find the store
make install                                 # uv pip install -e ".[dev]" into the Qlib venv
make dev-backend                             # uvicorn on :8200 (reload); COMPUTE_ENABLED defaults to true
make seed                                    # register the Alpha158 demo set (idempotent)
cd frontend/vue && npm install && npm run dev   # frontend on :3001
```

### Cloud (metadata only)

```bash
make build-image                             # docker build -t alphaforge:latest .
docker run -p 8200:8200 \
    -e COMPUTE_ENABLED=false \
    -e REQUIRE_API_TOKEN=true \
    -e ALPHAFORGE_API_TOKEN=<your-token> \
    -v $(pwd)/data:/app/data \
    alphaforge:latest
```

### Quality gates

```bash
make lint        # ruff check backend/
make format      # ruff format + fix
make typecheck   # mypy backend/
make check       # lint + typecheck
make test        # pytest (suite is small)
make clean
```

Override the venv when needed: `make dev-backend QLIB_VENV=/path/to/venv`.

## Directory Structure

```
backend/
├── core/
│   ├── db.py              # SQLite layer; psycopg2-compatible facade
│   ├── logging.py
│   └── redis_client.py    # optional shared state (cache, rate limit)
├── auth_tokens.py         # lightweight API token middleware + token store
├── factors/
│   ├── market_data.py     # Qlib seam (universe, calendar, expressions, processors)
│   ├── evaluation.py      # Qlib evaluation wrappers
│   ├── seed.py            # Alpha158 demo set (CLI only)
│   ├── routes.py          # router assembly + runtime migrations
│   ├── routes_core.py     # factor CRUD, register, workflow, change log, single register
│   ├── routes_compute.py  # Qlib compute (mounted only when COMPUTE_ENABLED=true)
│   ├── routes_analysis.py # Qlib analysis (mounted only when COMPUTE_ENABLED=true)
│   ├── routes_advanced.py # monitoring: check, check-all, schedules, alerts
│   ├── routes_management.py # filter presets, favorites, workflow
│   ├── routes_ingest.py   # POST /batch, PUT /{name}/ic — cross-project ingest
│   ├── routes_notifications.py
│   └── services.py, config.py, models.py
├── system/                # health, settings
├── dashboard/app.py       # FastAPI entry point (middleware assembly)
└── scripts/               # operator scripts

frontend/vue/src/
├── views/                 # 3 pages: Factors, Health, Settings
├── services/              # API client layer
├── components/            # MainLayout, shared UI
└── router/

data/                      # gitignored
├── alphaforge.db          # SQLite metadata + IC summaries
└── qlib_cn/               # Qlib binary store (local only)

examples/
└── alphagpt_client.py     # reference client: read mining run → POST batch
```

## How it works

### The Qlib seam — `factors/market_data.py`

All market-data access goes through this module. `provider_uri()` resolves from `QLIB_PROVIDER_URI` (required, no fallback) and raises `QlibStoreUnavailable` if absent. Key functions: `get_markets()`, `get_universe()`, `trading_calendar()`, `latest_date()`, `stats()`, `evaluate()`, `forward_returns()`, `apply_processors()`, and for expression provenance `store_fields()`, `referenced_fields()`, `unknown_fields()`, `qlib_version()`.

Frames keep Qlib's native `(instrument, datetime)` index order — that is what `qlib.contrib.eva.calc_ic` and the processors expect. `$close` is the adjusted close; raw price is `$close / $factor`. `$amount` is likewise adjustment-scaled.

### Factors are expressions

A factor row is a name + a Qlib expression (+ optional processors). The single-register endpoint is `POST /api/factor/` (query parameters, not a JSON body). Registration captures the environment it was validated against in `factor_registry.eval_*` — when a factor arrives from another project, or the store is rebuilt, that is what makes a mismatch detectable.

### Cross-project ingest (Phase 2)

Two endpoints form the ingest contract:

- `POST /api/factor/batch` — bulk-register a batch of factors. Carries a `batch_id` for idempotency; same `batch_id` + same factor set returns the prior result, while same `batch_id` + different factor set returns 409.
- `PUT /api/factor/{factor_name}/ic` — push a pre-computed IC summary (and optional `ic_series`). The factor must already exist (call `/batch` first). Same `(factor_name, stock_pool, batch_id)` is a no-op.

Both accept cross-project miner metadata (`source`, `mined_by`, `miner_config_hash`, `tags`) that surfaces on the factor list and detail pages.

### API token auth (Phase 3)

`backend/auth_tokens.py` provides per-project Bearer-token auth. Tokens are SHA-256 hashed; the cleartext is returned once at creation. Two modes:

- **`ALPHAFORGE_API_TOKEN` env var** — single token, all scopes, convenient for dev / CI.
- **DB-backed tokens** (`api_tokens` table) — per-project with explicit scopes (`read`, `register`, `ingest`).

`REQUIRE_API_TOKEN=false` (default) keeps auth permissive for local dev. Set `true` on cloud to reject anonymous requests on `/api/*`.

### Compute gating (Phase 1)

`COMPUTE_ENABLED` env var controls whether Qlib is initialized and whether the Qlib-dependent route modules (`routes_compute`, `routes_analysis`, `routes_advanced`) are mounted. Cloud runs with `false`, local with `true`. The startup log line `Compute: enabled | disabled` makes the mode visible at a glance.

### Evaluation is Qlib's

`factors/evaluation.py` wraps, never reimplements: `calc_ic` (IC and Rank IC series), `calc_long_short_return`, `risk_analysis`. `summarize_ic` only aggregates Qlib's per-date series.

**`qlib.contrib.evaluate.long_short_backtest` is broken in pyqlib 0.9.7** (it passes `pred=` to `get_exchange`, which rejects it). Use `calc_long_short_return` for factor-level long/short. Benchmark data starts 2024-09-18; for benchmark-based backtests before that, pass `benchmark=None`.

### SQLite layer — `core/db.py`

The callers still write PostgreSQL-flavoured SQL. `core/db.py` translates it: `%s`→`?`, `NOW()`→`datetime('now')`, casts and `CONCURRENTLY` stripped, DDL types mapped. `execute_values` accepts both the psycopg2 `(cursor, sql, rows)` form and a plain `(sql, rows)` form. JSONB columns are stored as TEXT and decoded via a column-name registry.

Connections are per-thread (`threading.local`) with WAL and a `busy_timeout`; writes additionally take a module-level lock because the compute `ThreadPoolExecutor` writes concurrently.

### Frontend — 3 pages

| Page | Purpose |
|------|---------|
| **Factors** | Filterable factor list, per-factor detail (expression, IC/ICIR, IC curve, decay, long/short, health), create/edit expressions, trigger compute |
| **因子健康** | IC drift status per factor, alerts and acknowledgement |
| **Settings** | Factor/system settings, Qlib store status, component health |

### Route order (critical)

In `factors/routes.py`, the `routes_ingest` module's `PUT /{factor_name}/ic` and `routes_core` `/{factor_name}` catch-all both key on the same path. The router assembly mounts `routes_ingest` first so the more specific route wins. `routes_advanced`, `routes_analysis`, `routes_compute` are mounted before `routes_core` for the same reason and are gated behind `COMPUTE_ENABLED`.

## Conventions

- **Formatter**: ruff, 100-char lines, double quotes, space indent
- **Type hints**: mypy permissive (`disallow_untyped_defs = false`)
- **Commits**: conventional commits (`feat:`, `fix:`, `docs:`)
- **A-share**: T+1, lot size 100, price limits 10%
- **No comments** unless the WHY is non-obvious
- **No new coupling to the shared Qlib venv** — cloud deployments do not have it.
