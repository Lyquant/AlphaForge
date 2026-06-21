"""Factor module API entry point — includes all sub-routers.

Refactored from a single 6000+ line file into domain-specific modules:
- routes_core.py:       Factor CRUD (list, register, status, delete)
- routes_management.py: Notes, combinations, presets, pools, strategies, favorites, custom factors
- routes_fundamental.py: Stock pools, factors-with-IC, data diagnostics, fundamental overview
- routes_compute.py:    Factor compute (dispatch, cancel, progress, job history)
- routes_analysis.py:   Single factor analysis, decay, batch analysis, analysis jobs, backtest
- routes_mining.py:     Factor mining jobs, templates, factor testing
- routes_portfolio.py:  Portfolio construction, strategy backtest, correlation matrix
- routes_risk.py:       Transaction costs, walk-forward validation, risk analysis
- routes_custom.py:     Custom factor, analysis jobs, factor detail endpoint

All sub-routers use APIRouter() (no prefix) and are included here.
The parent router provides the /api/factor prefix.
"""

import logging

from fastapi import APIRouter

from backend.factors.services import _describe_factor, _infer_category

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/factor", tags=["factor"])

# ── Auto-migrations (run at import time) ──────────────────────────────

def _run_migrations():
    """Create/update tables used across all factor sub-routers."""
    from backend.core.db import query, transaction

    def _get_retention() -> dict:
        """Read factor data_retention from settings, fallback to defaults."""
        try:
            from backend.system.settings import get_factor_retention
            return get_factor_retention()
        except Exception:
            return {
                "factor_values_years": 2,
                "factor_ic_timeseries_years": 1,
                "factor_compression_months": 6,
                "live_factor_ic_days": 30,
                "factor_monitoring_log_days": 30,
                "factor_alerts_days": 90,
            }

    migrations = [
        ("factor_registry status",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'active'"),
        ("factor_registry workflow_stage",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS workflow_stage TEXT DEFAULT 'discovery'"),
        ("factor_registry factor_type",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS factor_type TEXT DEFAULT 'time_series'"),
        ("factor_registry updated_at",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NOW()"),
        ("factor_registry source_detail",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS source_detail JSONB DEFAULT '{}'"),
        ("factor_registry deleted_at",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ DEFAULT NULL"),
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
        ("idx factor_values lookup",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_values_lookup ON factor_values (factor_name, instrument, date)"),
        ("idx factor_ic_metrics lookup",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_ic_metrics_lookup ON factor_ic_metrics (factor_name, stock_pool)"),
        ("idx factor_ic_timeseries lookup",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_ic_timeseries_lookup ON factor_ic_timeseries (factor_name, stock_pool, date)"),
        ("idx factor_analysis_cache lookup",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_analysis_cache_lookup ON factor_analysis_cache (factor_name, stock_pool)"),
        ("idx factor_economic_cache lookup",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_economic_cache_lookup ON factor_economic_cache (factor_name, stock_pool)"),
        ("idx factor_backtest_cache lookup",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_backtest_cache_lookup ON factor_backtest_cache (factor_name, stock_pool)"),
        ("idx factor_registry deleted",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_registry_deleted ON factor_registry (deleted_at) WHERE deleted_at IS NOT NULL"),
        ("idx factor_monitoring_log factor",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_monitoring_log_factor ON factor_monitoring_log (factor_name, check_date DESC)"),
        ("idx compute_jobs status",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_compute_jobs_status ON compute_jobs (status, created_at DESC)"),
        ("idx compute_job_logs job",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_compute_job_logs_job ON compute_job_logs (job_id, id)"),
        ("idx daily_bars symbol_date",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_daily_bars_symbol_date ON daily_bars (symbol, date)"),
        ("idx stock_pools name",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_stock_pools_name ON stock_pools (name)"),
        ("idx factor_registry factor_name",
         "CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_registry_factor_name ON factor_registry (factor_name)"),
        ("idx compute_jobs stock_pool",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_compute_jobs_stock_pool ON compute_jobs (stock_pool, created_at DESC)"),
        ("idx factor_analysis_jobs type_status",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_analysis_jobs_lookup ON factor_analysis_jobs (type, status, created_at DESC)"),
        ("idx factor_values date",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_values_date ON factor_values (date DESC)"),

        # ── Missing Tables (DI1-DI2) ──
        ("live_factor_ic table",
         """CREATE TABLE IF NOT EXISTS live_factor_ic (
            id BIGSERIAL PRIMARY KEY,
            factor_name TEXT NOT NULL,
            stock_pool TEXT DEFAULT '',
            date TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            ic_value FLOAT,
            n_days INTEGER,
            source TEXT DEFAULT 'trading_terminal',
            created_at TIMESTAMPTZ DEFAULT NOW()
          )"""),
        ("idx live_factor_ic lookup",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_live_factor_ic_lookup ON live_factor_ic (factor_name, date DESC)"),

        ("factor_alerts table",
         """CREATE TABLE IF NOT EXISTS factor_alerts (
            id BIGSERIAL PRIMARY KEY,
            factor_name TEXT NOT NULL,
            stock_pool TEXT DEFAULT '',
            alert_type TEXT NOT NULL DEFAULT 'ic_drift',
            severity TEXT NOT NULL DEFAULT 'warning',
            message TEXT DEFAULT '',
            details JSONB DEFAULT '{}',
            acknowledged BOOLEAN DEFAULT FALSE,
            acknowledged_at TIMESTAMPTZ,
            acknowledged_by TEXT DEFAULT '',
            created_at TIMESTAMPTZ DEFAULT NOW()
          )"""),
        ("idx factor_alerts active",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_alerts_active ON factor_alerts (factor_name, acknowledged, created_at DESC) WHERE acknowledged = FALSE"),

        ("factor_versions table",
         """CREATE TABLE IF NOT EXISTS factor_versions (
            id BIGSERIAL PRIMARY KEY,
            factor_name TEXT NOT NULL,
            version INTEGER NOT NULL DEFAULT 1,
            expression TEXT,
            category TEXT,
            description TEXT,
            source_detail JSONB DEFAULT '{}',
            created_by TEXT DEFAULT 'system',
            created_at TIMESTAMPTZ DEFAULT NOW(),
            UNIQUE(factor_name, version)
          )"""),

        ("factor_synthesis_results table",
         """CREATE TABLE IF NOT EXISTS factor_synthesis_results (
            id TEXT PRIMARY KEY,
            expression TEXT NOT NULL,
            factor_name TEXT NOT NULL,
            base_factors JSONB NOT NULL DEFAULT '[]',
            method TEXT DEFAULT 'manual',  -- manual, genetic, evolved
            ic_mean FLOAT,
            ic_ir FLOAT,
            n_dates INTEGER,
            fitness_score FLOAT,
            created_by TEXT DEFAULT 'system',
            created_at TIMESTAMPTZ DEFAULT NOW()
          )"""),

        # ── Auto-cleanup policies (DB4) ──
        ("compute_job_logs cleanup",
         """DO $$ BEGIN
            DELETE FROM compute_job_logs WHERE log_ts < NOW() - INTERVAL '30 days';
          EXCEPTION WHEN OTHERS THEN NULL; END $$"""),
        ("factor_analysis_jobs cleanup",
         """DO $$ BEGIN
            DELETE FROM factor_analysis_jobs WHERE created_at < NOW() - INTERVAL '90 days' AND status = 'completed';
          EXCEPTION WHEN OTHERS THEN NULL; END $$"""),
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

    # ── Monitoring table cleanup (reads retention from settings) ──
    try:
        retention = _get_retention()
        for table, key, interval_name in [
            ("live_factor_ic", "live_factor_ic_days", "live_factor_ic_days"),
            ("factor_monitoring_log", "factor_monitoring_log_days", "factor_monitoring_log_days"),
            ("factor_alerts", "factor_alerts_days", "factor_alerts_days"),
        ]:
            days = retention.get(key, 30)
            col = "created_at" if table != "factor_monitoring_log" else "check_date"
            if table == "factor_alerts":
                sql = f"""DO $$ BEGIN
                    DELETE FROM factor_alerts WHERE acknowledged = TRUE AND acknowledged_at < NOW() - INTERVAL '{days} days';
                  EXCEPTION WHEN OTHERS THEN NULL; END $$"""
            else:
                sql = f"""DO $$ BEGIN
                    DELETE FROM {table} WHERE {col} < NOW() - INTERVAL '{days} days';
                  EXCEPTION WHEN OTHERS THEN NULL; END $$"""
            with transaction() as conn:
                cur = conn.cursor()
                cur.execute(sql)
                conn.commit()
                cur.close()
    except Exception as e:
        logger.debug(f"Monitoring cleanup skipped: {e}")

    # Seed factor_registry if empty
    try:
        result = query("SELECT COUNT(*) as cnt FROM factor_registry")
        if result and result[0]["cnt"] == 0:
            with transaction() as conn:
                cur = conn.cursor()
                cur.execute("SELECT DISTINCT factor_name FROM factor_values ORDER BY factor_name")
                for i, r in enumerate(cur.fetchall(), 1):
                    fid = f"FAC-{i:06d}"
                    fname = r["factor_name"]
                    cur.execute(
                        "INSERT INTO factor_registry (factor_id, factor_name, category, description, status, source, factor_type) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (factor_name) DO NOTHING",
                        (fid, fname, _infer_category(fname), _describe_factor(fname), "active", "pipeline", "time_series"),
                    )
                conn.commit()
                cur.close()
    except Exception as e:
        logger.warning(f"factor_registry seeding failed: {e}")

    # Create tables used by sub-routers
    for name, sql in [
        ("factor_combinations", """
            CREATE TABLE IF NOT EXISTS factor_combinations (
                id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '',
                factors JSONB NOT NULL DEFAULT '[]', method TEXT NOT NULL DEFAULT 'equal_weight',
                top_n INTEGER DEFAULT 30, stock_pool TEXT DEFAULT '',
                metrics JSONB NOT NULL DEFAULT '{}', created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )"""),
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
        ("factor_pools", """
            CREATE TABLE IF NOT EXISTS factor_pools (
                id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '', factor_names JSONB NOT NULL DEFAULT '[]',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )"""),
        ("factor_strategies", """
            CREATE TABLE IF NOT EXISTS factor_strategies (
                id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', code TEXT NOT NULL DEFAULT '',
                config JSONB NOT NULL DEFAULT '{}', backtest_metrics JSONB NOT NULL DEFAULT '{}',
                source_session_id TEXT DEFAULT '', created_by TEXT DEFAULT '',
                status TEXT DEFAULT 'draft', created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )"""),
        ("factor_research_notes", """
            CREATE TABLE IF NOT EXISTS factor_research_notes (
                note_id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '',
                factors JSONB NOT NULL DEFAULT '[]', notes TEXT DEFAULT '',
                tags JSONB NOT NULL DEFAULT '[]', method TEXT DEFAULT '',
                top_n INTEGER, stock_pool TEXT DEFAULT '',
                sharpe FLOAT, annual_return FLOAT, max_drawdown FLOAT, win_rate FLOAT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )"""),
        ("factor_analysis_jobs", """
            CREATE TABLE IF NOT EXISTS factor_analysis_jobs (
                id TEXT PRIMARY KEY, type TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
                params JSONB NOT NULL DEFAULT '{}', result JSONB NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'pending', created_by TEXT DEFAULT 'default',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), completed_at TIMESTAMPTZ,
                duration_seconds REAL, error TEXT
            )"""),
        ("factor_test_results", """
            CREATE TABLE IF NOT EXISTS factor_test_results (
                id TEXT PRIMARY KEY, factors JSONB NOT NULL DEFAULT '[]',
                stock_pool TEXT DEFAULT '', benchmark TEXT DEFAULT '000300',
                status TEXT DEFAULT 'pending', progress FLOAT DEFAULT 0,
                metrics_json JSONB DEFAULT '[]', error TEXT DEFAULT '',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), completed_at TIMESTAMPTZ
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
        ("factor_registry workflow_stage",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS workflow_stage TEXT DEFAULT 'discovery'"),
        ("idx factor_values lookup",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_values_lookup ON factor_values (factor_name, instrument, date)"),
        ("idx factor_ic_metrics lookup",
         "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_factor_ic_metrics_lookup ON factor_ic_metrics (factor_name, stock_pool)"),
        ("live_factor_ic table",
         """CREATE TABLE IF NOT EXISTS live_factor_ic (
            id BIGSERIAL PRIMARY KEY, factor_name TEXT NOT NULL,
            stock_pool TEXT DEFAULT '', date TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            ic_value FLOAT, n_days INTEGER, source TEXT DEFAULT 'trading_terminal',
            created_at TIMESTAMPTZ DEFAULT NOW()
          )"""),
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
    routes_custom,
    routes_fundamental,
    routes_live_gap,
    routes_management,
    routes_mining,
    routes_notifications,
    routes_portfolio,
    routes_risk,
    routes_synthesis,
)

for sub in [
    routes_advanced,     # MUST be first: specific routes before {factor_name} catch-all
    routes_custom,       # analysis-jobs before {factor_name}
    routes_analysis,     # MUST be before core: backtest, batch-backtest before {factor_name}
    routes_management,   # notes-presets, favorites, pools, strategies before {factor_name}
    routes_fundamental,  # MUST be before core: stock-pools, factors-with-ic, data-diagnostics
    routes_core,
    routes_compute,
    routes_mining,
    routes_portfolio,
    routes_risk,
    routes_notifications, # notifications (read-only, no conflicts)
    routes_synthesis,     # factor synthesis (must be before {factor_name} catch-all)
    routes_live_gap,      # live-backtest gap analysis
]:
    router.include_router(sub.router)


# ── Rate Limiting Middleware ──────────────────────────────────────


# The `router` object is what gets included in dashboard/app.py

# ── Optional Auth Dependency (for production) ─────────────────────

def _get_auth_dependency():
    """Get auth dependency — returns no-op in dev, real auth in prod.

    IMPORTANT: DEV_MODE defaults to "false" for safety. Setting it to "true"
    bypasses authentication — never do this in production.

    In production, uses get_current_user from auth routes (not require_admin).
    Module-level write permission is enforced by AuthMiddleware in app.py.
    """
    import os
    if os.getenv("DEV_MODE", "false").lower() == "true":
        return lambda: {"username": "dev", "role": "admin"}
    try:
        from backend.auth.routes import get_current_user
        return get_current_user
    except ImportError:
        return lambda: {"username": "unknown", "role": "admin"}

FACTOR_AUTH = _get_auth_dependency()
