"""Factor module API entry point — includes all sub-routers.

Refactored from a single 6000+ line file into domain-specific modules:
- routes_core.py:       Factor CRUD (list, register, status, delete)
- routes_management.py: Notes, combinations, presets, pools, strategies, favorites, custom factors
- routes_compute.py:    Factor compute (dispatch, cancel, progress, job history)
- routes_analysis.py:   Single factor analysis, decay, batch analysis, backtest

All sub-routers use APIRouter() (no prefix) and are included here.
The parent router provides the /api/factor prefix.
"""

import logging

from fastapi import APIRouter

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/factor", tags=["factor"])

# ── Auto-migrations (run at import time) ──────────────────────────────

def _run_migrations():
    """Create/update tables used across all factor sub-routers."""
    from datetime import UTC, datetime, timedelta

    from backend.core.db import execute, query, transaction

    migrations = [
        ("factor_registry status",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'active'"),
        ("factor_registry tier",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS tier TEXT DEFAULT 'inventory'"),
        ("factor_registry factor_type",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS factor_type TEXT DEFAULT 'time_series'"),
        ("factor_registry updated_at",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NOW()"),
        ("factor_registry source_detail",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS source_detail JSONB DEFAULT '{}'"),
        ("factor_registry deleted_at",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ DEFAULT NULL"),
        ("factor_registry expression",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS expression TEXT DEFAULT ''"),
        ("factor_registry processors",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS processors JSONB DEFAULT '[]'"),
        ("factor_change_log table",
         """CREATE TABLE IF NOT EXISTS factor_change_log (
            id BIGSERIAL PRIMARY KEY,
            factor_name TEXT NOT NULL,
            change_type TEXT NOT NULL DEFAULT 'update',
            old_value JSONB,
            new_value JSONB,
            changed_by TEXT DEFAULT 'system',
            created_at TIMESTAMPTZ DEFAULT NOW()
          )"""),

        # ── Performance Indexes (DB1-DB3) ──
        ("idx factor_ic_metrics lookup",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_ic_metrics_lookup ON factor_ic_metrics (factor_name, stock_pool)"),
        ("idx factor_ic_timeseries lookup",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_ic_timeseries_lookup ON factor_ic_timeseries (factor_name, stock_pool, date)"),
        ("idx factor_economic_cache lookup",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_economic_cache_lookup ON factor_economic_cache (factor_name, stock_pool)"),
        ("idx factor_registry deleted",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_registry_deleted ON factor_registry (deleted_at) WHERE deleted_at IS NOT NULL"),
        ("idx factor_monitoring_log factor",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_monitoring_log_factor ON factor_monitoring_log (factor_name, check_date DESC)"),
        ("idx compute_jobs status",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_compute_jobs_status ON compute_jobs (status, created_at DESC)"),
        ("idx compute_job_logs job",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_compute_job_logs_job ON compute_job_logs (job_id, id)"),
        ("idx factor_registry factor_name",
         "CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_registry_factor_name ON factor_registry (factor_name)"),
        ("idx compute_jobs stock_pool",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_compute_jobs_stock_pool ON compute_jobs (stock_pool, created_at DESC)"),
        # ── Missing Tables (DI1-DI2) ──
        ("factor_alerts table",
         """CREATE TABLE IF NOT EXISTS factor_alerts (
            id BIGSERIAL PRIMARY KEY,
            factor_name TEXT NOT NULL,
            stock_pool TEXT DEFAULT '',
            alert_type TEXT NOT NULL DEFAULT 'ic_drift',
            severity TEXT DEFAULT 'warning',
            message TEXT DEFAULT '',
            details JSONB DEFAULT '{}',
            acknowledged BOOLEAN DEFAULT FALSE,
            acknowledged_at TIMESTAMPTZ,
            acknowledged_by TEXT DEFAULT '',
            created_at TIMESTAMPTZ DEFAULT NOW()
          )"""),
        ("idx factor_alerts active",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_alerts_active ON factor_alerts (factor_name, acknowledged, created_at DESC) WHERE acknowledged = FALSE"),
    ]
    for name, sql in migrations:
        try:
            with transaction() as conn:
                cur = conn.cursor()
                cur.execute(sql)
                conn.commit()
                cur.close()
        except Exception as e:
            logger.debug(f"Migration '{name}' skipped (already exists): {e}")

    # Create tables used by sub-routers before cleaning them up.
    for name, sql in [
        ("factor_filter_presets", """
            CREATE TABLE IF NOT EXISTS factor_filter_presets (
                id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '',
                filters JSONB NOT NULL DEFAULT '{}', created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )"""),
        ("factor_favorites", """
            CREATE TABLE IF NOT EXISTS factor_favorites (
                factor_name TEXT NOT NULL, user_id TEXT NOT NULL DEFAULT 'default',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (factor_name, user_id)
            )"""),
        ("compute_jobs", """
            CREATE TABLE IF NOT EXISTS compute_jobs (
                id TEXT PRIMARY KEY, library_id TEXT DEFAULT '', library_name TEXT DEFAULT '',
                stock_pool TEXT DEFAULT '', status TEXT DEFAULT 'pending',
                progress INTEGER DEFAULT 0, total_factors INTEGER DEFAULT 0,
                computed_factors INTEGER DEFAULT 0, error TEXT DEFAULT '',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), started_at TIMESTAMPTZ,
                completed_at TIMESTAMPTZ, duration_seconds REAL
            )"""),
        ("compute_job_logs", """
            CREATE TABLE IF NOT EXISTS compute_job_logs (
                id BIGSERIAL PRIMARY KEY, job_id TEXT NOT NULL,
                log_ts TIMESTAMPTZ NOT NULL DEFAULT NOW(), log_msg TEXT
            )"""),
        ("compute_state", """
            CREATE TABLE IF NOT EXISTS compute_state (
                id TEXT PRIMARY KEY DEFAULT 'global',
                status TEXT DEFAULT 'idle', progress INTEGER DEFAULT 0,
                total INTEGER DEFAULT 0, computed INTEGER DEFAULT 0,
                error TEXT, logs_json TEXT DEFAULT '[]',
                task_id TEXT DEFAULT '', last_computed_at TIMESTAMPTZ,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )"""),
        ("factor_monitoring_log", """
            CREATE TABLE IF NOT EXISTS factor_monitoring_log (
                id BIGSERIAL PRIMARY KEY,
                factor_name TEXT NOT NULL,
                stock_pool TEXT DEFAULT '',
                check_date TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                recent_ic_mean FLOAT,
                historical_ic_mean FLOAT,
                ic_drift FLOAT,
                status TEXT DEFAULT 'unknown',
                alerts JSONB DEFAULT '[]'
            )"""),
        ("monitoring_schedules", """
            CREATE TABLE IF NOT EXISTS monitoring_schedules (
                id TEXT PRIMARY KEY,
                frequency TEXT DEFAULT 'daily',
                time_utc TEXT DEFAULT '02:00',
                stock_pool TEXT DEFAULT '',
                lookback INTEGER DEFAULT 60,
                alert_threshold TEXT DEFAULT 'warning',
                created_at TIMESTAMPTZ DEFAULT NOW(),
                active BOOLEAN DEFAULT TRUE
            )"""),
    ]:
        try:
            query(f"SELECT 1 FROM {name} LIMIT 1")
        except Exception:
            try:
                with transaction() as conn:
                    cur = conn.cursor()
                    cur.execute(sql)
                    conn.commit()
                    cur.close()
            except Exception as e:
                logger.warning(f"Migration failed for {name}: {e}")

    # ── Auto-cleanup policies (DB4) ──
    # Run artifacts only: job logs and finished analysis caches. Factor rows and the
    # monitoring/alert history are never purged. The observation record *is* what health
    # management reads, and it cannot be reconstructed after the fact — `$close` is
    # adjusted, so a re-adjusted history yields a different IC than was observed.
    try:
        def _cutoff(days) -> str:
            return (datetime.now(UTC) - timedelta(days=int(days))).strftime("%Y-%m-%d %H:%M:%S")

        for table, column, days, extra in [
            ("compute_job_logs", "log_ts", 30, ""),
        ]:
            try:
                execute(f"DELETE FROM {table} WHERE {column} < %s{extra}", (_cutoff(days),))
            except Exception as e:
                logger.debug(f"Cleanup of {table} skipped: {e}")
    except Exception as e:
        logger.debug(f"Cleanup skipped: {e}")


def run_migrations() -> dict:
    """Run all pending database migrations. Returns status summary.

    Called explicitly via POST /api/system/migrate or on startup for
    backward compatibility. Returns dict with created/skipped/failed counts.
    """
    results = {"created": [], "skipped": [], "failed": []}
    # Re-run the migration logic but track results
    from backend.core.db import transaction

    migration_sqls = [
        ("factor_registry status",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'active'"),
        ("factor_registry tier",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS tier TEXT DEFAULT 'inventory'"),
        ("factor_registry expression",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS expression TEXT DEFAULT ''"),
        ("factor_registry processors",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS processors JSONB DEFAULT '[]'"),
        ("idx factor_ic_metrics lookup",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_ic_metrics_lookup ON factor_ic_metrics (factor_name, stock_pool)"),
        ("factor_alerts table",
         """CREATE TABLE IF NOT EXISTS factor_alerts (
            id BIGSERIAL PRIMARY KEY, factor_name TEXT NOT NULL,
            stock_pool TEXT DEFAULT '', alert_type TEXT NOT NULL DEFAULT 'ic_drift',
            severity TEXT NOT NULL DEFAULT 'warning', message TEXT DEFAULT '',
            details JSONB DEFAULT '{}', acknowledged BOOLEAN DEFAULT FALSE,
            acknowledged_at TIMESTAMPTZ, acknowledged_by TEXT DEFAULT '',
            created_at TIMESTAMPTZ DEFAULT NOW()
          )"""),
    ]

    for name, sql in migration_sqls:
        try:
            with transaction() as conn:
                cur = conn.cursor()
                cur.execute(sql)
                conn.commit()
                cur.close()
            results["created"].append(name)
        except Exception as e:
            if "already exists" in str(e).lower() or "duplicate" in str(e).lower():
                results["skipped"].append(name)
            else:
                results["failed"].append({"name": name, "error": str(e)})

    return results


# Migrations are now called from the lifespan handler in dashboard/app.py.
# The run_migrations() function remains public for explicit invocation via
# POST /api/system/migrate.


# ── Include sub-routers ──────────────────────────────────────────────
# Each sub-router uses APIRouter() (no prefix).
# Routes are already /path format, so they mount correctly under /api/factor.

from backend.factors import (
    routes_advanced,
    routes_analysis,
    routes_compute,
    routes_core,
    routes_ingest,
    routes_management,
    routes_notifications,
)

# Qlib-dependent route modules are mounted only when compute is enabled.
# Cloud (COMPUTE_ENABLED=false) runs without pyqlib, the binary store, or any
# on-demand evaluation — only metadata, register, ingest and read endpoints.
from backend.factors.market_data import is_compute_enabled  # noqa: E402

_compute_enabled = is_compute_enabled()

# Metadata-only modules are mounted in both modes. routes_ingest must come
# before routes_core so /{factor_name}/ic is matched before the catch-all.
_sub_routers: list = [
    routes_ingest,        # /batch, /{factor_name}/ic (no Qlib)
    routes_management,    # presets, favorites, workflow (no Qlib)
    routes_notifications, # notifications (no Qlib)
    routes_core,          # CRUD, register, detail, change log (no Qlib)
]
if _compute_enabled:
    # All three Qlib-dependent modules must come before routes_core because of
    # the {factor_name} catch-all; ordering is preserved within this branch.
    _sub_routers = [
        routes_advanced,     # monitoring/check, check-all, ic-series — Qlib compute
        routes_analysis,     # /analysis, decay-history, batch-analysis — Qlib compute
        *_sub_routers,
        routes_compute,      # /compute, /compute/single, /compute/cancel — Qlib compute
    ]
    logger.info("Compute enabled: mounted advanced, analysis, compute routes")
else:
    logger.info("Compute disabled (COMPUTE_ENABLED=false); "
                "advanced, analysis, compute routes not mounted")

for sub in _sub_routers:
    router.include_router(sub.router)

# The `router` object is what gets included in dashboard/app.py
