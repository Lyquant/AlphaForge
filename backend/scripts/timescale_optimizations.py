"""TimescaleDB optimization script.

Run this once to create continuous aggregates and convert paper trading tables to hypertables.

Usage:
    python backend/scripts/timescale_optimizations.py
"""

from backend.core.db import execute_one, query


def run_all():
    """Run all TimescaleDB optimizations."""

    print("1. Creating continuous aggregates for data catalog...")
    # Daily bars summary
    execute_one("""
        CREATE MATERIALIZED VIEW IF NOT EXISTS daily_bars_summary
        WITH (timescaledb.continuous, timescaledb.materialized_only = FALSE) AS
        SELECT time_bucket('1 month', date) AS bucket,
               symbol,
               COUNT(*) AS records,
               MIN(date) AS min_date,
               MAX(date) AS max_date
        FROM daily_bars
        GROUP BY bucket, symbol
        WITH NO DATA;
    """)
    print("   Created daily_bars_summary")

    # Refresh policy for daily_bars_summary
    try:
        execute_one("SELECT add_refresh_policy('daily_bars_summary', INTERVAL '1 hour');")
        print("   Added refresh policy for daily_bars_summary")
    except Exception:
        pass

    print("2. Creating continuous aggregates for storage stats...")
    execute_one("""
        CREATE MATERIALIZED VIEW IF NOT EXISTS storage_stats
        WITH (timescaledb.continuous) AS
        SELECT 'daily_bars' AS hypertable_name, COUNT(*) AS total_rows
        FROM daily_bars
        UNION ALL
        SELECT 'factor_values', COUNT(*)
        FROM factor_values;
    """)
    print("   Created storage_stats")

    print("3. Converting paper trading tables to hypertables...")
    for table in ['paper_pnl', 'paper_orders']:
        try:
            execute_one(f"""
                SELECT create_hypertable('{table}', 'created_at', if_not_exists => TRUE,
                                         migrate_data => TRUE);
            """)
            print(f"   Converted {table} to hypertable")
        except Exception as e:
            print(f"   {table}: {e}")

    print("4. Adding retention policies for paper trading tables...")
    for table in ['paper_pnl', 'paper_orders']:
        try:
            execute_one(f"""
                SELECT add_retention_policy('{table}', drop_after => INTERVAL '1 year',
                                            if_not_exists => TRUE);
            """)
            print(f"   Added retention policy for {table}")
        except Exception as e:
            print(f"   {table} retention: {e}")

    print("5. Converting compute_job_logs to hypertable...")
    try:
        execute_one("""
            SELECT create_hypertable('compute_job_logs', 'log_ts', if_not_exists => TRUE,
                                     migrate_data => TRUE);
        """)
        execute_one("SELECT add_retention_policy('compute_job_logs', drop_after => INTERVAL '90 days', if_not_exists => TRUE);")
        print("   Converted compute_job_logs to hypertable with 90-day retention")
    except Exception as e:
        print(f"   compute_job_logs: {e}")

    print("6. Setting chunk intervals for existing hypertables...")
    # Ensure appropriate chunk sizes
    try:
        execute_one("SELECT set_chunk_time_interval('daily_bars', INTERVAL '3 months');")
        print("   Set daily_bars chunk interval to 3 months")
    except Exception:
        pass
    try:
        execute_one("SELECT set_chunk_time_interval('factor_values', INTERVAL '3 months');")
        print("   Set factor_values chunk interval to 3 months")
    except Exception:
        pass

    print("\nDone! All TimescaleDB optimizations applied.")


if __name__ == "__main__":
    run_all()
