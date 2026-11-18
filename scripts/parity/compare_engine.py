"""Compare the local engine with a Qlib oracle (values + per-date IC).

Usage:
    PYTHONPATH=. .venv/bin/python scripts/parity/compare_engine.py \
        --factor-name a158_KMID --market csi300 \
        --start 2026-01-01 --end 2026-06-30 --limit 50

The oracle runs under the Qlib venv (pyqlib is not a dependency of the service).
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--factor-name", required=True)
    parser.add_argument("--market", default="csi300")
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--qlib-python", default="/Users/lx/quant/Qlib/.venv/bin/python")
    parser.add_argument(
        "--instruments",
        default="/Users/lx/quant/Qlib/data/qlib_cn/instruments/csi300.txt",
    )
    args = parser.parse_args(argv)

    from backend.core.db import execute_one
    from backend.core.market_db import close_market_pool, init_market_pool
    from backend.factors.engine.ast import fields, lookback
    from backend.factors.engine.evaluation import ic_series
    from backend.factors.engine.evaluator import evaluate_frame
    from backend.factors.engine.panel import load_panel
    from backend.factors.engine.parser import compile_expression

    row = execute_one(
        "SELECT expression FROM factor_registry WHERE factor_name=%s AND deleted_at IS NULL",
        (args.factor_name,),
    )
    if not row:
        print(f"factor not found: {args.factor_name}", file=sys.stderr)
        return 2
    expression = row["expression"]

    oracle = subprocess.run(
        [
            args.qlib_python,
            str(REPO / "scripts/parity/qlib_oracle.py"),
            "--expression",
            expression,
            "--instruments",
            args.instruments,
            "--start",
            args.start,
            "--end",
            args.end,
            "--limit",
            str(args.limit),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if oracle.returncode != 0:
        print(oracle.stderr[-2000:], file=sys.stderr)
        return 1
    expected = json.loads(oracle.stdout)
    codes = expected["codes"]

    init_market_pool()
    try:
        ast = compile_expression(expression)
        panel = load_panel(
            args.market,
            start=date.fromisoformat(args.start),
            end=date.fromisoformat(args.end),
            fields=set(fields(ast)) | {"close"},
            lookback=60,
            forward=3,
        )
        values = evaluate_frame(ast, panel)
        selected = [c for c in codes if c in values.columns]
        values = values.loc[:, selected]
        label = panel.close().shift(-1) / panel.close() - 1.0
        label = label.loc[:, selected]
        # pyqlib's D.features does not load warm-up before start_time, so the
        # first values use partial windows. Compare after the expression's
        # warm-up period (at least 10 trading days).
        warmup = max(lookback(ast), 10)
        cutoff = values.index[min(warmup, max(len(values.index) - 1, 0))]
        values_compare = values.loc[cutoff:]
        label_compare = label.loc[cutoff:]
        ic, _ = ic_series(values_compare, label_compare)
    finally:
        close_market_pool()

    worst_value = 0.0
    checked = 0
    for code in selected:
        for day, expected_value in expected["values"].get(code, {}).items():
            if day < str(cutoff.date()):
                continue
            try:
                actual = float(values.loc[day, code])
            except (KeyError, ValueError):
                continue
            if math.isnan(actual):
                continue
            worst_value = max(worst_value, abs(actual - expected_value))
            checked += 1

    ic_diffs = []
    for day, expected_ic in expected["ic"].items():
        if day < str(cutoff.date()):
            continue
        if day in ic.index and not math.isnan(float(ic.loc[day])):
            ic_diffs.append(abs(float(ic.loc[day]) - expected_ic))
    worst_ic = max(ic_diffs, default=0.0)

    print(f"factor={args.factor_name} codes={len(selected)} values_checked={checked}")
    print(f"max |value diff| = {worst_value:.3g}")
    print(f"max |IC diff|    = {worst_ic:.3g}")

    ok = worst_value <= 1e-3 and worst_ic <= 1e-3
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
