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
│   registry · ingest · monitoring    │
└────────────────┬───────────────────┘
                 │ psycopg3 pool
                 ▼
┌────────────────────────────────────┐
│   PostgreSQL                        │
│   metadata · IC summary/series      │
│   monitoring history · tokens       │
└────────────────────────────────────┘
```

**Key design principle**: the platform is a registry, not a compute engine. It never evaluates expressions, holds no market data, and stores no factor values. IC results are computed by the mining side and pushed in.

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

`backend/core/schema.sql` is the single source of truth; `init_schema()` applies it idempotently under an advisory lock.

## 3. Ingest Contract

- `POST /api/factor/batch` — idempotent on `batch_id`; 409 if the same `batch_id` covers a different factor set.
- `PUT /api/factor/{name}/ic` — idempotent on `(factor, stock_pool, batch_id)`; upserts the summary and optional series.

Scopes: `read`, `register`, `ingest`. Tokens are minted with `scripts/mint_token.py`.

## 4. Monitoring

Drift is computed from stored IC only: recent window mean vs full-history mean, sign flip, positive ratio → healthy / warning / critical. No external data source is consulted.

## 5. Deployment

- Direct server deployment: Python 3.11 venv + FastAPI + psycopg, no containers.
- Build the Vue app once (`npm run build`); FastAPI serves `frontend/vue/dist`.
- PostgreSQL is an external prerequisite (local service or managed instance).
- Run uvicorn under systemd with 1–4 workers; schema init is advisory-locked.
- `DATABASE_URL` is the only required connection setting; `DB_POOL_*` tune the pool.
- `GET /health/live` is liveness; `GET /health/ready` checks PostgreSQL and the schema.

## 6. Operations

- Schema init is idempotent and safe for concurrent workers.
- Tokens: mint/revoke via `scripts/mint_token.py` / `scripts/revoke_token.py`.
- Backups: standard PostgreSQL dump; all application state lives in the database.
