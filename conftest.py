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
os.environ["SEED_DEFAULT_QUOTE_FEEDS"] = "false"
os.environ["SEED_DEFAULT_HISTORY_FEEDS"] = "false"
os.environ["INDICATOR_ALERT_SCHEDULER_SECONDS"] = "0"
os.environ["AGENT_SCHEDULER_SECONDS"] = "0"
os.environ["AGENT_MEMORY_EXTRACT"] = "false"
os.environ["RETENTION_ENABLED"] = "false"

_db_name = urlparse(TEST_DATABASE_URL).path.lstrip("/")
if not _db_name.endswith("_test"):
    raise RuntimeError(
        f"Refusing to run tests against '{_db_name}': the database name must end with '_test'"
    )

_TRUNCATE_TABLES = (
    "compute_job_logs, compute_jobs, job_batches, universe_membership, "
    "data_sync_state, data_sync_runs, "
    "factor_analysis_cache, factor_ic_timeseries, factor_ic_metrics, factor_change_log, factor_alerts, "
    "factor_monitoring_log, monitoring_schedules, factor_filter_presets, "
    "factor_favorites, factor_versions, factor_pool_versions, factor_pool_members, factor_pools, "
    "factor_registry, system_settings, api_tokens, "
    "strategy_portfolio_members, strategy_portfolios, backtest_equity, backtest_trades, backtest_runs, "
    "trade_orders, trade_positions, trade_audit, trade_accounts, strategies, broker_accounts, "
    "market_bars, market_instruments, instrument_rules, market_universes, quote_feeds, history_feeds, custom_indicators, "
    "strategy_source_versions, strategy_logs, strategy_notifications, "
    "strategy_equity_snapshots, watchlist, indicator_alerts, indicator_alert_events, "
    "rebalance_plans, idempotency_keys, position_reservations, event_log, "
    "worker_heartbeats, rate_limit_counters, "
    "strategy_instances, trade_order_intents, trade_fills, strategy_positions, "
    "custom_indicator_versions, rebalance_plan_orders, "
    "agent_steps, agent_turns, agent_threads, "
    "agent_memories, agent_definitions, agent_definition_versions, agent_settings, "
    "agent_models, agent_skills, agent_documents, agent_embeddings, agent_triggers, "
    "agent_episodes, agent_lessons, agent_tasks, agent_task_steps"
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
    from backend.core import ratelimit

    ratelimit.reset()
    # The bar/universe caches outlive a truncate; a stale date would leak
    # between tests.
    for module in (bars, panel, universes):
        module.clear_cache()
    yield
    from backend.core import worker

    # Inline jobs run in background threads; truncating under them would race.
    worker.wait_idle(timeout=120)
