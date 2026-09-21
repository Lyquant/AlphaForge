# AlphaForge v2.0 — 因子管理平台

面向 A 股市场的因子研究与因子管理平台，核心功能：

1. **因子计算** — 因子库管理、批量计算、IC 评估
2. **因子研究** — 筛选、相关性、Fama-MacBeth、分组回测、因子合成
3. **因子组合与验证** — 组合权重优化、滚动 IC、regime 分析、walk-forward、压力测试

## 两端架构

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
│  Data Sources        │  BaoStock (取数) + TuShare (校验)
└─────────────────────┘
```

两端代码零依赖，各自独立虚拟环境，仅通过 HTTP API 在运行时通信。

## Quick Start (开发环境)

```bash
# 一次性：创建 conda 环境
make setup-venvs
# 创建 af-backend conda 环境

# 后端 (port 8200)
make dev-backend

# 前端 (另开终端)
cd frontend/vue && npm run dev
# 前端 http://localhost:3001, 后端 http://localhost:8200
```

## 目录结构

```
AlphaForge/
├── backend/           # 服务端 — FastAPI 应用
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

详见 `CLAUDE.md` 中的 Production Environments 章节。
