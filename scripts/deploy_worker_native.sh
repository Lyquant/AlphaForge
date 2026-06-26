#!/bin/bash
# AlphaForge Worker — native deploy script (run on remote server via SSH)
set -e

cd /home/ubuntu/AlphaForge

echo "[1/5] Pulling latest code..."
git fetch origin main
# Only checkout worker-related files
git sparse-checkout set worker/ scripts/ pyproject.toml Makefile conftest.py .env.example
git checkout main 2>/dev/null || true

echo "[2/5] Updating worker venv..."
# Create venv if not exists
[ -d venv-worker ] || python3 -m venv venv-worker
venv-worker/bin/pip install -e . --quiet
cd worker
../venv-worker/bin/pip install -e . --quiet

echo "[3/5] Restarting worker..."

# Kill existing worker
pkill -f "python.*worker.py" 2>/dev/null || true
sleep 2

# Start new worker
export SERVER_URL=http://127.0.0.1:8200
export WORKER_SECRET=5b6752524298c25e6c07a312d71d65fefe4455b6e75bbe192c7d8797cd4ed9be
cd /home/ubuntu/AlphaForge/worker
nohup ../venv-worker/bin/python worker.py >> worker.log 2>&1 &
disown

echo "[4/5] Waiting for worker registration..."
sleep 5

# Health check - verify worker is running
for i in 1 2 3 4 5 6 7 8 9 10; do
    if pgrep -f "worker.py" > /dev/null 2>&1; then
        echo "[5/5] ✅ Worker deployed successfully"
        tail -5 /home/ubuntu/AlphaForge/worker/worker.log 2>/dev/null || true
        exit 0
    fi
    sleep 2
done

echo "[5/5] ❌ Worker failed to start"
tail -20 /home/ubuntu/AlphaForge/worker/worker.log 2>/dev/null || true
exit 1
