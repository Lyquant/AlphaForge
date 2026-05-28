#!/bin/bash
# Start all AlphaForge services (backend + training worker).
#
# Usage: bash scripts/start_all.sh [--reload]

set -e

PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONDA_BACKEND="${CONDA_ENV_BACKEND:-af-backend}"
CONDA_WORKER="${CONDA_ENV_WORKER:-af-worker}"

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

# Check conda envs exist
for env in "$CONDA_BACKEND" "$CONDA_WORKER"; do
    if ! "$CONDA_BIN" env list | grep -q "^$env "; then
        echo "ERROR: conda env '$env' not found"
        echo "Run: bash scripts/setup_venvs.sh"
        exit 1
    fi
done

reload="--reload"
if [ "$1" = "--no-reload" ]; then
    reload=""
fi

# Start backend
echo "Starting backend on :8200..."
export PYTHONPATH="$PROJECT_ROOT"
export DEV_MODE="${DEV_MODE:-true}"
"$CONDA_BIN" run -n "$CONDA_BACKEND" \
    uvicorn backend.dashboard.app:app --host 0.0.0.0 --port 8200 $reload &
BACKEND_PID=$!

sleep 3

# Start worker
echo "Starting training worker..."
cd "$PROJECT_ROOT/worker"

if [ -f ".env" ]; then
    set -a
    source ".env"
    set +a
fi

export SERVER_URL="${SERVER_URL:-http://127.0.0.1:8200}"
export NODE_NAME="${NODE_NAME:-worker-$(hostname)}"
"$CONDA_BIN" run -n "$CONDA_WORKER" python worker.py &
WORKER_PID=$!

echo ""
echo "=== Services started ==="
echo "Backend:  http://127.0.0.1:8200"
echo "Worker:   polling (PID $WORKER_PID)"
echo ""
echo "Stop:     kill $BACKEND_PID $WORKER_PID"

wait
