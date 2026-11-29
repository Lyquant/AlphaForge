"""Rebuild the pgvector index for research notes and memory.

    PYTHONPATH=. .venv/bin/python scripts/reindex_agent_knowledge.py [--project P]

Safe to re-run: each source's chunks are replaced atomically.
"""

from __future__ import annotations

import argparse
import json
import sys

from backend.agent import embeddings
from backend.core import db


def main() -> int:
    parser = argparse.ArgumentParser(description="Reindex assistant knowledge embeddings")
    parser.add_argument("--project", default="", help="limit to one project")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    db.init_pool()
    try:
        result = embeddings.reindex_all(args.project)
        status = embeddings.status()
    finally:
        db.close()
    if args.json:
        print(json.dumps({"result": result, "status": status}, ensure_ascii=False, indent=2))
    else:
        print(
            f"documents={result['documents']} memories={result['memories']} "
            f"chunks={result['chunks']} vector={status['vector']} "
            f"provider={status['provider']} model={status['model']}"
        )
    return 0 if result.get("ready") else 1


if __name__ == "__main__":
    sys.exit(main())
