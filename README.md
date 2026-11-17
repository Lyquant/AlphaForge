# AlphaForge

**A 股因子注册与管理平台** — 多个 in-house 挖掘项目（Qlib / AlphaGPT / AlphaGen 等）的统一登记点。本项目不计算行情、不评估因子：它只存因子元数据与挖掘侧推送的 IC 结果，并提供一个管理界面。

## 定位

- **因子库 = 表达式字符串的注册中心**：所有挖掘侧产物最终落到一条表达式字符串；AlphaGen 等的树/算子先在源头翻译，再传进来
- **独立部署**：只依赖 PostgreSQL。没有 Qlib、没有本地计算引擎、没有大盘数据
- **跨项目身份**：每个调用方持一个 API token，scope 控制能 register / ingest / read
- **幂等**：批量注册和 IC 推送都带 `batch_id`，重试不重复入库
- **推送式 IC**：IC 汇总与时序由挖掘侧算好后推入，健康监控基于这些数据做漂移判定

## 数据流

```
┌─────────────────────────────────────────────────────────┐
│   挖掘侧:  Qlib · AlphaGPT · AlphaGen · ...             │
│   输出: 表达式字符串 + 预计算的 IC                        │
└─────────────────────────┬───────────────────────────────┘
                          │ POST /api/factor/batch
                          │ PUT  /api/factor/{name}/ic
                          │ Authorization: Bearer <token>
                          ▼
┌─────────────────────────────────────────────────────────┐
│   AlphaForge                                             │
│   FastAPI :8200  ·  Vue 3 :3001                          │
│   PostgreSQL: 元数据 + IC 摘要/时序 + 监控历史            │
└─────────────────────────────────────────────────────────┘
```

## 快速开始

### 本地

```bash
createdb alphaforge
make install                       # 创建 .venv 并安装依赖
make db-init                       # 建表（幂等）
make seed                          # 注册 Alpha158 demo 表达式（幂等）
make dev-backend                   # :8200
cd frontend/vue && npm install && npm run dev   # :3001
```

`DATABASE_URL` 默认 `postgresql://localhost:5432/alphaforge`，可在环境变量或 `.env` 中覆盖。

### 服务器直接部署

服务器上装好 Python 3.11、Node.js 与 PostgreSQL，然后：

```bash
git clone <repo> /opt/alphaforge && cd /opt/alphaforge

python3.11 -m venv .venv
.venv/bin/pip install -e .

createdb alphaforge
export DATABASE_URL=postgresql://alphaforge:<password>@localhost:5432/alphaforge
PYTHONPATH=. .venv/bin/python -c "from backend.core.db import init_schema; raise SystemExit(0 if init_schema() else 1)"

cd frontend/vue && npm ci && npm run build && cd ../..
```

用 systemd 托管（示例，按实际路径与用户调整）：

```ini
# /etc/systemd/system/alphaforge.service
[Unit]
Description=AlphaForge
After=network.target postgresql.service

[Service]
WorkingDirectory=/opt/alphaforge
Environment=DATABASE_URL=postgresql://alphaforge:<password>@localhost:5432/alphaforge
Environment=REQUIRE_API_TOKEN=true
Environment=LOG_FORMAT=json
ExecStart=/opt/alphaforge/.venv/bin/uvicorn backend.dashboard.app:app \
    --host 0.0.0.0 --port 8200 --workers 2
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

```bash
systemctl daemon-reload
systemctl enable --now alphaforge
systemctl status alphaforge
```

FastAPI 会自动把 `frontend/vue/dist` 作为 SPA 提供，无需单独的 nginx（需要反向代理/HTTPS 时再加）。数据库迁移在启动时自动完成，多 worker 由 advisory lock 串行化。

发放第一个 token：

```bash
DATABASE_URL=... PYTHONPATH=. .venv/bin/python scripts/mint_token.py research-bot
```

## REST API 概览

| 路径 | 方法 | 说明 | 需要 scope |
|---|---|---|---|
| `/api/factor/` | GET | 列出因子（筛选、分页、搜索） | read |
| `/api/factor/` | POST | 单条注册（query 参数） | register |
| `/api/factor/batch` | POST | 批量注册，幂等键 `batch_id` | register |
| `/api/factor/{name}` | GET | 因子详情（表达式、IC 摘要、coverage） | read |
| `/api/factor/{name}/ic` | PUT | 推送预计算的 IC 摘要 + 时序 | ingest |
| `/api/factor/monitoring/*` | GET / POST | 漂移概览、检查、告警、调度 | read / register |
| `/api/factor/{name}/...` | PATCH / DELETE | 状态 / tier / 删除 / 撤销 | register |
| `/api/system/health` | GET | 组件健康 | read |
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

### 推送 IC

```bash
curl -X PUT localhost:8200/api/factor/alphagpt_mom_001/ic \
    -H "Authorization: Bearer <token>" \
    -H "Content-Type: application/json" \
    -d '{
      "batch_id": "alphagpt-ic-2026-10-01",
      "stock_pool": "all",
      "ic_mean": 0.03,
      "ic_std": 0.08,
      "ic_ir": 0.38,
      "ic_positive_ratio": 0.55,
      "symbol_count": 5400,
      "date_count": 2400,
      "ic_series": [
        {"date": "2026-09-30", "ic_value": 0.02},
        {"date": "2026-10-01", "ic_value": 0.04}
      ]
    }'
```

参考实现见 `examples/alphagpt_client.py`。

## 架构要点

- **因子 = 表达式字符串**：平台不解析、不求值，只存储与检索
- **因子值从不落库**：只有挖掘侧推送的 IC 汇总与时序
- **元数据可重建**：所有数据都在 PostgreSQL 里，可通过重跑 ingest 灌回
- **Universe**：`all` / `stocks` / `csi300`，由挖掘侧在推送时标注
- **日频**：A 股 T+1，整手 100，±10% 涨跌幅

## 目录

```
backend/
├── core/
│   ├── db.py            # psycopg3 连接池 + 事务/查询
│   └── schema.sql       # PostgreSQL schema（启动时幂等建表）
├── auth_tokens.py       # Bearer-token auth
├── factors/
│   ├── seed.py          # Alpha158 demo 表达式
│   ├── routes.py        # 路由装配
│   ├── routes_core.py   # CRUD / 注册 / workflow / 详情
│   ├── routes_ingest.py # /batch 和 /ic 推送
│   ├── routes_monitoring.py # 漂移监控 / 告警 / 调度
│   ├── routes_management.py # 预设 / 收藏 / 变更日志
│   └── routes_notifications.py
├── system/              # 健康 / 设置
└── dashboard/app.py     # FastAPI 入口

frontend/vue/src/views/   # 3 个页面：Factors / 因子健康 / Settings

examples/alphagpt_client.py   # 参考客户端
scripts/mint_token.py         # 发放 API token
scripts/revoke_token.py       # 吊销 API token
```

## 命令清单

```bash
make install         # 创建 .venv 并安装依赖
make db-init         # 幂等建表
make dev-backend     # 本地后端 :8200
make seed            # 注册 Alpha158 demo
make lint            # ruff（backend + scripts）
make format          # ruff format + fix
make typecheck       # mypy
make check           # lint + typecheck
make test            # pytest（需要 alphaforge_test 库）
make clean
```

## 测试

测试连 `TEST_DATABASE_URL`（默认 `postgresql://localhost:5432/alphaforge_test`），每次用例前 TRUNCATE。数据库名必须以 `_test` 结尾，防止误清开发库。

```bash
createdb alphaforge_test
make test
```

## License

Internal use.
