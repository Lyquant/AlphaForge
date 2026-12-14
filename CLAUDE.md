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
   strategies and backtests run on any interval the market advertises
   (`1m`–`1H`, crypto also `4H`/`1w`); factor IC evaluation stays daily and
   paper auto-trading is still scheduled on daily bars. Trading rules (T+1, lot size, price
   limits, costs, bars per year) come from `MarketSpec`, never from hardcoded
   constants: A-share is T+1 with lot 100 and ±10% limits, US has lot 1 and no
   limits, crypto is fractional and 24/7.

## Architecture

```
┌────────────────────────────────────┐
│   Frontend (Vue 3 + TS + ECharts)   │  module-based nav: Charts (chart
│   localhost:3001 (dev)              │  tabs), Factors, Strategies, Trading,
│                                    │  Settings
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

The first-level **sidebar** carries the module menu (icon + label) with Settings
pinned to the bottom, and — below the menu — the **session list**: every open
strategy workbench and chart is a session there, grouped by kind. A **drawer**
beside it holds the current module's entity list (Settings: its page menu) or the
session's research assistant. The content column has **one header**: a page
module gets the module bar with its page tabs, a session page gets the
artifact's own bar — the strategy's views and actions, the chart's toolbar — so
a session is never named twice (`docs/MODULES.md` has the full map and the
build order).

| Module | Pages | Status | Backend |
|--------|-------|--------|---------|
| Factors | Library (health status per row), **screener**, **mining runs**, **factor pools**; per-factor Overview / IC analysis / Health; compute jobs live in Settings → Jobs | implemented | `backend/factors/` |
| Charts | **Chart sessions** (one per market/symbol, listed in the sidebar; multi-indicator workbench, indicator styles, replay, alerts drawer, Python indicators, TradingView library) + a **per-session research assistant** in the drawer; route stays `/markets` | implemented | `backend/markets/`, `backend/indicators/`, `backend/runtime/`, `backend/agent/assistant.py` |
| Data | UI: Settings → Data management; legacy `/data` redirects | implemented | `backend/datafeed/` |
| Strategies | **Strategy sessions** (`?id=`, one full workbench per open strategy, listed in the sidebar; `+` opens a browse session listing every strategy, `×` closes); the **drawer is the strategy list under the module menu, and the session's own research assistant once a session is opened from the session list**; `+ New strategy` opens a chat-only session where the assistant collects the definition and creates the strategy only once it is complete; per-strategy Overview / Backtests (runs and parameter sweeps) / Source & versions / Deployments / Activity; All backtests / Portfolios / Python strategies live in the browse session's footer | implemented | `backend/strategies/`, `backend/backtest/`, `backend/runtime/`, `backend/agent/assistant.py` |
| Trading | Operations (portfolio/fleet dashboard), Instances (per-instance equity curve + daily P&L chart, Overview / Plans / Orders / Positions / Activity, with plan approve/execute), Accounts; cross-instance Orders/Plans/Activity ledgers remain hidden deep links; broker connections live in Settings | implemented (paper only) | `backend/trading/` |
| Settings | **General** (interface language), Factor defaults, Data (incl. **Data quality** and **Instrument coverage**), Connections, **Market rules** (per-market/per-instrument overrides), **Jobs**, System & Health | implemented | `backend/system/`, `backend/datafeed/`, `backend/markets/`, `backend/core/` |
| Backtest | UI now Strategies → Results / Parameter sweeps (`/strategies/results`); legacy `/backtest` redirects | implemented | `backend/backtest/` |

Strategies, Backtest and Trading follow QuantDinger's functional split
(market data → indicators → strategy → backtest → live trading). Trading is
paper-only: no broker adapter exists, and a live one would have to be written
explicitly rather than enabled by a flag.

The frontend sidebar has four top-level modules (Charts, Factors, Strategies,
Trading) and a Settings row pinned to the bottom; opening Settings keeps the
sidebar (its page menu moves back into the drawer). Notifications and the panel
toggle live in a
top-right cluster above the content header (the sidebar keeps search). Settings
opens on General, which holds the interface language. The technical-indicator
library is not a module of its own: it belongs to the chart, so the indicator
library, custom formulas and signal alerts are reached from the chart (library
dialog / drawer) and `/indicators` URLs redirect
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
| Strategy instances | `strategy_instances`, `strategies/instances.py` | A source version deployed to a market/account/mode; backtest and paper trading pin it. `resolve_spec` rebuilds the pinned version's full spec and applies an instance's `config.overrides`, so a deployment reproduces the run it came from. |
| Run deployment | `POST /api/backtest/runs/{id}/deploy`, `backtest/routes.py` | One-click paper deployment of a completed run: pins its `source_version`, carries its sweep overrides, creates the instance (and binds a paper account when one is supplied) without editing the strategy source. |
| Order lifecycle | `trade_order_intents`, `trade_orders`, `trade_fills`, `strategy_positions` | intent → pending → partial/filled/cancelled; account and strategy positions are separate. |
| Paper matching | `trading/matcher.py`, `/api/trading/accounts/{id}/match` | Pending orders fill on the next bar's open, with limits, participation caps, reservations and expiry. |
| Plan modes | `notify_only / paper / paper_pending / live_pending` | `paper_pending` submits orders for the matcher instead of filling inside the request; `live_pending` is reserved for an installed live adapter and is validated against the account's derived mode. |
| Indicator versions | `custom_indicator_versions`, `custom.py` | Every formula update appends a version; alerts bind to the version at creation. |
| Templates | `strategies/templates.py`, `GET /api/strategy/templates` | Momentum, reversal, MA cross, breakout, RSI. |
| Authoring contract | `strategies/contracts.py`, `GET /api/strategy/contract` | Machine-readable API surface; the editor renders it. |
| Strategy logs / notifications | `strategies/activity.py`, `strategy_logs`, `strategy_notifications` | Backtest/paper steps write logs; failures and fills notify. |
| Equity snapshots | `strategy_equity_snapshots`, `trading/snapshots.py` | One row per paper step; `GET /api/trading/accounts/{id}/equity`. |
| Rebalance plans | `rebalance_plans`, `rebalance_plan_orders`, `trading/plans.py` | `planned → approved → executed`; per-order rows track filled/skipped/notified. |
| Portfolio plans | `portfolio_plans`, `portfolio_plan_legs`, `trading/portfolio_plans.py` | One header, one account-level plan per leg; approval and best-effort execution. |
| Broker adapters | `trading/brokers/` + `trading/gateway.py` | Explicit `BrokerAdapter` registry (paper/exness today, planned venues listed); gateway translates venue DTOs into the local ledger; live adapters must be written explicitly. |
| Position reservations | `position_reservations`, `trading/reservations.py` | Reserved shares are never sold by a paper step. |
| Indicator signal alerts | `indicator_alerts`, `indicator_alert_events`, `indicators/alerts.py` | Version-bound single-symbol or universe alerts; 1–4 AND/OR conditions; scheduler and in-app notifications. |
| User Python scripts | `python_scripts`, `script_runs`, `script_alerts`, `backend/runtime/` | Sandboxed indicator and strategy scripts with versions, validation, activation, backtests and per-run alerts; process isolation by default, optional bubblewrap. |
| TradingView library | `tradingview_scripts`, `indicators/tradingview.py` | Captured community/built-in catalog (288 scripts) metadata only (no Pine source stored); `tradingview_ports.py` maps supported scripts onto built-ins so they can be charted. |
| Experiment ledger | `experiment_ledger`, `backend/ledger/` | One row per backtest run with human verdict/notes; `make ledger-collect` / `ledger-summary`. |
| Trading runtime | `scripts/run_trader.py`, `trading/runtime.py` | Enqueues a deduplicated `trading_tick`; workers match orders and plan due instances (`AUTO_PLAN_MODE`, default `paper_pending`). |
| Instance schedule | `strategy_instances.next_run_at`, `config.schedule_time` | Weekday HH:MM (default 18:30); start pauses/stops the schedule. |
| Indicator scheduler | `INDICATOR_ALERT_SCHEDULER_SECONDS` | Due alerts are checked in the app lifespan (0 disables). |
| Watchlist | `watchlist`, `markets/watchlist.py` | Cross-market symbols; backend only — the Markets UI page was removed |
| Data quality | `markets/health.py`, `GET /api/markets/{market}/quality` | Coverage, missing/stale bars, zero-volume days and bad adjustment factors for a universe window. |
| Idempotency keys | `idempotency_keys`, `core/idempotency.py` | `Idempotency-Key` header on backtest run, trading step and agent writes. |
| Event outbox | `event_log`, `core/events.py` | PostgreSQL stand-in for Kafka; strategy/plan/trading events. |
| Agent attribution | `strategies.origin`/`actor`, `backtest_runs.origin`/`actor`, `strategy_source_versions.origin` | The route decides (`ui` vs `agent`), the token supplies the actor. `GET /api/strategy/agent-activity` folds in-flight agent jobs, finished runs and saves into one timeline; the Strategies workbench follows it live. |
| Realtime push | `backend/core/realtime.py`, `backend/realtime/routes.py`, schema triggers | `pg_notify` triggers on `compute_jobs`/`backtest_runs`/`strategy_notifications`/`event_log`/`agent_steps`; topics `job`/`run`/`notification`/`event`/`assistant`; one `LISTEN` per API worker; SSE at `/api/events/stream` and `/api/markets/quotes/stream`. Replaces the UI's polling. |
| Per-tab research assistant | `backend/agent/`: `assistant.py`, `assistant_routes.py`, `settings.py`, `definitions.py`, `catalog.py`, `memory.py`; `components/TabAssistantPanel.vue` | A tab is a project: `/api/strategy/{id}/assistant`, `/api/chart/{market}/{symbol}/assistant` and, before a strategy exists, `/api/strategy/draft/{id}/assistant` — a new-strategy session whose agent (策略构思) interviews the user, then calls `create_strategy` and hands the thread over to the strategy. One turn = one `agent_turn` job. A tab owns its own chat **sessions** (listed in the drawer, where a queued message can also interrupt the running turn); the sidebar lists work sessions, not chat tabs, so switching strategy/chart sessions switches the chat with it; the composer picks the model per session and carries a click-through context ring (used/window, tokens and cost). The drawer header shows the agent (`策略研究员`) as the title, with the strategy/symbol name as a muted subtitle. Agent follow also switches the workbench's inner page (Backtests for a job/run, Source for a version) when that strategy is already open. It is a standard agent. **Settings → Assistant** holds any number of **model profiles** (`agent_models`: provider/model/base URL/credential *variable name* — never the key — one marked default) plus the global step/timeout limits. Providers come from `PROVIDER_CATALOG` in `settings.py` (DeepSeek/OpenAI/Anthropic/OpenRouter/Moonshot/Qwen/Zhipu/OpenCode Go/Ollama/custom, each with a wire `protocol` and a `requires_key` flag — the local gateways answer without one; `OPENCODE_GO_BASE_URL` / `AGENT_<PROVIDER>_BASE_URL` override the endpoint), and `POST /api/agent/models/discover` asks the provider for its `GET /models` list so a profile is picked, not typed. The composer's model menu is **one flat list across providers** (`GET /api/agent/model-catalog`, `model_catalog.py`): every enabled profile's provider is asked what it serves (cached, `AGENT_MODELS_CACHE_SECONDS`), and each entry is `profile_key::model`, so picking a model switches the model — not just the provider. A turn carries that pair (`model_key` + `model`) and `settings.apply_model()` re-derives the context window and price for the chosen id; an explicitly picked model is never silently swapped by the profile fallback. The composer also picks a **reasoning effort** (auto / low / medium / high, remembered per session): OpenAI-compatible providers receive `reasoning_effort`, Anthropic maps it to an extended-thinking budget (`THINKING_BUDGETS`), and a provider that rejects the parameter is retried without it; the effort in force is stored on `agent_turns.reasoning`, and a model profile can set its own default (`agent_models.reasoning_effort`). Separately, each module has one **agent definition**: `soul` (identity/values), `system_prompt` (rules), model override, limits, a **skill list** (`agent_skills`, progressive disclosure — the prompt only carries the index, `use_skill` loads the body) and a **tool list** from `catalog.py` (22+ tools incl. `web_search`/`fetch_url`). The turn resolves the enabled definition, binds only its tools, injects soul → prompt → skill index → memory → live context. **Memory has three layers** in `agent_memories`: `session` (`thread:<id>`), `project` (`strategy:<id>`/`chart:…`) and `module` (`module:<kind>`), written by `remember(layer=…)` and injected broad→narrow. Tools never take a scope id — the server injects it. Code-writing agents get `read_contract`, `list_templates`, `check_code` (`backend/agent/codecheck.py`: compile + house rules — warmup, universe, weight range, `g` persistence, bare except, 100-col style), `read_source` (chunked full source) and `edit_source` (exact old→new replacements; a focused edit does not rewrite the whole file) plus the `strategy-code` skill. The tab drawer lists its **sessions** (new/switch/delete); a queued message has **Run now**, which cancels the running turn and starts that message immediately. Settings → Assistant also has a **Memory** page (scope, layer, search, pin/delete) over the same three layers, and a **Learning journey** graph: lessons, preferences, proposals, learned skills and episodes on a time axis, with click-through inspection and proposal approval. Usage and cost survive a cancel, an approval resume and a failed job (the turn keeps the totals it accumulated). Steps stream on the `assistant` topic. **Runtime hardening**: token deltas are pushed over the same topic and rendered as Markdown; the OpenAI and Anthropic clients retry 429/5xx/network failures with backoff and fall back to another enabled profile; `_history` repairs tool-call/tool-result pairs (including legacy steps) and trims complete turns into a stored `agent_threads.summary` under a model-sized context budget; **`/compact`** in the composer folds the whole session into that summary and moves `agent_threads.compacted_through_id` past it, so the next turn replays only the summary (the transcript keeps every step and shows a collapsible compaction marker); **`/clear`** wipes the session's steps, turns, summary, boundary and session-layer memories but keeps the tab, so the next message starts from zero. Engine choice is explicit: a cross-sectional screen runs as an `expression`
strategy (cheaper, factor-library linked), timing/sizing needs `code`, a named
factor set needs `pool`; `save_source` may switch the engine only while the
strategy still has one version and rejects a field the chosen engine ignores.
Both `/compact` and `/clear` are typed commands — the composer suggests them
while the draft is a bare `/word`; every turn records `usage`, `cost_usd` and `latency_ms`, exposed at `GET /api/agent/usage` and Settings → Assistant → Usage. **Write policy** per agent (`approval_mode`: `auto` / `writes` / `read_only`, `max_writes`): `writes` pauses the turn as `awaiting_approval`, the drawer shows Approve/Deny, and `POST /api/agent/turns/{id}/approve|deny` executes or denies the batch and resumes the job. **Agent management** supports create/duplicate/activate and `agent_definition_versions` with restore. Parameter research is the assistant's home turf: `run_sweep` returns an ETA from recent run durations, and `get_batch` reads a sweep best-first (sorted by any metric, scoped to its own strategy, `param_keys` included) while `compare_runs` diffs 2–5 runs against the first. **Knowledge** (`agent_documents`, `search_knowledge`, optional pgvector embeddings in `agent_embeddings` (1536-dim, HNSW index) with a local hashing fallback and an OpenAI/Ollama-compatible embedder) and **scheduled turns** (`agent_triggers`, `AGENT_SCHEDULER_SECONDS`, leader-locked) reuse the same turn loop. Web/document output is labelled untrusted, `fetch_url` honours `AGENT_FETCH_ALLOWED_DOMAINS` and rejects private addresses, and tool errors are sanitized before they reach the model. |
| Recursive self-improvement | `backend/agent/learning.py`, `agent_episodes`/`agent_lessons`, `rsi_routes.py`, `TabAssistantPanel.vue` | Every turn can become an **episode** (outcome, tool errors, user corrections, periodic nudges, session end). A low-priority `agent_reflect` job turns signals into **lessons** (injected into later prompts, token-capped) and at most one **prompt/skill proposal**; proposals wait in Settings → Assistant → Learning (journey graph) for approval (`agent:admin`), or auto-apply only with `AGENT_RSI_AUTO_APPLY=true` and high confidence. `AGENT_REFLECT=false` disables the loop; `AGENT_LESSON_PROMPT_TOKENS` caps injection. A reflection job never starts a turn, so the loop cannot recurse on its own. `/learn` turns the current session into a pending skill via `propose_skill`; `search_sessions` recalls past turns with PostgreSQL FTS. The loop is modelled on Hermes: autonomous curation, periodic nudges, cross-session recall, and operator-gated (or explicitly auto-applied) skill evolution. |
| Long-running tasks | `backend/agent/tasks.py`, `agent_tasks`/`agent_task_steps`, `AGENT_TASK_SCHEDULER_SECONDS` | `/task <goal>` plans 1–24 bounded steps and runs **one normal turn per step**, checkpointing after each. The leader-locked scheduler starts the next step only when the session is idle; a paused/failed/cancelled step is resumable, the plan and step summaries survive a worker restart, and a token budget pauses the task. The task plan/progress/guidance live in a strip above the transcript; task completion triggers one reflection over the whole plan. |
| Worker mode | `WORKER_MODE=external`, `scripts/run_worker.py` | API enqueues only; workers claim any job type from the DB. |
| CI | `.github/workflows/ci.yml` | Postgres service, lint, typecheck, `make test-ci-github`, frontend build. |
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
.venv/bin/python scripts/sync_market_ticks.py --symbol XAUUSD --start 2026-01 --end 2026-11
.venv/bin/python scripts/sync_market_ticks.py --symbol XAUUSD --status

cd frontend/vue && npm install && npm run dev     # frontend on :3001

# separate workers (production): API enqueues only
WORKER_MODE=external PYTHONPATH=. .venv/bin/python -m uvicorn backend.dashboard.app:app --port 8200
PYTHONPATH=. .venv/bin/python scripts/run_worker.py --types backtest          # repeat per CPU
PYTHONPATH=. .venv/bin/python scripts/run_worker.py --types sync,market_sync,indicator_alerts
PYTHONPATH=. .venv/bin/python scripts/run_worker.py --once                    # drain and exit

# separate paper trading scheduler (optional): enqueues a deduplicated tick
PYTHONPATH=. .venv/bin/python scripts/run_trader.py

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
make test-ci     # full pytest subset; needs the market DB (market_integration included)
make test-ci-github  # CI subset: same ignores, excludes @pytest.mark.market_integration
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
│   ├── ticks.py           # market_ticks + tick_imports (monthly archives)
│   ├── providers/         # eastmoney (us/forex/futures), histdata (ticks)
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
├── backtest/              # Backtest module: bar simulation (any interval)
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
├── agent/                 # in-page research assistant + model settings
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
  default 1000), creates one child job per combination and records each run's
  overrides in `backtest_runs.params/batch_id`. A sweep larger than
  `BATCH_CHUNK_SIZE` (500) becomes a **root batch over child batches**
  (`{batch_id}-{n}`, `job_batches.parent_batch_id`): the root aggregates their
  status counts and `batch_job_ids()` resolves a listing/run filter to every
  chunk. A combination that fails still writes a `backtest_runs` row
  (`runner._persist_failure`), so "done" never hides a lost run.
- **Task Center**: `GET /api/jobs`, `/summary`, `/{id}`, `/{id}/logs`,
  `/{id}/cancel|retry`, `/batches` (router `backend/core/job_routes.py`). The
  Vue Settings → Jobs page polls the summary once and shows every module's jobs.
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
  (factor, market, universe, interval, forward period, window); expression/processor hashes
  invalidate stale rows. `POST /compute` accepts `with_analysis=true` to
  pre-fill the cache for every factor it computes. IC metrics, the IC series and
  the analysis cache are all keyed by interval, so 1d and 1H results never
  overwrite each other; a read that omits `interval` defaults to `1d`
  (`interval=""` in the monitoring endpoints means "any").
- Factor definitions are versioned. `factor_versions` + `factor_registry.current_version`
  append a row on create, expression edit, re-registration and restore
  (`GET /{name}/versions`, `POST /{name}/versions/{v}/restore`). IC rows carry
  `version` + `expression_hash`, and the detail/list responses expose
  `ic_stale` when the stored IC came from an older definition.
- Analysis computes real quantile group returns and group monotonicity, and
  annualises with `markets.spec.periods_per_year(market, interval)` (not a
  hardcoded 252), so an intraday or crypto report is annualised correctly. The
  report also carries rolling IC, calendar-year IC stats and per-group turnover.
- Analysis accepts `neutralize=none|industry|size|both`: industry residuals use
  `stock_basic.industry` (A-shares only), size uses `daily_basic.total_mv` when
  present and otherwise `stock_basic` share counts × raw close. It is an
  analysis view — stored IC metrics are not rewritten.
- Cross-factor research: `GET /api/factor/correlation` (stored IC-series
  correlation by default, or `method=value` to correlate evaluated factor
  panels), `POST /api/factor/compare` (metrics + t/p + Benjamini–Hochberg q +
  IC correlation for 2–20 factors), `POST /api/factor/orthogonalize`
  (sequential Gram–Schmidt or symmetric residualisation, reporting raw vs
  orthogonalised IC and the post-correlation matrix) and
  `GET /api/factor/significance` (t/p/BH q for a whole family, optionally one
  `batch_id`). The Factors → Compare page consumes them.
- Factor-pool weights can be suggested from the pool's stored IC history:
  `POST /api/factor/pools/{id}/optimize` with `max_icir` (IC covariance
  tangency, non-negative) or `risk_parity` (inverse volatility); `apply=true`
  writes the weights as `weighting=manual` and appends a pool version.
- A pool carries a `transform` (`none`, `orthogonalize_sequential`,
  `orthogonalize_symmetric`) applied to the member frames before normalisation;
  it is snapshotted with the version. A pool-engined strategy can sweep
  `factor_pool_version` in a parameter grid, so optimized/transformed versions
  are compared by the normal batch runner.
- Parser limits: window/lag ≤ 2500, expression ≤ 4096 chars, nesting errors are
  converted to 400. Unknown functions/fields and unknown processors are
  rejected at registration — the single-factor endpoint parses the expression
  with the same engine as batch registration and compute.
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
- `rules.py` — per-**instrument** execution rules resolved on top of
  `MarketSpec`: `lot_size`, `tick_size`, `price_limit_pct`, `multiplier`,
  `margin_rate`/`maintenance_margin_rate`, `t_plus_one`, `shortable`,
  `tradable`. `instrument_rules` is sparse (`(market, symbol)`; `symbol='*'`
  is a market-wide row; a NULL field inherits the market; A-share symbols do
  not need a `market_instruments` row). `resolve(market, symbol)` /
  `resolve_many(market, symbols)` return `TradingRules`/`RuleSet`; the
  backtest stays pure and receives a `RuleSet`, paper trading resolves per step.
  The code defaults live in `MarketSpec`; overrides are edited in **Settings →
  Market rules** (`GET/PUT/DELETE /api/markets/{market}/instrument-rules` and
  `GET /api/markets/{market}/rules`). `seed_defaults()` inserts the exchange
  facts for the continuous futures contracts (`GC00Y` …), never replacing an
  operator row. `round_adjusted_qty`/`floor_adjusted_qty` round a backtest
  quantity in **raw-share** space so a lot of 100 stays a real lot when
  `factor != 1`; Hong Kong's price-banded tick table and `tick_size` defaults
  are applied in raw space too. `stamp_duty_both_sides` makes HK charge stamp
  duty on buys as well as sells.
- `accounting.py` — the one portfolio model shared by backtest and paper:
  signed positions, `notional = qty × price × multiplier`, cash vs margin
  instruments, `equity = cash + Σ cash market value + Σ margin unrealized`,
  `margin_used`, short collateral, buying power, and `apply_fill()` (fee split
  on a sign flip, realized PnL, cash delta). `affordable_quantity()` lives
  here; the engine keeps a legacy shim.
- `instruments.py` — `market_instruments`; `instrument_id = "market:SYMBOL"`
  (e.g. `us:AAPL`, `forex:EURUSD`). Upsert, search, per-market counts, and
  `delist_date` (the data layer fills it; `bars.delist_dates` reads it for
  every non-A market so a delisted holding is closed instead of carried at a
  stale price forever).
- `bars.py` — `load_frame` (COPY from either source into a long frame),
  `wide_panel` (float32 `date × symbol` panels), `raw_bars` (unadjusted prices
  plus tradability flags for execution), `coverage`, `latest_bar_date`. A
  cache keyed by (market, interval) holds the latest date; clear it after a
  backfill in the same process. `spec.panel_fields(market, interval)` keeps the
  A-share limit/suspension flags visible on an intraday panel; the panel loader
  merges them from `daily_bar` by date, so intraday execution uses the venue's
  real limit prices instead of a generic percentage.
- `store.py` — the only writer for `market_bars` (`upsert_bars`,
  `write_frame`, `apply_retention`). `factor` defaults to 1.0, and intraday
  intervals expire per `RETENTION_DAYS`; daily bars are kept forever.
- `universes.py` — `market_universes` / `universe_membership`; `resolve`
  returns the symbol list for (market, universe, interval, window). `all`
  means "every symbol with bars in the window" and is never stored.
  `point_in_time_mask()` turns an index/custom membership into a
  `date × symbol` mask, so a name added mid-window is not selectable before
  its `in_date` (the resolved list alone is a union over the window and would
  introduce survivorship/look-ahead bias).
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
- `providers/base.py` + `providers/bar.py` — the canonical `BarProvider`
  protocol (`fetch_bars(BarRequest)`, `list_instruments`) and its wrappers.
  `markets/history.py` no longer branches on provider keys; adding a provider
  is one wrapper plus one registry row. `providers/adjusted.py` holds the
  Eastmoney intraday factor-chain adjustment so the HTTP client stays DB-free.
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
  symbol and reported, never written as partial data. It also drops
  connections under load, so `_get` retries `URLError`, `ConnectionError` and
  `http.client.HTTPException` (a `RemoteDisconnected` is the last of those, not
  a `URLError`) with backoff before reporting a symbol failed.
- `routes.py` — `GET /api/markets/catalog` (markets, universes, intervals,
  coverage, instrument counts), `/{market}/instruments`, `/{market}/coverage`,
  `/{market}/universes`. The frontend builds every market selector from this.
- `quality.py` — write-time validation shared by every `market_bars` writer.
  `prepare_rows` drops all-null OHLC placeholder rows, fills close-only rows,
  rejects non-positive OHLC, `high < low`, a high/low that excludes open/close,
  negative volume/amount, `factor <= 0` and `pre_close <= 0`, deduplicates on
  `(instrument_id, interval, ts)` keeping the last row, and normalizes daily
  stamps to UTC midnight. Callers that must not write a partial series use the
  default `strict=True` (`BarValidationError` on the first bad row); `store.upsert_bars`
  passes `strict=False`, so one malformed bar from an unofficial venue feed is
  dropped and logged instead of discarding a multi-year series.
  A-share writes get the equivalent `_clean_adjusted` pass in
  `datafeed/store.py`. `scripts/check_data_quality.py` audits the stored bars.
- `ticks.py` — quote-level prints in `market_ticks`, kept out of `market_bars`
  because a year of one FX/metal symbol is tens of millions of rows and no
  chart or backtest scans it. Months are imported from HistData's free ASCII
  archives (`providers/histdata.py`: bid/ask/sizes per print, timestamps in EST
  without DST, shifted a fixed +5h to UTC — verified against the stored daily
  highs/lows). `tick_imports` is the per-instrument-month ledger, so a re-run
  is a no-op and `--force` replaces that month instead of duplicating it.
  `GET /api/markets/{market}/ticks` is an explicit, row-capped range read.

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
once bars exist. Extra forex instruments come from two Eastmoney venues the FX
list (`m:119`) does not carry, registered by `instruments.seed_forex_extras()`
at startup with a stored `eastmoney_secid`: spot metals (`XAUUSD` / `XAGUSD`,
`122.XAU` / `122.XAG`) and the 20 offshore-renminbi crosses (`USDCNH` first,
`133.<SYMBOL>`). Gold/silver futures stay in `futures` (`GC00Y` / `SI00Y`).

### Data module — `backend/datafeed/`

The catalog mirrors TuShare's tables and fields (2000-point tier), so switching
the source does not change the schema. BaoStock fills the bars today; TuShare
takes the rest once the token allows it.

- `fields.py` is the **single** implementation of the 17 adjusted fields and the
  factor chain (ported verbatim from the Qlib project's `market_fields.py`).
- A sync writes the mirror layer (TuShare-shaped raw tables) and derives the
  adjusted layer (`daily_bar`) in the same run, so the factor engine and the
  `.bin` exporter keep working unchanged.
- `DATASET_SYNCERS` maps a dataset name to its sync function, so adding a
  dataset does not grow an `if` chain. `completeness.py` compares each day's
  symbol count with the trailing median; `/api/data/health` and the sync-run
  note report under-filled days.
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
`strategy:write`, `backtest:run`, `indicator:write` and `agent:admin` (global
assistant model/agent/skill configuration). The module scopes fall back to
`register`, so existing tokens keep working.

`REQUIRE_API_TOKEN=false` (default) keeps auth permissive for local dev. Set `true` in production.

### Database layer — `core/db.py`

PostgreSQL only, via `psycopg` 3 + `psycopg_pool`. Public API: `query`, `execute`, `execute_one`, `execute_values`, `transaction`, `_connection`, `init_schema`, `init_pool`, `is_available`, `close`, `aquery`, `DBError`, `TIERS`.

- `DATABASE_URL` is required. The pool is opened in the FastAPI lifespan and closed on shutdown.
- `query()` returns `list[dict]` via `dict_row`. JSONB columns come back as Python dict/list.
- `transaction()` stores its connection in a `ContextVar`; every helper inside the block reuses it, so nested `execute()` joins the transaction. Do **not** call `conn.commit()` inside a transaction body.
- psycopg3 binds `str` as `text`, and PostgreSQL has no `text → timestamptz/date/jsonb/boolean` cast. Pass Python `datetime` for time columns, `Jsonb(obj)` for JSONB (handled by `_adapt_params`), and real booleans. Empty strings must not be written to timestamp columns.
- `execute_values` accepts both `(cursor, sql, rows)` and `(sql, rows)`; `VALUES %s` is expanded explicitly and batched under PostgreSQL's 65535-parameter limit.
- A plain Python list binds as **JSONB**; for a PostgreSQL array parameter (`= ANY(%s)`) wrap it in `core.db.Array` (batch/job queries do).
- `init_schema()` executes `schema.sql` in one transaction under `pg_advisory_xact_lock`, so concurrent workers are safe. There are no runtime ALTER migrations.

### Frontend — sidebar + drawer + content

The shell is a three-column frame: a 248px **sidebar**, a **drawer**, and the
content. The sidebar holds the module menu (icon + label, Settings pinned at the
bottom) and, under it, the **session list**; the drawer holds the current
module's entity list (or the active session's assistant); the content is the
selected page.

- `components/SessionList.vue` and `composables/useSessions.ts` are the session
  manager. An open strategy workbench and an open chart are both sessions, so
  they are listed together (grouped Strategies / Charts) instead of as a tab
  strip over the canvas: label, the inner page (or market · interval), an agent
  dot, a close control, and one `+` per group. The rows are only a view over
  `stores/strategyTabs.ts` and `stores/charts.ts`; the URL stays the source of
  truth (`?id=`, `?chart=`), and every switch or close goes through
  `canLeaveTab()`. At ≤900px the sidebar collapses to a 60px icon rail and the
  list is hidden; the content header then carries a compact session `<select>`
  + `+` (`components/SessionSwitcher.vue`).
- **Workspace state is server-side.** The open strategy/chart sessions are a
  project-scoped record (`workspace_state`: `state` JSONB, `rev` for optimistic
  writes), read and written through `GET|PUT /api/system/workspace` by
  `composables/useWorkspaceSync.ts`; localStorage stays the synchronous boot
  cache. The web app and a desktop shell therefore share one session list, and a
  writer that loses the `rev` race re-reads instead of overwriting. The schema
  is at revision 33. `GET /api/system/info` also reports `api_version` and
  `min_client_version`, so a client can gate itself against the API it found.
- `components/PageMenuDrawer.vue` is the middle column. Entity modules publish
  their **entity list** into it — the page keeps the data and renders the list,
  and `WorkbenchLayout.vue` teleports that markup into the drawer — so the
  middle column is the factor / strategy / account list itself, not a menu.
  Settings has no entity list, so the drawer falls back to its page menu, with
  the page's `sections` (`navigation.ts`) indented under the active page and
  selected by `?view=` (Data and Jobs use this instead of in-page tab rows).
  The drawer runs the full window height, is drag-resizable up to two thirds of
  the body beside the sidebar (at least 240px stays for the canvas) and
  collapses to nothing; open state and the per-mode width are shared across
  modules (`stores/drawer.ts`, persisted in `localStorage`). At ≤900px it
  becomes a fixed overlay and starts closed. Its header carries the menu
  toggle: the panel is the primary surface, so that button collapses the
  **rail** (icons only), not the drawer; the content header carries the drawer
  toggle. The **rail** folds away completely: the top-right cluster carries a
  panel toggle for it — the same glyph as the content toggle with the left
  pane filled — next to the notifications bell and the content toggle, so the
  two panes of the frame are toggled side by side. Pressing it hides the whole
  rail (module menu and session list) and gives the canvas the full window;
  pressing it again brings it back. `stores/layout.ts` (`af.layout`) keeps the
  rail state and a second toggle: the panel icon at the right of the top-right
  cluster (notifications / EN·中 / panel) hides the whole content column, so
  the session panel takes the window beside the rail — the chat-as-main-window
  layout.
- **One header per column.** A *session* page (a chart, a strategy) has no
  shell bar: the artifact supplies the content column's only header. The shell
  renders the bar and the `#af-artifact-head` target (`MainLayout`), and the
  page teleports its name, views and actions into it: a strategy's bar is a
  **tab strip** — `概览` plus a `+` menu that appends Backtests / Source &
  versions / Deployments — with one primary action and a `⋯` menu; the chart
  puts its toolbar there (market/interval/symbol, live quote,
  replay/alerts/indicators). The bar also carries the drawer toggle and, at
  ≤900px, the session switcher. Identity is not repeated: the sidebar
  row and the assistant header already name the session.
- `components/ModuleBar.vue` is the **content header for page modules only**
  (Factor library / Screener / Mining runs / Factor pools; Operations /
  Instances / Accounts): its page tabs. Settings shows its page title because
  the drawer is its menu. `moduleForRoute()`, `pageKeyForRoute()` and
  `isSessionRoute()` derive module, page and header owner, so a page is
  declared once. `?view=` selects a page; detail tabs never move the page
  highlight (a selected strategy keeps *All strategies* active).
- Backtests and parameter sweeps are **children of a strategy**: they live in
  the strategy's Backtests tab (`Runs | Sweeps`), not in the drawer. The
  Overview is the **research canvas**. A **version table** lists every version
  with its note, completed-run count, the best run's return / Sharpe / max DD /
  Calmar (best by the chosen metric, Sharpe by default) and the Δ of that metric
  against the previous version; clicking a version selects its best run (a cold
  open does the same for the newest version), shift-clicking adds it as a
  comparison baseline (up to three, colour-coded and clipped to the runs' common
  window, each rebased to the selected run's starting capital). The equity and
  drawdown chart and the metric deltas follow the selection; deltas are relative
  to the first baseline, named above them. A **run table** lists the selected
  version's runs (version, name, period, return, Sharpe, max DD, Calmar, trades,
  win rate, status) with sortable columns, adds a column per grid parameter when
  a sweep is scoped, selects a run on click and toggles it as a baseline on
  shift-click; an `All versions` toggle widens it for cross-version reading. No per-run price/holdings/trade panel is shown
  here: the version and parameter comparison is the point (the run detail page
  keeps fills).
- **Parameter research is scoped to a version.** A sweep belongs to the source
  version its runs came from (`core/jobs.get_batch` derives `source_version` from
  `backtest_runs`), so the research card lists only the selected version's
  batches: a batch selector, a metric selector, a sensitivity chart per
  parameter (best and mean of the metric at each value) and, for two-parameter
  grids, a heatmap whose cells select the run behind them. `Compare top 3` makes
  the batch's best run the selection and the next two its baselines. Scoping to a
  batch filters the run table to that batch and adds a column per grid
  parameter; leaving the version drops the batch scope. The sweep action is only
  offered on the latest version, because `enqueue_batch` always runs the latest
  source.
- **Source & versions is one view**: a version selector drives the code shown,
  the spec/code-hash diff against the previous version and the restore action,
  so "what changed" and "the code that changed" sit together. **Deployments are
  status-first** (running/total, instance rows, the create form behind
  `+ New deployment`). **Activity** is a collapsible at the bottom of the
  Overview. `Overview / Backtests / Source & versions / Deployments` are
  **tabs of the canvas**, not of the header: the overview carries the entry
  points (`All backtests` on the run table, the source and deployment rows in
  the side column, the `+` menu), and each opens as a closable tab in the
  canvas **title bar** next to `概览`; closing a tab returns to the overview.
- The content below the header is the canvas (`WorkbenchLayout.vue`), with an
  optional `#toolbar` row above it (Trading's paper/live switch). Factors =
  IC / Overview / Health / Activity canvas for the factor picked in the drawer;
  Factor pools = combined IC / members / versions; Strategies = equity-first
  Overview / Backtests / Source / Deployments / Activity; Trading = Operations
  dashboard (portfolio equity/cash/market value, allocation bars) / account /
  instance canvas. Charts is the chart canvas alone: each chart is a session
  in the sidebar (market/symbol/interval, `?chart=`), and each keeps its own
  instrument; alerts open in a drawer. The watchlist page was removed.
- the primary canvas is chart-first: Factors opens on **IC analysis** (IC over
  time, decay, long/short cumulative), Strategies opens on a **run comparison**
  (one run against a baseline — default the best run of the previous version —
  solid vs dashed equity/drawdown, with metric deltas), Trading accounts open on
  **Equity** when the account has history, and Charts is the chart. The Screener
  adds a signal distribution strip above its ranked table; Settings (including
  Jobs) is a system area.
- long-running work reports progress **where it was started**: Factors shows its
  compute bar, Strategies → Backtests shows queued/running backtest jobs (cancel,
  refresh on completion), Data shows sync runs, and Settings → Jobs is the
  cross-module ops queue (all tasks + job batches). Tasks is not a first-level
  module. The updates arrive over the realtime stream (`composables/useRealtime.ts`),
  not a timer: pages load once over HTTP and refresh when their topic fires.

- **Strategy sessions.** The Strategies module is one session per open strategy
  (`?id=<strategy_id>`), like the chart sessions: a session *is* the strategy's
  workbench, not a create form, and it is listed in the sidebar under
  *Strategies*. `stores/strategyTabs.ts` persists the open list and each
  session's inner page, `views/Strategies.vue` is the shell and
  `views/strategies/StrategyWorkbench.vue` is the per-strategy canvas, keyed by
  the id so nothing leaks between them. The three-column frame stays. The middle
  column follows the entry point (`stores/strategyPanel.ts`): the module menu is
  the traditional page and keeps the **strategy list** in the drawer, while a
  session opened from the session list is the harness and gets that **session's
  assistant** there instead (the browse session has no strategy to talk to, so
  it keeps the list). The panel is mounted by the session, not by the shell:
  `components/TabAssistantPanel.vue` teleports itself into `#af-drawer-chat`
  and registers the drawer title. `WorkbenchLayout` takes a `browser` prop to
  hand the drawer over, and only clears a drawer title it registered itself. The session group's `+` opens a
  **browse session** (`?id=browse`): the strategy list *is* that session's body
  (`StrategyBrowserCompact`, with All backtests / Portfolios / Python
  strategies in its footer), and picking a row — or pressing `+ New strategy` —
  `replaceId`s that same session with the strategy's workbench. **New strategy is
  a session page of its own and writes nothing until it is complete**: the `+`
  opens a tab marked `creating` with a client-side id (`new-…`,
  `stores/strategyTabs.ts`), listed as *新建策略 · 创建中*, whose drawer is the
  assistant at scope `draft:<id>` (`assistant.draft_scope`) and whose content
  column is hidden — no workbench exists yet, because no strategy does. The
  draft agent (definition *策略构思*, `scope_kind='draft'`) interviews the user
  in chat: it infers what it can ("做黄金" = futures + gold), asks only for what
  is missing (market, universe, interval, engine, name, and the engine's source:
  expression / code / pool), and restates the whole definition before writing.
  Its tools are `get_market_catalog`, `list_factor_pools` and `create_strategy`;
  `create_strategy` refuses an incomplete or invalid definition (unknown market,
  planned market, unknown universe, missing expression/code/pool) and otherwise
  writes the strategy with `service.create_strategy(origin='agent')`, then
  `assistant.adopt_thread` moves the thread, its turns and its steps onto
  `strategy:<id>` — the workbench opens on the same transcript. The panel emits
  `created` from that tool result; the shell `replaceId`s the tab, restores the
  content column and the overview appears beside the assistant. Closing the
  session drops the draft; nothing was ever persisted before the tool call.
  The chart's `→ Strategy` opens the same chat with its market/interval/universe
  already stated as context (`?new=1`).
  (`?pick=1` links still resolve to the browse session.)
  `onBeforeRouteLeave` cannot see a session switch, so
  `composables/useTabGuard.ts` carries the unsaved-form guard for the session
  list, the browse session and the router alike.
- **Agent follow.** Work created by the in-page assistant is tagged
  `origin='agent'`; the Strategies shell subscribes to
  `job`/`run`/`event` and, while `af.agentFollow` is on (default), opens a
  session for the strategy an agent is working on. It never yanks the inner page
  of the session you are already on — the workbench refreshes itself. A manual
  pick in the browse session or the session list pauses it
  (`af.agentFollow=0`); the toolbar strip shows
  what the agent is doing and can resume. Agent rows carry an `AI` badge and a
  dot on their session row, the browser filters by source, and the Backtests
  table groups flat rows by version (column + filter) — research is many
  versions × many runs.
- **Dev SSE needs the API origin.** Vite's dev proxy buffers
  `text/event-stream`, so `services/stream.ts` points EventSource at
  `http://<host>:8200` when the page runs on :3001 (CORS already allows it);
  builds served by FastAPI use a relative path. `VITE_API_ORIGIN` overrides.
- entity selection is URL-driven (`?factor=`, `?id=`, `?account=`,
  `?instance=`, `?symbol=`) and `?tab=` is used only inside a canvas. On entry a
  module restores the URL selection, else the last entity (`useLastEntity`,
  `af.last.<scope>`), else the first row; the canvas is only empty when the
  library itself is empty.
- page-level create actions belong to the browser/canvas toolbar (`+ New
  strategy`, `+ New account`), not to the navigation.
- `stores/sidebar.ts` was removed; pages no longer publish entity lists into a
  sidebar.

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

Rail icons are declared once in `navigationIcons.ts` (`ICONS`).

| Page | Purpose |
|------|---------|
| **Charts** | Chart-tab workbench for indicators and signals (one tab per market/symbol, symbol search, multi-indicator, multi-timeframe, replay, live quotes, alerts drawer) |
| **Factors** | Filterable factor list with health badges, per-factor detail (expression, IC/ICIR, IC curve, decay, long/short, health drift, alerts), cross-sectional screener, create/edit expressions, compute buttons and progress |
| **Data** | Dataset catalog, provider status, sync/backfill, run history, data quality, instrument coverage |
| **Strategies** | Strategy workbench: browser + Overview / Backtests / Source & versions / Deployments / Activity canvas |
| **Backtest** | Strategy list under Strategies; the body runs the selected strategy and lists its runs |
| **Trading** | Operations dashboard (portfolio equity/cash/market value, allocation, fleet, exceptions, plans, activity) plus account/instance workspaces, orders/fills and portfolio plans |
| **Settings** | Factor/system settings, PostgreSQL and market-data status |

### Frontend i18n — optional Chinese

`src/i18n/index.ts` is a dependency-free translator: English strings are the
keys, `t(key, params)` falls back to English, and the locale is persisted in
`localStorage` (`alphaforge.locale`). Chinese dictionaries live under
`src/i18n/zh/` (`common`, `home`, `markets`, `data`, `factors`, `health`,
`indicators`, `strategies`, `backtest`, `trading`, `settings`) and are merged
in one place. **Settings → General** (`/settings?view=general`, the Settings
landing page) holds the interface language — English / 中文, applied instantly
and stored per browser. New UI text must be wrapped in `t()`
and its pair added to the matching zh file; chart/tooltip strings rendered in
script should also use `t()`.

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
- `compute.py` computes over one instrument's adjusted bars: 65 indicators in
  four categories — trend (MA/EMA/WMA/BOLL/MACD/Supertrend/Ichimoku/
  linear-regression channel/pivot points…), momentum (RSI/KDJ/Stoch RSI/
  KST/Vortex…), volatility (ATR/STD/historical volatility/Ulcer/Mass…) and
  volume (OBV/AD/CMF/VWAP…). `STD` is a population standard deviation;
  `RSI`/`ATR` use Wilder smoothing (shared ATR seed); `KDJ` uses TDX recursive
  smoothing.
- `GET /api/indicator/catalog`, `/symbols`, `/values` (all `read` scope).
  `/values` returns the bars it computed from, so the page can draw candles
  next to the indicator. A parameter name the indicator does not declare is a
  400 (not a silent fall back to the default), so a misspelled key cannot
  return a series the caller did not ask for; out-of-range values are still
  clamped and echoed in `resolved_params`.
- `POST /api/indicator/values/batch` computes many indicator instances over
  one bar load and returns aligned `dates`/`bars` plus a `series` entry per
  instance (id, key, panel, resolved params, outputs). The chart page uses it
  for TradingView-style multi-indicator layouts: several overlays on price,
  one pane per visible subpanel, per-instance color/params/visibility, and a
  layout persisted in `localStorage` per `market:symbol`. It is capped at 20
  instances; duplicates of the same key with different params are allowed.
- **Research window.** Both value endpoints accept `range` (`1y/3y/5y/10y/all`)
  and prepend a 600-bar warm-up before an explicit `start`, so a 250-bar
  indicator is not NaN across a short window; `INDICATOR_MAX_BARS` defaults to
  12000. The payload carries `times` (epoch ms), market-local intraday labels
  and raw OHLC derived from the row `factor`. Downsampling aggregates buckets
  (first open, max high, min low, last close, summed volume) and takes the
  last indicator value; it never strides individual candles. `GET
  /api/markets/{market}/series` returns the same bars without an indicator, for
  comparison overlays and CSV export. Chart indicators may pin a higher
  `interval` (true MTF, aligned forward onto the chart's bars).
- **Alerts.** `above/below` compare an output with a constant;
  `cross_above/cross_below` compare it with `price` or another output of the
  same indicator. A rule holds 1–4 conditions with AND/OR, runs on its own
  `interval` (default `1d`), and rejects lookahead outputs (Ichimoku `chikou`).
  Universe alerts fingerprint the symbol, so every matching name reports once
  per bar date.
- **Chart chrome.** The chart has no left rail: market/interval and symbol search
  sit in a toolbar on the chart card, and each active indicator or strategy is a
  TradingView-style legend row floating over the chart's top-left as a
  transparent overlay (color, label/params, latest values; eye and a `⋯` menu
  with settings, move up/down, remove appear on hover). `Reset layout` lives in the
  legend header; the ECharts legend box is hidden so the two do not duplicate
  each other. The chart opens on the latest bar of the selected range (1Y by
  default; 3Y/5Y/All are presets) with live quotes, and replay keeps its own
  start-date picker.
- **Chart-page tools.** The chart page also carries TradingView-style bar
  replay (pick a start bar on the chart or by date, play/pause, step, speed, keyboard shortcuts; indicators still computed from full history) and a
  contextual signal-alert drawer for the focused indicator/symbol. The chart
  card can go fullscreen. Indicator formulas are Python/TDX-flavoured, not
  Pine Script: built-ins are pandas/numpy functions in `compute.py`; custom
  formulas use the tiny TDX language in `custom.py`.
- **Chart research surface.** The toolbar carries the range preset, an
  adjusted/raw price switch (raw OHLC is derived from `factor`), a log/percent
  price axis (percent rebases on the first bar), corporate-action
  markers (a step in the stored factor), a CSV export, a data table, a
  comparison symbol (rebased onto the first aligned close), a factor overlay
  (`GET /api/factor/{name}/series`, own pane) and a backtest overlay (`?run=`,
  fills drawn as buy/sell arrows). A drawing layer (horizontal line, trend line,
  rectangle, undo/clear) persists per `market:symbol:interval` in
  `localStorage`; anchors are stored in price space so the raw/percent axes
  agree. A statistics strip shows total return, annualised
  volatility, Sharpe, max drawdown, skew, excess kurtosis and lag-1
  autocorrelation for the loaded window. `→ Strategy` creates a blank strategy
  seeded with the chart's market/universe/interval. A downsample badge reports
  the bucket ratio, a data-quality badge reports gaps/staleness, and a stale
  daily chart triggers a throttled history sync instead of silently staying old.
- **Chart assistant writes.** `chart_action` is a client-side instruction: the
  tool returns `{chart_action: {...}}` and `TabAssistantPanel` emits it once;
  the chart applies add/remove indicator, range, comparison, factor, price mode
  and event markers. It has no server-side effect.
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
- **Indicators dialog and styles.** One searchable dialog
  (`IndicatorsLibraryDialog.vue`) covers built-in and custom indicators, with
  category chips, favorites and recents in localStorage; indicator rows add
  with catalog defaults. Each instance's gear opens
  `IndicatorSettingsDialog.vue`: Inputs, Style (base color, per-output colors,
  line width/style, opacity, precision) and Visibility (on/off plus timeframe
  checkboxes; an empty list means every timeframe). `ActiveIndicator` carries
  those fields, and the layout is stored as `{v:3, indicators}`.
  The Charts module (`/markets`) is indicator/signal research only:
  strategy overlays and the chart strategy tester were removed; backtests live
  in Strategies. A completed run's fills can still be drawn on the chart
  read-only (`GET /api/backtest/runs/{id}/overlay`), which is evidence, not an
  in-chart strategy evaluation. Each chart is a **session** in the sidebar (`?chart=<id>` plus
  market/symbol/interval, persisted in `localStorage`): the Charts group's `+`
  opens another chart and each row carries its own close control.
- **Custom indicators** (`custom.py`) are user formulas saved in
  `custom_indicators` under keys like `custom:dual_ema_spread`. The language
  is deliberately not the factor engine's: fields `OPEN/HIGH/LOW/CLOSE/VOL/
  AMOUNT`, functions `MA EMA SMA REF SUM STD MAX MIN HHV LLV COUNT ABS SQRT
  LOG IF`, arithmetic and parentheses, literal windows 1–500. `SMA(X,N,M)` is
  TDX-recursive, rolling windows use `min_periods=1`, and only the built-ins
  stay pinned to the module's own conventions. **Statements and outputs**:
  `X = expr;` defines a variable (later statements may use it), `NAME: expr;`
  declares a named output (up to 4), and a single bare expression is the
  unnamed default; variables and outputs cannot be mixed in the same formula.
  Comparisons (`< > <= >= == !=`), `AND/OR/NOT` and `IF(cond, a, b)` produce
  0/1 series. Creating and deleting need the `register` scope; the catalog
  lists them under `category: custom`.
- **Data quality on the chart.** `GET /api/markets/{market}/instruments/{symbol}/quality`
  compares the instrument's stored dates against the market's session union
  (A-share daily uses `daily_bar` itself) and reports gaps, staleness, zero
  volume and bad factor rows; the chart shows an amber badge when any is
  present. `GET /api/markets/{market}/series` is the indicator-free bar read.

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
`Indicators` dialog has a `TradingView library` browser that lists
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
  min_amount, max_sector_weight, skip_limit_moved, `allow_short`,
  `max_gross_exposure`, `max_short_exposure`; shorting is code-strategy only),
  `CostModel` (commission,
  min commission, stamp duty, slippage; all bps), and an optional `benchmark`
  symbol. Validation rejects bad enums and unparsable expressions; explicit
  zeros are kept so validation can reject them. A cost field the caller leaves
  out falls back to the market's `default_cost_model` (forex pays no commission
  or stamp duty, A-shares do), so a non-A-share backtest is not charged
  印花税 by accident.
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

- `set_universe` takes either an explicit symbol list or a **named universe**
  (`context.set_universe("csi300")`), which the parent resolves at load time,
  so a code strategy keeps live membership without embedding a symbol list.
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
  reason)` and `print` (captured to the job log). `get_history`/`subscribe`
  return the strategy's own bar interval (`1d` is accepted as "the panel's
  bars"). Targets are
  `[-max_short_exposure, 1]` with `Σ|w| ≤ max_gross_exposure`; a negative
  target needs `allow_short` and a `shortable` instrument. `get_position`
  reports `market_value` including the contract multiplier.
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

- `engine.py` — a bar loop. The signal is read at the close of a rebalance
  bar; orders execute at the **next** bar's open. Rebalance anchors are
  calendar based (first bar of each trading day / ISO week / month, plus the
  analysis start), evaluated on the venue clock for intraday panels, never
  "every fifth loaded bar", so the expression lookback cannot shift them.
  Sells run before buys; lot size 100; suspended and limit-moved names are
  refused and recorded as `skipped` trades with a reason; quantities are capped
  by cash **including commission** and by 10% of the bar's volume
  (`BACKTEST_PARTICIPATION_RATE`, converted from raw volume to adjusted shares
  with `factor`); sells carry realized `pnl`. A fill that cannot happen stays
  pending for `BACKTEST_PENDING_DAYS` trading days (converted to bars on an
  intraday panel) instead of being dropped, buys that cannot all be funded are
  scaled together, and a holding past its delist date is closed at its last
  close. On a T+1 venue shares bought on the current venue day cannot be sold
  in a later bar of that same day. The limit test compares the **open** with
  the day's limit price (scaled by `factor`), or a band derived from
  `price_limit_pct` when the venue has neither a limit price nor a flag, never
  the close-derived `is_limit_up` flag. Intraday bars carry no
  limit/suspension flags (`spec.available_fields(market, interval)`), so the
  band is always derived there and a missing bar means the name did not trade. Per-symbol `TradingRules` drive
  lot/tick/tradability; the contract `multiplier` scales notional and PnL,
  `margin_rate` admits orders against equity and triggers a liquidation pass
  when maintenance is breached, and negative targets open shorts when
  `constraints.allow_short` and the instrument is `shortable`. Code strategies
  enter through the optional `target_provider` / `decision_dates` seam: the
  provider sees real cash and holdings, returns target weights (and audit
  reasons), and `_execute` still owns every trading rule. `benchmark_close`
  overrides the equal-weight benchmark; `should_stop` makes
  `/api/backtest/cancel` work. Holdings are marked with the last traded close
  carried forward, so a symbol whose venue was closed (or whose feed is stale)
  on a date another venue traded is valued flat, not at zero.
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
  `job_batches` row (chunked under root+child batches above 500 combinations).
  `GET /api/backtest/batches/{id}` returns every run of the sweep and the
  `param_keys` the grid varied, so a results table can build one column per
  parameter. Persists `backtest_runs`, `backtest_equity`,
  `backtest_trades`. Run lists are summary-only and paginated; the detail
  endpoint downsamples equity and pages trades.
- `runner.chart_overlay(run_id, symbol)` is the chart seam for one run: equity,
  the filled buys/sells of one symbol and that symbol's OHLC bars across the run
  window (downsampled, market-aware fields), exposed at
  `GET /api/backtest/runs/{id}/overlay`.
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
  Paper/Live switch filters accounts, instances, orders and plans. The mode is
  **derived from the account's broker connection**, never stored on the
  account: `broker_accounts.environment` is one of `paper` / `demo` / `live`
  and `trade_accounts_view` projects it to `mode` (`paper` for paper/demo,
  `live` for live). A live/demo account can be configured before an adapter is
  installed; it is marked non-executable until `adapter_key` resolves to an
  installed adapter and the environment is verified. Accounts is
  administration. Instance rows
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
  positions and then projects it into the panel's adjusted units
  (`strategies/service.research_state`) before the decision, so
  `get_position` and `data.current()` share one price universe and match the
  backtest; execution still uses raw prices. `g` and child state do not persist
  between steps. Fills use `COALESCE(raw_close, close)` — a broker quotes raw
  prices, the adjusted series is research-only. Guardrails: internal paper
  environment only, account must be `active`, `max_order_value` per order,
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
- `brokers/` is the execution plugin layer. `base.py` defines the
  `BrokerAdapter` protocol and canonical DTOs (`BrokerOrderRequest`,
  `BrokerOrder`, `BrokerFill`, `BrokerAccount`, `BrokerPosition`) plus an error
  taxonomy (`BrokerRejected` / `BrokerUnknownState` / …). `registry.py` is the
  explicit supported list (`available` / `data_only` / `planned`); a planned
  provider cannot be connected. `default.py` (Eastmoney/Binance data + internal paper fills), `paper.py` and
  `exness.py` are the first implementations; a live broker adds one module and
  one registry row.
  `adapters.py` is a compatibility facade.
- **A configured broker is also the preferred market-data source.** When a
  real connection has `quotes` / `bars` capability and `use_for_data` is on, it
  becomes the market's quote/bar source ahead of the vendor feeds. The shared
  `Eastmoney (default)` connection (`is_default`, public endpoint, optional
  `EASTMONEY_API_KEY`, data-only)
  fills the gap when no real broker and no explicit quote feed is configured;
  it is seeded at startup, can be deleted (the deletion is remembered in `system_settings`) and restored from Accounts with **Restore default data source**. `trading/broker_data.py` owns
  this resolution; accounts prefer their own broker, then an explicitly bound
  quote feed, then the market default. `broker_accounts.use_for_data` /
  `data_priority` control precedence. A-share daily bars still come from the
  Data module unless a real (non-default) broker with bar capability exists.
- `gateway.py` is the only place adapter DTOs are written to
  `trade_orders`/`trade_fills`; it owns the client order id and the
  unknown-state rule (query, never retry). `connections.py` owns
  `broker_accounts` config only. `reconcile.py` compares a venue snapshot with
  the local mirror and writes `reconcile_mismatch` / `reconcile_applied` audit
  rows; the paper adapter reconciles against itself.
- `portfolio_plans.py` groups account-level plans under one header. Approval
  and execution are best-effort across legs (cross-account execution is not
  atomic) and each leg records its own status/error.
- `matcher.py` fills pending orders on the first bar **after** the order's
  trade date: open price, slippage, lot rules, limit checks, the account's
  `max_order_value`/`max_positions`, a participation cap on volume
  (`PAPER_PARTICIPATION_RATE`), T+1 locks keyed by `trade_fills.bar_date`,
  manual reservations, and expiry (`PAPER_MAX_PENDING_DAYS`). Rules come from
  `markets/rules.py` per symbol (lot, tick rounding, T+1, shortable,
  multiplier, margin), fills go through `markets/accounting.py`, and
  `max_order_value` compares notional (`|q| × price × multiplier`). Skips and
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
  for `PAPER_MAX_PENDING_DAYS`; the backtest does the same with
  `BACKTEST_PENDING_DAYS` (default: the paper value): an order that is suspended,
  at the open's limit or short of volume stays pending and is retried on later
  bars, then expires. Buys that cannot all be funded are scaled by one common
  factor instead of starving the names later in the list, and a holding past its
  `stock_basic.delist_date` is closed at its last close (run warnings say so).
- `connections.py` holds the broker/exchange connections configured from
  **Settings → Accounts** (QuantDinger's Accounts concept). **Secrets are never
  stored**: a connection records only the environment variable names that hold
  its keys (`credential_env`), so the database and git stay clean and rotating
  a key needs no redeploy. A connection owns one immutable `environment`
  (`paper` / `demo` / `live`) and one registered provider; `check()` probes the
  adapter and reports data and trading capability separately. A startup seed
  creates one shared `Eastmoney (default)` connection (`is_default`, public
  Eastmoney/Binance data, internal paper fills); every paper account references
  it, while a real broker connection is 1:1 with its local account. The
  account's paper/live mode is derived from the connection. A connection used by an account cannot change its
  venue/environment or be deleted; an account with positions/fills cannot be
  re-pointed. Plans, orders and fills snapshot `connection_id` and
  `execution_environment` so history does not change when a connection does.
  `POST /api/trading/accounts/{id}/reconcile|sync` expose reconciliation and
  fill import; `/api/trading/broker-providers` exposes the registry.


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
