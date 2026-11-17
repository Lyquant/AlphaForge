# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

AlphaForge is a **standalone cross-project factor registry and management UI** for A-share equities. It is the **shared registration point** for factors mined by Qlib, AlphaGPT, AlphaGen and other in-house projects.

It does **not** compute market data or evaluate factors. Factor values never exist here; miners push registration metadata and pre-computed IC results, and AlphaForge stores/query/serves them from PostgreSQL.

```
┌─────────────────────────────────────────────────────────┐
│   Miners: Qlib · AlphaGPT · AlphaGen · …                │
│   Emit expression strings + pre-computed IC              │
└─────────────────────────┬───────────────────────────────┘
                          │ POST /api/factor/batch
                          │ PUT  /api/factor/{name}/ic
                          ▼
┌─────────────────────────────────────────────────────────┐
│   AlphaForge                                             │
│   Vue 3 + TS + ECharts (frontend)                        │
│   FastAPI + psycopg3 + PostgreSQL (backend)              │
│   Bearer-token auth, per-project                         │
└─────────────────────────────────────────────────────────┘
```

## Core design principles

1. **A factor is an expression string**, nothing else. Mining-side complexity (AlphaGPT/AlphaGen trees, etc.) is translated into the string at the source; the registry only stores it.
2. **The registry does not evaluate expressions.** It validates only shape (non-empty, contains `$field`). Field-set, engine version and calendar are the mining side's responsibility.
3. **IC is pushed, never recomputed.** `PUT /{name}/ic` writes the summary and optional per-date series; health monitoring is a pure function of those rows.
4. **Factor values are never stored.** Only metadata, IC summaries/series and monitoring history.
5. **Metadata is portable.** Everything lives in PostgreSQL; the registry can be rebuilt by re-running ingest.
6. **Universe = market group** (`all` / `stocks` / `csi300`), supplied by the pusher. Daily frequency only. A-share: T+1, lot 100, ±10% limit.

## Architecture

```
┌────────────────────────────────────┐
│   Frontend (Vue 3 + TS + ECharts)   │  3 pages: Factors, Health, Settings
│   localhost:3001 (dev)              │
└────────────────┬───────────────────┘
                 │ REST /api/* (Bearer-token)
┌────────────────▼───────────────────┐
│   backend/ (FastAPI, :8200)         │  registry API + monitoring + UI
│   PostgreSQL (DATABASE_URL)         │
└────────────────────────────────────┘
```

## Commands

```bash
createdb alphaforge                              # first time
make install                                     # create .venv + install deps
make db-init                                     # apply backend/core/schema.sql (idempotent)
make dev-backend                                 # uvicorn on :8200 (reload)
make seed                                        # register the Alpha158 demo set (idempotent)
cd frontend/vue && npm install && npm run dev     # frontend on :3001
```

### Server deployment

No container images. Run from a project venv under systemd (or any process
supervisor), with PostgreSQL reachable through `DATABASE_URL`:

```bash
python3.11 -m venv .venv && .venv/bin/pip install -e .
cd frontend/vue && npm ci && npm run build && cd ../..
PYTHONPATH=. .venv/bin/uvicorn backend.dashboard.app:app --host 0.0.0.0 --port 8200 --workers 2
```

FastAPI serves `frontend/vue/dist` as the SPA. Schema initialization happens in
the lifespan under an advisory lock, so multiple workers and restarts are safe.
Mint tokens with `PYTHONPATH=. .venv/bin/python scripts/mint_token.py <project>`
against the same `DATABASE_URL`.

### Quality gates

```bash
make lint        # ruff check backend/ scripts/
make format      # ruff format + fix
make typecheck   # mypy backend/
make check       # lint + typecheck
make test        # pytest against alphaforge_test
make clean
```

## Directory Structure

```
backend/
├── core/
│   ├── db.py              # psycopg3 pool, transactions, query helpers
│   ├── schema.sql         # PostgreSQL schema (idempotent, run at startup)
│   ├── logging.py
│   └── redis_client.py    # optional shared state (cache, rate limit)
├── auth_tokens.py         # lightweight API token middleware + token store
├── factors/
│   ├── seed.py            # Alpha158 demo expressions (CLI only)
│   ├── routes.py          # router assembly
│   ├── routes_core.py     # factor CRUD, register, workflow, change log, detail
│   ├── routes_ingest.py   # POST /batch, PUT /{name}/ic — cross-project ingest
│   ├── routes_monitoring.py # drift checks, alerts, schedules
│   ├── routes_management.py # filter presets, favorites, change log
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

scripts/
├── mint_token.py / revoke_token.py
└── tests/

examples/
└── alphagpt_client.py     # reference client: read mining run → POST batch
```

## How it works

### Factors are expressions

A factor row is a name + an expression (+ optional processors). The single-register endpoint is `POST /api/factor/` (query parameters, not a JSON body). No local field validation: the registry has no market-data store.

### Cross-project ingest

Two endpoints form the ingest contract:

- `POST /api/factor/batch` — bulk-register a batch of factors. Carries a `batch_id` for idempotency; same `batch_id` + same factor set returns the prior result, while same `batch_id` + different factor set returns 409.
- `PUT /api/factor/{factor_name}/ic` — push a pre-computed IC summary (and optional `ic_series`). The factor must already exist (call `/batch` first). Same `(factor_name, stock_pool, batch_id)` is a no-op.

Both accept cross-project miner metadata (`source`, `mined_by`, `miner_config_hash`, `tags`) that surfaces on the factor list and detail pages.

### Monitoring is derived from stored IC

`routes_monitoring.py` reads `factor_ic_timeseries` only. It compares a recent window against the full history (mean drift, sign flip, positive ratio) and grades healthy / warning / critical. No Pandas, no local market data.

### API token auth

`backend/auth_tokens.py` provides per-project Bearer-token auth. Tokens are SHA-256 hashed; the cleartext is returned once at creation. Two modes:

- **`ALPHAFORGE_API_TOKEN` env var** — single token, all scopes, convenient for dev / CI.
- **DB-backed tokens** (`api_tokens` table) — per-project with explicit scopes (`read`, `register`, `ingest`).

`REQUIRE_API_TOKEN=false` (default) keeps auth permissive for local dev. Set `true` in production.

### Database layer — `core/db.py`

PostgreSQL only, via `psycopg` 3 + `psycopg_pool`. Public API: `query`, `execute`, `execute_one`, `execute_values`, `transaction`, `_connection`, `init_schema`, `init_pool`, `is_available`, `close`, `aquery`, `DBError`, `TIERS`.

- `DATABASE_URL` is required. The pool is opened in the FastAPI lifespan and closed on shutdown.
- `query()` returns `list[dict]` via `dict_row`. JSONB columns come back as Python dict/list.
- `transaction()` stores its connection in a `ContextVar`; every helper inside the block reuses it, so nested `execute()` joins the transaction. Do **not** call `conn.commit()` inside a transaction body.
- psycopg3 binds `str` as `text`, and PostgreSQL has no `text → timestamptz/date/jsonb/boolean` cast. Pass Python `datetime` for time columns, `Jsonb(obj)` for JSONB (handled by `_adapt_params`), and real booleans. Empty strings must not be written to timestamp columns.
- `execute_values` accepts both `(cursor, sql, rows)` and `(sql, rows)`; `VALUES %s` is expanded explicitly and batched under PostgreSQL's 65535-parameter limit.
- `init_schema()` executes `schema.sql` in one transaction under `pg_advisory_xact_lock`, so concurrent workers are safe. There are no runtime ALTER migrations.

### Frontend — 3 pages

| Page | Purpose |
|------|---------|
| **Factors** | Filterable factor list, per-factor detail (expression, pushed IC/ICIR/coverage, IC series, health), create/edit expressions |
| **因子健康** | IC drift status per factor, alerts and acknowledgement |
| **Settings** | Factor/system settings, PostgreSQL status, component health |

The frontend has no compute/analysis controls and no Qlib card.

### Route order (critical)

In `factors/routes.py`, `routes_ingest` (`PUT /{factor_name}/ic`) and `routes_monitoring` (`/monitoring/*`) must be included before `routes_core`, whose `/{factor_name}` catch-all would otherwise swallow them. Current order: `routes_ingest → routes_monitoring → routes_management → routes_notifications → routes_core`.

## Conventions

- **Formatter**: ruff, 100-char lines, double quotes, space indent
- **Type hints**: mypy permissive (`disallow_untyped_defs = false`)
- **Commits**: conventional commits (`feat:`, `fix:`, `docs:`)
- **A-share**: T+1, lot size 100, price limits 10%
- **No comments** unless the WHY is non-obvious
- **No Qlib / Pandas / NumPy in this service.** The image has no market-data stack; do not add coupling to one.
- **SQL**: write native PostgreSQL; use `%s` placeholders and pass typed Python values (see the database layer notes).

<!-- BEGIN: obsidian-project-rules -->

## Obsidian 记录

本项目在全局 Obsidian 库里留记录。库根：`/Users/lx/PersonaNote`，本项目记录：`10-项目/AlphaForge/AlphaForge.md`。

- **开工**（一次）：`bash ~/PersonaNote/工具/新建项目记录.sh --name "AlphaForge" --desc "<一句话说明>" --path "/Users/lx/quant/AlphaForge"`
- **记录**：只在决策点（影响后续的选择 / 非显而易见的坑 / 可复用的结论）或收尾时写。`bash ~/PersonaNote/工具/追加记录.sh "AlphaForge" "<一行>"`，默认追加到「关键决定」（写配套笔记加 `--file`，换小节加 `--section`）。**没有决策就不写**，别记进度、尝试过程、工具调用。
- **归档**（一次）：`bash ~/PersonaNote/工具/归档项目.sh "AlphaForge" "<说明>"`

细则见 `~/PersonaNote/工具/README.md`。不写密码、密钥等敏感信息。
<!-- END: obsidian-project-rules -->
