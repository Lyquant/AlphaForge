#!/bin/bash
# Start AlphaForge backend server (local dev).
#
# Prerequisites:
#   1. bash scripts/setup_venvs.sh  (creates af-backend conda env)
#   2. PostgreSQL running and accessible
#
# Usage: bash scripts/start_backend.sh [--reload]
#   --reload  Enable uvicorn auto-reload (default in dev)

set -e

PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONDA_ENV="${CONDA_ENV_BACKEND:-af-backend}"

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
    echo "ERROR: conda not found. Install miniconda first."
    exit 1
}

detect_conda
CONDA_PYTHON="$("$CONDA_BIN" run -n "$CONDA_ENV" which python 2>/dev/null)" || {
    echo "ERROR: conda env '$CONDA_ENV' not found"
    echo "Run: bash scripts/setup_venvs.sh"
    exit 1
}

reload="--reload"
if [ "$1" = "--no-reload" ]; then
    reload=""
fi

echo "Starting backend on :8200..."
echo "  Conda env: $CONDA_ENV"
echo "  Python:    $CONDA_PYTHON"

export PYTHONPATH="$PROJECT_ROOT"
export DEV_MODE="${DEV_MODE:-true}"

exec "$CONDA_BIN" run -n "$CONDA_ENV" \
    uvicorn backend.dashboard.app:app --host 0.0.0.0 --port 8200 $reload
