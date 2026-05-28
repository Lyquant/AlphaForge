# Training Worker

Standalone training worker — polls main server for ML training tasks.
Zero dependency on `alphaforge/` code — all envs and config are self-contained.

## Architecture

```
Worker (conda: af-worker)               Server (port 8200)
┌──────────────────────┐               ┌──────────────────────┐
│  worker/worker.py    │  HTTP GET     │  /api/training/nodes │
│  worker/envs/        ├──────────────►│  /register           │
│  worker/config.py    │  poll task    │  /{id}/poll          │
│                      │◄──────────────│  returns task or null│
│  [Local Executor]    │  HTTP POST    │  /{id}/progress      │
│  rl_env / qlib_env / ├──────────────►│  /{id}/result        │
│  optuna_env / factor │  progress     │                      │
│                      │──────────────►│                      │
│                      │  heartbeat    │  /{id}/heartbeat     │
│                      │──────────────►│                      │
└──────────────────────┘               └──────────────────────┘
```

## Local Development

The backend and worker run in **separate conda environments**:

| Process | Conda Env | Port | Command |
|---------|-----------|------|---------|
| Backend | `af-server` | 8200 | `make dev-backend` |
| Worker | `af-worker` | — | `make dev-worker` |

### Setup

```bash
# Backend (terminal 1)
make dev-backend

# Worker (terminal 2)
cd worker
conda activate af-worker
cp .env.example .env  # set SERVER_URL=http://127.0.0.1:8200
./run.sh
```

`./run.sh` auto-switches to the `af-worker` conda environment if not already active. Override with `TRAINING_CONDA_ENV=custom-name ./run.sh`.

## Remote Deploy (GPU Machine)

```bash
# Copy worker/ to GPU machine
scp -r worker/ user@gpu-server:~/AlphaForge/

# On GPU machine
cd ~/AlphaForge/worker
pip install -r requirements.txt
cp .env.example .env  # edit SERVER_URL
./run.sh
```

## Config

| Variable | Default | Description |
|----------|---------|-------------|
| `SERVER_URL` | (required) | Main server URL, e.g. `http://192.168.1.100:8200` |
| `NODE_NAME` | auto-generated | Worker display name |
| `POLL_INTERVAL` | `3` | Seconds between task polls |
| `HEARTBEAT_INTERVAL` | `30` | Seconds between heartbeats |
| `LOG_LEVEL` | `INFO` | Logging level |
| `TRAINING_DATA_ROOT` | `~/.alphaforge/training` | Local directory for model artifacts |
| `TRAINING_CONDA_ENV` | `af-worker` | Conda env name (local only) |
