# Python 指标/策略运行时

状态：M1–M6 已实现（沙箱、注册表、在线编辑器、ta/多周期/绘图输出、策略 SDK、回测与纸上交易、bwrap 隔离、版本回滚）
决策：**B —— 用户在页面编写 Python，存库后由引擎执行**（不是 Pine 解释器）

## 1. 目标

把 TradingView 那套运行时能力用 Python 重做：指标和策略都是 Python 代码，引擎提供
上下文、数据、状态、输出和安全边界。

明确不做：

- 不解析、不执行 Pine。
- 不在 API 进程里 `exec`/`eval` 用户代码。
- 不承诺语言层沙箱绝对安全；安全边界是**进程 + OS 隔离**。

## 2. 能力矩阵

| 层 | 能力 | 归属 |
|---|---|---|
| L0 定义与注册 | 声明式定义、源码入库、版本、状态、依赖声明、指标组合 | `backend/indicators/scripts.py` + DB |
| L1 执行 | 逐 bar 上下文、历史缓冲、跨 bar 状态、生命周期、快慢双路径、错误隔离、超时取消 | `backend/runtime/` |
| L2 数据 | 当前品种、多周期、横截面面板、会话/时区、品种元数据、复权、扩展数据、缓存预算 | `backend/runtime/data.py` |
| L3 数学 | `ta` 等价库、pivot/zigzag、cross/barssince/valuewhen、分位数、形态、NaN 语义 | `backend/indicators/lib/` |
| L4 输出 | 序列、绘图对象、告警、表格、序列化、前端渲染、对象生命周期 | `backend/runtime/output.py` + frontend |
| L5 输入 | 类型化输入、分组/tooltip/options、schema 驱动表单、参数持久化 | `backend/runtime/inputs.py` + frontend |
| L6 策略 | 持仓/现金/订单、下单 API、市场约束、成本、三种运行、绩效、风控 | `backend/strategies/` + `backend/backtest/` |
| L7 安全 | 禁网禁文件、导入白名单、资源配额、进程隔离、确定性、审计 | `backend/runtime/sandbox.py` |
| L8 存储 | 源码/哈希/版本/回滚、运行时版本锁定、黄金用例、兼容性分级 | DB + `scripts/tests/` |

## 3. 安全模型（B 的核心）

### 3.1 威胁模型

用户代码是不可信输入，必须假设它可能：

- 读取其他用户数据或环境变量（密钥）；
- 发起网络请求、写文件、起子进程；
- 死循环、吃满内存、生成海量输出；
- 通过反射/导入逃逸语言层限制。

### 3.2 执行拓扑

```
API 进程
  └─ 校验请求 / 读库 / 入队
        │  (job_queue: core/jobs.py，slot=3)
        ▼
沙箱 worker（独立进程，非 API 线程）
  ├─ AST 静态校验（白名单）
  ├─ 编译 + 导入（受限 builtins）
  ├─ resource.setrlimit：CPU / AS / FSIZE / NOFILE / NPROC
  ├─ sys.addaudithook：拒绝 socket / open / subprocess / ctypes / import 非白名单
  ├─ 只读临时目录；无网络（生产：network namespace / systemd PrivateNetwork）
  └─ 输出配额：序列长度、绘图对象、告警条数、JSON 大小
        │
        ▼
结果落库（序列 + 对象 + 告警 + 运行日志）→ API 返回前端
```

开发机（macOS）：独立进程 + `resource` + audit hook + 导入白名单。
生产（Linux）：systemd 单元加固（`NoNewPrivileges`、`PrivateNetwork`、
`ProtectSystem=strict`、`MemoryMax`、`CPUQuota`），或 bubblewrap/nsjail/容器。
**语言层限制只做纵深防御，不能替代 OS 隔离。**

### 3.3 静态校验（编译前）

- AST 白名单：拒绝 `Import`/`ImportFrom`（白名单模块除外）、`Exec`、`Eval`、
  `Global`/`Nonlocal`、`With`、`Try` 之外的异常吞没、双下划线属性访问、
  `open`/`exec`/`eval`/`compile`/`__import__`/`getattr` 动态调用。
- 禁止 `while True` 无退出条件（尽力静态检查，运行时仍靠超时）。
- 源码长度、AST 节点数、字面量大小上限。
- 依赖声明必须显式：`requires = ["bars:1d", "security:1w"]`，运行时只注入声明的数据。

### 3.4 运行时限制

| 限制 | 建议值 |
|---|---|
| 单次执行 CPU | 5 s（指标）/ 30 s（策略回测） |
| 内存 | 512 MB |
| bar 数 | 指标 20,000；策略 5,000 |
| 多周期请求 | 8 个 |
| 绘图对象 | 2,000 |
| 告警 | 1,000 |
| 输出 JSON | 20 MB |
| 递归深度 | 100 |

### 3.5 运行模式与部署

| 模式 | 行为 |
|---|---|
| `process`（默认） | 独立 worker 进程 + rlimit + 审计钩子 + 导入白名单；macOS 也可用 |
| `bwrap` | 在 Linux 上再用 bubblewrap 包裹：`--unshare-all`（含网络）、只读绑定项目与 venv、`--tmpfs /tmp`、`--cap-drop ALL` |

- `SCRIPT_SANDBOX=bwrap` 启用；未安装 bwrap 时回退到 process 并记录 warning。
- `GET /api/indicator/sandbox` 返回请求模式、实际模式、配额和超时。
- 启动日志打印 `Script sandbox: <effective> (requested <requested>)`。
- **Linux 生产**：`apt install bubblewrap`（或发行版对应包），
  `export SCRIPT_SANDBOX=bwrap`，再用 `GET /api/indicator/sandbox` 确认
  `effective=bwrap`。部分发行版需要允许非特权 user namespace。
- **macOS 本地**：保持 `SCRIPT_SANDBOX=process`；独立 worker + rlimit + 审计钩子。
#### 并发闸门与运行时设置

`system_settings.runtime.scripts`（页面 Settings → Runtime）可在线修改，保存后立即生效：

| 字段 | 含义 |
|---|---|
| `max_concurrency` | 同时运行的 worker 数（1–64） |
| `queue_timeout_seconds` | 超过并发上限后的排队超时；超时返回 429 |
| `indicator_timeout_seconds` / `strategy_timeout_seconds` | 单次运行超时 |
| `cpu_seconds` / `memory_mb` / `max_points` | rlimit 与 bar 数上限 |

- 初始默认值来自 `SCRIPT_MAX_CONCURRENCY` / `SCRIPT_QUEUE_TIMEOUT`，之后以数据库为准。
- Settings → Runtime 有 `Run test`：用真实 worker 和 limiter 跑 N 个短指标，返回 wall time、单次耗时和吞吐。
- 本机基准（10 核 / 16 GB）：短指标 10 并发约 30 次/s；建议 `max_concurrency=6`，服务器按 `min(核数-2, 可用内存/120MB, 32)` 设置。

- 生产部署再叠加 systemd 加固：

```ini
[Service]
Environment=SCRIPT_SANDBOX=bwrap
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths=/srv/alphaforge/data
MemoryMax=2G
CPUQuota=200%
```

### 3.6 版本回滚

- `GET /api/indicator/scripts/{key}/versions`、`GET .../versions/{version}`。
- `POST .../rollback/{version}`：把旧源码复制成新版本，状态回到 `draft`，需重新 validate + activate。
- 策略脚本使用同一套接口前缀 `/api/strategy/scripts`。
- 前端编辑器里有版本下拉和 Rollback 按钮。

### 3.7 纸上交易

- 账号的 `strategy_id` 写成 `python:<script_key>` 即使用 Python 策略。
- `backend/trading/runner.py` 通过 `strategy_service.latest_weights()` 取最近一次调仓权重，再走原有的下单/风控/审计路径。
- 账号表单的 Strategy 下拉里会列出已激活的 Python 策略。

### 3.8 上线流程

`draft → validated → approved → active`。用户代码默认 `draft`，校验通过后仍需
显式批准（单用户部署可由同一账号批准；多用户部署由管理员）。每次修改生成新版本，
运行只认 `active` 版本，旧版本可回滚。所有运行写 `script_runs` 审计。

## 4. Python SDK

### 4.1 指标

```python
from alphaforge.runtime import indicator, Input, Bar, Context

@indicator(
    key="supertrend_py",
    label="SuperTrend (Python)",
    category="trend",
    overlay=True,
    bars_back=200,
    requires=["bars:1d"],
    inputs=[
        Input.int("period", "ATR period", 10, minimum=1, maximum=200),
        Input.float("mult", "Multiplier", 3.0, minimum=0.1, maximum=10),
    ],
    outputs=["line", "direction"],
)
class SuperTrend:
    def init(self):
        self.direction = 1

    def on_bar(self, bar: Bar, ctx: Context):
        atr = ctx.ta.atr(self.period)
        upper = bar.hl2 + self.mult * atr
        lower = bar.hl2 - self.mult * atr
        ...
        ctx.plot("line", value=line, color="#ef4444")
        ctx.plot("direction", value=self.direction, panel="subpanel")
        if flipped:
            ctx.alert("SuperTrend flip", message=f"{bar.symbol} {bar.time}")
```

### 4.2 策略

```python
from alphaforge.runtime import strategy, Bar, Context

@strategy(key="rsi_reversion", label="RSI Reversion", market="cn_a", universe="csi300")
class RsiReversion:
    def on_bar(self, bar: Bar, ctx: Context):
        rsi = ctx.ta.rsi(14)
        htf = ctx.security("1d", "close", lookahead=False)
        if rsi < 30 and ctx.position.size == 0 and bar.close > htf:
            ctx.buy(weight=0.2, stop=bar.close * 0.95)
        elif rsi > 70 and ctx.position.size > 0:
            ctx.sell(all=True)
```

### 4.3 多周期语义

- 在 `@indicator` 上声明 `requires=["security:1w"]`，运行时只注入声明过的周期。
- 日线聚合为周线（`W-FRI`）或月线（`ME`），再按日对齐：周一至周四取上一个已收盘周线，周五取本周收盘；最后一周未走完时取上一周。
- `lookahead=True` 不支持：引擎只暴露已收盘的高周期值。
- 上下文还提供 `ctx.syminfo`（currency/timezone/bars_per_year/lot_size/session 等）、`ctx.session`、`ctx.time`、`ctx.dayofweek`、`bar.weekday`。

```python
@indicator(key="weekly_bias", label="Weekly Bias", requires=["security:1w"])
class WeeklyBias:
    def on_bar(self, bar, ctx):
        weekly = ctx.security("1w", "close")
        ctx.plot("weekly", weekly[-1], panel="subpanel")
```

### 4.4 输出对象

- `ctx.line/box/label` 返回对象 id，支持 `update(id, ...)` 与 `delete(id)`；`ctx.table` 另有 `cell(table_id, row, column, text, ...)`。
- 数量上限默认 2,000，超出后淘汰最旧对象并标记 `truncated`。
- 告警随响应返回并带 `date`；`/run` 与 `/values` 会把告警写入 `script_alerts`，`GET /api/indicator/scripts/{key}/alerts` 可查历史。
- 前端渲染：box/line 用 ECharts custom series，label 用 markPoint，table 用 HTML 覆盖层；告警列在图表下方。

```python
ctx.plot(name, value, panel="overlay|subpanel", color=..., style=...)
ctx.hline(value, color=..., style=...)
ctx.fill(a, b, color=...)
ctx.line.new(x1, y1, x2, y2, color=..., width=...)
ctx.box.new(left, right, top, bottom, color=..., border_color=...)
ctx.label.new(x, y, text=..., style=..., color=...)
ctx.table.new(rows, cols); ctx.table.cell(...)
ctx.alert(condition, message=..., freq="once_per_bar|once_per_bar_close|all")
```

序列坐标系与前端一致：`x` 为 bar 索引，`y` 为价格；对象随窗口裁剪，超出上限丢最旧。

### 4.5 策略语义

策略按调仓日运行，返回目标权重；只看到当日及之前的数据。

```python
@strategy(
    key="momentum_top",
    label="Momentum Top N",
    market="cn_a",
    universe="csi300",
    rebalance="weekly",
    inputs=[Input.int("lookback", "Lookback", 20, 2, 250), Input.int("top_n", "Top N", 5, 1, 50)],
    requires=["panel:close"],
    constraints={"max_weight": 0.25, "max_holdings": 5},
)
class Momentum:
    def on_rebalance(self, date, ctx):
        close = ctx.panel("close")          # DataFrame: dates × symbols, up to `date`
        scores = close.iloc[-1] / close.iloc[-1 - self.lookback] - 1.0
        chosen = scores.dropna().sort_values(ascending=False).head(self.top_n)
        return ctx.normalize(chosen, max_weight=0.25, max_holdings=5)
```

- `ctx.panel(field)` / `ctx.history(field, bars)`、`ctx.date`、`ctx.symbols`、`ctx.normalize(...)`。
- 权重经 `max_weight`/`max_holdings` 约束后，交给现有回测引擎（T+1、手数、涨跌停、成本）。
- `POST /api/strategy/scripts/{key}/backtest` 返回 metrics、equity、trades、weights、logs。
- 纸上交易目前仍只认表达式策略；Python 权重函数已就绪，接入是下一步。

## 5. 存储与 API

### 5.1 表

```sql
CREATE TABLE python_scripts (
    script_key     TEXT PRIMARY KEY,
    kind           TEXT NOT NULL,              -- indicator | strategy
    name           TEXT NOT NULL,
    source         TEXT NOT NULL,
    source_hash    TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'draft',
    version        INTEGER NOT NULL DEFAULT 1,
    author         TEXT NOT NULL DEFAULT '',
    requires       JSONB NOT NULL DEFAULT '[]'::jsonb,
    inputs_schema  JSONB NOT NULL DEFAULT '[]'::jsonb,
    outputs_schema JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE python_script_versions (
    script_key TEXT NOT NULL REFERENCES python_scripts(script_key) ON DELETE CASCADE,
    version    INTEGER NOT NULL,
    source     TEXT NOT NULL,
    source_hash TEXT NOT NULL,
    note       TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (script_key, version)
);

CREATE TABLE script_runs (
    id          BIGSERIAL PRIMARY KEY,
    script_key  TEXT NOT NULL,
    version     INTEGER NOT NULL,
    status      TEXT NOT NULL DEFAULT 'queued',
    market      TEXT NOT NULL DEFAULT '',
    symbol      TEXT NOT NULL DEFAULT '',
    started_at  TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    duration_ms INTEGER,
    error       TEXT NOT NULL DEFAULT '',
    stats       JSONB NOT NULL DEFAULT '{}'::jsonb
);
```

内置指标仍是仓库 Python（可由 `catalog.py` 注册），用户脚本走上述表；两者在
`/api/indicator/catalog` 合并呈现，用 `source` 区分。

### 5.2 API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/indicator/scripts` | 用户脚本列表 |
| POST | `/api/indicator/scripts` | 新建（draft） |
| PUT | `/api/indicator/scripts/{key}` | 保存新版本 |
| POST | `/api/indicator/scripts/{key}/validate` | AST + 试编译 |
| POST | `/api/indicator/scripts/{key}/approve` | 校验通过后上线 |
| GET | `/api/indicator/scripts/{key}/schema` | 输入/输出 schema |
| POST | `/api/indicator/scripts/{key}/run` | 手动测试运行 |
| GET | `/api/indicator/scripts/{key}/alerts` | 告警历史 |
| POST | `/api/strategy/scripts` … | 策略脚本 CRUD/validate/activate |
| POST | `/api/strategy/scripts/{key}/backtest` | 策略回测 |
| GET | `/api/indicator/values?indicator={key}` | 统一计算入口（内置 + 用户） |

策略复用 `/api/strategy/*`，多一个 `source=python` 分支。

## 6. 里程碑（B 优先）

| 阶段 | 交付 | 验收 |
|---|---|---|
| M1 沙箱骨架 | worker 进程、AST 校验、rlimit、audit hook、脚本表、validate/run | 一个 `ma` 用户脚本能存库、校验、安全执行 |
| M2 SDK + 指标 | `indicator` 装饰器、`on_bar`、`ta` 基础库、序列输出、输入 schema、统一 `/values` | 用户脚本出现在指标库并画出曲线 |
| M3 数据层 | 多周期 `security`、会话/时区、品种元数据（跨品种面板随策略在 M5） | 一个多周期指标可运行 |
| M4 输出层 | 绘图对象、告警、表格、前端渲染与清理 | SMC 类脚本能画出 box/label |
| M5 策略 | `strategy` 装饰器、横截面面板、权重返回、回测对接（纸上交易复用同一权重函数，待接） | 用户策略可回测 |
| M6 加固 | `SCRIPT_SANDBOX=bwrap`、版本回滚、黄金/逃逸测试、沙箱状态接口 | 已实现（bwrap 需 Linux 部署环境） |

## 7. 验证与加固结果

- 测试：`pytest backend/runtime backend/indicators` 53 passed。
- 逃逸矩阵：`os/subprocess/socket/ctypes/urllib/importlib` 导入被拒；`open/eval/exec/getattr/__import__` 被拒；
  双下划线属性/方法定义被拒；`subprocess.Popen`、`os.system`、`ctypes.dlopen` 被审计钩子拦截。
- 资源：无限循环在超时后被终止；输出存在系列/绘图/告警/体积上限。
- 版本：每个版本保留源码与哈希，`rollback/{version}` 生成新版本并回到 draft；运行历史写 `script_runs`，告警写 `script_alerts`。
- 纸上交易：账号 `strategy_id=python:<key>` 已验证可下单、记账、写审计。
- 已知限制：bwrap 仅在安装它的 Linux 上生效；macOS 回退 process 并告警。状态可由 `GET /api/indicator/sandbox` 查询。

## 8. 风险与取舍

- **安全**：用户 Python 的危险性高于 Pine。进程隔离、审批流和配额是硬要求；
  单人部署可以放宽审批，但不能去掉隔离。
- **性能**：逐 bar Python 比向量化慢 1–2 个数量级。无状态指标走向量化快路径；
  有状态脚本限制 bar 数与并发，必要时用 numba/原生扩展。
- **可移植性**：用户脚本依赖引擎 SDK 版本；升级需版本锁定与回归用例。
- **数据**：多周期、扩展数据、日内是外部依赖，缺失时脚本必须显式失败而不是静默降级。
- **与 TradingView 的关系**：只做结果对照（黄金用例），不追求源码级兼容。
