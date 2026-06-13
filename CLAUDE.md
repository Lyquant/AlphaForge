# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

AlphaForge v2.0 is an ML-driven quantitative strategy research platform for A-share (Chinese stock market) trading. Two core capabilities:
- **ML Experiment Management** — full pipeline from strategy to model, experiment tracking, hyperparameter search, result comparison
- **Factor Mining** — factor computation, IC evaluation, factor research, factor screening

## Three-Tier Architecture

```
┌────────────────────────────────────┐
│        前端 Dashboard (浏览器)       │
│     Vue 3 + TypeScript + ECharts   │
└────────────────┬───────────────────┘
                 │ REST API
                 ▼
┌────────────────────────────────────────────┐
│       AlphaForge 服务端 (Linux)             │
│  backend/  (标准 Python 包结构)           │
│  职责：API 网关、任务调度、数据存储            │
│  训练任务由独立 training worker 执行         │
└────────────────────────────────────────────┘
                 │ 历史数据拉取 + 结果推送
                 ▼
┌────────────────────────────────────┐
│      QMT 交易终端 (Windows)         │
│  trading/  (独立部署)              │
│  独立部署，提供历史数据+接收结果推送   │
└────────────────────────────────────┘
                 │
                 ▼
┌────────────────────────────────────┐
│      Training Worker (GPU 机器)     │
│  worker/  (独立部署到 GPU 机器)     │
│  HTTP 轮询 backend 拉取训练任务      │
└────────────────────────────────────┘
```

### 关键设计原则

1. **实时行情不跨服务器** — 交易端本地处理实时行情，用于交易决策
2. **历史数据从交易端拉取** — 服务端按需批量拉取历史行情，存入 PostgreSQL
3. **实盘/模拟盘在交易端** — 服务端不直接连接券商，只接收结果数据
4. **服务端专注研究** — 因子挖掘、ML 训练、回测都用 PostgreSQL 数据
5. **训练独立进程执行** — 训练任务由 `worker/worker.py` 独立进程执行，与后端解耦
6. **松耦合** — 任一端挂掉不影响其他端独立运行
7. **原生部署** — 所有端均通过原生进程运行，不使用 Docker

## Commands

### Development (local, conda)

Each end runs in its own conda environment. Zero code dependency between ends — only HTTP API at runtime.

```bash
# One-time setup: create conda environments
make setup-venvs
# Creates: af-backend (backend deps) and af-worker (torch, sb3, optuna)

# Terminal 1 — Backend (port 8200)
make dev-backend
# or: conda activate af-backend && PYTHONPATH=. DEV_MODE=true uvicorn backend.dashboard.app:app --host 0.0.0.0 --port 8200 --reload

# Terminal 2 — Training Worker (polls backend for tasks)
make dev-worker
# or: cd worker && conda activate af-worker && cp -n .env.example .env && SERVER_URL=http://127.0.0.1:8200 python worker.py

# Or start both at once:
make dev-all

# Frontend (in a separate terminal)
cd frontend/vue && npm run dev
# Frontend runs on http://localhost:3001, Backend on http://0.0.0.0:8200
```

### Other Commands

```bash
# Install dependencies (in project root)
make install

# Run Trading Terminal (Windows only, in trading/ directory)
cd trading && python server.py

# Code quality
make lint             # ruff check backend/
make format           # ruff format backend/ + fix
make typecheck        # mypy backend/
make check            # lint + typecheck

# Tests
make test
make test-cov

# Cleanup
make clean
```

## Directory Structure

```
AlphaForge/
├── backend/                      # 服务端 (标准 Python 包)
│   ├── __init__.py
│   ├── core/                    # 配置 + 数据库连接
│   ├── data_sources/            # 数据管理 (采集/ETL/存储/质量)
│   │   ├── routes.py            # 数据 API 路由
│   │   ├── quality_routes.py    # 数据质量 API
│   │   ├── sources/             # 数据源适配 (AkShare, BaoStock, QMT)
│   │   └── stock_pool_routes.py # 股票池管理
│   ├── factors/                 # 因子模块
│   │   ├── routes.py            # 因子 API 入口 (组合所有 sub-routers)
│   │   ├── routes_core.py       # 因子 CRUD (list, register, status, delete)
│   │   ├── routes_management.py # Notes, presets, favorites, pools, strategies
│   │   ├── routes_fundamental.py # Stock pools, factors-with-IC, data diagnostics
│   │   ├── routes_compute.py    # Factor compute (dispatch, cancel, progress)
│   │   ├── routes_analysis.py   # Single factor analysis, batch analysis, backtest
│   │   ├── routes_advanced.py   # Fama-MacBeth, rolling-ic, regime-analysis, stress-test
│   │   ├── routes_mining.py     # Factor mining, factor testing
│   │   ├── routes_portfolio.py  # Portfolio construction, correlation matrix
│   │   ├── routes_risk.py       # Transaction costs, walk-forward, risk analysis
│   │   ├── routes_custom.py     # Custom factors, analysis-jobs persistence
│   │   ├── evaluator.py         # IC/IR/单调性评估
│   │   ├── combiner.py          # 因子合成
│   │   ├── pipeline.py          # 因子流水线
│   │   ├── research.py          # 因子研究
│   │   ├── miner.py             # 因子挖掘引擎
│   │   ├── orchestrator.py      # 因子计算编排
│   │   └── library/             # 因子库
│   ├── backtest/                # 回测引擎 + 实验管理
│   │   └── experiment/          # 实验追踪
│   ├── strategies/              # 策略框架 + 用户策略
│   │   ├── routes.py            # 策略 API
│   │   ├── framework/           # 策略框架
│   │   │   ├── base.py          # 基类策略
│   │   │   ├── selection_env.py # 选股环境 (Gymnasium)
│   │   │   ├── timing_env.py    # 择时环境 (Gymnasium)
│   │   │   └── trainer.py       # 策略训练器
│   │   └── user/                # 用户策略示例
│   ├── live_trading/            # 实盘监控 + 交易端推送接收
│   │   ├── routes.py            # Live trading API
│   │   ├── models.py            # 实盘 Pydantic 模型
│   │   └── paper_trading.py     # 模拟盘引擎
│   ├── env_registry/            # 训练环境注册 (内置)
│   │   ├── __init__.py          # 环境注册
│   │   ├── registry.py          # 环境注册/配置管理
│   │   └── routes.py            # 环境管理 API
│   ├── tasks/                   # 任务调度
│   ├── system/                  # 系统管理
│   ├── auth/                    # JWT + RBAC 认证
│   ├── dashboard/               # FastAPI 应用入口
│   └── scripts/                 # 运维脚本
│
├── worker/                      # 训练 Worker (独立部署到 GPU 机器)
│   ├── pyproject.toml           # 独立依赖 (torch, sb3, optuna)
│   ├── worker.py                # 入口点 (HTTP 轮询 backend 拉取任务)
│   ├── envs/                    # 训练环境实现
│   ├── config.py                # Worker 配置
│   ├── run.sh / run.bat         # 启动脚本
│   └── Makefile                 # Worker 专属 Makefile
│
├── trading/                     # 交易终端 (Windows, 独立部署)
│   ├── pyproject.toml
│   ├── server.py                # 入口点
│   ├── trading_engine.py        # 交易引擎
│   ├── push_server.py           # 结果推送服务
│   ├── dual_engine.py           # 实盘+模拟盘双引擎
│   ├── config.py
│   └── ...
│
├── frontend/                    # 前端
│   └── vue/                     # Vue 3 + TypeScript + Vite
│       └── src/
│           ├── views/           # 26 页面 (20 factor + 6 ML/other)
│           ├── components/      # ResearchWorkflowNav 等
│           ├── services/        # factors.ts (API 服务层)
│           ├── composables/     # useListData, usePolling 等
│           └── router/          # 路由配置
│
├── scripts/                     # CNB 原生部署脚本
│   ├── deploy_backend_native.sh   # 后端部署
│   ├── deploy_frontend_native.sh  # 前端部署
│   ├── deploy_worker_native.sh    # Worker 部署 (GPU 机器)
│   └── deploy_trading_native.ps1  # 交易端部署 (Windows)
│
├── docs/                        # 设计文档 + UI 规范
├── pyproject.toml               # 服务端 (backend)
├── Makefile
└── .cnb.yml                     # CNB CI/CD 流水线配置
```

### Data Directory (runtime)

```
backend/data/runtime/
├── fundamental.db       # SQLite (基础数据)
├── experiments.db       # SQLite (实验元数据)
├── live/                # 实盘结果
├── metadata/
├── logs/
├── models/
├── paper/               # 模拟盘结果
└── strategies/          # 策略文件
```

## Key Architectural Patterns

- **PostgreSQL-backed storage**: Time-series data in PostgreSQL, queried via psycopg2. SQLite for metadata.
- **QMT as primary data source**: Historical data batch-pulled from QMT trading terminal. AkShare/BaoStock as fallbacks.
- **交易端 result-only sync**: Only P&L/position/order pushed from trading terminal. No raw market data transfer.
- **Task dispatch**: 训练任务通过 `POST /api/tasks` 创建，写入 PostgreSQL 队列。训练 worker 主动轮询拉取任务并执行。无本地 fallback 执行器。
- **Training worker**: 独立进程 `worker/worker.py`，通过 HTTP 轮询 backend 拉取任务，执行后回报结果。无需公网 IP，通信由 worker 主动发起
- **Environment management**: 环境通过 `backend/env_registry/registry.py` 注册管理，支持 CRUD、启用/禁用、依赖检查、加载测试。启动时自动注册默认环境，后续可通过 `POST /api/training/envs` 动态添加
- **Training environments**: 训练环境实现放在 `worker/envs/`，新增环境需实现 `run(params, data_path)` → `(metrics: dict, artifacts: list[str])` 接口，然后在注册表添加配置即可
- **Dual trading mode**: Live + paper trading both on trading terminal side. Backend monitors results only.
- **Auth**: All GET public. All POST/PUT/DELETE/PATCH require admin. Production mode blocks data writes.
- **RL environments**: Gymnasium-based selection + timing, trained via stable-baselines3 (PPO/A2C/DQN).
- **Factor evaluation**: IC/IR/monotonicity against forward returns.

### Data Flow

```
Historical (batch, low-frequency):
  QMT ──GET /api/history/*──► backend/data_sources/ ──ETL──► PostgreSQL ──► factors/ + backtest/

Live (push, lightweight):
  QMT ──POST /api/live/*──► backend/live_trading/ ──store──► backend/data/runtime/live/ ──► Dashboard

Task (training dispatch):
  User ──POST /api/tasks──► backend/tasks/routes.py ──queue──► PostgreSQL
  Worker ──GET /api/training/nodes/{id}/poll──► backend/system/training_nodes.py ──dequeue──► worker executes
  Worker ──POST /api/training/nodes/{id}/result──► backend ──update task status──► Dashboard
```

## Factor Module UI Patterns

### Research Workflow Pipeline
6 stages: **Compute** → **Screening** → **Analysis** → **Portfolio** → **Validation** → **Production**
Navigation: `ResearchWorkflowNav.vue` component on all factor pages.

### Screening as Unified Multi-Factor Entry
Factor Screening (`FactorScreening.vue`) is the central entry point for all analysis:
- Filter factors by IC metrics, category, type, favorites
- Select multiple factors → **Analyze dropdown** → choose any of 13 analysis types
- Auto-navigates with `?factors=` query param; target pages auto-run analysis

### 13 Analysis Types (all under `/factor` menu)
| Section | Pages | Query Param |
|---------|-------|-------------|
| Comparison | FactorComparison, FactorCorrelation | `?factors=a,b` |
| Regression | FamaMacBethAnalysis, FactorAttributionAnalysis | `?factors=a,b` |
| Optimization | WeightOptimizationAnalysis, FactorGroupAnalysis, FactorCombination | `?factors=a,b` |
| Stability | RollingICAnalysis, RegimeAnalysis, FactorTesting | `?factor=X` |
| Risk & Stats | FactorRiskAnalysis, FactorStats | `?factor=X` or `?factors=a,b` |

### List→Detail Pattern
All analysis pages follow: **History list** (stats + search + filter) → **click job** → **view saved result** (not re-run).
Results persist via `analysisJobsApi` (`factor_analysis_jobs` table).

### Backend Route Order (critical)
In `backend/factors/routes.py`, specific routes MUST be included before `routes_core` which has the `/{factor_name}` catch-all:
1. `routes_advanced` → 2. `routes_custom` → 3. `routes_management` → 4. `routes_fundamental` → 5. `routes_core` → ...

## Production Environments

All ends are independently deployable via direct SSH connection.

### Deployment Setup

```bash
# One-time: configure deploy credentials
cp .deploy.env.example .deploy.env
# Edit .deploy.env with server hosts, users, SSH keys

# Deploy (runs locally → SSHs to remote server)
make deploy-backend    # Backend only
make deploy-frontend   # Frontend only
make deploy-worker     # Worker only
make deploy-trading    # Trading terminal only
make deploy-all        # Backend + Frontend + Trading
```

Each deploy script:
1. SSHs to the target server (key-based auth recommended)
2. Pulls latest code on the server (`git fetch` + `git reset --hard`)
3. Installs dependencies
4. Restarts the service
5. Runs health check

### Backend

| Item | Value |
|------|-------|
| **OS** | Linux (Ubuntu) |
| **Path** | `/home/ubuntu/AlphaForge/` |
| **Python** | venv `venv-backend/` (system python3) |
| **Database** | PostgreSQL local, `alphaforge:alphaforge@localhost:5432/alphaforge` |
| **Process** | `uvicorn backend.dashboard.app:app --host 0.0.0.0 --port 8200` |
| **Script** | `scripts/deploy_backend.sh` |
| **Health check** | `curl http://<host>:8200/health` |
| **Logs** | `/home/ubuntu/AlphaForge/backend.log` |

### Frontend

| Item | Value |
|------|-------|
| **Build** | `cd frontend/vue && npx vite build --mode production` |
| **Deploy path** | `/home/ubuntu/AlphaForge/frontend/vue/dist/` (served by nginx) |
| **Script** | `scripts/deploy_frontend.sh` |
| **Reverse proxy** | nginx serves `dist/` as static files, proxies `/api/*` to backend:8200 |

### Trading Terminal

| Item | Value |
|------|-------|
| **OS** | Windows |
| **Path** | `C:\AlphaForge\` |
| **Python** | Miniconda (`C:\ProgramData\miniconda3\python.exe`) |
| **Process** | `python server.py` |
| **Port** | 9000 |
| **Script** | `scripts/deploy_trading.sh` |
| **Health check** | `curl http://<host>:9000/health` |

### Training Worker

| Item | Value |
|------|-------|
| **OS** | Linux (GPU machine, independently deployed) |
| **Python** | venv `venv-worker/` (system python3) |
| **Process** | `venv-worker/bin/python worker.py` |
| **Config** | env vars: `SERVER_URL=http://<backend>:8200`, `WORKER_SECRET=<secret>` |
| **Script** | `scripts/deploy_worker.sh` |
| **Communication** | Worker → Backend HTTP only (no inbound ports needed) |

### Deploy Config (`.deploy.env`)

All deploy scripts read from `.deploy.env` (see `.deploy.env.example`):

```bash
# Backend / Frontend (same server)
DEPLOY_HOST=162.14.115.79
DEPLOY_USER=ubuntu
DEPLOY_SSH_KEY=~/.ssh/id_ed25519

# Worker (GPU machine)
WORKER_HOST=<gpu-server-ip>
WORKER_USER=ubuntu
WORKER_SECRET=<secret>

# Trading Terminal (Windows)
TRADING_HOST=47.108.150.173
TRADING_USER=Administrator
# TRADING_PASS=<password>  # Only needed if not using SSH keys
```

## Tech Stack

| Layer | Technology |
|-------|------------|
| **Backend** | Python 3.11+, FastAPI, uvicorn, Pydantic — conda: `af-backend` (dev) / venv (prod) |
| **Training** | stable-baselines3, gymnasium, torch, optuna — conda: `af-worker` (dev) / venv (prod) |
| **QMT** | Python 3.10+, xtquant SDK, FastAPI — Windows miniconda |
| **Storage** | PostgreSQL, SQLite |
| **Frontend** | Vue 3 + TypeScript + Vite, ECharts — npm |
| **Auth** | bcrypt + itsdangerous JWT cookies |
| **CI/CD** | CNB (cnb.cool) native deployment, no Docker |
| **Code Quality** | ruff, mypy (permissive), pytest |

## Conventions

- **Formatter**: ruff, 100-char line, double quotes, space indent
- **Type hints**: mypy permissive (`disallow_untyped_defs = false`)
- **Commits**: conventional commits (`feat:`, `fix:`, `docs:`)
- **A-share**: T+1, lot size 100, price limits 10%
- **No comments** unless WHY is non-obvious

## CLI Design Principle

**CLI 是前端功能的 100% 镜像** — 前端有的每一个功能，CLI 必须有对应的命令。

- CLI 面向智能体使用，所有输出为 JSON，无交互式确认
- 前端新增功能时，同步在 CLI 中实现对应命令
- 前端修改功能时，同步更新 CLI 对应命令的输入/输出
- CLI 命令设计以"一个命令完成一个操作"为原子粒度，不拆多步
