"""Seed the csi300 membership table from a Qlib-format instruments file.

Usage:
    PYTHONPATH=. .venv/bin/python scripts/seed_market_membership.py \
        --csi300 /path/to/qlib_cn/instruments/csi300.txt

The file is tab-separated: ts_code, in_date, out_date. It is read once here;
the running service only reads `market_membership`.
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


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Seed csi300 membership")
    parser.add_argument("--csi300", required=True, help="Path to csi300.txt")
    parser.add_argument("--market", default="csi300")
    parser.add_argument("--source", default="qlib_csi300_static")
    args = parser.parse_args(argv)

    path = Path(args.csi300)
    if not path.exists():
        print(f"error: {path} not found", file=sys.stderr)
        return 1

    rows = [r for r in (parse_line(line) for line in path.read_text().splitlines()) if r]
    if not rows:
        print("error: no membership rows found", file=sys.stderr)
        return 1

    from backend.core.db import close, execute_values, init_pool, init_schema, transaction

    try:
        init_pool()
        if not init_schema():
            print("error: could not initialize the metadata schema", file=sys.stderr)
            return 1
        with transaction() as conn:
            execute_values(
                conn.cursor(),
                "INSERT INTO market_membership (market, ts_code, in_date, out_date, source) "
                "VALUES %s "
                "ON CONFLICT (market, ts_code, in_date) DO UPDATE SET "
                "out_date=EXCLUDED.out_date, source=EXCLUDED.source",
                [(args.market, code, in_date, out_date, args.source) for code, in_date, out_date in rows],
            )
        print(f"seeded {len(rows)} rows into market_membership ({args.market})")
        return 0
    finally:
        close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
