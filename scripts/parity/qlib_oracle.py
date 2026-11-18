"""Qlib oracle for parity checks.

Runs under a Python environment that has pyqlib (for example the Qlib venv).
Instruments are loaded one at a time because pyqlib's multi-instrument
`D.features` is unreliable on this store.

Usage:
    /path/to/qlib/venv/bin/python scripts/parity/qlib_oracle.py \
        --expression '($close-$open)/$open' \
        --instruments /path/to/qlib_cn/instruments/csi300.txt \
        --start 2026-01-01 --end 2026-06-30 --limit 50
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
from pathlib import Path

logging.disable(logging.CRITICAL)


def _codes(path: Path, limit: int) -> list[str]:
    codes: list[str] = []
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        code = line.split("\t")[0].strip().upper()
        if code:
            codes.append(code)
        if len(codes) >= limit:
            break
    return codes


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--expression", required=True)
    parser.add_argument("--instruments", required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--provider-uri", default="/Users/lx/quant/Qlib/data/qlib_cn")
    args = parser.parse_args(argv)

    import qlib
    from qlib.data import D

    qlib.init(provider_uri=args.provider_uri, region="cn")
    codes = _codes(Path(args.instruments), args.limit)

    values: dict[str, dict[str, float]] = {}
    labels: dict[str, dict[str, float]] = {}
    label_expr = "Ref($close,-1)/$close-1"
    for code in codes:
        frame = D.features(
            [code], [args.expression, label_expr], start_time=args.start, end_time=args.end
        )
        if frame.empty:
            continue
        factor_series = frame[args.expression]
        label_series = frame[label_expr]
        values[code] = {
            str(index[1].date()): float(value)
            for index, value in factor_series.items()
            if not (isinstance(value, float) and math.isnan(value))
        }
        labels[code] = {
            str(index[1].date()): float(value)
            for index, value in label_series.items()
            if not (isinstance(value, float) and math.isnan(value))
        }

    ic: dict[str, float] = {}
    dates = sorted({d for series in values.values() for d in series})
    for day in dates:
        xs = [(values[c][day], labels[c][day]) for c in codes if day in values.get(c, {}) and day in labels.get(c, {})]
        if len(xs) < 2:
            continue
        xs_arr = list(zip(*xs, strict=True))
        try:
            import pandas as pd

            corr = pd.Series(xs_arr[0]).corr(pd.Series(xs_arr[1]))
        except Exception:
            continue
        if corr == corr:
            ic[day] = float(corr)

    json.dump(
        {
            "expression": args.expression,
            "start": args.start,
            "end": args.end,
            "codes": codes,
            "values": values,
            "ic": ic,
        },
        sys.stdout,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
