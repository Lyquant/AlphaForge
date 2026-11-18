"""Root conftest — points the app at the PostgreSQL test database."""

import os
import sys
from urllib.parse import urlparse

import pytest

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://localhost:5432/alphaforge_test"
)
os.environ["DATABASE_URL"] = TEST_DATABASE_URL

_db_name = urlparse(TEST_DATABASE_URL).path.lstrip("/")
if not _db_name.endswith("_test"):
    raise RuntimeError(
        f"Refusing to run tests against '{_db_name}': the database name must end with '_test'"
    )

_TRUNCATE_TABLES = (
    "compute_job_logs, compute_jobs, universe_membership, "
    "data_sync_state, data_sync_runs, "
    "factor_analysis_cache, factor_ic_timeseries, factor_ic_metrics, factor_change_log, factor_alerts, "
    "factor_monitoring_log, monitoring_schedules, factor_filter_presets, "
    "factor_favorites, factor_registry, system_settings, api_tokens, "
    "backtest_equity, backtest_trades, backtest_runs, "
    "trade_orders, trade_positions, trade_audit, trade_accounts, strategies, broker_accounts, "
    "market_bars, market_instruments, market_universes"
)


@pytest.fixture(scope="session", autouse=True)
def _database_schema():
    from backend.core.db import close, init_pool, init_schema

    init_pool()
    if not init_schema():
        raise RuntimeError(f"could not initialize the schema in {TEST_DATABASE_URL}")
    yield
    close()


@pytest.fixture(autouse=True)
def _clean_tables(_database_schema):
    from backend.core.db import execute
    from backend.factors.engine import panel
    from backend.markets import bars, universes

    execute(f"TRUNCATE {_TRUNCATE_TABLES} RESTART IDENTITY CASCADE")
    # The bar/universe caches outlive a truncate; a stale date would leak
    # between tests.
    for module in (bars, panel, universes):
        module.clear_cache()
    yield
