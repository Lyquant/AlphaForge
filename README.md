# AlphaForge v2.0 — 策略研发平台

基于机器学习的量化策略研发平台，核心功能：

1. **ML 实验管理** — 策略到模型的全流程管理，实验跟踪、超参搜索、结果对比
2. **因子挖掘** — 因子计算、IC评估、因子研究、因子筛选

## 三端架构

```
┌─────────────────────┐
│  Frontend (浏览器)    │  Vue 3 + TypeScript + ECharts
└──────────┬──────────┘
           │ REST API
           ▼
┌─────────────────────┐
│  Backend (Linux/Mac) │  FastAPI + PostgreSQL + TimescaleDB
└──────────┬──────────┘
           │ HTTP
           ▼
┌─────────────────────┐
│  Trading (Windows)   │  QMT + xtquant (独立部署)
└─────────────────────┘
```

三端代码零依赖，各自独立虚拟环境，仅通过 HTTP API 在运行时通信。

## Quick Start (开发环境)

```bash
# 一次性：创建 conda 环境
make setup-venvs
# 创建 af-backend 和 af-worker 两个 conda 环境

# 终端 1 — 后端 (port 8200)
make dev-backend

# 终端 2 — 训练 Worker
make dev-worker

# 前端 (另开终端)
cd frontend/vue && npm run dev
# 前端 http://localhost:3001, 后端 http://localhost:8200
```

## 目录结构

```
AlphaForge/
├── backend/           # 服务端 — FastAPI 应用
├── trading/           # 交易终端 — Windows QMT (独立部署)
├── worker/            # 训练 Worker — 独立部署到 GPU 机器
├── frontend/vue/      # 前端 — Vue 3 + TypeScript
├── CLAUDE.md          # 完整架构文档
├── Makefile           # 项目命令
└── scripts/           # 启动/部署脚本
```

## 生产环境部署

| 端 | 部署方式 |
|---|---------|
| **Backend** | `make deploy-backend` → 远程 Linux (nginx 反代 80) |
| **Frontend** | `make deploy-frontend` → 远程 Linux (nginx 静态文件) |
| **Trading** | `make deploy-trading` → 远程 Windows (47.108.150.173) |
| **Worker** | 手动复制到 GPU 机器，`./run.sh` 启动 |

详见 `CLAUDE.md` 中的 Production Environments 章节。
