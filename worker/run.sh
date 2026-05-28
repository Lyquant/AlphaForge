#!/bin/bash
# Start training worker with .env file support.
# Uses the af-worker conda environment (or TRAINING_CONDA_ENV override).
#
# Usage: ./run.sh
#   Optional: TRAINING_CONDA_ENV=custom-env ./run.sh
#
# Prerequisites:
#   1. Copy .env.example to .env and edit SERVER_URL
#   2. conda env: pip install -r requirements.txt

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# ── Conda environment ──
CONDA_ENV="${TRAINING_CONDA_ENV:-af-worker}"

# Detect conda executable
if [ -n "$CONDA_PREFIX" ]; then
    # Already in a conda env, but switch if different
    CURRENT_ENV="$(basename "$CONDA_PREFIX")"
    if [ "$CURRENT_ENV" != "$CONDA_ENV" ]; then
        echo "Switching from conda env '$CURRENT_ENV' to '$CONDA_ENV'..."
        CONDA_BASE="$(conda info --base)"
        exec "$CONDA_BASE/bin/conda" run -n "$CONDA_ENV" "$0" "$@"
    fi
    PYTHON="$(which python)"
else
    # Not in conda — activate it
    CONDA_BASE="$(conda info --base 2>/dev/null)"
    if [ -z "$CONDA_BASE" ]; then
        echo "ERROR: conda not found. Install miniconda or activate manually."
        exit 1
    fi
    PYTHON="$CONDA_BASE/envs/$CONDA_ENV/bin/python"
    if [ ! -x "$PYTHON" ]; then
        echo "ERROR: conda env '$CONDA_ENV' not found."
        echo "Create it: conda create -n $CONDA_ENV python=3.11"
        echo "Then:      conda activate $CONDA_ENV && pip install -r requirements.txt"
        exit 1
    fi
fi

# ── Load .env ──
if [ -f "$SCRIPT_DIR/.env" ]; then
    set -a
    source "$SCRIPT_DIR/.env"
    set +a
fi

export SERVER_URL="${SERVER_URL:?SERVER_URL is not set. Copy .env.example to .env and configure it.}"
export NODE_NAME="${NODE_NAME:-worker-$(hostname)}"
export POLL_INTERVAL="${POLL_INTERVAL:-3}"
export HEARTBEAT_INTERVAL="${HEARTBEAT_INTERVAL:-30}"

echo "Starting training worker..."
echo "  Conda env: $CONDA_ENV"
echo "  Python:    $($PYTHON --version 2>&1)"
echo "  Server:    $SERVER_URL"
echo "  Name:      $NODE_NAME"
echo "  Poll:      ${POLL_INTERVAL}s, Heartbeat: ${HEARTBEAT_INTERVAL}s"

cd "$SCRIPT_DIR"
exec "$PYTHON" worker.py
