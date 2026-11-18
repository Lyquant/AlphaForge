# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

AlphaForge is a **standalone cross-project factor registry and management UI** for A-share equities. It is the **shared registration point** for factors mined by Qlib, AlphaGPT, AlphaGen and other in-house projects.

It does **not** depend on pyqlib. It can evaluate factor expressions itself with a lightweight engine (`backend/factors/engine/`) against daily bars stored in PostgreSQL, and it can also accept pre-computed IC pushed by miners. Factor values are never persisted.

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
2. **Expressions are evaluated locally** by a Qlib-free engine over `date × instrument` pandas panels. The language surface is the 18 Alpha158 operators plus arithmetic/comparisons; unknown operators are rejected.
3. **IC has two sources.** Local compute writes `factor_ic_metrics` / `factor_ic_timeseries`; ingest can push the same rows. Health monitoring reads only the stored series.
4. **Factor values are never stored.** Only metadata, IC summaries/series and monitoring history.
5. **Metadata is portable.** Everything lives in PostgreSQL; the registry can be rebuilt by re-running ingest or compute.
6. **Universe = market group** (`all` / `stocks` / `csi300`). Daily frequency only. A-share: T+1, lot 100, ±10% limit.

## Architecture

```
┌────────────────────────────────────┐
│   Frontend (Vue 3 + TS + ECharts)   │  module-based nav: Factors, Data,
│   localhost:3001 (dev)              │  Indicators, Strategies, Backtest,
│                                    │  Trading, Settings
└────────────────┬───────────────────┘
                 │ REST /api/* (Bearer-token)
┌────────────────▼───────────────────┐
│   backend/ (FastAPI, :8200)         │  registry API + engine + monitoring
│   alphaforge DB (DATABASE_URL)      │  metadata, IC, compute jobs
└────────────────┬───────────────────┘
                 │ read-only
┌────────────────▼───────────────────┐
│   qlib_cn DB (MARKET_DATABASE_URL)  │  daily_bar, stock_basic
└────────────────────────────────────┘
```

### Module map

The first-level rail is the module list; the sidebar holds that module's pages
(`docs/MODULES.md` has the full map and the build order).

| Module | Pages | Status | Backend |
|--------|-------|--------|---------|
| Factors | Factors, Factor Health | implemented | `backend/factors/` |
| Data | Data | implemented | `backend/datafeed/` |
| Indicators | Indicators | implemented | `backend/indicators/` |
| Strategies | Strategies | planned (placeholder) | — |
| Backtest | Backtest | planned (placeholder) | — |
| Trading | Trading | planned (placeholder) | — |
| Settings | Settings | implemented | `backend/system/` |

Strategies, Backtest and Trading follow QuantDinger's functional split
(market data → indicators → strategy → backtest → live trading). Placeholder
pages state the agreed scope honestly instead of pretending the module works.

## Commands

```bash
createdb alphaforge                              # first time
make install                                     # create .venv + install deps
make db-init                                     # apply backend/core/schema.sql (idempotent)
make dev-backend                                 # uvicorn on :8200 (reload)
make seed                                        # register the Alpha158 demo set (idempotent)

# read-only market data
export MARKET_DATABASE_URL=postgresql://user:<password>@localhost:5432/qlib_cn
make seed-membership                             # import the csi300 basket (idempotent)

cd frontend/vue && npm install && npm run dev     # frontend on :3001
```

The application role needs `SELECT` on `public.daily_bar`, `public.stock_basic`
and `public.index_bar` in the market database.

### Server deployment

No container images. Run from a project venv under systemd (or any process
supervisor), with PostgreSQL reachable through `DATABASE_URL`:

```bash
python3.11 -m venv .venv && .venv/bin/pip install -e .
cd frontend/vue && npm ci && npm run build && cd ../..
export DATABASE_URL=postgresql://alphaforge:...@localhost:5432/alphaforge
export MARKET_DATABASE_URL=postgresql://alphaforge:...@localhost:5432/qlib_cn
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
│   ├── market_db.py       # read-only pool for the market database
│   ├── schema.sql         # PostgreSQL schema (idempotent, run at startup)
│   ├── logging.py
│   └── redis_client.py    # optional shared state (cache, rate limit)
├── auth_tokens.py         # lightweight API token middleware + token store
├── factors/
│   ├── engine/            # Qlib-free expression engine
│   │   ├── parser.py, ast.py, evaluator.py, ops.py
│   │   ├── panel.py       # COPY + pivot + LRU panel cache
│   │   ├── universe.py    # all/stocks/csi300
│   │   ├── processors.py, evaluation.py, serialization.py
│   │   └── compute.py     # DB-backed job state + heartbeat/reaper
│   ├── seed.py            # Alpha158 demo expressions (CLI only)
│   ├── routes.py          # router assembly
│   ├── routes_core.py     # factor CRUD, register, workflow, change log, detail
│   ├── routes_ingest.py   # POST /batch, PUT /{name}/ic — cross-project ingest
│   ├── routes_compute.py  # compute jobs and progress
│   ├── routes_analysis.py # analysis and decay
│   ├── routes_monitoring.py # drift checks, alerts, schedules
│   ├── routes_management.py # filter presets, favorites, change log
│   ├── routes_notifications.py
│   └── services.py, config.py, models.py
├── datafeed/              # Data module: TuShare-shaped mirror + providers
│   ├── catalog.py         # dataset catalog (TuShare api, fields, pk, cursor, providers)
│   ├── fields.py          # the 17 adjusted fields + factor chain (single口径)
│   ├── providers/         # baostock, tushare adapters + registry
│   ├── store.py           # mirror + adjusted writes (COPY + upsert), coverage
│   ├── sync.py            # dataset sync engine, watermarks, run history
│   ├── scheduler.py       # the module's own daily scheduler
│   ├── health.py          # coverage + source health + db_health_check()
│   └── routes.py          # /api/data/*
├── indicators/            # Indicators module: technical indicator library
│   ├── catalog.py         # indicator definitions (params, outputs, formula)
│   ├── compute.py         # indicator math over one instrument's bars
│   └── routes.py          # /api/indicator/*
├── system/                # health, settings
├── dashboard/app.py       # FastAPI entry point (middleware assembly)
└── scripts/               # operator scripts

frontend/vue/src/
├── views/                 # one view per page (see the module map below)
├── services/              # API client layer
├── components/            # MainLayout, shared UI
└── router/

scripts/
├── mint_token.py / revoke_token.py
├── seed_market_membership.py
├── parity/                # pyqlib oracle + engine comparison (dev only)
└── tests/

examples/
└── alphagpt_client.py     # reference client: read mining run → POST batch
```

## How it works

### Factors are expressions

A factor row is a name + an expression (+ optional processors). The single-register endpoint is `POST /api/factor/` (query parameters, not a JSON body). Registration checks only shape (non-empty); field availability is resolved by the engine when computing.

### Cross-project ingest

Two endpoints form the ingest contract:

- `POST /api/factor/batch` — bulk-register a batch of factors. Carries a `batch_id` for idempotency; same `batch_id` + same factor set returns the prior result, while same `batch_id` + different factor set returns 409.
- `PUT /api/factor/{factor_name}/ic` — push a pre-computed IC summary (and optional `ic_series`). The factor must already exist (call `/batch` first). Same `(factor_name, stock_pool, batch_id)` is a no-op.

Both accept cross-project miner metadata (`source`, `mined_by`, `miner_config_hash`, `tags`) that surfaces on the factor list and detail pages.

### Local compute engine

`backend/factors/engine/` parses the expression language with a Pratt parser
(`parser.py`), evaluates it over a `date × instrument` pandas panel
(`evaluator.py` / `ops.py`), and computes IC, RankIC, long/short, decay, group
returns and risk (`evaluation.py`).

- Market data comes from `MARKET_DATABASE_URL` via a read-only pool
  (`core/market_db.py`). Panels are loaded with `COPY`, pivoted with numpy,
  cast to **float32** (the Qlib store's precision), and cached per request
  window.
- Rolling operators use `min_periods=1`; `Std` is sample std; `IdxMax/IdxMin`
  are 1-based; `Greater`/`Less` are `np.maximum`/`np.minimum` (not
  comparisons); `>`/`<` are comparisons.
- `Slope/Resi/Rsquare` port pyqlib's incremental OLS with x positions
  `1..window` (newest = window).
- Jobs are recorded in `compute_jobs` with heartbeat and a partial unique index;
  one active job across workers is enforced with an advisory transaction lock.
  `compute_job_logs` holds the progress log. Job writes are fenced by
  `worker_id`, so a reaped/timed-out worker cannot resurrect a job; `enqueue`
  runs the stale-job reaper first.
- Compute endpoints require the `register` scope; progress/job history require
  `read`.
- Analysis reports are persisted in `factor_analysis_cache` (`engine/analysis_cache.py`)
  so the detail view reads from PostgreSQL instead of recomputing. The key is
  (factor, market, forward period, window); expression/processor hashes
  invalidate stale rows. `POST /compute` accepts `with_analysis=true` to
  pre-fill the cache for every factor it computes.
- Parser limits: window/lag ≤ 2500, expression ≤ 4096 chars, nesting errors are
  converted to 400. Unknown functions/fields and unknown processors are
  rejected at registration.
- `Ref(x, 0)` returns the first value (pyqlib semantics). `dropna` is a no-op on
  a wide panel; IC alignment already drops NaN pairs.
- `zscore`, `robust_zscore` and `minmax` fit on the analysis window (there is no
  separate fit window). `process_inf` matches pyqlib: inf → cross-sectional
  finite mean, NaNs untouched.

### Data module — `backend/datafeed/`

The catalog mirrors TuShare's tables and fields (2000-point tier), so switching
the source does not change the schema. BaoStock fills the bars today; TuShare
takes the rest once the token allows it.

- `fields.py` is the **single** implementation of the 17 adjusted fields and the
  factor chain (ported verbatim from the Qlib project's `market_fields.py`).
- A sync writes the mirror layer (TuShare-shaped raw tables) and derives the
  adjusted layer (`daily_bar`) in the same run, so the factor engine and the
  `.bin` exporter keep working unchanged.
- Jobs reuse `backend/core/jobs.py` (claim, `worker_id` fencing, heartbeat,
  reaper, cancel) with `job_type='sync'` — the same table as the compute jobs.
- The scheduler is AlphaForge's own thread (`schedule.time`, default 18:20);
  pg_cron keeps the database-level jobs (VACUUM, health snapshot).
- The application role may stay read-only on the market database; point
  `DATA_WRITE_DATABASE_URL` at a privileged identity for the sync.
- Datasets without an equivalent source stay `blocked` — never substitute a
  static file for point-in-time data.

### Monitoring is derived from stored IC

`routes_monitoring.py` reads `factor_ic_timeseries` only. It compares a recent window against the full history (mean drift, sign flip, positive ratio) and grades healthy / warning / critical.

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

### Frontend — module-based nav

The rail lists modules; the sidebar lists the active module's pages. Icons are
declared once in `MainLayout.vue` (`ICONS`) and reused in both places.

| Page | Purpose |
|------|---------|
| **Factors** | Filterable factor list, per-factor detail (expression, IC/ICIR, IC curve, decay, long/short, health), create/edit expressions, compute buttons and progress |
| **Factor Health** | IC drift status per factor, alerts and acknowledgement |
| **Data** | Dataset catalog, provider status, sync/backfill, run history |
| **Indicators** | Technical indicator library: pick an indicator and instrument, chart K-line + indicator + volume |
| **Strategies** | Planned module: factor/indicator → position rules |
| **Backtest** | Planned module: historical simulation, metrics, trades |
| **Trading** | Planned module: paper/live accounts, orders, positions |
| **Settings** | Factor/system settings, PostgreSQL and market-data status |

The analysis panel caches reports for 10 minutes; `recompute=true` bypasses the
cache. The market selector drives both analysis and compute.

### Indicators module — `backend/indicators/`

The technical-indicator library is deliberately **outside** the factor engine:
the engine's operator set is pinned to Qlib semantics by the parity gate, while
indicators follow TDX conventions (recursive `SMA(X,N,M)`, Wilder smoothing,
KDJ/PSY A-share definitions).

- `catalog.py` declares every indicator: key, category, parameters, outputs,
  panel (overlay or subpanel) and formula. The UI builds its parameter form
  from the catalog, so adding an indicator needs no frontend change.
- `compute.py` computes over one instrument's adjusted bars: MA, EMA, WMA,
  BOLL, MACD, RSI, KDJ, WR, CCI, ROC, PSY, MFI, BIAS, ATR, STD, OBV, Volume MA.
  `STD` is a population standard deviation; `RSI`/`ATR` use Wilder smoothing;
  `KDJ` uses TDX recursive smoothing.
- `GET /api/indicator/catalog`, `/symbols`, `/values` (all `read` scope).
  `/values` returns the bars it computed from, so the page can draw candles
  next to the indicator.


### Route order (critical)

In `factors/routes.py`, `routes_ingest` (`PUT /{factor_name}/ic`),
`routes_monitoring` (`/monitoring/*`), `routes_analysis` (`/analysis`) and
`routes_compute` (`/compute/*`) must be included before `routes_core`, whose
`/{factor_name}` catch-all would otherwise swallow them. Current order:
`routes_ingest → routes_monitoring → routes_management → routes_notifications →
routes_analysis → routes_compute → routes_core`.

## Conventions

- **Formatter**: ruff, 100-char lines, double quotes, space indent
- **Type hints**: mypy permissive (`disallow_untyped_defs = false`)
- **Commits**: conventional commits (`feat:`, `fix:`, `docs:`)
- **A-share**: T+1, lot size 100, price limits 10%
- **No comments** unless the WHY is non-obvious
- **No pyqlib in this service.** The engine uses pandas/numpy directly; do not add Qlib imports or a Qlib venv dependency.
- **Market data is read-only.** Never write to the `qlib_cn` database; use `core/market_db.py`.
- **Engine parity matters.** Any change to `ops.py`/`evaluation.py` should be checked with `make test-parity` against the pyqlib oracle.
- **SQL**: write native PostgreSQL; use `%s` placeholders and pass typed Python values (see the database layer notes).
- **Data writes** go through `backend/datafeed/store.py`; the factor engine stays read-only on the market database.

<!-- BEGIN: obsidian-project-rules -->

## Obsidian 记录

本项目在全局 Obsidian 库里留记录。库根：`/Users/lx/PersonaNote`，本项目记录：`10-项目/AlphaForge/AlphaForge.md`。

- **开工**（一次）：`bash ~/PersonaNote/工具/新建项目记录.sh --name "AlphaForge" --desc "<一句话说明>" --path "/Users/lx/quant/AlphaForge"`
- **记录**：只在决策点（影响后续的选择 / 非显而易见的坑 / 可复用的结论）或收尾时写。`bash ~/PersonaNote/工具/追加记录.sh "AlphaForge" "<一行>"`，默认追加到「关键决定」（写配套笔记加 `--file`，换小节加 `--section`）。**没有决策就不写**，别记进度、尝试过程、工具调用。
- **归档**（一次）：`bash ~/PersonaNote/工具/归档项目.sh "AlphaForge" "<说明>"`

细则见 `~/PersonaNote/工具/README.md`。不写密码、密钥等敏感信息。
<!-- END: obsidian-project-rules -->
