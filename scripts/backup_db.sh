#!/usr/bin/env bash
set -euo pipefail

: "${DATABASE_URL:?DATABASE_URL is required}"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"
mkdir -p "$BACKUP_DIR"
STAMP="$(date +%Y%m%dT%H%M%SZ)"
FILE="$BACKUP_DIR/alphaforge-$STAMP.dump"

pg_dump --dbname="$DATABASE_URL" --format=custom --no-owner --file="$FILE"
echo "backup written: $FILE"

if [[ -n "${BACKUP_S3_URI:-}" ]]; then
  command -v aws >/dev/null || { echo "aws CLI not found" >&2; exit 1; }
  aws s3 cp "$FILE" "${BACKUP_S3_URI%/}/"
  echo "uploaded to ${BACKUP_S3_URI%/}/"
fi

find "$BACKUP_DIR" -name 'alphaforge-*.dump' -mtime +"$RETENTION_DAYS" -delete
