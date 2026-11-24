"""Seed the csi300 membership table from a tab-separated instruments file.

Usage:
    PYTHONPATH=. .venv/bin/python scripts/seed_market_membership.py \
        --csi300 /path/to/csi300.txt

The file is tab-separated: ts_code, in_date, out_date. It is read once here;
the running service only reads `universe_membership`.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path


def parse_line(line: str) -> tuple[str, date, date | None] | None:
    parts = line.strip().split("\t")
    if len(parts) < 2 or not parts[0]:
        return None
    code = parts[0].strip().upper()
    in_date = date.fromisoformat(parts[1].strip())
    out_text = parts[2].strip() if len(parts) > 2 else ""
    out_date = date.fromisoformat(out_text) if out_text else None
    return code, in_date, out_date


def seed_rows(
    rows: list[tuple[str, date, date | None]], universe: str, source: str
) -> int:
    """Write membership rows for the A-share market (idempotent)."""
    from backend.core.db import execute_values, transaction

    with transaction() as conn:
        execute_values(
            conn.cursor(),
            "INSERT INTO universe_membership "
            "(market, universe, symbol, in_date, out_date, source) "
            "VALUES %s "
            "ON CONFLICT (market, universe, symbol, in_date) DO UPDATE SET "
            "out_date=EXCLUDED.out_date, source=EXCLUDED.source",
            [("cn_a", universe, code, in_date, out_date, source) for code, in_date, out_date in rows],
        )
    return len(rows)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Seed csi300 membership")
    parser.add_argument("--csi300", required=True, help="Path to csi300.txt")
    parser.add_argument("--market", default="csi300")
    parser.add_argument("--source", default="csi300_static")
    args = parser.parse_args(argv)

    path = Path(args.csi300)
    if not path.exists():
        print(f"error: {path} not found", file=sys.stderr)
        return 1

    rows = [r for r in (parse_line(line) for line in path.read_text().splitlines()) if r]
    if not rows:
        print("error: no membership rows found", file=sys.stderr)
        return 1

    from backend.core.db import close, init_pool, init_schema

    try:
        init_pool()
        if not init_schema():
            print("error: could not initialize the metadata schema", file=sys.stderr)
            return 1
        seed_rows(rows, args.market, args.source)
        print(f"seeded {len(rows)} rows into universe_membership ({args.market})")
        return 0
    finally:
        close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
