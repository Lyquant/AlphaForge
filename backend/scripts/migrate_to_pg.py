"""Migrate data from legacy storage (SQLite/JSON/Parquet) to PostgreSQL.

Usage:
    PYTHONPATH=/path/to/AlphaForge python alphaforge/scripts/migrate_to_pg.py

Detects and migr:
- experiments.db → experiments/runs/run_metrics tables
- live_trading.db → live_positions/live_orders/live_pnl/live_accounts
- paper_accounts.db → paper_accounts/paper_orders/paper_positions/paper_pnl
- users.json → users table
- strategies.json → strategies table
- sync_jobs.json → sync_jobs table
- models.json → models/active_models tables
- sources.json → data_sources table
- metadata/*.json → metadata table
- Daily Parquet files → daily_bars table
"""

import json
import logging
import os
import sqlite3
import sys
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_RUNTIME = PROJECT_ROOT / "data" / "runtime"


def ensure_pg():
    """Ensure PostgreSQL is available."""
    sys.path.insert(0, str(PROJECT_ROOT))
    from backend.core.db import init_schema, is_available, get_conn

    if not is_available():
        logger.error("PostgreSQL not available. Set DATABASE_URL or start Docker Compose.")
        sys.exit(1)

    init_schema()
    return get_conn()


def migrate_experiments():
    """Migrate experiments.db → PG experiments/runs/run_metrics tables."""
    db_path = DATA_RUNTIME / "experiments.db"
    if not db_path.exists():
        logger.info("No experiments.db found, skipping")
        return 0

    from backend.core.db import execute, query

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    migrated = 0

    try:
        # Experiments
        rows = conn.execute("SELECT * FROM experiments").fetchall()
        for r in rows:
            execute(
                "INSERT INTO experiments (id, name, description, created_at) VALUES (%s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                (r["id"], r["name"], r.get("description", ""), r["created_at"]),
            )
            migrated += 1

        # Runs
        rows = conn.execute("SELECT * FROM runs").fetchall()
        for r in rows:
            execute(
                """INSERT INTO runs
                (id, experiment_id, experiment_name, run_name, model_type, status,
                 params_json, metrics_json, tags_json, parent_run_id, curves_json,
                 artifacts_json, notes, started_at, completed_at, error, duration_seconds)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (id) DO NOTHING""",
                (
                    r["id"], r.get("experiment_id", ""), r["experiment_name"],
                    r["run_name"], r["model_type"], r["status"],
                    r.get("params_json", "{}"), r.get("metrics_json", "{}"),
                    r.get("tags_json", "[]"), r.get("parent_run_id"),
                    r.get("curves_json", "{}"), r.get("artifacts_json", "[]"),
                    r.get("notes", ""), r["started_at"], r.get("completed_at"),
                    r.get("error", ""), r.get("duration_seconds", 0),
                ),
            )
            migrated += 1

            # run_metrics
            metrics = json.loads(r.get("metrics_json", "{}"))
            for mname, mval in metrics.items():
                if isinstance(mval, (int, float)):
                    execute(
                        "INSERT INTO run_metrics (run_id, metric_name, metric_value) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                        (r["id"], mname, float(mval)),
                    )
    finally:
        conn.close()

    logger.info(f"Migrated {migrated} experiment/run records")
    return migrated


def migrate_live_trading():
    """Migrate live_trading.db → PG live_* tables."""
    db_path = DATA_RUNTIME / "live" / "live_trading.db"
    if not db_path.exists():
        logger.info("No live_trading.db found, skipping")
        return 0

    from backend.core.db import execute

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    migrated = 0

    try:
        for table in ("positions", "orders", "pnl", "accounts"):
            rows = conn.execute(f"SELECT * FROM {table}").fetchall()
            pg_table = f"live_{table}"
            for r in rows:
                d = dict(r)
                if table == "positions":
                    execute(
                        "INSERT INTO live_positions (symbol, account_type, account_id, data, updated_at) VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                        (d["symbol"], d.get("account_type", "live"), d.get("account_id", ""),
                         d["data"], d["updated_at"]),
                    )
                elif table == "orders":
                    execute(
                        "INSERT INTO live_orders (order_id, symbol, account_type, account_id, data, created_at) VALUES (%s,%s,%s,%s,%s,%s)",
                        (d.get("order_id"), d.get("symbol"), d.get("account_type", "live"),
                         d.get("account_id", ""), d["data"], d["created_at"]),
                    )
                elif table == "pnl":
                    execute(
                        "INSERT INTO live_pnl (account_type, account_id, data, created_at) VALUES (%s,%s,%s,%s)",
                        (d.get("account_type", "live"), d.get("account_id", ""), d["data"], d["created_at"]),
                    )
                elif table == "accounts":
                    execute(
                        "INSERT INTO live_accounts (account_type, account_id, data, created_at) VALUES (%s,%s,%s,%s)",
                        (d.get("account_type"), d.get("account_id", ""), d["data"], d["created_at"]),
                    )
                migrated += 1
    finally:
        conn.close()

    logger.info(f"Migrated {migrated} live trading records")
    return migrated


def migrate_paper_trading():
    """Migrate paper_accounts.db → PG paper_* tables."""
    db_path = DATA_RUNTIME / "live" / "paper_accounts.db"
    if not db_path.exists():
        logger.info("No paper_accounts.db found, skipping")
        return 0

    from backend.core.db import execute

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    migrated = 0

    try:
        rows = conn.execute("SELECT * FROM paper_accounts").fetchall()
        for r in rows:
            d = dict(r)
            execute(
                "INSERT INTO paper_accounts (id, name, initial_capital, strategy_ids, symbols, status, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                (d["id"], d["name"], d["initial_capital"], d.get("strategy_ids", "[]"),
                 d.get("symbols", "[]"), d.get("status", "running"), d["created_at"]),
            )
            migrated += 1
    finally:
        conn.close()

    logger.info(f"Migrated {migrated} paper trading records")
    return migrated


def migrate_users():
    """Migrate users.json → PG users table."""
    users_file = PROJECT_ROOT / "data" / "metadata" / "users.json"
    if not users_file.exists():
        logger.info("No users.json found, skipping")
        return 0

    from backend.core.db import execute

    data = json.loads(users_file.read_text())
    users = data.get("users", {})
    migrated = 0

    for username, u in users.items():
        execute(
            "INSERT INTO users (username, password_hash, role, created_at, last_login) VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (username, u["password_hash"], u.get("role", "viewer"),
             u.get("created_at", ""), u.get("last_login", "")),
        )
        migrated += 1

    logger.info(f"Migrated {migrated} users")
    return migrated


def migrate_strategies():
    """Migrate strategies.json → PG strategies table."""
    strat_file = DATA_RUNTIME / "strategies" / "strategies.json"
    if not strat_file.exists():
        logger.info("No strategies.json found, skipping")
        return 0

    from backend.core.db import execute

    items = json.loads(strat_file.read_text())
    migrated = 0

    for item in items:
        execute(
            """INSERT INTO strategies
            (id, name, strategy_type, model_id, factor_names, config, universe, account_ids, created_at, status, backtest_metrics)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            (
                item["id"], item["name"], item.get("strategy_type", "ml"),
                item.get("model_id", ""), json.dumps(item.get("factor_names", [])),
                json.dumps(item.get("config", {})), json.dumps(item.get("universe", [])),
                json.dumps(item.get("account_ids", [])), item.get("created_at", ""),
                item.get("status", "draft"),
                json.dumps(item.get("backtest_metrics", {})),
            ),
        )
        migrated += 1

    logger.info(f"Migrated {migrated} strategies")
    return migrated


def migrate_sync_jobs():
    """Migrate sync_jobs.json → PG sync_jobs table."""
    jobs_file = DATA_RUNTIME / "data_config" / "sync_jobs.json"
    if not jobs_file.exists():
        logger.info("No sync_jobs.json found, skipping")
        return 0

    from backend.core.db import execute

    data = json.loads(jobs_file.read_text())
    migrated = 0

    for job_id, job in data.items():
        execute(
            """INSERT INTO sync_jobs
            (id, name, source_id, target_table, frequency, status, params, last_run, next_run, error, created_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            (
                job_id, job.get("name", ""), job.get("source_id"),
                job.get("target_table"), job.get("frequency", "daily"),
                job.get("status", "idle"), json.dumps(job.get("params", {})),
                job.get("last_run"), job.get("next_run"),
                job.get("error", ""), job.get("created_at", ""),
            ),
        )
        migrated += 1

    logger.info(f"Migrated {migrated} sync jobs")
    return migrated


def migrate_daily_bars():
    """Migrate daily Parquet files → PG daily_bars table."""
    daily_dir = DATA_RUNTIME / "daily"
    if not daily_dir.exists() or not any(daily_dir.glob("*.parquet")):
        logger.info("No daily Parquet files found, skipping")
        return 0

    import pandas as pd
    from backend.core.db import execute

    migrated = 0
    for path in sorted(daily_dir.glob("*.parquet")):
        symbol = path.stem
        try:
            df = pd.read_parquet(path)
            if "date" not in df.columns:
                continue
            df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")

            for _, row in df.iterrows():
                execute(
                    """INSERT INTO daily_bars
                    (symbol, date, open, high, low, close, volume, amount, adjusted_close)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (symbol, date) DO NOTHING""",
                    (
                        symbol, row["date"],
                        float(row.get("open", 0)), float(row.get("high", 0)),
                        float(row.get("low", 0)), float(row.get("close", 0)),
                        float(row.get("volume", 0)), float(row.get("amount", 0)),
                        float(row.get("adjusted_close", 0)) if "adjusted_close" in row else None,
                    ),
                )
                migrated += 1
        except Exception as e:
            logger.warning(f"Failed to migrate {path}: {e}")

    logger.info(f"Migrated {migrated} daily bar records")
    return migrated


def migrate_models():
    """Migrate models.json → PG models/active_models tables."""
    models_file = DATA_RUNTIME / "models" / "models.json"
    if not models_file.exists():
        logger.info("No models.json found, skipping")
        return 0

    from backend.core.db import execute

    data = json.loads(models_file.read_text())
    migrated = 0

    for model_id, m in data.items():
        execute(
            """INSERT INTO models
            (id, name, model_type, version, qlib_config, rl_config, metrics, status, path, training_history)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            (
                model_id, m.get("name", ""), m.get("model_type", ""),
                m.get("version", ""), json.dumps(m.get("qlib_config", {})),
                json.dumps(m.get("rl_config", {})), json.dumps(m.get("metrics", {})),
                m.get("status", "registered"), m.get("path", ""),
                json.dumps(m.get("training_history", {})),
            ),
        )
        migrated += 1

    # Active model
    active_file = DATA_RUNTIME / "models" / "active_model.json"
    if active_file.exists():
        active = json.loads(active_file.read_text())
        for model_type, model_id in active.items():
            execute(
                """INSERT INTO active_models (model_type, model_id)
                   VALUES (%s, %s) ON CONFLICT (model_type) DO UPDATE SET model_id=EXCLUDED.model_id""",
                (model_type, model_id),
            )

    logger.info(f"Migrated {migrated} model records")
    return migrated


def migrate_data_sources():
    """Migrate sources.json → PG data_sources table."""
    sources_file = DATA_RUNTIME / "data_config" / "sources.json"
    if not sources_file.exists():
        logger.info("No sources.json found, skipping")
        return 0

    from backend.core.db import execute

    data = json.loads(sources_file.read_text())
    migrated = 0

    for source_id, s in data.items():
        execute(
            """INSERT INTO data_sources (name, source_type, credentials, enabled)
               VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING""",
            (
                s.get("name", source_id), s.get("source_type", ""),
                json.dumps(s.get("config", {})),
                s.get("status", "active") == "active",
            ),
        )
        migrated += 1

    logger.info(f"Migrated {migrated} data source records")
    return migrated


def migrate_metadata():
    """Migrate metadata/*.json → PG metadata table."""
    meta_dir = DATA_RUNTIME / "metadata"
    if not meta_dir.exists():
        logger.info("No metadata directory found, skipping")
        return 0

    from backend.core.db import execute

    migrated = 0
    for f in meta_dir.glob("*.json"):
        if f.name == "users.json":
            continue  # handled by migrate_users
        key = f.stem
        value = f.read_text()
        execute(
            """INSERT INTO metadata (key, value) VALUES (%s, %s)
               ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value""",
            (key, value),
        )
        migrated += 1

    logger.info(f"Migrated {migrated} metadata records")
    return migrated


def main():
    logger.info("=" * 60)
    logger.info("AlphaForge — Legacy Storage to PostgreSQL Migration")
    logger.info("=" * 60)

    conn = ensure_pg()
    total = 0

    migrations = [
        ("Experiments", migrate_experiments),
        ("Live Trading", migrate_live_trading),
        ("Paper Trading", migrate_paper_trading),
        ("Users", migrate_users),
        ("Strategies", migrate_strategies),
        ("Sync Jobs", migrate_sync_jobs),
        ("Models", migrate_models),
        ("Data Sources", migrate_data_sources),
        ("Metadata", migrate_metadata),
        ("Daily Bars", migrate_daily_bars),
    ]

    for name, fn in migrations:
        try:
            n = fn()
            total += n
        except Exception as e:
            logger.error(f"Migration {name} failed: {e}")

    logger.info(f"Migration complete. Total records migrated: {total}")


if __name__ == "__main__":
    main()
