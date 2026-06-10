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

import json
import logging
import uuid
from datetime import datetime
from typing import Optional

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException

from backend.factors.services import (
    _resolve_factor_formula, _infer_category, _describe_factor,
    _safe_float, _sanitize, _compute_factor_quality_score,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/factor", tags=["factor"])

# ── Auto-migrations (run at import time) ──────────────────────────────

def _run_migrations():
    """Create/update tables used across all factor sub-routers."""
    from backend.core.db import query, transaction

    migrations = [
        ("factor_registry status",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'active'"),
        ("factor_registry workflow_stage",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS workflow_stage TEXT DEFAULT 'discovery'"),
        ("factor_registry factor_type",
         "ALTER TABLE factor_registry ADD COLUMN IF NOT EXISTS factor_type TEXT DEFAULT 'time_series'"),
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


_run_migrations()


# ── Include sub-routers ──────────────────────────────────────────────
# Each sub-router uses APIRouter() (no prefix).
# Routes are already /path format, so they mount correctly under /api/factor.

from backend.factors import (
    routes_core,
    routes_management,
    routes_fundamental,
    routes_compute,
    routes_analysis,
    routes_mining,
    routes_portfolio,
    routes_risk,
    routes_custom,
    routes_advanced,
)

for sub in [routes_advanced,     # MUST be first: specific routes before {factor_name} catch-all
            routes_custom,       # analysis-jobs before {factor_name}
            routes_management,   # notes-presets, favorites, pools, strategies before {factor_name}
            routes_fundamental,  # MUST be before core: stock-pools, factors-with-ic, data-diagnostics
            routes_core, routes_compute,
            routes_compute, routes_analysis, routes_mining,
            routes_portfolio, routes_risk, routes_custom]:
    router.include_router(sub.router)

# The `router` object is what gets included in dashboard/app.py
