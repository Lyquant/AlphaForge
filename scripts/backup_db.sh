#!/bin/bash
# PostgreSQL Backup Script for AlphaForge
#
# Usage:
#   bash scripts/backup_db.sh                    # Full backup now
#   bash scripts/backup_db.sh --incremental      # Incremental (WAL) backup
#   bash scripts/backup_db.sh --list             # List existing backups
#   bash scripts/backup_db.sh --restore <file>   # Restore from backup
#
# Cron example (daily at 2am, keep 7 days):
#   0 2 * * * /path/to/scripts/backup_db.sh --auto-cleanup 7
#
# Environment variables:
#   DATABASE_URL     PostgreSQL connection string (required)
#   BACKUP_DIR       Backup directory (default: backend/data/runtime/backups)
#   BACKUP_RETENTION Days to keep backups (default: 7)

set -euo pipefail

# ── Configuration ──────────────────────────────────────────────────────────

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

BACKUP_DIR="${BACKUP_DIR:-${PROJECT_DIR}/backend/data/runtime/backups}"
BACKUP_RETENTION="${BACKUP_RETENTION:-7}"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
BACKUP_FILE="${BACKUP_DIR}/alphaforge_${TIMESTAMP}.sql.gz"

# ── Helpers ────────────────────────────────────────────────────────────────

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"; }

extract_db_url_parts() {
    # Parse DATABASE_URL into components for pg_dump
    local url="$1"
    # postgresql://user:pass@host:port/dbname
    DB_HOST="$(echo "$url" | sed -n 's|.*://[^@]*@\([^:/]*\).*|\1|p')"
    DB_PORT="$(echo "$url" | sed -n 's|.*://[^@]*@\([^:]*\):\([0-9]*\).*|\2|p')"
    DB_USER="$(echo "$url" | sed -n 's|.*://\([^:]*\):.*@.*|\1|p')"
    DB_PASS="$(echo "$url" | sed -n 's|.*://[^:]*:\([^@]*\)@.*|\1|p')"
    DB_NAME="$(echo "$url" | sed -n 's|.*/\([^?]*\).*|\1|p')"
}

# ── Functions ──────────────────────────────────────────────────────────────

do_backup() {
    log "Starting PostgreSQL backup..."

    if [ -z "${DATABASE_URL:-}" ]; then
        log "ERROR: DATABASE_URL not set"
        exit 1
    fi

    extract_db_url_parts "$DATABASE_URL"

    # Verify pg_dump is available
    if ! command -v pg_dump &>/dev/null; then
        log "ERROR: pg_dump not found in PATH"
        exit 1
    fi

    # Create backup directory
    mkdir -p "$BACKUP_DIR"

    # Run backup
    log "Dumping database '$DB_NAME' from $DB_HOST:$DB_PORT..."
    PGPASSWORD="$DB_PASS" pg_dump \
        -h "$DB_HOST" \
        -p "${DB_PORT:-5432}" \
        -U "$DB_USER" \
        -d "$DB_NAME" \
        --format=plain \
        --no-owner \
        --no-privileges \
        --verbose 2>>"${BACKUP_FILE}.log" \
        | gzip > "$BACKUP_FILE"

    local size
    size=$(du -h "$BACKUP_FILE" | cut -f1)
    log "Backup complete: $BACKUP_FILE ($size)"

    # Verify backup
    if gzip -t "$BACKUP_FILE" 2>/dev/null; then
        log "Backup integrity verified (gzip check passed)"
    else
        log "WARNING: Backup file may be corrupted!"
        exit 1
    fi

    # Show backup contents
    local tables
    tables=$(zgrep -c "CREATE TABLE" "$BACKUP_FILE" 2>/dev/null || echo "0")
    log "Backup contains ~$tables CREATE TABLE statements"
}

do_incremental_backup() {
    log "Starting incremental (WAL) backup..."

    if ! command -v pg_basebackup &>/dev/null; then
        log "ERROR: pg_basebackup not found in PATH"
        exit 1
    fi

    if [ -z "${DATABASE_URL:-}" ]; then
        log "ERROR: DATABASE_URL not set"
        exit 1
    fi

    extract_db_url_parts "$DATABASE_URL"
    WAL_DIR="${BACKUP_DIR}/wal_${TIMESTAMP}"
    mkdir -p "$WAL_DIR"

    log "Running pg_basebackup to $WAL_DIR..."
    PGPASSWORD="$DB_PASS" pg_basebackup \
        -h "$DB_HOST" \
        -p "${DB_PORT:-5432}" \
        -U "$DB_USER" \
        -D "$WAL_DIR" \
        --format=tar \
        --gzip \
        --checkpoint=fast \
        --progress

    log "Incremental backup complete: $WAL_DIR"
}

do_list() {
    log "Existing backups in $BACKUP_DIR:"
    if [ -d "$BACKUP_DIR" ]; then
        ls -lh "$BACKUP_DIR"/*.sql.gz 2>/dev/null || log "No backups found"
    else
        log "Backup directory does not exist: $BACKUP_DIR"
    fi
}

do_restore() {
    local restore_file="$1"

    if [ -z "$restore_file" ]; then
        log "ERROR: No backup file specified. Usage: $0 --restore <file>"
        exit 1
    fi

    if [ ! -f "$restore_file" ]; then
        log "ERROR: Backup file not found: $restore_file"
        exit 1
    fi

    if [ -z "${DATABASE_URL:-}" ]; then
        log "ERROR: DATABASE_URL not set"
        exit 1
    fi

    extract_db_url_parts "$DATABASE_URL"

    log "WARNING: This will overwrite database '$DB_NAME' on $DB_HOST"
    log "Restoring from: $restore_file"

    gunzip -c "$restore_file" | PGPASSWORD="$DB_PASS" psql \
        -h "$DB_HOST" \
        -p "${DB_PORT:-5432}" \
        -U "$DB_USER" \
        -d "$DB_NAME"

    log "Restore complete"
}

do_cleanup() {
    local retention_days="${1:-$BACKUP_RETENTION}"

    log "Cleaning up backups older than $retention_days days..."
    if [ -d "$BACKUP_DIR" ]; then
        find "$BACKUP_DIR" -name "*.sql.gz" -mtime +"$retention_days" -delete -print
        find "$BACKUP_DIR" -name "*.log" -mtime +"$retention_days" -delete -print
        find "$BACKUP_DIR" -name "wal_*" -type d -mtime +"$retention_days" -exec rm -rf {} + 2>/dev/null || true
    fi
    log "Cleanup complete"
}

# ── Main ───────────────────────────────────────────────────────────────────

case "${1:-}" in
    --incremental)
        do_incremental_backup
        ;;
    --list)
        do_list
        ;;
    --restore)
        do_restore "${2:-}"
        ;;
    --auto-cleanup)
        do_backup
        do_cleanup "${2:-$BACKUP_RETENTION}"
        ;;
    --cleanup)
        do_cleanup "${2:-$BACKUP_RETENTION}"
        ;;
    --help|-h)
        echo "Usage: $0 [--incremental|--list|--restore <file>|--auto-cleanup [days]|--cleanup [days]|--help]"
        ;;
    *)
        do_backup
        ;;
esac
