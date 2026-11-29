"""Run the deterministic agent eval suite against one strategy.

    PYTHONPATH=. .venv/bin/python scripts/run_agent_eval.py --strategy stg-...
"""

from __future__ import annotations

import argparse
import json
import sys

from backend.agent import eval as agent_eval
from backend.core import db


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the AlphaForge agent eval suite")
    parser.add_argument("--strategy", required=True, help="strategy id used as the project")
    parser.add_argument("--project", default="eval", help="project name for the transcript")
    parser.add_argument("--json", action="store_true", help="print the full result JSON")
    args = parser.parse_args()

    db.init_pool()
    try:
        results = agent_eval.run_all(args.strategy, args.project)
    finally:
        db.close()
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2, default=str))
    else:
        for row in results:
            mark = "PASS" if row["passed"] else "FAIL"
            print(f"{mark} {row['case']:<22} tools={','.join(row['tools']) or '-'}")
            for failure in row["failures"]:
                print(f"     - {failure}")
    return 0 if all(row["passed"] for row in results) else 1


if __name__ == "__main__":
    sys.exit(main())
