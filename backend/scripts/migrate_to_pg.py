"""Migrate data from legacy storage (SQLite/JSON/Parquet) to PostgreSQL.

Usage:
    PYTHONPATH=/path/to/AlphaForge python alphaforge/scripts/migrate_to_pg.py

Detects and migrates:
- users.json → users table
- sync_jobs.json → sync_jobs table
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
        ("Users", migrate_users),
        ("Sync Jobs", migrate_sync_jobs),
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
