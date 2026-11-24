# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

AlphaForge is a **standalone cross-project factor registry and management UI**. A-share equities are the default and deepest market, but the data layer is multi-asset — US equities, FX and futures/metals are ingestible today, crypto and HK are declared and waiting on a provider. It is the **shared registration point** for factors mined by Qlib, AlphaGPT, AlphaGen and other in-house projects.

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
6. **`market` is the asset class, `universe` is the stock pool.** `market` ∈
   `cn_a / us / hk / crypto / forex / futures`; `universe` ∈ `all / stocks /
   csi300 / us_large_cap / …`. The pair plus `interval` identifies every panel:
   strategies and backtests run on `1d`, while the chart also serves `1m`–`1H`
   (crypto: `4H`/`1w`). Trading rules (T+1, lot size, price
   limits, costs, bars per year) come from `MarketSpec`, never from hardcoded
   constants: A-share is T+1 with lot 100 and ±10% limits, US has lot 1 and no
   limits, crypto is fractional and 24/7.

## Architecture

```
┌────────────────────────────────────┐
│   Frontend (Vue 3 + TS + ECharts)   │  module-based nav: Markets (chart +
│   localhost:3001 (dev)              │  indicators), Factors, Strategies,
│                                    │  Trading, Tasks, Settings
└────────────────┬───────────────────┘
                 │ REST /api/* (Bearer-token)
┌────────────────▼───────────────────┐
│   backend/ (FastAPI, :8200)         │  registry API + engine + monitoring
│   alphaforge DB (DATABASE_URL)      │  metadata, IC, compute jobs,
│                                    │  market_bars + market_instruments
└────────────────┬───────────────────┘
                 │ read-only (cn_a daily bars)
┌────────────────▼───────────────────┐
│   market DB (MARKET_DATABASE_URL)   │  daily_bar, stock_basic
└────────────────────────────────────┘
```

Bar reads dispatch on the market: `cn_a` + `1d` reads the `daily_bar` store
(17 back-adjusted fields); every other market/interval reads `market_bars` in
AlphaForge's own database. The application path never writes to the market
database; the Data module's sync uses a separate write identity.

### Module map

The first-level rail is the module list; the sidebar holds that module's pages
(`docs/MODULES.md` has the full map and the build order).

| Module | Pages | Status | Backend |
|--------|-------|--------|---------|
| Factors | Library, **screener**, **mining runs**, **factor pools**, health; compute jobs live in Tasks | implemented | `backend/factors/` |
| Markets | **Chart** (multi-indicator workbench, indicator styles, replay, alerts drawer, strategy overlays, Python indicators, TradingView library), Watchlist | implemented | `backend/markets/`, `backend/indicators/`, `backend/runtime/` |
| Data | UI: Settings → Data management; legacy `/data` redirects | implemented | `backend/datafeed/` |
| Strategies | All strategies, All backtests, Parameter sweeps, **Portfolios**, Python strategies (modal); per-strategy Overview / Source & versions / Deployments / Backtests / Activity | implemented | `backend/strategies/`, `backend/backtest/`, `backend/runtime/` |
| Trading | Operations, Instances, Orders, Plans, Activity, Accounts; broker connections live in Settings | implemented (paper only) | `backend/trading/` |
| Settings | General, Factor defaults, Data (incl. **Data quality** and **Instrument coverage**), Connections, System & Health | implemented | `backend/system/`, `backend/datafeed/`, `backend/markets/` |
| Tasks | All tasks, job batches | implemented | `backend/core/` |
| Backtest | UI now Strategies → Results / Parameter sweeps (`/strategies/results`); legacy `/backtest` redirects | implemented | `backend/backtest/` |

Strategies, Backtest and Trading follow QuantDinger's functional split
(market data → indicators → strategy → backtest → live trading). Trading is
paper-only: no broker adapter exists, and a live one would have to be written
explicitly rather than enabled by a flag.

The frontend rail is now 7 areas (Home, Markets, Factors, Strategies, Trading,
Tasks, Settings). Indicators are not a first-level module: they belong to the
market chart, so the indicator library, custom formulas and signal alerts are
reached from the chart (library dialog / drawer) and `/indicators` URLs redirect
to `/markets`. Backtest is a Strategies sub-page, broker connections live under
Trading, and Data is a Settings group (data management, not data querying);
the backend packages above are unchanged. `docs/MODULES.md` tracks the phase
progress and redirects.

### Platform capabilities

Borrowed from QuantDinger's research-to-execution surface, at a single-team,
PostgreSQL-only scale:

| Capability | Where | Notes |
|---|---|---|
| Strategy source versions | `strategy_source_versions`, `strategies/versions.py` | Every create/update appends a version; restore re-compiles and records a new version. |
| Factor pools | `factor_pools`/`factor_pool_members`/`factor_pool_versions`, `factors/pools.py` | A weighted factor set scoped to a market/universe/interval; strategies can use `engine=pool` with a pinned pool version. |
| Mining runs | `factor_registry.batch_id/source/mined_by`, `factors/routes_mining.py` | Read-only batches pushed by Qlib/AlphaGPT/AlphaGen; `/api/factor/mining/runs`. |
| Screener | `factors/routes_screen.py`, `/api/factor/screen` | Rank one expression/factor over the latest cross-section. |
| Strategy portfolios | `strategy_portfolios`/`strategy_portfolio_members`, `strategies/portfolios.py` | Weighted combinations of completed backtest equity curves; `/api/strategy/portfolios`. |
| Strategy instances | `strategy_instances`, `strategies/instances.py` | A source version deployed to a market/account/mode; backtest and paper trading pin it. |
| Order lifecycle | `trade_order_intents`, `trade_orders`, `trade_fills`, `strategy_positions` | intent → pending → partial/filled/cancelled; account and strategy positions are separate. |
| Paper matching | `trading/matcher.py`, `/api/trading/accounts/{id}/match` | Pending orders fill on the next bar's open, with limits, participation caps, reservations and expiry. |
| Plan modes | `notify_only / paper / paper_pending` | `paper_pending` submits orders for the matcher instead of filling inside the request. |
| Indicator versions | `custom_indicator_versions`, `custom.py` | Every formula update appends a version; alerts bind to the version at creation. |
| Templates | `strategies/templates.py`, `GET /api/strategy/templates` | Momentum, reversal, MA cross, breakout, RSI. |
| Authoring contract | `strategies/contracts.py`, `GET /api/strategy/contract` | Machine-readable API surface; the editor renders it. |
| Strategy logs / notifications | `strategies/activity.py`, `strategy_logs`, `strategy_notifications` | Backtest/paper steps write logs; failures and fills notify. |
| Equity snapshots | `strategy_equity_snapshots`, `trading/snapshots.py` | One row per paper step; `GET /api/trading/accounts/{id}/equity`. |
| Rebalance plans | `rebalance_plans`, `rebalance_plan_orders`, `trading/plans.py` | `planned → approved → executed`; per-order rows track filled/skipped/notified. |
| Portfolio plans | `portfolio_plans`, `portfolio_plan_legs`, `trading/portfolio_plans.py` | One header, one account-level plan per leg; approval and best-effort execution. |
| Broker adapters | `trading/adapters.py` | `BrokerAdapter` boundary; paper implemented, live must be written explicitly. |
| Position reservations | `position_reservations`, `trading/reservations.py` | Reserved shares are never sold by a paper step. |
| Indicator signal alerts | `indicator_alerts`, `indicator_alert_events`, `indicators/alerts.py` | Version-bound single-symbol or universe alerts; 1–4 AND/OR conditions; scheduler and in-app notifications. |
| User Python scripts | `python_scripts`, `script_runs`, `script_alerts`, `backend/runtime/` | Sandboxed indicator and strategy scripts with versions, validation, activation, backtests and per-run alerts; process isolation by default, optional bubblewrap. |
| TradingView library | `tradingview_scripts`, `indicators/tradingview.py` | Captured community/built-in catalog (288 scripts) metadata only (no Pine source stored); `tradingview_ports.py` maps supported scripts onto built-ins so they can be charted. |
| Experiment ledger | `experiment_ledger`, `backend/ledger/` | One row per backtest run with human verdict/notes; `make ledger-collect` / `ledger-summary`. |
| Trading runtime | `scripts/run_trader.py`, `trading/runtime.py` | Enqueues a deduplicated `trading_tick`; workers match orders and plan due instances (`AUTO_PLAN_MODE`, default `paper_pending`). |
| Instance schedule | `strategy_instances.next_run_at`, `config.schedule_time` | Weekday HH:MM (default 18:30); start pauses/stops the schedule. |
| Indicator scheduler | `INDICATOR_ALERT_SCHEDULER_SECONDS` | Due alerts are checked in the app lifespan (0 disables). |
| Watchlist | `watchlist`, `markets/watchlist.py` | Cross-market symbols. |
| Data quality | `markets/health.py`, `GET /api/markets/{market}/quality` | Coverage, missing/stale bars, zero-volume days and bad adjustment factors for a universe window. |
| Idempotency keys | `idempotency_keys`, `core/idempotency.py` | `Idempotency-Key` header on backtest run, trading step and agent writes. |
| Event outbox | `event_log`, `core/events.py` | PostgreSQL stand-in for Kafka; strategy/plan/trading events. |
| Agent Gateway | `backend/agent/routes.py`, `/api/agent/v1` | Contract, compile, save source, submit backtest, read job. |
| MCP server | `mcp_server/server.py` | Seven stdio tools over the Agent Gateway (`mcp>=2`). |
| Worker mode | `WORKER_MODE=external`, `scripts/run_worker.py` | API enqueues only; workers claim any job type from the DB. |
| CI | `.github/workflows/ci.yml` | Postgres service, lint, typecheck, `make test-ci`, frontend build. |
| Schema version | `schema_migrations`, `core/schema_version.py`, `scripts/migrate.py` | Explicit deploy step; readiness fails on a stale version. |
| Readiness / metrics | `/health/ready`, `/api/system/metrics`, `core/metrics.py` | DB, schema, market DB, worker heartbeat; Prometheus text. |
| Backup / DR | `scripts/backup_db.sh`, `scripts/restore_db.sh`, `deploy/alphaforge-backup.*` | Nightly `pg_dump -Fc`, offsite optional, documented RPO/RTO. |
| Token lifecycle | `expires_at`, `scripts/mint_token.py --days`, `scripts/rotate_token.py` | Expiring tokens and atomic rotation. |
| Retention | `core/retention.py`, `scripts/purge.py` | Daily purge with an advisory lock; windows in `POLICIES`. |
| Shared rate limit | `RATE_LIMIT_BACKEND=postgres`, `rate_limit_counters` | Multi-worker safe; keyed by project + client bucket. |
| Request IDs | `RequestIDMiddleware` | Inbound `X-Request-ID` echoed; present on auth/limit denials. |
| Production runbook | `docs/PRODUCTION.md`, `prod.env.example` | Topology, deploy/rollback, backups, alerts, incident steps. |

## Commands

```bash
createdb alphaforge                              # first time
make install                                     # create .venv + install deps
make db-init                                     # apply backend/core/schema.sql (idempotent)
make dev-backend                                 # uvicorn on :8200 (reload)
make seed                                        # register the Alpha158 demo set (idempotent)

# read-only market data
export MARKET_DATABASE_URL=postgresql://user:<password>@localhost:5432/alphaforge_market
make seed-membership CSI300_FILE=/path/to/csi300.txt   # import the csi300 basket (idempotent)

# non-A-share bars (US / forex / futures) into the app database
.venv/bin/python scripts/sync_market_bars.py --market crypto --list --limit 20
.venv/bin/python scripts/sync_market_bars.py --market crypto --symbols BTC/USDT,ETH/USDT --start 2025-01-01
.venv/bin/python scripts/sync_market_bars.py --market us --list --limit 200
.venv/bin/python scripts/sync_market_bars.py --market us --symbols AAPL,MSFT --start 2023-01-01

cd frontend/vue && npm install && npm run dev     # frontend on :3001

# separate workers (production): API enqueues only
WORKER_MODE=external PYTHONPATH=. .venv/bin/python -m uvicorn backend.dashboard.app:app --port 8200
PYTHONPATH=. .venv/bin/python scripts/run_worker.py --types backtest          # repeat per CPU
PYTHONPATH=. .venv/bin/python scripts/run_worker.py --types sync,market_sync,indicator_alerts
PYTHONPATH=. .venv/bin/python scripts/run_worker.py --once                    # drain and exit

# separate paper trading scheduler (optional): enqueues a deduplicated tick
PYTHONPATH=. .venv/bin/python scripts/run_trader.py

# MCP server (stdio) for an agent client
PYTHONPATH=. .venv/bin/python -m mcp_server.server
```

The application role needs `SELECT` on `public.daily_bar`, `public.stock_basic`
and `public.index_bar` in the market database.

### Server deployment

No container images. Run from a project venv under systemd (or any process
supervisor), with PostgreSQL reachable through `DATABASE_URL`:

```bash
python3 -m venv .venv && .venv/bin/pip install -e .
cd frontend/vue && npm ci && npm run build && cd ../..
export DATABASE_URL=postgresql://alphaforge:...@localhost:5432/alphaforge
export MARKET_DATABASE_URL=postgresql://alphaforge:...@localhost:5432/alphaforge_market
PYTHONPATH=. .venv/bin/uvicorn backend.dashboard.app:app --host 0.0.0.0 --port 8200 --workers 2
```

FastAPI serves `frontend/vue/dist` as the SPA. Schema initialization happens in
the lifespan under an advisory lock in dev; `SCHEMA_AUTO_INIT=false`
(production default) makes startup verify the recorded version only, with
`scripts/migrate.py` owning DDL.
Mint tokens with `PYTHONPATH=. .venv/bin/python scripts/mint_token.py <project>`
against the same `DATABASE_URL`.

### Quality gates

```bash
make lint        # ruff check backend/ scripts/
make format      # ruff format + fix
make typecheck   # mypy backend/
make check       # lint + typecheck
make test        # pytest against alphaforge_test (needs the market DB)
make test-ci     # unit subset; excludes market-dependent integration tests
make lock        # regenerate requirements.lock
make clean
```

Operations:

```bash
PYTHONPATH=. .venv/bin/python scripts/migrate.py   # explicit schema step
PYTHONPATH=. .venv/bin/python scripts/purge.py     # retention pass
PYTHONPATH=. .venv/bin/python scripts/backfill_trade_fills.py --apply  # reconstruct legacy fills
PYTHONPATH=. .venv/bin/python scripts/backfill_audit_instances.py  # link legacy audit to instances
scripts/backup_db.sh                               # pg_dump -Fc + retention
scripts/restore_db.sh backups/alphaforge-*.dump    # restore + migrate
PYTHONPATH=. .venv/bin/python scripts/rotate_token.py <token> --days 90
k6 run -e BASE_URL=http://127.0.0.1:8200 scripts/load_test.js
```

## Directory Structure

```
backend/
├── core/
│   ├── db.py              # psycopg3 pool, transactions, query helpers
│   ├── market_db.py       # read-only pool for the market database
│   ├── schema.sql         # PostgreSQL schema (idempotent, run at startup)
│   ├── logging.py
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
│   ├── routes_pools.py    # factor pools + versions + evaluation
│   ├── routes_mining.py   # mining runs (batch_id / source aggregates)
│   ├── routes_screen.py   # cross-sectional screener
│   └── services.py
├── markets/               # multi-asset core: spec, instruments, bars, universes
│   ├── spec.py            # MarketSpec registry (rules, fields, intervals)
│   ├── instruments.py     # market_instruments, instrument_id
│   ├── bars.py            # source dispatch, wide panels, raw execution bars
│   ├── store.py           # the only writer for market_bars
│   ├── universes.py       # named pools + membership
│   ├── quotes.py          # realtime quote feeds + snapshots (Eastmoney/Binance)
│   ├── providers/         # eastmoney (us/forex/futures)
│   └── routes.py          # /api/markets/*
├── datafeed/              # Data module: TuShare-shaped mirror + providers
│   ├── catalog.py         # dataset catalog (TuShare api, fields, pk, cursor, providers)
│   ├── fields.py          # the 17 adjusted fields + factor chain (single口径)
│   ├── providers/         # baostock, tushare adapters + registry
│   ├── store.py           # mirror + adjusted writes (COPY + upsert), coverage
│   ├── sync.py            # dataset sync engine, watermarks, run history
│   ├── scheduler.py       # the module's own daily scheduler
│   ├── health.py          # coverage + source health + db_health_check()
│   └── routes.py          # /api/data/*
├── runtime/               # sandboxed user Python indicators and strategies
│   ├── registry.py        # python_scripts + versions/runs/alerts
│   ├── sandbox.py         # spawned child, rlimits, optional bwrap, quotas
│   ├── service.py         # definition/run/payload for indicator scripts
│   ├── strategy_service.py
│   └── routes.py, strategy_routes.py
├── ledger/                # experiment ledger collector + summary
├── indicators/            # Indicators module: technical indicator library
│   ├── catalog.py         # indicator definitions (params, outputs, formula)
│   ├── tradingview.py     # captured TradingView catalog + ports
│   ├── compute.py         # indicator math over one instrument's bars
│   ├── custom.py          # custom formula definitions + versions
│   ├── alerts.py          # version-bound signal alerts + scheduler
│   └── routes.py          # /api/indicator/*
├── strategies/            # Strategies module: source → instance → position rule
│   ├── spec.py            # StrategySpec, Selection, Constraints, CostModel
│   ├── signals.py         # rebalance dates, selection, weighting, caps
│   ├── service.py         # source registry + compute_signal()
│   ├── code_runtime.py    # validate/compile/execute user Python
│   ├── sandbox.py         # spawned child, scrubbed env, timeout
│   ├── versions.py        # source versions + restore
│   ├── instances.py       # deployed instances, lifecycle, pinned versions
│   ├── templates.py       # starter strategies
│   ├── contracts.py       # authoring contract
│   ├── activity.py        # logs + notifications
│   └── routes.py          # /api/strategy/*
├── backtest/              # Backtest module: daily simulation
│   ├── engine.py          # execution loop (T+1, lots, limits, costs)
│   ├── metrics.py         # returns, Sharpe, drawdown, alpha/beta
│   ├── runner.py          # job, persistence (runs/equity/trades)
│   └── routes.py          # /api/backtest/*
├── trading/               # Trading module: paper accounts and execution
│   ├── service.py         # accounts, positions, orders, fills, audit
│   ├── runner.py          # one rebalance step against raw prices
│   ├── plans.py           # plan → per-order rows → execute
│   ├── reservations.py    # manual inventory protection
│   ├── snapshots.py       # equity snapshots
│   └── routes.py          # /api/trading/*
├── agent/                 # Agent Gateway (/api/agent/v1)
├── system/                # health, settings
├── dashboard/app.py       # FastAPI entry point (middleware assembly)
└── scripts/               # operator scripts

frontend/vue/src/
├── views/                 # one view per page (see the module map below)
├── navigation.ts          # module → submodule menu config
├── services/              # API client layer (factors/data/markets/indicators/
│                          #   strategies/backtest/trading/jobs/system)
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

### Job queue and workers

`compute_jobs` is a durable multi-lane queue, not a single-active-slot table.
The old `uq_compute_active_job (slot)` index is dropped; capacity is per job
type (`JOB_CONCURRENCY_*`), and workers claim with `FOR UPDATE SKIP LOCKED`
under a short advisory lock (`claim_next`).

- **Worker processes** (`scripts/run_worker.py --types … --concurrency …`)
  claim jobs and dispatch through `backend/core/worker.py`. One process runs
  one job at a time by default; start several processes for CPU-bound
  backtests. The API only enqueues in production (`WORKER_MODE=external`);
  inline mode keeps a one-thread executor for development.
- **Job rows** carry `priority`, `attempts/max_attempts`, `available_at`,
  `dedupe_key`, `parent_id`, `project` and a `result` JSONB. `JobContext`
  wraps progress, logs, cancellation and fenced finish/retry.
- **Batches** (`job_batches`) group parameter-sweep backtests. `POST
  /api/backtest/batch` expands a `{key: [values]}` grid (cap `BATCH_MAX_RUNS`,
  default 200), creates one child job per combination and records each run's
  overrides in `backtest_runs.params/batch_id`.
- **Task Center**: `GET /api/jobs`, `/summary`, `/{id}`, `/{id}/logs`,
  `/{id}/cancel|retry`, `/batches` (router `backend/core/job_routes.py`). The
  Vue `/tasks` page polls the summary once and shows every module's jobs.
- **Schedulers** (data sync, indicator alerts, retention, health) use
  `backend/core/leader.py` session advisory locks, so multiple uvicorn workers
  do not run the same loop. Indicator alerts additionally lease due rows with
  `FOR UPDATE SKIP LOCKED`.
- **Trading** runs `trading_tick` as a deduplicated job; instances are claimed
  with a lease (`instances.claim_due`), so two traders cannot plan one instance
  twice. `/accounts/{id}/run`, `/match`, `/tick` and `/plans/{id}/execute`
  return `202 {job_id}` by default (`?sync=true` keeps the old synchronous
  behaviour for tests and scripts).
- `reclaim_stale_jobs` is scoped by job type and re-queues attempts below
  `max_attempts`; queued jobs expire only after `JOB_QUEUE_TTL_HOURS` (24h).
- Env defaults: `JOB_CONCURRENCY_BACKTEST=4`, `..._FACTOR=2`, `..._SYNC=1`,
  `..._MARKET_SYNC=1`, `..._INDICATOR=2`, `..._TRADING=1`, `..._PREVIEW=2`,
  `JOB_PROJECT_CONCURRENCY=8`, `JOB_MAX_QUEUE_PER_PROJECT=500`. Workers should
  run with `DB_POOL_MAX_SIZE=4`; the `run_worker.py` script sets it.

### Factors are expressions

A factor row is a name + an expression (+ optional processors). The single-register endpoint is `POST /api/factor/` (query parameters, not a JSON body). Registration checks only shape (non-empty); field availability is resolved by the engine when computing.

### Cross-project ingest

Two endpoints form the ingest contract:

- `POST /api/factor/batch` — bulk-register a batch of factors. Carries a `batch_id` for idempotency; same `batch_id` + same factor set returns the prior result, while same `batch_id` + different factor set returns 409.
- `PUT /api/factor/{factor_name}/ic` — push a pre-computed IC summary (and optional `ic_series`). The factor must already exist (call `/batch` first). Same `(factor_name, market, universe, batch_id)` is a no-op.

Both accept cross-project miner metadata (`source`, `mined_by`, `miner_config_hash`, `tags`) that surfaces on the factor list and detail pages.

### Local compute engine

`backend/factors/engine/` parses the expression language with a Pratt parser
(`parser.py`), evaluates it over a `date × instrument` pandas panel
(`evaluator.py` / `ops.py`), and computes IC, RankIC, long/short, decay, group
returns and risk (`evaluation.py`).

- Market data comes from `MARKET_DATABASE_URL` via a read-only pool
  (`core/market_db.py`). Panels are loaded with `COPY`, pivoted with numpy,
  cast to **float32** (the bar store's precision), and cached per request
  window.
- Rolling operators use `min_periods=1`; `Std` is sample std; `IdxMax/IdxMin`
  are 1-based; `Greater`/`Less` are `np.maximum`/`np.minimum` (not
  comparisons); `>`/`<` are comparisons.
- `Slope/Resi/Rsquare` port pyqlib's incremental OLS with x positions
  `1..window` (newest = window).
- Jobs are recorded in `compute_jobs` with heartbeat and claimed through the
  shared queue (`JOB_CONCURRENCY_FACTOR`, `FOR UPDATE SKIP LOCKED`).
  `compute_job_logs` holds the progress log. Job writes are fenced by
  `worker_id`, so a reaped/timed-out worker cannot resurrect a job.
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

### Markets — `backend/markets/`

The multi-asset core: everything that decides *which* bars to read and *how*
to trade them lives here, so the factor engine, backtest and paper trading
share one definition.

- `spec.py` — `MarketSpec` per market: label, currency, timezone, intervals,
  fields, symbol regex, lot size, fractional flag, price limits, T+1, bars per
  year, default cost model, universes, providers, and a status
  (`live` = readable now, `ingestible` = a provider can fill it, `planned` =
  no provider on this machine). `get_market` rejects a universe name passed as
  a market with a message that says so.
- `instruments.py` — `market_instruments`; `instrument_id = "market:SYMBOL"`
  (e.g. `us:AAPL`, `forex:EURUSD`). Upsert, search, per-market counts.
- `bars.py` — `load_frame` (COPY from either source into a long frame),
  `wide_panel` (float32 `date × symbol` panels), `raw_bars` (unadjusted prices
  plus tradability flags for execution), `coverage`, `latest_bar_date`. A
  cache keyed by (market, interval) holds the latest date; clear it after a
  backfill in the same process.
- `store.py` — the only writer for `market_bars` (`upsert_bars`,
  `write_frame`, `apply_retention`). `factor` defaults to 1.0, and intraday
  intervals expire per `RETENTION_DAYS`; daily bars are kept forever.
- `universes.py` — `market_universes` / `universe_membership`; `resolve`
  returns the symbol list for (market, universe, interval, window). `all`
  means "every symbol with bars in the window" and is never stored.
- `quotes.py` — realtime quote feeds, deliberately separate from broker
  connections. `quote_feeds` stores market/provider/interval/endpoint,
  `credential_env` (the variable name, never the value), enable flag and last
  status. Providers: Eastmoney (one snapshot per symbol, scaled by the venue's
  `f59` precision), Sina (`hq.sinajs.cn`, GBK + Referer), Tencent
  (`qt.gtimg.cn`, GBK) for A-shares, and Binance
  (`data-api.binance.vision`) for crypto, with Gate.io as the fallback. On startup `seed_defaults()` creates
  one enabled feed per market when that market has none: cn_a/us/hk/forex/
  futures use Eastmoney, crypto uses Binance. Set
  `SEED_DEFAULT_QUOTE_FEEDS=false` to disable the seed (tests do). Results are
  cached for 3 s
  and failures are isolated per symbol and recorded on the feed. `GET /api/markets/feeds`
  (CRUD), `POST /feeds/{id}/check` and `GET /api/markets/quote` expose it.
  Paper valuation and the manual “Rebalance at close” action use these quotes
  when a feed is enabled; the scheduled `paper_pending` matcher still fills at
  the next daily bar's open so it stays comparable to the backtest.
- `history.py` — configurable **backtest** bar sources, separate from
  `quote_feeds`. `history_feeds` stores market/provider/interval/symbols/limit/
  lookback; defaults (seeded on startup unless `SEED_DEFAULT_HISTORY_FEEDS=false`)
  are A-share via the Data module (BaoStock), US/HK/FX/futures via Eastmoney,
  crypto via Binance. `POST /api/data/history-feeds/{id}/sync` runs a
  `market_sync` job in `compute_jobs`; A-share delegates to the Data module
  dataset sync. Configured in Settings → Data / Data module under
  “Historical data”. Backtests read only the resulting `daily_bar` /
  `market_bars`; they never read quote feeds.
- `providers/binance.py` — crypto spot daily bars and 24h quotes from
  `data-api.binance.vision` (the main `api.binance.com` host is blocked from
  this network, the public market-data host is not). Symbols map between
  `BTC/USDT` and `BTCUSDT`; no API key is used. `providers/gate.py` is the
  free fallback (`api.gateio.ws` spot candles/tickers) for both history and
  realtime quotes when Binance fails.
- `providers/eastmoney.py` — US, FX and futures/metals daily bars. `fqt=2`
  comes back backed-adjusted to inception, so the provider rebases it onto the
  latest raw close (front-adjusted): returns are unchanged and quotes read in
  today's money. Venue ids: 105 NASDAQ, 106 NYSE, 107 AMEX, 119 FX, 101 COMEX,
  102 NYMEX, 103 CBOT. The endpoint is unofficial — failures are isolated per
  symbol and reported, never written as partial data.
- `routes.py` — `GET /api/markets/catalog` (markets, universes, intervals,
  coverage, instrument counts), `/{market}/instruments`, `/{market}/coverage`,
  `/{market}/universes`. The frontend builds every market selector from this.
- `quality.py` — write-time validation shared by every `market_bars` writer.
  `prepare_rows` drops all-null OHLC placeholder rows, fills close-only rows,
  rejects non-positive OHLC, `high < low`, a high/low that excludes open/close,
  negative volume/amount, `factor <= 0` and `pre_close <= 0`, deduplicates on
  `(instrument_id, interval, ts)` keeping the last row, and normalizes daily
  stamps to UTC midnight. `BarValidationError` is for configuration mistakes;
  bad venue rows are counted and skipped, never written partially.
  A-share writes get the equivalent `_clean_adjusted` pass in
  `datafeed/store.py`. `scripts/check_data_quality.py` audits the stored bars.

The bar convention is the same in every market, and the backtest/trading
layers depend on it: daily `ts` at 00:00 UTC; `close`/`open`/`high`/`low` and
`pre_close` are adjusted, `raw_*` are unadjusted, `factor = close / raw_close`;
`volume` is raw while `amount` is adjusted (`amount / volume` = adjusted VWAP);
`pct_chg` is a percentage. Eastmoney rebases its back-adjusted series to the
latest raw close and scales `amount`/`pre_close` by the factor for this reason.

`scripts/sync_market_bars.py --market us|forex|futures|crypto [--list]
[--symbols …] [--universe …] [--start …]` seeds instruments and syncs bars
into `market_bars`. Crypto uses Binance public market data
(`data-api.binance.vision`); `--list` seeds USDT spot pairs and `--symbols
BTC/USDT,ETH/USDT` syncs klines. The catalog reports crypto as `ingestible`
once bars exist.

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

Scopes: `read`, `register` (legacy coarse write scope), `ingest`, `data`
(Data module writes), `trade`, plus module write scopes `factor:write`,
`strategy:write`, `backtest:run` and `indicator:write`. The module scopes fall
back to `register`, so existing tokens keep working.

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

The rail lists modules; the sidebar is the **module's function menu** (Chart /
Watchlist for Markets, Factor library / Screener / Mining runs / Factor pools /
Factor health for Factors, All strategies / Backtests / Portfolios for
Strategies, Accounts / Orders & audit / Plans for Trading, …). Entity selection and browsing live in
the page body as searchable, server-paginated tables, so the menu stays small as
each module gains features. Query views (`?view=custom`, `?view=orders`) select
a menu item and scroll/set the matching page section.

- every module has the middle menu, so the module → submodule relationship is
  always visible; Home/Markets/Data/Tasks expose their sections there too
  (`Home → Overview`, `Markets → Chart / Watchlist`,
  `Factors → Factor library / Screener / Mining runs / Factor pools / Factor health`,
  `Strategies → All strategies / Backtests / Parameter sweeps / Portfolios`,
  `Trading → Operations / Instances / Orders / Plans / Activity / Accounts`,
  `Tasks → All tasks / Job batches`). The indicator library and signal alerts live
  inside the chart (dialog/drawer) and have no menu entry of their own;
- a selected entity replaces the menu with its detail pages: Strategies swaps
  to Overview / Source & versions / Deployments / Backtests / Activity for `?id=…`, and Factors opens `?factor=…` on
  a single page (overview, IC analysis, health); entity details are URL-driven
  (`?id/run/job/order/plan/batch/factor/dataset/alert/version`);
- the create action belongs to the page header (`+ New strategy`, `+ New
  account`), not to the menu;
- `stores/sidebar.ts` was removed; pages no longer publish entity lists into
  the sidebar.

Large libraries stay usable: the main pane is a server-paginated table
(`q`, `market`, `engine` filters) built on `TablePager.vue`. The factor library
pages on the server and sorts IC columns (`ic_mean`, `ic_ir`,
`ic_positive_ratio`) in the same query, so page 2 is not a re-sort of page 1. Custom indicators
have their own searchable browser (`GET /api/indicator/custom?q=&limit=&offset=`);
the catalog returns built-ins plus the first 200 custom definitions. Backtest
runs and Task Center jobs support server-side `q`/date/status filters, and the
command palette searches strategies, indicators, jobs and backtest runs too.
Backtest uses a list → detail drill-down: `/backtest` is the strategy/run list,
`?run=<id>` is the full result page (deep-linkable, with a back action), and
the list is not rendered underneath the detail.

Icons are declared once in `MainLayout.vue` (`ICONS`) and reused in both
places.

| Page | Purpose |
|------|---------|
| **Home** | Overview: paper equity/cash, market status, watchlist, running instances, open orders, recent backtests, notifications/alerts |
| **Markets** | Chart workbench (symbol search, multi-indicator, multi-timeframe, replay, live quotes, alerts drawer, strategy overlays), plus watchlist |
| **Factors** | Filterable factor list, per-factor detail (expression, IC/ICIR, IC curve, decay, long/short, health), cross-sectional screener, create/edit expressions, compute buttons and progress |
| **Factor Health** | IC drift status per factor, alerts and acknowledgement |
| **Data** | Dataset catalog, provider status, sync/backfill, run history, data quality, instrument coverage |
| **Strategies** | Source workspace with tabs: Overview / Code / Instances / Versions / Logs / Backtest |
| **Backtest** | Strategy list in the sidebar; the body runs the selected strategy and lists its runs |
| **Trading** | Account workspace with tabs: Positions / Equity curve / Plans / Reservations / Notifications, plus orders/fills and portfolio plans |
| **Settings** | Factor/system settings, PostgreSQL and market-data status |

### Frontend i18n — optional Chinese

`src/i18n/index.ts` is a dependency-free translator: English strings are the
keys, `t(key, params)` falls back to English, and the locale is persisted in
`localStorage` (`alphaforge.locale`). Chinese dictionaries live under
`src/i18n/zh/` (`common`, `home`, `markets`, `data`, `factors`, `health`,
`indicators`, `strategies`, `backtest`, `trading`, `settings`) and are merged
in one place. The rail has an `EN / 中` toggle and Settings exposes a language
select. New UI text must be wrapped in `t()` and its pair added to the matching
zh file; chart/tooltip strings rendered in script should also use `t()`.

The analysis panel caches reports for 10 minutes; `recompute=true` bypasses the
cache. The market selector drives both analysis and compute.

### Indicators module — `backend/indicators/`

The indicator backend is deliberately **outside** the factor engine. On the
frontend it is not a module of its own: the chart workbench lives at
`/markets` (`views/markets/MarketChart.vue`), and the library dialog, custom
formulas and signal alerts open from inside that chart.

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
- `POST /api/indicator/values/batch` computes many indicator instances over
  one bar load and returns aligned `dates`/`bars` plus a `series` entry per
  instance (id, key, panel, resolved params, outputs). The chart page uses it
  for TradingView-style multi-indicator layouts: several overlays on price,
  one pane per visible subpanel, per-instance color/params/visibility, and a
  layout persisted in `localStorage` per `market:symbol`. It is capped at 20
  instances; duplicates of the same key with different params are allowed.
- **Chart chrome.** The chart has no left rail: market/interval and symbol search
  sit in a toolbar on the chart card, and each active indicator or strategy is a
  TradingView-style legend row (color, label/params, latest values, eye, and a
  `⋯` menu with settings, move up/down, remove). `Reset layout` lives in the
  legend header; the ECharts legend box is hidden so the two do not duplicate
  each other. There is no manual date range: the chart opens on the latest bars
  (the backend's per-interval lookback, capped at `INDICATOR_MAX_BARS`) with the
  live quote polling, and replay keeps its own start-date picker.
- **Chart-page tools.** The chart page also carries TradingView-style bar
  replay (pick a start bar on the chart or by date, play/pause, step, speed, keyboard shortcuts; indicators still computed from full history) and a
  contextual signal-alert drawer for the focused indicator/symbol. The chart
  card can go fullscreen. Indicator formulas are Python/TDX-flavoured, not
  Pine Script: built-ins are pandas/numpy functions in `compute.py`; custom
  formulas use the tiny TDX language in `custom.py`.
- **Timeframes and live quotes.** The chart's interval selector is driven by
  `MarketSpec.available_intervals`; `check_interval()` validates against that
  delivered set, not the wider modelled `intervals`. `cn_a`, `us`, `hk`,
  `forex` and `futures` advertise `1m/5m/15m/30m/1H/1d` through Eastmoney
  klines; crypto adds `4H` and `1w` (Binance/Gate). A-share daily still comes
  from `daily_bar`; every A-share intraday bar and all other markets' bars are
  stored in `market_bars`. Selecting an
  symbol/interval with no stored bars (any non-A-share market, daily included)
  triggers `POST /api/markets/{market}/history?interval=…`, a `market_sync` job
  with the requested interval (dedupe key includes it) and a short poll before
  the chart reloads. The on-demand daily window is one year; intraday uses the
  per-interval lookback in `history.py`. Eastmoney intraday bars are fetched
  raw and multiplied by the **daily factor for their trade date** (from
  `daily_bar` for A-shares, `market_bars` otherwise), so 1H and 1d charts share
  one adjustment scale. Intraday `market_bars` keep their timestamp (`load_frame`
  only truncates to a date for `1d`/`1w`), so bars on one day stay distinct;
  the value payload labels them `YYYY-MM-DD HH:MM`. The chart polls
  `GET /api/markets/quote` every 10 s (paused during replay and when the tab
  is hidden) for a live price chip and a dashed price marker. The forming
  candle is appended/updated client-side from the quote in chart units
  (`quote × factor`, where the batch payload's `factor` array is the last
  stored adjustment factor), so a symbol whose stored daily bar is yesterday
  still shows today's candle; indicators remain computed from stored bars. Rate-limit counters separate
  reads from writes per bucket, so quote polling cannot starve a POST.
- **Indicators & strategies dialog and styles.** One searchable dialog
  (`IndicatorsLibraryDialog.vue`) covers built-in indicators, custom
  indicators and strategies, with category chips, favorites and recents in
  localStorage. Indicator rows add with catalog defaults; strategy rows list
  their completed backtests and can attach one or start a new run
  (`POST /api/backtest/run`, polled through the job queue). Each instance's
  gear opens `IndicatorSettingsDialog.vue`: Inputs, Style (base color,
  per-output colors, line width/style, opacity, precision) and Visibility
  (on/off plus timeframe checkboxes; an empty list means every timeframe).
  `ActiveIndicator` carries those fields, and the layout is stored as
  `{v:2, indicators, strategies}` — an old bare array still loads.
- **Strategies on the chart.** `GET /api/backtest/runs/{run_id}/overlay?symbol=`
  returns the run summary, downsampled equity and the filled trades for one
  symbol (`backend/backtest/runner.py:chart_overlay`). The chart draws buy/sell
  scatter markers on the price grid, keeps strategy series out of the ECharts
  legend, and shows metrics plus a normalized equity curve in
  `ChartStrategyTester.vue`. Overlays require a matching market and `1d`
  charts, because persisted trades only carry a trade date; a strategy that
  never traded the chart symbol still contributes its equity curve. The
  layout keeps only `{runId, sourceId, names, market, color, visible}` and
  rehydrates overlays on load.
- **Custom indicators** (`custom.py`) are user formulas saved in
  `custom_indicators` under keys like `custom:dual_ema_spread`. The language
  is deliberately not the factor engine's: fields `OPEN/HIGH/LOW/CLOSE/VOL/
  AMOUNT`, functions `MA EMA SMA REF SUM STD MAX MIN HHV LLV COUNT ABS SQRT
  LOG`, arithmetic and parentheses, literal windows 1–500. `SMA(X,N,M)` is
  TDX-recursive, rolling windows use `min_periods=1`, and only the 17
  built-ins stay pinned to the module's own conventions. Creating and
  deleting need the `register` scope; the catalog lists them under
  `category: custom`.

### Python script runtime — `backend/runtime/`

User-authored indicators and strategies are Python, not Pine. `python_scripts`
stores `kind` (`indicator` | `strategy`), source, status/version, inputs and
outputs schema, and `script_runs` / `script_alerts` keep execution history and
per-run alerts. Every edit appends a version; activation flips the status the
catalog reads.

- `sandbox.py` runs each call in a spawned child with a scrubbed environment,
  rlimits, a wall-clock timeout and a shared concurrency limiter
  (`SCRIPT_SANDBOX=process`; Linux can use `bwrap`). `GET /api/indicator/sandbox`
  reports the effective mode and quotas.
- Indicator scripts enter the normal indicator APIs: `POST /values` and
  `POST /values/batch` accept the script key, evaluate it through
  `runtime.service.run_indicator` and return the same aligned `series` shape as
  built-ins, so they use the same chart, styles, alerts and layout.
- Strategy scripts are managed at `/api/strategy/scripts` and can be attached
  to paper accounts as `strategy_id = "python:<key>"`; the trading runner calls
  `runtime.strategy_service.latest_weights`.
- The UI exposes them from the chart (`Python indicator` button) and from
  Strategies (`Python strategy`), with validate/activate/disable/rollback and a
  script backtest.

### TradingView library — `backend/indicators/tradingview.py`

A captured catalog of 288 TradingView scripts (community top/trending plus
built-in lists), seeded on startup into `tradingview_scripts`. The chart's
`Indicators & strategies` dialog has a `TradingView library` browser that lists
the catalog metadata and adds a script when `tradingview_ports.resolve()` maps it
to a native indicator; otherwise it stays reference-only. Pine source is neither
stored nor served. `GET
/api/indicator/tradingview[/{key}]` exposes the catalog and source.

### Strategies module — `backend/strategies/`

A strategy is either a **declarative expression** (factor → selection rule) or
**Python code** written against the QuantDinger-style API
(`initialize(context)` / `handle_data(context, data)`). The registry separates
the **source** (definition + versions) from **instances** (a version deployed
to a market/account/mode). Backtest and paper trading run an instance, so the
source version used is always pinned.

Declarative path:

- `spec.py` — `StrategySpec` (expression, market, direction, rebalance),
  `Selection` (top_n | quantile), `Constraints` (max_weight, max_holdings,
  min_amount, max_sector_weight, skip_limit_moved), `CostModel` (commission,
  min commission, stamp duty, slippage; all bps), and an optional `benchmark`
  symbol. Validation rejects bad enums and unparsable expressions; explicit
  zeros are kept so validation can reject them.
- `signals.py` — rebalance dates, cross-sectional ranking (`top_n`/`quantile`),
  the three weightings (equal / score / inverse_vol), a capped-simplex
  projection for `max_weight`, and a sector cap for `max_sector_weight`
  (industry from `stock_basic.industry`; excess is redistributed across
  sectors, and whatever cannot fit stays in cash). Code strategies get the
  same sector cap applied to their target weights. This is where
  cross-sectional work happens: the expression language only produces a value
  per instrument per day.
- `service.py` — registry persistence and `compute_signal()`, which loads the
  panel with the expression's fields plus trading fields (`open`, `volume`,
  `amount`, `is_limit_up`), evaluates the expression and returns
  `SignalResult(panel, values, weights)`. `engine="pool"` instead resolves a
  pinned `factor_pools` version and uses its combined signal.
- `backend/factors/pools.py` — a factor pool is a named factor set bound to one
  `market/universe/interval` with per-member weights and directions. Every
  membership change appends a `factor_pool_versions` snapshot (expressions and
  processors included), so a strategy/backtest pinned to
  `factor_pool_version` stays reproducible. Reads and writes are exposed at
  `/api/factor/pools`; the UI is Factors → Factor pools.

Code path:

- `code_runtime.py` — `validate_code` (AST whitelist: exact pure-module
  imports only — **numpy/pandas are not importable** because they re-export
  os/subprocess/ctypes; no dunder attributes; no `eval/exec/open/getenv`; no
  filesystem/network methods), `compile_manifest` (runs `initialize` in a
  child and records universe/benchmark/fields/warmup/schedules),
  `scheduled_dates` (daily / weekly / monthly), and `CodeRuntime` (one child
  per run). User code sees `g`, `context.params`,
  `context.set_universe/set_benchmark/subscribe/set_warmup/set_metadata`,
  `context.run_daily/weekly/monthly`, `get_history`, `get_indicator`,
  `get_factor`, `context.pool`, `get_position`
  (amount/shares/avg_cost/market_value), `order_target_percent(symbol, pct,
  reason)` and `print` (captured to the job log). Only `1d`, long-only
  targets in `[0,1]` summing to `≤1`.
- **Declared inputs.** Code strategies declare library inputs in `initialize`:
  `context.use_indicator(key, params)`, `context.use_factor(name)` and
  `context.use_pool(pool_id, version)`. Declarations are recorded in the
  manifest. `get_indicator` is computed inside the child from the panel bars
  (built-ins via `indicators.compute`, `custom:<key>` via the formula the
  parent resolves); factors and pools are evaluated in the parent and passed
  as derived date × symbol arrays (`factor:<name>`, `pool:<id>`) through the
  same float32 panel payload. Undeclared calls log and return empty frames.
  `service._code_inputs` widens the panel fields/lookback and
  `_build_code_derived` caches factor/pool frames per panel signature.
- `sandbox.py` — `multiprocessing` spawn child with a **scrubbed environment**
  (no DATABASE_URL/API token), no DB/network handles, rlimits, a per-call
  wall-clock timeout and a cumulative run budget; the parent kills the child
  on timeout. This is **process isolation, not an OS sandbox** — code
  authoring requires the `register` scope and trusted operators. A
  Docker/nsjail executor can replace it without changing the strategy API.
- Persistence: `strategies.engine` (`expression` | `code`), `code`,
  `code_hash`, `manifest` JSONB and `params` JSONB. The manifest is recompiled
  on create/update; a changed `code_hash` refuses to run until recompiled.
- `instances.py` — `strategy_instances` CRUD and `resolve_spec(instance_id)`,
  which loads the pinned `strategy_source_versions` row and applies the
  instance's market/universe/interval. Lifecycle: `running` / `paused` /
  `stopped`; `next_run_at` drives the paper trading runtime.
- `routes.py` — `/api/strategy/schema`, CRUD, `POST /validate` (always a 200
  envelope with `{valid, manifest, errors, warnings}`), source versions,
  instances (`/instances`, `/{source_id}/instances`, start/pause/stop), logs,
  notifications, templates and the authoring contract.

### Backtest module — `backend/backtest/`

- `engine.py` — a daily loop. The signal is read at the close of a rebalance
  day; orders execute at the **next** day's open. Rebalance dates are calendar
  anchored (first trading day of each ISO week/month, plus the analysis start),
  never "every fifth loaded bar", so the expression lookback cannot shift them.
  Sells run before buys; lot size 100; suspended and limit-moved names are
  refused and recorded as `skipped` trades with a reason; quantities are capped
  by cash **including commission** and by 10% of the bar's volume
  (`BACKTEST_PARTICIPATION_RATE`); sells carry realized `pnl`. Code strategies
  enter through the optional `target_provider` / `decision_dates` seam: the
  provider sees real cash and holdings, returns target weights (and audit
  reasons), and `_execute` still owns every trading rule. `benchmark_close`
  overrides the equal-weight benchmark; `should_stop` makes
  `/api/backtest/cancel` work.
- `metrics.py` — total return, CAGR, volatility, Sharpe, max drawdown, Calmar,
  win rate, turnover, average holdings, and benchmark comparison (excess
  return, beta, annualised alpha, information ratio). Annualisation uses the
  market's `bars_per_year` (252/247/260/365), not a hardcoded 252. Win rate is
  per realized sell (`pnl > 0`), not per symbol cash flow. Turnover and average
  holdings come from the equity frame, not from the trade list.
- `runner.py` — queues a `backtest` job on `core/jobs.py` (priority 50;
  `JOB_CONCURRENCY_BACKTEST` workers run them). A run is queued for an
  **instance** (or a source's latest version); `backtest_runs` stores
  `instance_id`, `source_id`, `source_version`, `batch_id`, `params` and
  `job_id`. `enqueue_batch` expands a parameter grid into child jobs under one
  `job_batches` row. Persists `backtest_runs`, `backtest_equity`,
  `backtest_trades`. Run lists are summary-only and paginated; the detail
  endpoint downsamples equity and pages trades.
- Prices are back-adjusted: returns are correct, but the trade list shows
  adjusted prices. Paper trading uses raw prices instead (below).

### Trading module — `backend/trading/`

Paper execution only — no broker adapter, and adding one is an explicit piece
of work, not a configuration flag.

- `overview.py` — `fleet(mode)` powers `GET /api/trading/fleet?mode=paper|live`:
  account/instance/plan/order counts, exception rows (unassigned running
  instances, pending approvals, approved/executing plans, pending orders,
  failed portfolio plans) and a 20-row instance snapshot, without fanning out
  quote requests. The Trading UI lands on Operations (the fleet view); its
  Paper/Live switch filters accounts, instances, orders and plans. Live is
  visible but locked: no broker adapter exists, and creating a live account is
  rejected with an explicit error. Accounts is administration. Instance rows
  open a Trading instance detail (Overview / Plans / Orders / Positions /
  Activity); Plans and Orders are also global cross-instance views, with
  `instance_id` filters on `/api/trading/plans|orders|audit`. `trade_audit`
  carries `instance_id` (backfilled from the account's instance).
- `service.py` — accounts, positions, orders and the audit trail. Account
  names are unique; `update_account` writes only an allow-list of columns.
- `runner.py` — one rebalance step: target weights from the account's
  **instance** (pinned source version; falls back to `strategy_id`), current
  positions, orders for the difference, fills at the latest close. Every trade
  is an `order_intent → trade_orders (pending) → fill`, with
  `trade_fills` and `strategy_positions` updated alongside `trade_positions`.
  The whole step runs in one transaction with the account row locked. For code
  strategies the runner builds a `PortfolioState` from the account's cash and
  positions, so `get_position` sees the real book; `g` and child state do not
  persist between steps. Fills use `COALESCE(raw_close, close)` — a broker
  quotes raw prices, the adjusted series is research-only. Guardrails: paper
  mode only, account must be `active`, `max_order_value` per order,
  `max_positions`, T+1 sell locks (same-day buys are not sellable), and every
  decision (fill or skip, with reason) goes to `trade_audit`.
  `scripts/run_trader.py` drives due running instances from a
  separate process; the API can also run a single step manually.
- Pending orders can be cancelled (`POST /api/trading/orders/{id}/cancel`);
  fills are exposed at `GET /api/trading/orders/{id}/fills`. Manual orders
  support market, limit, stop and stop-limit; the matcher waits for the stop
  to trade through the bar before filling (gaps fill at the open).
- Cash can be deposited/withdrawn (`POST /api/trading/accounts/{id}/cash`,
  recorded in `trade_cash_flows` and included in the return denominator), and
  `GET /api/trading/accounts/{id}/statement.csv` exports trades and cash flows.
  `account_snapshot()` reports realized (replayed from fills), unrealized,
  total P&L and net-deposit-adjusted return.
- `adapters.py` defines the execution boundary: `PaperAdapter` fills through
  the order/fill tables; `adapter_for(account)` raises for live/third-party
  brokers because no live adapter is installed. `describe_broker()` reports
  capabilities without ever exposing a credential.
- `portfolio_plans.py` groups account-level plans under one header. Approval
  and execution are best-effort across legs (cross-account execution is not
  atomic) and each leg records its own status/error.
- `matcher.py` fills pending orders on the first bar **after** the order's
  trade date: open price, slippage, lot rules, limit checks, the account's
  `max_order_value`/`max_positions`, a participation cap on volume
  (`PAPER_PARTICIPATION_RATE`), T+1 locks keyed by `trade_fills.bar_date`,
  manual reservations, and expiry (`PAPER_MAX_PENDING_DAYS`). Skips and
  cancellations are written to `trade_audit`; a partial fill advances the
  order's trade date so the remainder retries on the next bar. Before each
  snapshot it re-marks every holding to the latest raw close, not just the
  symbols that traded that day.
  `scripts/run_trader.py` runs it before stepping due instances;
  `POST /api/trading/accounts/{id}/match` does it manually.
- `runtime.py` is the scheduled paper loop: `tick()` matches pending orders,
  then creates/approves/executes a plan for each due running instance
  (`AUTO_PLAN_MODE=paper_pending` by default). It only plans on the strategy's
  rebalance dates (calendar anchors for expressions, compiled schedules for
  code), so a weekly strategy does not trade every weekday.
  `POST /api/trading/tick` and `POST /api/trading/instances/{id}/plan` expose
  it to operators; the manual plan endpoint returns `skipped` off-schedule.
- Requires the `trade` scope for account creation, status changes and steps;
  reads use `read`.
- **Fidelity boundary.** The scheduled `paper_pending` path is the live-like
  one: signal at the close, fill at the next open, volume participation cap,
  pending-order retry/expiry. The manual `POST /accounts/{id}/run` ("Rebalance
  at close") is an explicit override that fills at the latest close — or the
  realtime quote when Settings → Data has an enabled feed. Paper valuation
  always prefers a fresh quote and falls back to the daily close. Paper
  tracks raw prices while the backtest uses adjusted prices, so positions are
  not split/dividend adjusted and `max_order_value` / `max_positions` apply to
  paper only; the backtest models strategy constraints (max weight, max
  holdings, volume cap) but not those account guardrails. Pending orders retry
  for `PAPER_MAX_PENDING_DAYS`; the backtest gives up at that rebalance.
- `brokers.py` holds the broker/exchange connections configured from
  **Settings → Accounts** (QuantDinger's Accounts concept). **Secrets are never
  stored**: a connection records only the environment variable name that holds
  its key (`credential_env`), so the database and git stay clean and rotating a
  key needs no redeploy. `check()` reports configuration completeness and says
  plainly that no live adapter is installed — a configured broker must never
  look like a working one. A startup seed creates the internal `Paper`
  connection.


### Route order (critical)

In `factors/routes.py`, `routes_ingest` (`PUT /{factor_name}/ic`),
`routes_monitoring` (`/monitoring/*`), `routes_analysis` (`/analysis`) and
`routes_compute` (`/compute/*`) must be included before `routes_core`, whose
`/{factor_name}` catch-all would otherwise swallow them. Current order:
`routes_ingest → routes_monitoring → routes_management → routes_notifications →
routes_analysis → routes_compute → routes_pools → routes_mining → routes_screen →
routes_core`.

## Conventions

- **Formatter**: ruff, 100-char lines, double quotes, space indent
- **Type hints**: mypy permissive (`disallow_untyped_defs = false`)
- **Commits**: conventional commits (`feat:`, `fix:`, `docs:`)
- **Market rules** come from `MarketSpec` (`backend/markets/spec.py`) — T+1,
  lot size, price limits, costs and bars per year are never hardcoded in
  strategies, backtest or trading.
- **`market` means asset class.** Never use it for a stock pool; that is
  `universe`.
- **No comments** unless the WHY is non-obvious
- **No pyqlib in this service.** The engine uses pandas/numpy directly; do not add Qlib imports or a Qlib venv dependency.
- **Market data is read-only on the app path.** Use `core/market_db.py`; the Data module writes through `datafeed/store.py` with its own write identity.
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
