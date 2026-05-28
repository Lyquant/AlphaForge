#!/bin/bash
# Create and configure conda environments for backend and training worker.
#
# Usage: bash scripts/setup_venvs.sh [--recreate]
#   --recreate  Delete existing conda envs and start fresh

set -e

PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONDA_ENV_BACKEND="${CONDA_ENV_BACKEND:-af-backend}"
CONDA_ENV_WORKER="${CONDA_ENV_WORKER:-af-worker}"
PYTHON_VERSION="3.11"

recreate=false
if [ "$1" = "--recreate" ]; then
    recreate=true
fi

# ── Detect conda ──

detect_conda() {
    if command -v conda &>/dev/null; then
        CONDA_BIN="conda"
        return 0
    fi
    # Fallback: common miniconda/anaconda locations
    for path in "$HOME/miniconda3/bin/conda" "$HOME/anaconda3/bin/conda" "/opt/homebrew/Caskroom/miniconda/base/bin/conda"; do
        if [ -x "$path" ]; then
            CONDA_BIN="$path"
            return 0
        fi
    done
    echo "ERROR: conda not found. Install miniconda first:"
    echo "  https://docs.conda.io/en/latest/miniconda.html"
    exit 1
}

detect_conda
CONDA_BASE="$("$CONDA_BIN" info --base)"

# ── Helpers ──

env_exists() {
    "$CONDA_BIN" env list | grep -q "^$1 "
}

create_env() {
    local name="$1"
    local pip_target="$2"
    if env_exists "$name"; then
        if [ "$recreate" = true ]; then
            echo "Removing existing conda env '$name'..."
            "$CONDA_BIN" env remove -n "$name" -y
        else
            echo "Conda env '$name' already exists (skip). Recreate with: --recreate"
            return
        fi
    fi
    echo "Creating conda env '$name' (python=$PYTHON_VERSION)..."
    "$CONDA_BIN" create -n "$name" python="$PYTHON_VERSION" -y -q
    echo "  Installing dependencies..."
    "$CONDA_BIN" run -n "$name" pip install -q --upgrade pip
    # Use direct pip path to avoid conda run quoting issues
    local pip_exe="$("$CONDA_BIN" run -n "$name" which pip)"
    "$pip_exe" install -q --upgrade pip
    eval "$pip_exe install -q $pip_target"
    echo "  Ready"
}

# ── Backend ──

setup_backend() {
    echo ""
    echo "--- Backend ($CONDA_ENV_BACKEND) ---"
    create_env "$CONDA_ENV_BACKEND" "-e $PROJECT_ROOT[dev]"
}

# ── Worker ──

setup_worker() {
    echo ""
    echo "--- Worker ($CONDA_ENV_WORKER) ---"
    create_env "$CONDA_ENV_WORKER" "-r $PROJECT_ROOT/worker/requirements.txt"
}

# ── Run ──

echo "=== Setting up conda environments ==="
echo "Project root: $PROJECT_ROOT"
echo "Conda base:   $CONDA_BASE"
echo ""

setup_backend
setup_worker

echo ""
echo "=== Done ==="
echo ""
echo "Start backend:  conda activate $CONDA_ENV_BACKEND && PYTHONPATH=. DEV_MODE=true uvicorn backend.dashboard.app:app --host 0.0.0.0 --port 8200 --reload"
echo "Start worker:   cd worker && conda activate $CONDA_ENV_WORKER && cp -n .env.example .env && SERVER_URL=http://127.0.0.1:8200 python worker.py"
echo ""
echo "Or use: make dev-backend   (terminal 1)"
echo "        make dev-worker    (terminal 2)"
