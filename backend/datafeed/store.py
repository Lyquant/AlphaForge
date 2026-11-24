"""Storage layer for the data module.

Two databases are involved:

- **mirror** (``MARKET_MIRROR_DATABASE_URL``, default: the market server with
  the database name replaced by ``market``) holds the TuShare-shaped tables.
- **adjusted** (``MARKET_ADJUSTED_DATABASE_URL``, default:
  ``MARKET_DATABASE_URL``) holds the 17-field back-adjusted bar table the
  factor engine and the ``.bin`` exporter read.

Both connections are write pools with their own identity — the application role
may stay read-only on the market server while the sync runs with a privileged
one.
"""

from __future__ import annotations

import io
import logging
import os
import threading
from urllib.parse import urlsplit, urlunsplit

import pandas as pd
from psycopg import sql
from psycopg_pool import ConnectionPool

from backend.datafeed import catalog
from backend.datafeed.fields import FIELDS, RAW_COLS

logger = logging.getLogger(__name__)

_pool_lock = threading.Lock()
_mirror_pool: ConnectionPool | None = None
_adjusted_pool: ConnectionPool | None = None

_TEXT_FIELDS = {
    "ts_code",
    "con_code",
    "index_code",
    "code",
    "symbol",
    "name",
    "area",
    "industry",
    "market",
    "exchange",
    "curr_type",
    "list_status",
    "fullname",
    "enname",
    "cnspell",
    "act_name",
    "act_ent_type",
    "category",
    "publisher",
    "benchmark",
    "province",
    "city",
    "website",
    "email",
    "introduction",
    "main_business",
    "business_scope",
    "change_reason",
    "summary",
    "suspend_timing",
    "suspend_type",
    "hs_code",
    "audit_result",
    "audit_agency",
    "audit_sign",
    "type",
    "div_proc",
    "source",
    "origin",
    "note",
}

_SMALLINT_FIELDS = {"is_open", "is_hs", "list_status_flag"}


def _dsn_with_database(dsn: str, database: str) -> str:
    parts = urlsplit(dsn)
    path = "/" + database
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))


def mirror_dsn() -> str:
    """Connection string for the mirror tables.

    By default the mirror lives in the same database as the adjusted bars
    (the market database) — the tables are what differ, not the database.
    Point ``MARKET_MIRROR_DATABASE_URL`` at another database to split them.
    """
    dsn = os.environ.get("MARKET_MIRROR_DATABASE_URL", "").strip()
    if dsn:
        return dsn
    base = os.environ.get("DATA_WRITE_DATABASE_URL", "").strip()
    if base:
        return base
    fallback = os.environ.get("MARKET_DATABASE_URL", "").strip()
    if not fallback:
        raise RuntimeError("MARKET_DATABASE_URL is not set")
    return fallback


def adjusted_dsn() -> str:
    """Connection string for the adjusted bar table.

    ``DATA_WRITE_DATABASE_URL`` lets the sync run under a dedicated write
    identity while the application keeps a read-only market connection.
    """
    dsn = os.environ.get("MARKET_ADJUSTED_DATABASE_URL", "").strip()
    if dsn:
        return dsn
    write_dsn = os.environ.get("DATA_WRITE_DATABASE_URL", "").strip()
    if write_dsn:
        return write_dsn
    return os.environ.get("MARKET_DATABASE_URL", "").strip()


def mirror_pool() -> ConnectionPool:
    global _mirror_pool
    with _pool_lock:
        if _mirror_pool is None:
            _mirror_pool = ConnectionPool(
                mirror_dsn(),
                min_size=0,
                max_size=int(os.getenv("DATA_POOL_MAX_SIZE", "4")),
                timeout=float(os.getenv("DATA_POOL_TIMEOUT", "15")),
                open=False,
                kwargs={"autocommit": True, "application_name": "alphaforge-data"},
            )
            _mirror_pool.open()
        return _mirror_pool


def adjusted_pool() -> ConnectionPool:
    global _adjusted_pool
    with _pool_lock:
        if _adjusted_pool is None:
            _adjusted_pool = ConnectionPool(
                adjusted_dsn(),
                min_size=0,
                max_size=int(os.getenv("DATA_POOL_MAX_SIZE", "4")),
                timeout=float(os.getenv("DATA_POOL_TIMEOUT", "15")),
                open=False,
                kwargs={"autocommit": True, "application_name": "alphaforge-data"},
            )
            _adjusted_pool.open()
        return _adjusted_pool


def close_pools() -> None:
    global _mirror_pool, _adjusted_pool
    with _pool_lock:
        for pool in (_mirror_pool, _adjusted_pool):
            if pool is not None:
                pool.close()
        _mirror_pool = None
        _adjusted_pool = None


# ── Schema ───────────────────────────────────────────────────────────


def _column_type(name: str) -> str:
    if name.endswith("_date") or name in {"cal_date", "pretrade_date", "trade_date"}:
        return "date"
    if name in _TEXT_FIELDS:
        return "text"
    if name in _SMALLINT_FIELDS:
        return "smallint"
    return "double precision"


def mirror_ddl(dataset_name: str) -> str:
    """CREATE TABLE statement for one catalog dataset."""
    ds = catalog.get(dataset_name)
    if ds is None:
        raise KeyError(dataset_name)
    cols = ",\n    ".join(f"{f} {_column_type(f)}" for f in ds.fields)
    pk = ", ".join(ds.primary_key)
    return (
        f"CREATE TABLE IF NOT EXISTS {ds.table} (\n    {cols},\n"
        f"    PRIMARY KEY ({pk})\n)"
    )


def ensure_mirror_database() -> tuple[bool, str]:
    """Make sure the mirror database exists. Returns (ok, detail).

    The mirror shares the market database by default, so this is a no-op
    unless ``MARKET_MIRROR_DATABASE_URL`` points somewhere else.
    """
    if mirror_dsn() == adjusted_dsn():
        return True, "mirror tables share the market database"

    import psycopg

    target = urlsplit(mirror_dsn()).path.lstrip("/") or "market"
    admin_dsn = _dsn_with_database(mirror_dsn(), "postgres")
    try:
        with psycopg.connect(admin_dsn, autocommit=True) as conn, conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (target,))
            if cur.fetchone():
                return True, f"database {target} already exists"
            cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target)))
            return True, f"created database {target}"
    except Exception as exc:
        return False, f"cannot create the mirror database: {exc}"


def ensure_mirror_schema(datasets: list[str] | None = None) -> list[str]:
    """Create the mirror tables. Returns the tables that were created."""
    names = datasets or [d.name for d in catalog.CATALOG]
    created: list[str] = []
    with mirror_pool().connection() as conn, conn.cursor() as cur:
        for name in names:
            ds = catalog.get(name)
            if ds is None or ds.status == catalog.BLOCKED:
                continue
            cur.execute(mirror_ddl(name))
            created.append(ds.table)
    return created


# ── Reads ────────────────────────────────────────────────────────────


def _coverage_sql(table: str) -> str:
    return (
        f"SELECT count(*) AS rows, min(trade_date) AS min_date, max(trade_date) AS max_date "
        f"FROM {table}"
    )


def mirror_coverage(table: str) -> dict | None:
    """Row count and date span of a mirror table (None when it does not exist)."""
    try:
        with mirror_pool().connection() as conn, conn.cursor() as cur:
            cur.execute(_coverage_sql(table))
            row = cur.fetchone()
            if row is None:
                return None
            return {
                "rows": int(row[0] or 0),
                "symbols": None,
                "min_date": str(row[1]) if row[1] else None,
                "max_date": str(row[2]) if row[2] else None,
            }
    except Exception as exc:
        logger.debug("coverage for %s unavailable: %s", table, exc)
        return None


def mirror_coverage_all(tables: list[str]) -> dict[str, dict]:
    """Coverage for many tables in one round trip (missing tables are skipped)."""
    if not tables:
        return {}
    try:
        with mirror_pool().connection() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = current_schema() "
                "AND tablename = ANY(%s)",
                (list(tables),),
            )
            existing = [r[0] for r in cur.fetchall()]
            if not existing:
                return {}
            union = " UNION ALL ".join(
                f"SELECT '{t}' AS table_name, count(*) AS rows, "
                f"min(trade_date) AS min_date, max(trade_date) AS max_date FROM {t}"
                for t in existing
            )
            cur.execute(union)
            return {
                r[0]: {
                    "rows": int(r[1] or 0),
                    "symbols": None,
                    "min_date": str(r[2]) if r[2] else None,
                    "max_date": str(r[3]) if r[3] else None,
                }
                for r in cur.fetchall()
            }
    except Exception as exc:
        logger.debug("batched coverage unavailable: %s", exc)
        return {}


def adjusted_coverage() -> dict | None:
    """Coverage of the 17-field adjusted bar table."""
    try:
        with adjusted_pool().connection() as conn, conn.cursor() as cur:
            cur.execute(_coverage_sql("daily_bar"))
            row = cur.fetchone()
            if row is None:
                return None
            return {
                "rows": int(row[0] or 0),
                "symbols": None,
                "min_date": str(row[1]) if row[1] else None,
                "max_date": str(row[2]) if row[2] else None,
            }
    except Exception as exc:
        logger.debug("adjusted coverage unavailable: %s", exc)
        return None


def load_ref() -> tuple[dict, dict, dict]:
    """Reference data from the adjusted database.

    Returns (list_dates, float_shares, st_map): listing dates drive the IPO-day
    limit rule, float shares drive turnover, ST intervals drive the 5% limit.
    """
    list_dates: dict[str, str] = {}
    float_shares: dict[str, float] = {}
    st_map: dict[str, list[tuple[str, str]]] = {}
    with adjusted_pool().connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT ts_code, list_date, float_share FROM stock_basic")
        for code, list_date, float_share in cur.fetchall():
            if list_date is not None:
                list_dates[code] = list_date.strftime("%Y%m%d")
            if float_share:
                float_shares[code] = float(float_share)
        cur.execute("SELECT ts_code, name, start_date, end_date FROM namechange")
        for code, name, start, end in cur.fetchall():
            if not name or "ST" not in name:
                continue
            start_txt = start.strftime("%Y%m%d")
            end_txt = end.strftime("%Y%m%d") if end is not None else "20991231"
            st_map.setdefault(code, []).append((start_txt, end_txt))
    return list_dates, float_shares, st_map


def anchor_map(codes: list[str], first_day: str) -> dict[str, tuple]:
    """Each symbol's last row before the window: the factor chain's anchor."""
    if not codes:
        return {}
    with adjusted_pool().connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT ON (ts_code) ts_code, factor, raw_close FROM daily_bar "
            "WHERE trade_date < %s AND ts_code = ANY(%s) "
            "ORDER BY ts_code, trade_date DESC",
            (first_day, codes),
        )
        return {r[0]: (r[1], r[2]) for r in cur.fetchall()}


# ── Writes ───────────────────────────────────────────────────────────


def _csv(df: pd.DataFrame) -> bytes:
    buf = io.StringIO()
    df.to_csv(buf, index=False, header=False, na_rep="\\N", float_format="%.17g")
    return buf.getvalue().encode()


def upsert_mirror(dataset_name: str, df: pd.DataFrame) -> int:
    """Write rows into a mirror table (COPY into a temp table, then upsert)."""
    ds = catalog.get(dataset_name)
    if ds is None:
        raise KeyError(dataset_name)
    if df is None or df.empty:
        return 0
    cols = [f for f in ds.fields if f in df.columns]
    if not cols:
        return 0
    payload = df[cols].copy()
    tmp = f"{ds.table}_upsert_tmp"
    with mirror_pool().connection() as conn, conn.cursor() as cur:
        cur.execute(f"DROP TABLE IF EXISTS {tmp}")
        cur.execute(f"CREATE TEMP TABLE {tmp} (LIKE {ds.table})")
        with cur.copy(f"COPY {tmp} FROM STDIN WITH (FORMAT csv, NULL '\\N')") as copy:
            copy.write(_csv(payload))
        updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols if c not in ds.primary_key)
        conflict = ", ".join(ds.primary_key)
        cur.execute(
            f"INSERT INTO {ds.table} ({', '.join(cols)}) "
            f"SELECT {', '.join(cols)} FROM {tmp} "
            f"ON CONFLICT ({conflict}) DO UPDATE SET {updates}"
        )
        cur.execute(f"DROP TABLE {tmp}")
    return len(payload)


def _clean_adjusted(df: pd.DataFrame) -> pd.DataFrame:
    """Drop no-trade placeholders and reject impossible OHLC before COPY."""
    if "close" not in df.columns:
        return df
    clean = df[df["close"].notna()].copy()
    if clean.empty:
        return clean
    clean = clean.drop_duplicates(["ts_code", "trade_date"], keep="last")
    for column in ("open", "high", "low", "close"):
        if column not in clean.columns:
            continue
        bad = clean[clean[column].notna() & (clean[column] <= 0)]
        if not bad.empty:
            row = bad.iloc[0]
            raise ValueError(
                f"invalid {column} for {row['ts_code']} {row['trade_date']}: {row[column]}"
            )
    if {"open", "high", "low", "close"} <= set(clean.columns):
        bad = clean[
            (clean["high"] < clean["low"])
            | (clean["high"] < clean[["open", "close"]].max(axis=1))
            | (clean["low"] > clean[["open", "close"]].min(axis=1))
        ]
        if not bad.empty:
            row = bad.iloc[0]
            raise ValueError(
                f"invalid OHLC for {row['ts_code']} {row['trade_date']}: "
                f"O={row['open']} H={row['high']} L={row['low']} C={row['close']}"
            )
    return clean


def upsert_adjusted(df: pd.DataFrame) -> int:
    """Write the 17-field adjusted bars into the adjusted database."""
    if df is None or df.empty:
        return 0
    df = _clean_adjusted(df)
    if df.empty:
        return 0
    cols = ["ts_code", "trade_date", *FIELDS, *RAW_COLS]
    payload = df[[c for c in cols if c in df.columns]].copy()
    tmp = "daily_bar_upsert_tmp"
    with adjusted_pool().connection() as conn, conn.cursor() as cur:
        cur.execute(f"DROP TABLE IF EXISTS {tmp}")
        cur.execute(f"CREATE TEMP TABLE {tmp} (LIKE daily_bar)")
        with cur.copy(f"COPY {tmp} FROM STDIN WITH (FORMAT csv, NULL '\\N')") as copy:
            copy.write(_csv(payload))
        updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols if c not in ("ts_code", "trade_date"))
        cur.execute(
            f"INSERT INTO daily_bar ({', '.join(cols)}) "
            f"SELECT {', '.join(cols)} FROM {tmp} "
            "ON CONFLICT (ts_code, trade_date) DO UPDATE SET " + updates
        )
        cur.execute(f"DROP TABLE {tmp}")
    return len(payload)


def record_run(version: str, n_rows: int, source: str, note: str) -> None:
    """Append a provenance row to load_meta in the adjusted database."""
    try:
        with adjusted_pool().connection() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO load_meta (version, loaded_at, n_rows, source, note) "
                "VALUES (%s, NOW(), %s, %s, %s) "
                "ON CONFLICT (version) DO UPDATE SET loaded_at=NOW(), "
                "n_rows=EXCLUDED.n_rows, source=EXCLUDED.source, note=EXCLUDED.note",
                (version, int(n_rows), source, note),
            )
    except Exception as exc:
        logger.debug("could not record run: %s", exc)


__all__ = [
    "adjusted_coverage",
    "adjusted_dsn",
    "adjusted_pool",
    "anchor_map",
    "close_pools",
    "ensure_mirror_database",
    "ensure_mirror_schema",
    "load_ref",
    "mirror_coverage",
    "mirror_coverage_all",
    "mirror_ddl",
    "mirror_dsn",
    "mirror_pool",
    "record_run",
    "upsert_adjusted",
    "upsert_mirror",
]
