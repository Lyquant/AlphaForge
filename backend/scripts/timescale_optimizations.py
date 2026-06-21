"""TimescaleDB optimization script.

Run this once to create continuous aggregates and convert paper trading tables to hypertables.

Usage:
    python backend/scripts/timescale_optimizations.py
"""

from backend.core.db import execute_one, query


def _get_retention():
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

    print("7. Adding retention policies for factor tables...")
    retention = _get_retention()

    # factor_values: configurable retention (default 2 years)
    # Older data is rarely queried; recompute from daily_bars if needed
    fv_years = retention.get("factor_values_years", 2)
    try:
        execute_one(f"""
            SELECT add_retention_policy('factor_values', drop_after => INTERVAL '{fv_years} years', if_not_exists => TRUE);
        """)
        print(f"   factor_values retention: {fv_years} years")
    except Exception as e:
        print(f"   factor_values retention: {e}")

    # factor_ic_timeseries: configurable retention (default 1 year)
    # IC summary metrics in factor_ic_metrics are kept permanently
    ic_years = retention.get("factor_ic_timeseries_years", 1)
    try:
        execute_one(f"""
            SELECT create_hypertable('factor_ic_timeseries', 'date', if_not_exists => TRUE, migrate_data => TRUE);
        """)
        execute_one(f"""
            SELECT add_retention_policy('factor_ic_timeseries', drop_after => INTERVAL '{ic_years} years', if_not_exists => TRUE);
        """)
        print(f"   factor_ic_timeseries: hypertable + {ic_years} year retention")
    except Exception as e:
        print(f"   factor_ic_timeseries: {e}")

    print("8. Enabling compression for old chunks...")
    # Compress chunks older than configured threshold — saves 50-70% on disk
    comp_months = retention.get("factor_compression_months", 6)
    for table in ['factor_values', 'daily_bars']:
        try:
            execute_one(f"""
                ALTER TABLE {table} SET (
                    timescaledb.compress = true,
                    timescaledb.compress_segmentby = 'instrument',
                    timescaledb.compress_orderby = 'date'
                );
                SELECT add_compression_policy('{table}', compress_after => INTERVAL '{comp_months} months', if_not_exists => TRUE);
            """)
            print(f"   {table}: compression enabled, {comp_months}-month policy")
        except Exception as e:
            print(f"   {table} compression: {e}")

    print("9. Adding retention for live/monitoring tables...")
    for table, key, default_days in [
        ('live_factor_ic', 'live_factor_ic_days', 30),
        ('factor_monitoring_log', 'factor_monitoring_log_days', 30),
        ('factor_alerts', 'factor_alerts_days', 90),
    ]:
        days = retention.get(key, default_days)
        try:
            execute_one(f"""
                SELECT create_hypertable('{table}', 'created_at', if_not_exists => TRUE, migrate_data => TRUE);
                SELECT add_retention_policy('{table}', drop_after => INTERVAL '{days} days', if_not_exists => TRUE);
            """)
            print(f"   {table}: {days} days retention")
        except Exception as e:
            print(f"   {table}: {e}")

    print("\nDone! All TimescaleDB optimizations applied.")


if __name__ == "__main__":
    run_all()
