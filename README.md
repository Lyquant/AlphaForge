# AlphaForge

[English](README.en.md) | 中文

开发日志：[docs/devlog](docs/devlog/README.md)

**多市场因子注册与管理平台** — 多个 in-house 挖掘项目（Qlib / AlphaGPT / AlphaGen 等）的统一登记点。A 股是默认且数据最全的市场，同时支持美股、外汇、贵金属/期货（加密与港股已声明、等 provider）。它存储因子元数据，既能接收挖掘侧推送的 IC，也能用**自研轻量表达式引擎**直接读 PostgreSQL 行情计算因子。

## 定位

- **因子库 = 表达式字符串的注册中心**：所有挖掘侧产物最终落到一条表达式字符串；AlphaGen 等的树/算子先在源头翻译，再传进来
- **不依赖 pyqlib**：表达式解析与求值在 `backend/factors/engine/` 内实现；A 股日线读行情库的 `daily_bar`，其他市场读本库 `market_bars`
- **market = 资产类别，universe = 股票池**：`MarketSpec` 集中定义手数、T+1、涨跌停、成本与年化天数，策略/回测/交易共用
- **两种 IC 来源**：本地计算（Compute 按钮 / `POST /compute`）或挖掘侧推送（`PUT /{name}/ic`），两者写入同一张 IC 表
- **跨项目身份**：每个调用方持一个 API token，scope 控制能 register / ingest / read / data / trade
- **幂等**：批量注册和 IC 推送都带 `batch_id`，重试不重复入库

## 数据流

```
┌─────────────────────────────────────────────────────────┐
│   挖掘侧: Qlib · AlphaGPT · AlphaGen · ...              │
│   expressions (+ optional pushed IC)                     │
└─────────────────────────┬───────────────────────────────┘
                          │ POST /api/factor/batch
                          │ PUT  /api/factor/{name}/ic
                          ▼
┌─────────────────────────────────────────────────────────┐
│   AlphaForge                                             │
│   FastAPI :8200 · Vue 3 :3001                            │
│   engine/ (lexer → parser → evaluator, pandas panel)     │
└───────────────┬─────────────────────────┬───────────────┘
                │ metadata + IC            │ read-only bars
                ▼                          ▼
┌──────────────────────────┐   ┌──────────────────────────┐
│ alphaforge (PostgreSQL)  │   │ market (PostgreSQL)      │
│ factors, IC, jobs        │   │ daily_bar, stock_basic   │
└──────────────────────────┘   └──────────────────────────┘
```

## 市场数据

| market | 显示名 | 来源 | 状态 |
|---|---|---|---|
| `cn_a` | CNStock | 行情库 `daily_bar`（17 个后复权字段） | 已接入 |
| `us` | USStock | 本库 `market_bars`（Eastmoney 日线） | 可同步 |
| `forex` | Forex | 本库 `market_bars`（Eastmoney） | 可同步 |
| `futures` | Futures | 本库 `market_bars`（COMEX / NYMEX / CBOT 连续合约） | 可同步 |
| `hk` / `crypto` | HKStock / Crypto | — | 待接入（本机无可用 provider，UI 如实标 planned） |

```bash
# 先灌标的清单，再同步日线（写入 AlphaForge 自己的库）
.venv/bin/python scripts/sync_market_bars.py --market us --list --limit 200
.venv/bin/python scripts/sync_market_bars.py --market us --symbols AAPL,MSFT,NVDA --start 2023-01-01
```

`GET /api/markets/catalog` 返回每个市场的股票池、周期、标的数与覆盖区间，前端所有选择器都由它渲染。

## 模块地图

左侧一级菜单是模块；中间侧边栏显示该模块的**内容本身**（策略列表、指标库、回测记录、交易账户），不再重复模块名。划分参考 QuantDinger 的功能设计（行情 → 指标 → 策略 → 回测 → 实盘），加上 AlphaForge 自己的因子研究层：

| 模块 | 页面 | 状态 | 后端 |
|---|---|---|---|
| Markets | Chart（多指标图表工作台）、Watchlist | 已实现 | `backend/markets/`、`backend/indicators/` |
| Factors | Factors、因子健康 | 已实现 | `backend/factors/` |
| Strategies | Strategies | 已实现 | `backend/strategies/` |
| Backtest | Backtest | 已实现 | `backend/backtest/` |
| Trading | Trading | 已实现（模拟盘） | `backend/trading/` |
| Settings | Settings、Accounts | 已实现 | `backend/system/`、`backend/trading/brokers.py` |

- **Markets**：图表工作台（TradingView 式）——多指标叠加、多副图、周期切换、回放、实时行情、买卖点/策略叠加；指标库（MA/EMA/WMA/BOLL/MACD/RSI/KDJ/WR/CCI/ROC/PSY/MFI/BIAS/ATR/STD/OBV/量能均线）从图表内打开，指标定义在 `catalog.py` 里声明式维护，页面据此自动生成参数表单。Watchlist 是同一模块的另一页；Screener 归入 Factors，Instrument coverage 归入 Settings → Data。
- **Strategies**：把一条因子表达式变成持仓规则（跨截面 top-N/分位选股、等权/分数/逆波动加权、单票上限、流动性过滤、涨跌停不可买、佣金/印花税/滑点）。一份定义同时给回测与交易用。
- **Backtest**：日频回放，信号在调仓日收盘读、次一交易日开盘成交；整手 100、T+1、±10% 涨跌停、停牌、现金约束全部执行；输出净值/回撤曲线、指标卡（Sharpe、最大回撤、CAGR、胜率、Alpha）与逐笔交易（含未成交及原因）。
- **Trading**：模拟盘。按最新收盘价把账户调到策略目标权重，单笔金额与持仓数有上限，每个决策写审计日志；成交用不复权价，因为那才是券商报价。接真实券商前必须先积累模拟盘记录。

完整地图、模块边界与尚未覆盖的部分见 [`docs/MODULES.md`](docs/MODULES.md)。

## 快速开始

### 本地

```bash
createdb alphaforge
make install                       # 创建 .venv 并安装依赖
make db-init                       # 建表（幂等）
make seed                          # 注册 Alpha158 demo 表达式（幂等）

# 行情库：应用角色只读
psql alphaforge_market -c 'GRANT SELECT ON public.daily_bar, public.stock_basic, public.index_bar TO alphaforge;'
export MARKET_DATABASE_URL=postgresql://alphaforge:<password>@localhost:5432/alphaforge_market
make seed-membership CSI300_FILE=/path/to/csi300.txt   # 导入 csi300 篮子（一次性，幂等）

make dev-backend                   # :8200
cd frontend/vue && npm install && npm run dev   # :3001
```

`DATABASE_URL` 默认 `postgresql://localhost:5432/alphaforge`，`MARKET_DATABASE_URL` 指向行情库，可在环境变量或 `.env` 中覆盖。

### 服务器直接部署

服务器上装好 Python 3.11+（CPython 3.14 已验证可通过依赖解析）、Node.js 与 PostgreSQL，然后：

```bash
git clone <repo> /opt/alphaforge && cd /opt/alphaforge

python3 -m venv .venv
.venv/bin/pip install -e .

createdb alphaforge
export DATABASE_URL=postgresql://alphaforge:<password>@localhost:5432/alphaforge
export MARKET_DATABASE_URL=postgresql://alphaforge:<password>@localhost:5432/alphaforge_market
PYTHONPATH=. .venv/bin/python -c "from backend.core.db import init_schema; raise SystemExit(0 if init_schema() else 1)"
PYTHONPATH=. .venv/bin/python scripts/seed_market_membership.py --csi300 /path/to/csi300.txt

cd frontend/vue && npm ci && npm run build && cd ../..
```

行情库需要给应用角色只读权限：

```sql
GRANT SELECT ON public.daily_bar, public.stock_basic, public.index_bar TO alphaforge;
```

生产部署使用仓库自带的 systemd 单元与运维手册（API、外部 worker、每日备份）：

```bash
cp prod.env.example /etc/alphaforge/alphaforge.env   # 填入真实值，chmod 600
cp deploy/alphaforge-api.service deploy/alphaforge-worker.service \
   deploy/alphaforge-worker-aux.service /etc/systemd/system/
cp deploy/alphaforge-backup.* /etc/systemd/system/

.venv/bin/python scripts/migrate.py                  # 显式迁移步骤
systemctl daemon-reload
systemctl enable --now alphaforge-api alphaforge-worker alphaforge-worker-aux alphaforge-backup.timer
curl -fsS http://127.0.0.1:8200/health/ready
```

回测并发由 worker 进程数决定：按 CPU 复制 `alphaforge-worker.service`
（或直接多起 `scripts/run_worker.py --types backtest`）。同步、指标预警与策略
预览由 `alphaforge-worker-aux.service` 承担；模拟盘 tick 由
`scripts/run_trader.py` 入队、worker 执行。任务进度、日志、取消与批次在
`/tasks` 页面或 `GET /api/jobs` 查看。

监控与告警：`/health/ready`（DB、schema 版本、行情库、worker 心跳）、
`/api/system/metrics`（Prometheus 文本）、JSON 日志带 `request_id`。
备份/RPO/RTO、恢复演练、token 轮换、限流与保留策略见
[`docs/PRODUCTION.md`](docs/PRODUCTION.md)。

FastAPI 会自动把 `frontend/vue/dist` 作为 SPA 提供，无需单独的 nginx（需要反向代理/HTTPS 时再加）。数据库迁移在启动时自动完成，多 worker 由 advisory lock 串行化；生产建议用 `scripts/migrate.py` 作为显式发布步骤。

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
| `/api/factor/compute` | POST | 后台计算全部因子（`market`、`start_date`、`end_date`） | register |
| `/api/factor/compute/single` | POST | 计算单个因子 | register |
| `/api/factor/compute/progress` | GET | 计算进度、日志、阶段 | read |
| `/api/factor/compute/jobs` | GET | 计算任务历史 | read |
| `/api/factor/analysis` | GET | 因子分析（IC、衰减、多空、分组、风险） | read |
| `/api/factor/{name}/decay-history` | GET | IC 衰减 | read |
| `/api/factor/monitoring/*` | GET / POST | 漂移概览、检查、告警、调度 | read / register |
| `/api/factor/{name}/...` | PATCH / DELETE | 状态 / tier / 删除 / 撤销 | register |
| `/api/data/datasets` | GET | 数据集目录（覆盖范围、同步状态） | read |
| `/api/data/sources` | GET | 数据源状态 | read |
| `/api/data/sync` | POST | 触发一次同步 | data |
| `/api/data/health` | GET | 数据层体检 | read |
| `/api/indicator/catalog` | GET | 指标目录（参数、输出、公式） | read |
| `/api/indicator/symbols` | GET | 标的搜索 | read |
| `/api/indicator/values` | GET | 单标的指标值与 K 线 | read |
| `/api/strategy/schema` | GET | 策略词汇表（方向、调仓、加权、默认值） | read |
| `/api/strategy/` | GET / POST | 策略列表 / 新建 | read / register |
| `/api/strategy/{id}` | GET / PUT / DELETE | 策略详情 / 更新 / 删除 | read / register |
| `/api/strategy/{id}/preview` | POST | 最近一次目标持仓 | read |
| `/api/backtest/runs` | GET | 回测历史 | read |
| `/api/backtest/run` | POST | 触发回测（后台作业） | register |
| `/api/backtest/runs/{id}` | GET | 净值、交易与指标 | read |
| `/api/backtest/cancel` | POST | 取消回测任务（可指定 job_id） | register |
| `/api/backtest/batch` | POST | 参数网格批量回测 | register |
| `/api/jobs` | GET | 跨模块任务列表 / 进度 / 日志 / 取消重试 | read / register |
| `/api/trading/accounts` | GET / POST | 账户列表 / 新建 | read / trade |
| `/api/trading/accounts/{id}` | GET / PATCH / DELETE | 账户快照 / 改状态 / 删除 | read / trade |
| `/api/trading/accounts/{id}/run` | POST | 执行一次调仓 | trade |
| `/api/trading/brokers` | GET / POST | 券商/交易所连接（Settings → Accounts） | read / trade |
| `/api/trading/brokers/{id}` | PATCH / DELETE | 改配置 / 删除 | trade |
| `/api/trading/brokers/{id}/check` | POST | 配置完备性检查（不下单） | trade |
| `/api/trading/orders` · `/audit` | GET | 委托与审计 | read |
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

### 本地计算

```bash
# 计算单个因子（默认最近 2 年）；with_analysis=true 会顺带把分析报告落库
curl -X POST 'localhost:8200/api/factor/compute/single?factor_name=a158_KMID&market=csi300&with_analysis=true'
curl 'localhost:8200/api/factor/compute/progress'

# 分析：IC / RankIC、衰减、多空、分组、风险
curl 'localhost:8200/api/factor/analysis?factor_name=a158_KMID&market=csi300'
curl 'localhost:8200/api/factor/a158_KMID/decay-history?market=csi300'
```

分析报告写入 `factor_analysis_cache`（JSONB），详情页再次打开直接读库：全市场首次约 9s，之后约 10ms，进程重启后依然命中。

## Data 模块（行情 / 财务取数）

左侧导航的 **Data** 页面对应 `backend/datafeed/`，负责把行情、参考表与财务数据维护进 PostgreSQL。

- **目录即 TuShare 镜像**：每个 dataset 对应一个 TuShare 接口（表名、字段名一致），按 2000 积分档设计；现在由 BaoStock 供数，日后切 TuShare 只换 provider、不改表结构。目录里标出 `ready / pending / blocked`，没有等价数据源的（如 PIT 指数成分）一律 blocked，不用静态文件冒充。
- **口径唯一**：`datafeed/fields.py` 是 17 个后复权字段与复权链的唯一实现（从 Qlib 项目逐字移植）。
- **两条链路**：镜像层（TuShare 形状的原始表）→ 派生层（`daily_bar` 的 17 字段后复权价，供因子引擎与 `.bin` 导出器消费）。
- **自带调度**：AlphaForge 的调度线程每日跑一次（默认 18:20），主源 BaoStock、失败回退 TuShare；任务状态与 compute 共用同一套作业机制。
- **写身份分离**：应用对行情库保持只读，同步作业可用 `DATA_WRITE_DATABASE_URL` 指向有写权限的账号。

```bash
# 只读连接（应用）
export MARKET_DATABASE_URL=postgresql://alphaforge:...@localhost:5432/alphaforge_market
# 写连接（同步作业，可选；不给就用应用账号）
export DATA_WRITE_DATABASE_URL='postgresql://lx@/alphaforge_market?host=/tmp'
```

页面上 **Bootstrap schema** 建镜像表（需要目标库 CREATE 权限），**Sync now** 立即跑一次。

## 架构要点

- **因子 = 表达式字符串**：平台用自研引擎解析并在本地求值，也接受挖掘侧推送的 IC
- **因子值从不落库**：只存 IC 汇总/时序；行情只读自 `MARKET_DATABASE_URL`
- **分析结果落库**：详情页的完整分析（IC、衰减、多空、分组、风险）缓存在 `factor_analysis_cache`，按 (因子, 市场, 远期, 窗口) 命中，表达式变更自动失效
- **元数据可重建**：所有数据都在 PostgreSQL 里，可通过重跑 ingest 灌回
- **Universe**：`all` / `stocks` / `csi300`（`csi300` 来自 `market_membership`）
- **表达式上限**：窗口/滞后 ≤ 2500，表达式 ≤ 4096 字符；未知算子/processor 在注册时返回 400
- **权限**：本地计算与回测需要 `register` scope；数据同步需要 `data`；建交易账户与下单需要 `trade`；读取一律 `read`
- **日频**：A 股 T+1，整手 100，±10% 涨跌幅

## 目录

```
backend/
├── core/
│   ├── db.py            # psycopg3 连接池 + 事务/查询
│   ├── market_db.py     # 行情库只读连接池
│   └── schema.sql       # PostgreSQL schema（启动时幂等建表）
├── auth_tokens.py       # Bearer-token auth
├── factors/
│   ├── engine/          # 自研表达式引擎
│   │   ├── parser.py    # lexer + Pratt parser
│   │   ├── ast.py       # AST + lookback/fields
│   │   ├── ops.py       # 18 个算子（pandas 宽表）
│   │   ├── evaluator.py # AST 求值
│   │   ├── panel.py     # 行情面板加载 + LRU
│   │   ├── universe.py  # all/stocks/csi300
│   │   ├── processors.py
│   │   ├── evaluation.py # IC/多空/衰减/风险
│   │   └── compute.py   # 后台任务 + 进度
│   ├── seed.py          # Alpha158 demo 表达式
│   ├── routes.py        # 路由装配
│   ├── routes_core.py   # CRUD / 注册 / workflow / 详情
│   ├── routes_ingest.py # /batch 和 /ic 推送
│   ├── routes_compute.py # 计算任务
│   ├── routes_analysis.py # 分析 / 衰减
│   ├── routes_monitoring.py # 漂移监控 / 告警 / 调度
│   ├── routes_management.py # 预设 / 收藏 / 变更日志
│   └── routes_notifications.py
├── indicators/          # 指标模块：技术指标库
│   ├── catalog.py       # 指标定义（参数、输出、公式）
│   ├── compute.py       # 单标的指标计算
│   └── routes.py        # /api/indicator/*
├── strategies/          # 策略模块：表达式 → 持仓规则
│   ├── spec.py          # 策略定义与校验
│   ├── signals.py       # 调仓日、选股、加权、单票上限
│   ├── service.py       # 注册表 + compute_signal()
│   └── routes.py        # /api/strategy/*
├── backtest/            # 回测模块：日频回放
│   ├── engine.py        # 成交循环（T+1、整手、涨跌停、成本）
│   ├── metrics.py       # 收益/回撤/Sharpe/Alpha
│   ├── runner.py        # 作业与结果落库
│   └── routes.py        # /api/backtest/*
├── trading/             # 交易模块：模拟盘账户与委托
│   ├── service.py       # 账户/持仓/委托/审计
│   ├── runner.py        # 一次调仓
│   └── routes.py        # /api/trading/*
├── system/              # 健康 / 设置
└── dashboard/app.py     # FastAPI 入口

frontend/vue/src/views/   # 页面：Markets（图表/选股/自选/覆盖）/ Factors / Strategies / Trading / Tasks / Settings

examples/alphagpt_client.py   # 参考客户端
scripts/mint_token.py         # 发放 API token
scripts/revoke_token.py       # 吊销 API token
scripts/seed_market_membership.py
scripts/parity/               # 与 pyqlib 的数值对拍（开发工具）
```

## 命令清单

```bash
make install         # 创建 .venv 并安装依赖
make db-init         # 幂等建表
make dev-backend     # 本地后端 :8200
make seed            # 注册 Alpha158 demo
make seed-membership # 导入 csi300 篮子
make lint            # ruff（backend + scripts）
make format          # ruff format + fix
make typecheck       # mypy
make check           # lint + typecheck
make test            # pytest（需要 alphaforge_test + 行情库）
make test-ci         # 完整测试子集（需要行情库，含 market_integration）
make test-ci-github  # CI 用：同一忽略列表，再排除 market_integration
make lock            # 重新生成 requirements.lock
make test-parity     # 与 pyqlib 对拍（需要 Qlib venv）
make clean
```

## 测试

测试连 `TEST_DATABASE_URL`（默认 `postgresql://localhost:5432/alphaforge_test`），每次用例前 TRUNCATE。数据库名必须以 `_test` 结尾，防止误清开发库。

本地 `make test-ci` 全跑（包括标了 `@pytest.mark.market_integration`、需要真实行情或外部行情源的用例），因此需要可用的 `MARKET_DATABASE_URL`。CI 没有行情快照，`make test-ci-github` 用 `-m "not market_integration"` 排除这些用例；新增依赖真实行情的测试时请加这个 marker。

```bash
createdb alphaforge_test
make test
```

数值对拍（开发时使用，不进入服务依赖）：`make test-parity` 会在 Qlib venv 下逐只股票调用 pyqlib，比较因子值与 IC，要求最大误差 ≤ 1e-3。需要设置 `MARKET_DATABASE_URL` 和可用的 Qlib venv。

## License

MIT — 见 [LICENSE](LICENSE)。
