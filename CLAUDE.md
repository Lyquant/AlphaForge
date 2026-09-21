# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

AlphaForge is a factor research and management platform for A-share (Chinese stock market) equities. It covers the full factor lifecycle: computation, IC evaluation, screening, analysis, portfolio construction, and factor backtesting.

## Two-Tier Architecture

```
┌────────────────────────────────────┐
│        前端 Dashboard (浏览器)       │
│     Vue 3 + TypeScript + ECharts   │
└────────────────┬───────────────────┘
                 │ REST API
                 ▼
┌────────────────────────────────────┐
│       AlphaForge 服务端 (Linux)      │
│  backend/  (标准 Python 包结构)      │
│  职责：API 网关、因子计算、数据存储    │
└────────────────┬───────────────────┘
                 │ 历史数据拉取
                 ▼
┌────────────────────────────────────┐
│           数据源                     │
│  BaoStock (取数) + TuShare (校验)    │
│  AkShare (财务 + 第三备选)           │
└────────────────────────────────────┘
```

### 关键设计原则

1. **纯研究平台** — 服务端专注因子计算、评估、组合、回测，不连接券商、不做交易执行
2. **数据从外部数据源拉取** — BaoStock 取行情、TuShare 抽样校验、AkShare 供财务数据；结果存入 PostgreSQL
3. **日频为主** — 因子研究与回测基于日频数据；分钟/tick 入库未实现
4. **原生部署** — 前后端均通过原生进程运行，不使用 Docker

## Commands

### Development (local, conda)

```bash
# One-time setup: create conda environment
make setup-venvs
# Creates: af-backend

# Terminal 1 — Backend (port 8200)
make dev-backend
# or: conda activate af-backend && PYTHONPATH=. DEV_MODE=true uvicorn backend.dashboard.app:app --host 0.0.0.0 --port 8200 --reload

# Frontend (in a separate terminal)
cd frontend/vue && npm run dev
# Frontend runs on http://localhost:3001, Backend on http://0.0.0.0:8200
```

### Other Commands

```bash
# Install dependencies (in project root)
make install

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
│   ├── data_sources/            # 数据管理 (采集/ETL/存储)
│   │   ├── routes.py            # 数据 API 路由 + 同步编排
│   │   ├── repository.py        # SQL 操作与 bar 数据持久化
│   │   ├── config.py            # 数据源注册与路由表
│   │   ├── sources/             # 数据源适配 (BaoStock / AkShare / TuShare)
│   │   └── stock_pool_routes.py # 股票池管理
│   ├── factors/                 # 因子模块
│   │   ├── routes.py            # 因子 API 入口 (组合所有 sub-routers)
│   │   ├── routes_core.py       # 因子 CRUD (list, register, status, delete)
│   │   ├── routes_management.py # Notes, presets, favorites, pools, strategies
│   │   ├── routes_fundamental.py # Stock pools, factors-with-IC, data diagnostics
│   │   ├── routes_compute.py    # Factor compute (dispatch, cancel, progress)
│   │   ├── routes_analysis.py   # Single factor analysis, batch analysis, backtest
│   │   ├── routes_advanced.py   # Fama-MacBeth, rolling-ic, regime-analysis, stress-test
│   │   ├── routes_portfolio.py  # Portfolio construction, correlation matrix
│   │   ├── routes_risk.py       # Transaction costs, walk-forward, risk analysis
│   │   ├── routes_custom.py     # Custom factors, analysis-jobs persistence
│   │   ├── routes_synthesis.py  # Factor synthesis / genetic evolution
│   │   ├── routes_live_gap.py   # Live-backtest gap analysis
│   │   ├── routes_notifications.py # Factor notifications
│   │   ├── evaluator.py         # IC/IR/单调性评估
│   │   ├── combiner.py          # 因子合成
│   │   ├── synthesizer.py       # 遗传规划因子合成
│   │   ├── pipeline.py          # 因子流水线
│   │   ├── research.py          # 因子研究
│   │   ├── orchestrator.py      # 因子计算编排
│   │   └── library/             # 因子库 (alpha101, fundamental, price_volume, technical)
│   ├── backtest/                # 因子回测引擎
│   │   ├── engine.py            # 事件驱动回测引擎
│   │   ├── portfolio.py         # 组合管理 (T+1, 手数, 涨跌停)
│   │   ├── cost_model.py        # 交易成本模型
│   │   └── metrics.py           # 绩效指标
│   ├── strategies/              # 因子策略生成
│   │   ├── factor_strategy_generator.py  # 由因子配置生成策略代码
│   │   ├── factor_strategy_routes.py     # 因子策略 API
│   │   └── factor_strategies/            # 生成的策略文件
│   ├── system/                  # 系统管理 (health/settings/schedules/endpoints)
│   ├── auth/                    # JWT + RBAC 认证
│   ├── dashboard/               # FastAPI 应用入口
│   └── scripts/                 # 运维脚本
│
├── frontend/                    # 前端
│   └── vue/                     # Vue 3 + TypeScript + Vite
│       └── src/
│           ├── views/           # 因子/数据/系统页面
│           ├── components/      # ResearchWorkflowNav 等
│           ├── services/        # factors.ts (API 服务层)
│           ├── composables/     # useListData, usePolling 等
│           └── router/          # 路由配置
│
├── scripts/                     # 部署脚本
│   ├── deploy_backend.sh        # 后端部署
│   ├── deploy_backend_native.sh
│   ├── deploy_frontend.sh       # 前端部署
│   ├── deploy_frontend_native.sh
│   ├── setup_venvs.sh           # conda 环境
│   └── test_production.sh       # 生产环境冒烟测试
│
├── docs/                        # 设计文档
├── pyproject.toml               # 服务端 (backend)
├── Makefile
└── .cnb.yml                     # CNB CI/CD 流水线配置
```

### Data Directory (runtime)

```
backend/data/runtime/
└── logs/                # 运行日志
```

业务数据与时间序列数据全部存 PostgreSQL，不使用本地 SQLite。

## Key Architectural Patterns

- **PostgreSQL-backed storage**: Time-series data in PostgreSQL, queried via psycopg2.
- **BaoStock fetches, TuShare validates**: Daily bars, stock lists, and stock status come from BaoStock; AkShare is the fallback for bars and the source for financial reports. A sampled fraction of each sync is cross-checked against TuShare on the unadjusted basis. TuShare needs `TUSHARE_TOKEN`; without it validation is skipped and bars stay marked `unchecked`. Rows are never dropped on a mismatch — the date is marked `mismatch` with the diff and both sides' adjustment factors in `validation_detail`.
- **In-process factor compute**: `backend/factors/routes_compute.py` runs factor computation on a bounded `ThreadPoolExecutor` inside the backend process. There is no external task queue or worker.
- **Daily frequency only**: `daily_bars` is the sole ingested bar table. Minute/tick sync endpoints return 400.
- **Auth**: All GET public. All POST/PUT/DELETE/PATCH require module-level permission (`factor`, `data`, `system`); admin bypasses.
- **Factor evaluation**: IC/IR/monotonicity against forward returns.

### Data Flow

```
Historical (batch, low-frequency):
  BaoStock ──sync job──► backend/data_sources/ ──ETL──► PostgreSQL ──► factors/ + backtest/
                          └── sampled ──► TuShare (validation) ──► daily_bars.validation

Factor research:
  User ──POST /api/factor/compute──► ThreadPoolExecutor ──► factor_values + factor_ic_metrics
  User ──analysis request──────────► persisted ──► factor_analysis_jobs (re-viewable, not re-run)
```

## Factor Module UI Patterns

### Research Workflow Pipeline
6 stages: **Compute** → **Screening** → **Analysis** → **Portfolio** → **Validation** → **Production**
Navigation: `ResearchWorkflowNav.vue` component on all factor pages.

### Screening as Unified Multi-Factor Entry
Factor Screening (`FactorScreening.vue`) is the central entry point for all analysis:
- Filter factors by IC metrics, category, type, favorites
- Select multiple factors → **Analyze dropdown** → choose any of 11 analysis types
- Auto-navigates with `?factors=` query param; target pages auto-run analysis

### 11 Analysis Types (all under `/factor` menu)
| Section | Pages | Query Param |
|---------|-------|-------------|
| Comparison | FactorComparison, FactorCorrelation | `?factors=a,b` |
| Regression | FamaMacBethAnalysis, FactorAttributionAnalysis | `?factors=a,b` |
| Optimization | WeightOptimizationAnalysis, FactorGroupAnalysis, FactorCombination | `?factors=a,b` |
| Stability | RollingICAnalysis, RegimeAnalysis | `?factor=X` |
| Risk & Stats | FactorRiskAnalysis, FactorStats | `?factor=X` or `?factors=a,b` |

### List→Detail Pattern
All analysis pages follow: **History list** (stats + search + filter) → **click job** → **view saved result** (not re-run).
Results persist via `analysisJobsApi` (`factor_analysis_jobs` table).

### Backend Route Order (critical)
In `backend/factors/routes.py`, specific routes MUST be included before `routes_core` which has the `/{factor_name}` catch-all:
1. `routes_advanced` → 2. `routes_custom` → 3. `routes_management` → 4. `routes_fundamental` → 5. `routes_core` → ...

## Production Environments

Both ends are independently deployable via direct SSH connection.

### Deployment Setup

```bash
# One-time: configure deploy credentials
cp .deploy.env.example .deploy.env
# Edit .deploy.env with server hosts, users, SSH keys

# Deploy (runs locally → SSHs to remote server)
make deploy-backend    # Backend only
make deploy-frontend   # Frontend only
make deploy-all        # Backend + Frontend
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

### Deploy Config (`.deploy.env`)

All deploy scripts read from `.deploy.env` (see `.deploy.env.example`):

```bash
# Backend / Frontend (same server)
DEPLOY_HOST=162.14.115.79
DEPLOY_USER=ubuntu
DEPLOY_SSH_KEY=~/.ssh/id_ed25519
```

## Tech Stack

| Layer | Technology |
|-------|------------|
| **Backend** | Python 3.11+, FastAPI, uvicorn, Pydantic — conda: `af-backend` (dev) / venv (prod) |
| **Storage** | PostgreSQL |
| **Data sources** | BaoStock (bars), TuShare (validation), AkShare (financial + fallback) |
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
