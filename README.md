# AlphaForge

**A 股因子注册与管理平台** — 多个 in-house 挖掘项目（Qlib / AlphaGPT / AlphaGen 等）的统一登记点。薄壳：数据和计算交给 Qlib；本项目只存因子元数据 + 暴露 API + 跑管理 UI。

## 定位

- **因子库 = 表达式字符串的注册中心**：所有挖掘侧产物最终落到 Qlib 表达式；AlphaGen 等的树/算子先翻译，再传进来
- **单一代码库，两种部署**：
  - **本地** — 装 Qlib，能注册 + 重算 IC + 监控
  - **云** — 不装 Qlib，只接 ingest 推送过来的因子 + IC
- **跨项目身份**：每个调用方持一个 API token，scope 控制能 register / ingest / read
- **幂等**：批量注册和 IC 推送都带 `batch_id`，重试不重复入库

## 数据流

```
┌─────────────────────────────────────────────────────────┐
│   挖掘侧:  Qlib · AlphaGPT · AlphaGen · ...             │
│   输出: Qlib 表达式字符串                                 │
└─────────────────────────┬───────────────────────────────┘
                          │ POST /api/factor/batch
                          │ PUT  /api/factor/{name}/ic
                          │ Authorization: Bearer <token>
                          ▼
┌─────────────────────────────────────────────────────────┐
│   AlphaForge                                             │
│   FastAPI :8200  ·  Vue 3 :3001                          │
│   SQLite 元数据 + IC 摘要                                 │
└─────────────────────────────────────────────────────────┘
```

## 快速开始

### 本地（带 Qlib）

```bash
export QLIB_PROVIDER_URI=/path/to/qlib_cn      # 必须
make install                                    # 把项目依赖装进 Qlib 的 venv
make dev-backend                                # :8200, COMPUTE_ENABLED 默认 true
make seed                                       # 注册 Alpha158 demo 因子集（幂等）
cd frontend/vue && npm install && npm run dev   # 前端 :3001
```

### 云（仅元数据）

```bash
make build-image
docker run -p 8200:8200 \
    -e COMPUTE_ENABLED=false \
    -e REQUIRE_API_TOKEN=true \
    -e ALPHAFORGE_API_TOKEN=<your-token> \
    -v $(pwd)/data:/app/data \
    alphaforge:latest
```

云镜像不装 pyqlib，体积约 200 MB 而不是 ~2 GB。

## REST API 概览

| 路径 | 方法 | 说明 | 需要 scope |
|---|---|---|---|
| `/api/factor/` | GET | 列出因子（筛选、分页、搜索） | read |
| `/api/factor/` | POST | 单条注册（query 参数） | register |
| `/api/factor/batch` | POST | 批量注册，幂等键 `batch_id` | register |
| `/api/factor/{name}` | GET | 因子详情（表达式、IC 摘要、coverage、change log） | read |
| `/api/factor/{name}/ic` | PUT | 推送预计算的 IC 摘要 | ingest |
| `/api/factor/{name}/...` | PATCH / DELETE | 状态 / tier / 删除 / 撤销 | register |
| `/api/factor/compute` | POST | **本地模式**：触发本地 Qlib 重算 | (only when COMPUTE_ENABLED=true) |
| `/api/system/health` | GET | 健康 | read |
| `/api/system/settings` | GET / PUT | 平台设置 | read / register |

OpenAPI 完整定义见 `GET /openapi.json`。

### 批量注册示例

```bash
curl -X POST localhost:8200/api/factor/batch \
    -H "Authorization: Bearer <token>" \
    -H "Content-Type: application/json" \
    -d '{
      "batch_id": "alphagpt-2026-10-01",
      "factors": [
        {
          "factor_name": "alphagpt_mom_001",
          "expression": "$close/Ref($close,20)-1",
          "category": "momentum",
          "source": "alphagpt",
          "mined_by": "alphagpt",
          "miner_config_hash": "abc123",
          "tags": ["run-2026-10-01", "gen-3"]
        }
      ]
    }'
```

参考实现见 `examples/alphagpt_client.py`。

## 架构要点

- **因子 = 表达式字符串**：不做自定义因子库，不实现 IC 数学，不用自有回测引擎，全部走 Qlib
- **因子值从不落库**：每次都是 `expression + Qlib store` 的纯函数重算
- **元数据可丢弃**：`data/alphaforge.db` 在 git 之外，可删除 + 通过 ingest 重建
- **Universe = Qlib 市场组**（`all` / `stocks` / `csi300`），不支持自定义股票池
- **日频**：A 股 T+1，整手 100，±10% 涨跌幅

## 目录

```
backend/
├── core/                # db / logging / redis_client
├── auth_tokens.py       # Bearer-token auth
├── factors/
│   ├── market_data.py   # 唯一的 Qlib 访问层
│   ├── evaluation.py    # qlib.contrib.eva / evaluate 包装
│   ├── seed.py          # Alpha158 demo
│   ├── routes.py        # router assembly + 启动期 migration
│   ├── routes_core.py   # CRUD / 注册 / workflow / 详情
│   ├── routes_compute.py # Qlib compute（仅 COMPUTE_ENABLED=true）
│   ├── routes_analysis.py # Qlib 分析（同上）
│   ├── routes_advanced.py # 监控（同上）
│   ├── routes_management.py # 预设 / 收藏
│   ├── routes_ingest.py  # /batch 和 /ic 推送（云也挂）
│   └── routes_notifications.py
├── system/              # 健康 / 设置
└── dashboard/app.py     # FastAPI 入口

frontend/vue/src/views/   # 3 个页面

data/                     # gitignored
├── alphaforge.db         # SQLite 元数据 + IC 摘要
└── qlib_cn/              # 本地的 Qlib 二进制库

examples/alphagpt_client.py   # 参考客户端
```

## 已知坑

- `qlib.contrib.evaluate.long_short_backtest` 在 pyqlib 0.9.7 里坏掉（`pred=` 参数被 `get_exchange` 拒收）。因子级用 `calc_long_short_return`，组合级用 `backtest_daily`
- 基准数据从 2024-09-18 起，早于该日期的 benchmark 回测必须传 `benchmark=None`

## 命令清单

```bash
make install         # 装依赖到 Qlib venv
make dev-backend     # 本地后端 :8200（COMPUTE_ENABLED 默认 true）
make seed            # 注册 Alpha158 demo
make build-image     # 打云镜像（不装 pyqlib）
make dev-cloud       # 本地以云模式启动（COMPUTE_ENABLED=false）
make lint            # ruff
make format          # ruff format + fix
make typecheck       # mypy
make check           # lint + typecheck
make test            # pytest
make clean
```

## License

Internal use; see `LICENSE`.
