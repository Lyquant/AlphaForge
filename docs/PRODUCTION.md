# Production Runbook

AlphaForge is a single-tenant research and paper-trading service. This runbook
describes the supported production topology, deployment, backup, observability
and incident response.

## Topology

```
reverse proxy (TLS, optional shared rate limit)
        │
        ├── alphaforge-api.service    uvicorn :8200, N workers, WORKER_MODE=external
        ├── alphaforge-worker.service scripts/run_worker.py --types backtest (one per slot)
        └── alphaforge-worker-aux.service sync / market sync / alerts / preview
                    │
              PostgreSQL (alphaforge)          # metadata, jobs, IC, plans, audit
              PostgreSQL (alphaforge_market)   # read-only daily_bar/index_bar
```

The API and the workers share `DATABASE_URL`. Workers claim jobs only through
`core/jobs.py` with `worker_id` fencing; they never serve HTTP. Capacity is
per job type (`JOB_CONCURRENCY_*`): start one backtest worker process per
slot, and keep one auxiliary worker for sync/alerts/preview. Trading ticks are
enqueued by `scripts/run_trader.py` and executed by the auxiliary worker (or a
dedicated `WORKER_TYPES=trading_tick` process). The market database is
read-only for all processes.

**Schema v6 migration (one-time, brief downtime):** the queue moved from
one-active-job-per-slot to per-type capacity. Stop the API, workers and
trader, run `scripts/migrate.py` (it drops `uq_compute_active_job`), then
start the workers before the API. Old API processes must not run against the
new schema; do not roll back the code without restoring the old index.

## Configuration gate

Set `APP_ENV=prod` (or `staging`) and copy `prod.env.example` to
`/etc/alphaforge/alphaforge.env` (mode 0600). The API refuses to start when:

- `REQUIRE_API_TOKEN` is false and no `ALPHAFORGE_API_TOKEN`/file is set
- `LOG_FORMAT` is not `json`
- `CORS_ORIGIN` is empty
- `DATABASE_URL` points at localhost
- `MARKET_DATABASE_URL` is empty

## Deploy

```bash
git pull
.venv/bin/pip install -r requirements.lock
.venv/bin/pip install -e . --no-deps
.venv/bin/python scripts/migrate.py        # explicit migration step
cd frontend/vue && npm ci && npm run build && cd ../..
sudo systemctl restart alphaforge-api alphaforge-worker alphaforge-worker-aux
curl -fsS http://127.0.0.1:8200/health/ready
```

Rollback: restore the previous release directory, run
`pg_restore` from the pre-deploy dump if the schema changed, then restart.
Migrations are forward-only; take a backup before every deploy.

## Backups, RPO and RTO

- Nightly `alphaforge-backup.timer` → `scripts/backup_db.sh` → `pg_dump -Fc`.
- Offsite: set `BACKUP_S3_URI`; the script uploads after the local dump.
- Retention: 30 days local by default (`RETENTION_DAYS`).
- Target **RPO 24h** (nightly dump; enable WAL archiving/PITR for lower).
- Target **RTO 1h** (restore + `scripts/migrate.py` + readiness check).
- Quarterly restore drill:
  ```bash
  createdb alphaforge_restore
  DATABASE_URL=postgresql://.../alphaforge_restore scripts/restore_db.sh backups/alphaforge-<stamp>.dump
  ```

## Observability

- `/health/live` — process only.
- `/health/ready` — DB, schema version, market DB, external worker heartbeat
  (503 when any gates fail).
- `/api/system/metrics` — Prometheus text: HTTP count/latency by route,
  job queue depth/age, DB pool gauges, schema version. Requires `read` scope.
- Logs are JSON with `request_id`; inbound `X-Request-ID` is echoed.
- Suggested alerts:
  - `alphaforge_job_oldest_queued_seconds > 300`
  - `alphaforge_jobs{status="queued"} > 20`
  - `/health/ready` failing for 2 minutes
  - `alphaforge_db_pool{state="waiting"} > 0` for 5 minutes
  - 5xx rate > 1% over 5 minutes

## Security

- Every mutating endpoint requires `register`/`trade`; reads require `read`.
  Auth fails closed whenever a token is configured.
- Tokens expire (`scripts/mint_token.py --days 90`); rotate with
  `scripts/rotate_token.py <old> --days 90`.
- Strategy code runs in a spawned child with a scrubbed environment, a pure
  module allowlist, rlimits and a hard timeout. This is **process isolation,
  not an OS sandbox**; treat `register` tokens as trusted operators. For
  untrusted authors, replace the executor with nsjail/firejail or a container.
- `RATE_LIMIT_BACKEND=postgres` gives a shared limiter across API workers.
  `TRUST_PROXY_HEADERS=true` only behind a gateway that rewrites the header.
- The remote `/api/system/migrate` endpoint is disabled outside dev unless
  `ALLOW_REMOTE_MIGRATE=true`.

## Retention

`RETENTION_ENABLED=true` starts a daily job (and `scripts/purge.py` runs it
manually). Defaults: events/logs/notifications 30d, idempotency keys 7d,
rate-limit counters 1d, audit/backtest runs 365d.

## Load test

```bash
k6 run -e BASE_URL=http://127.0.0.1:8200 -e ALPHAFORGE_API_TOKEN=<read-token> scripts/load_test.js
```

Thresholds: p95 < 1.5s, error rate < 1%. Market-data-heavy tests should run
against a staging database with representative coverage.

## Known limitations

- No live broker adapter; trading is paper-only.
- The code sandbox is process-level, not a hardened OS sandbox.
- PIT fundamentals are catalogued but blocked on a provider.

## Realtime push (SSE)

The UI no longer polls: the API keeps a `LISTEN alphaforge_events` connection
(one per uvicorn worker) and streams domain events to the browser at
`GET /api/events/stream`. `GET /api/markets/quotes/stream` does the same for the
chart's live quote. Everything else stays REST.

Operational consequences:

- **Graceful shutdown must be bounded.** An open SSE stream is a long-lived
  request; without a timeout uvicorn waits for it forever and a deploy hangs.
  Both the api unit and `make dev-backend` pass `--timeout-graceful-shutdown`
  (10s in production, 5s in dev). Clients reconnect automatically.
- **Reverse proxies must not buffer.** For nginx:

  ```nginx
  location /api/ {
      proxy_pass http://127.0.0.1:8200;
      proxy_http_version 1.1;
      proxy_buffering off;          # required for text/event-stream
      proxy_read_timeout 3600s;     # do not cut an idle stream at 60s
      proxy_set_header Authorization $http_authorization;
  }
  ```

  The API already sends `X-Accel-Buffering: no` and `Cache-Control: no-cache`.
- **Auth.** EventSource cannot set headers, so `/api/events/stream` and
  `/api/markets/quotes/stream` also accept `?token=`. No other path does.
- **Metrics.** Streams are excluded from the request-latency histogram, so the
  p95 stays meaningful.
- **Quote freshness** is bounded by the upstream snapshot APIs (3s cache in
  `markets/quotes.py`); pushing does not make the feed faster than its source.
