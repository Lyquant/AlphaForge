#!/usr/bin/env bash
set -euo pipefail

: "${DATABASE_URL:?DATABASE_URL is required}"
: "${1:?usage: restore_db.sh <dump file>}"

DUMP="$1"
[[ -f "$DUMP" ]] || { echo "dump not found: $DUMP" >&2; exit 1; }

pg_restore --dbname="$DATABASE_URL" --clean --if-exists --no-owner "$DUMP"
PYTHONPATH=. python scripts/migrate.py
echo "restored from $DUMP"
