# AlphaForge — Production Design

## 1. System Architecture

```
┌────────────────────────────────────┐
│   Miners (Qlib · AlphaGPT · …)      │
│   expressions + pre-computed IC     │
└────────────────┬───────────────────┘
                 │ REST: /batch, /{name}/ic (Bearer token)
                 ▼
┌────────────────────────────────────┐
│   Backend (FastAPI, :8200)          │
│   registry · engine · monitoring    │
└───────┬────────────────────┬────────┘
        │ metadata + IC      │ read-only bars
        ▼                    ▼
┌──────────────────┐  ┌──────────────────┐
│ alphaforge (PG)  │  │ qlib_cn (PG)     │
│ factors, IC, jobs│  │ daily_bar        │
└──────────────────┘  └──────────────────┘
```

**Key design principle**: the platform is a registry with a lightweight, Qlib-free expression engine. Market data is read-only from a separate PostgreSQL database; factor values are never stored. IC can be computed locally or pushed by miners.

## 2. Data Model

| Table | Purpose |
|---|---|
| `factor_registry` | Factor identity, expression, provenance, workflow state |
| `factor_ic_metrics` | One IC summary per `(factor, stock_pool)` |
| `factor_ic_timeseries` | Per-date IC series |
| `factor_monitoring_log` | Drift check results |
| `factor_alerts` | Warning/critical alerts and acknowledgement |
| `monitoring_schedules` | Saved monitoring schedules |
| `factor_change_log` | Workflow/status/tier audit trail |
| `factor_filter_presets`, `factor_favorites` | UI state |
| `system_settings` | Platform settings |
| `api_tokens` | SHA-256 token hashes, per-project scopes |
| `compute_jobs` / `compute_job_logs` | Background compute state, heartbeat, progress log |
| `market_membership` | Market baskets (csi300 seeded from an instruments file) |

`backend/core/schema.sql` is the single source of truth; `init_schema()` applies it idempotently under an advisory lock.

## 3. Ingest Contract

- `POST /api/factor/batch` — idempotent on `batch_id`; 409 if the same `batch_id` covers a different factor set.
- `PUT /api/factor/{name}/ic` — idempotent on `(factor, stock_pool, batch_id)`; upserts the summary and optional series.

Scopes: `read`, `register`, `ingest`. Tokens are minted with `scripts/mint_token.py`.

## 4. Compute Engine

`backend/factors/engine/` implements a Pratt parser, 18 rolling/elementwise operators
(`Ref/Mean/Std/Sum/Max/Min/Quantile/Rank/Slope/Resi/Rsquare/IdxMax/IdxMin/Corr/Greater/Less/Abs/Log`),
a `COPY`-based panel loader over `daily_bar`, processors, and IC/decay/long-short/risk math.
Panels are float32 to match the Qlib store's precision. Numeric parity is checked against
pyqlib with `make test-parity` (a dev-only oracle, not a service dependency).

## 5. Monitoring

Drift is computed from stored IC only: recent window mean vs full-history mean, sign flip, positive ratio → healthy / warning / critical. No external data source is consulted.

## 6. Deployment

- Direct server deployment: Python 3.11 venv + FastAPI + psycopg, no containers.
- Build the Vue app once (`npm run build`); FastAPI serves `frontend/vue/dist`.
- Two PostgreSQL databases are prerequisites: `alphaforge` (metadata) and `qlib_cn` (daily bars).
- Run uvicorn under systemd with 1–4 workers; schema init and compute jobs are advisory-locked.
- `DATABASE_URL` and `MARKET_DATABASE_URL` are the required connection settings; `DB_POOL_*` tune the pools.
- `GET /health/live` is liveness; `GET /health/ready` checks metadata PostgreSQL and reports market data.

## 7. Operations

- Schema init is idempotent and safe for concurrent workers.
- Tokens: mint/revoke via `scripts/mint_token.py` / `scripts/revoke_token.py`.
- Backups: standard PostgreSQL dump; all application state lives in the database.
