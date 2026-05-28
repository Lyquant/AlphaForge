#!/bin/bash
# Start AlphaForge training worker (local dev).
#
# Prerequisites:
#   1. bash scripts/setup_venvs.sh  (creates af-worker conda env)
#   2. Backend server running on port 8200
#   3. worker/.env configured (copy from .env.example)
#
# Usage: bash scripts/start_worker.sh

set -e

PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONDA_ENV="${CONDA_ENV_WORKER:-af-worker}"
WORKER_DIR="$PROJECT_ROOT/worker"

detect_conda() {
    if command -v conda &>/dev/null; then
        CONDA_BIN="conda"
        return 0
    fi
    for path in "$HOME/miniconda3/bin/conda" "$HOME/anaconda3/bin/conda" "/opt/homebrew/Caskroom/miniconda/base/bin/conda"; do
        if [ -x "$path" ]; then
            CONDA_BIN="$path"
            return 0
        fi
    done
    echo "ERROR: conda not found."
    exit 1
}

detect_conda
CONDA_PYTHON="$("$CONDA_BIN" run -n "$CONDA_ENV" which python 2>/dev/null)" || {
    echo "ERROR: conda env '$CONDA_ENV' not found"
    echo "Run: bash scripts/setup_venvs.sh"
    exit 1
}

# Load .env if it exists
if [ -f "$WORKER_DIR/.env" ]; then
    set -a
    source "$WORKER_DIR/.env"
    set +a
fi

export SERVER_URL="${SERVER_URL:-http://127.0.0.1:8200}"
export NODE_NAME="${NODE_NAME:-worker-$(hostname)}"
export POLL_INTERVAL="${POLL_INTERVAL:-3}"
export HEARTBEAT_INTERVAL="${HEARTBEAT_INTERVAL:-30}"

echo "Starting training worker..."
echo "  Conda env: $CONDA_ENV"
echo "  Server:    $SERVER_URL"
echo "  Name:      $NODE_NAME"

cd "$WORKER_DIR"
exec "$CONDA_BIN" run -n "$CONDA_ENV" python -m worker
