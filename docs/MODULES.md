# 模块地图（Module Map）

AlphaForge 的左侧一级菜单按 **QuantDinger 的功能划分** 来组织：行情数据 → 指标 → 策略 → 回测 → 实盘交易，加上 AlphaForge 自己的因子研究层与设置。

```
┌──────────────────────────────────────────────────────────────┐
│  Home           投资工作台总览                                │
│  Markets        图表工作台（多指标/回放/预警）+ 选股/自选/覆盖│
│  Factors        因子研究：表达式注册、IC、漂移、因子池        │
│  Strategies     信号生成器：因子+指标 → 持仓规则               │
│  Trading        交易：账户、持仓、委托、计划、风控与审计       │
│  Tasks          任务中心：计算、回测、同步、交易 tick          │
│  Settings       系统设置；Data 管理在 Settings → Data          │
└──────────────────────────────────────────────────────────────┘
```

| 模块 | 页面 | 状态 | 后端 | API 前缀 |
|---|---|---|---|---|
| Home | Overview | 已实现 | 聚合各模块 | — |
| Markets | Chart（图表工作台：多指标、回放、预警、策略叠加）、Watchlist | 已实现 | `backend/markets/`、`backend/indicators/` | `/api/markets`、`/api/indicator` |
| Factors | Library、Screener、Mining runs、Factor pools、Factor Health | 已实现 | `backend/factors/` | `/api/factor` |
| Strategies | Library、All backtests、Parameter sweeps、Portfolios、Strategy detail | 已实现 | `backend/strategies/`、`backend/backtest/` | `/api/strategy`、`/api/backtest` |
| Trading | Operations、Instances、Orders、Plans、Activity、Accounts | 已实现（模拟盘） | `backend/trading/` | `/api/trading` |
| Tasks | All tasks、Job batches | 已实现 | `backend/core/` | `/api/jobs` |
| Settings | General、Factor defaults、Data（含 Data quality）、Connections、System & Health | 已实现 | `backend/system/`、`backend/datafeed/` | `/api/system`、`/api/data` |

一级菜单 = 模块。中间侧边栏是**该模块的功能菜单**，不再承载实体列表：

- **Home** → Overview
- **Markets** → Chart / Watchlist
- **Factors** → Factor library / Screener / Mining runs / Factor pools / Factor health；factor 详情 `?factor=`，单页依次展示概览 / IC 分析 / 健康
- **Strategies** → All strategies / All backtests / Parameter sweeps / Portfolios；选中策略后菜单切换为 Overview / Source & versions / Deployments / Backtests / Activity（`?id=&tab=`）；Deployments 只读，实例启停/账户/计划在 Trading → Instances 管理
- **Trading** → Operations / Instances（含实例详情：概览/计划/委托/持仓/动态）/ Orders（跨实例委托流水）/ Plans（跨实例调仓审批队列）/ Activity（审计台账）/ Accounts；Operations 是默认页（舰队视图），账户 `?account=`，订单 `?order=`
- **Tasks** → All tasks / Job batches；job 详情 `?job=`
- **Settings** → General / Factor defaults / Data / Connections / System & Health；Data 页内 tab 为 Overview / Datasets / Realtime / History / Sync runs / Data quality / Instrument coverage

前端大页开始按“页面壳 + 子组件”拆分：
- Strategies → `components/strategies/StrategyBrowser|FormPanel|Overview|SourceTab|InstancesTab|VersionsTab|LogsTab|BacktestsTab`
- Trading → `components/trading/TradingPlansPage|TradingLedgerPage|TradingAccountDetail`
- Backtest → `components/backtest/BacktestBatches|BacktestMetricsGrid|BacktestRiskPanels|BacktestMonthlyReturns|BacktestTradesTable`
- Factors → `components/factors/FactorLibrary|FactorCompute|FactorOverview|FactorAnalysis|FactorHealthPanel|FactorCreateModal|FactorEditModal`
- Markets → `views/markets/MarketChart.vue` + `components/indicators/IndicatorsLibrary|IndicatorsAlertsPanel|IndicatorsCreateModal|IndicatorsLibraryDialog|IndicatorSettingsDialog|ChartStrategyTester`
图表主体由 `MarketChart.vue` 持有 ECharts 生命周期；指标库与预警从图表内打开（弹窗/抽屉），没有独立菜单项。

实体选择、搜索和分页都在页面主区完成（`TablePager` + 服务端 `q/limit/offset`；因子库的 IC 列也由服务端排序，因此翻页后排序仍然全局一致），
菜单保持固定且可扩展；`?view=` 选择子模块，`?id/run/job/order/plan/batch/dataset/alert/factor/version` 选择实体，
`?tab=` 只用于详情页内部。旧的实体列表侧边栏（`stores/sidebar.ts`）已删除，页面不再发布实体列表。

## 前端信息架构（Phase 1 进度）

一级模块为 **Home / Markets / Factors / Strategies / Trading / Tasks / Settings**。

已落地（Phase 0 + Phase 1）：

- 页面减法：去掉重复的模块名 eyebrow；表格在 <1100px 按列优先级隐藏而不是裁切；首页分区加载（单区块失败/超时不再卡死整页）；术语统一为预警 / 回测记录 / 批次 / 券商连接 / 交易账户。
- Backtest 不再是独立一级模块：回测结果与参数扫描在 Strategies 下（`/strategies/results`、`/strategies/results?view=batches`），旧 `/backtest` 重定向并保留查询参数。
- 券商连接回到 Settings → Connections（`/settings/connections`）；旧 `/trading/brokers`、`/accounts` 重定向。
- 侧栏移除动作型/重复入口：「New strategy」「Compute jobs」「Job batches」；任务统一在 Tasks，业务页面深链过去（`/tasks?job=`）。
- 实体之间不再有死链：首页、因子健康、策略回测记录、数据同步/任务行都可跳到对应详情。
- Data 不再是一级模块：它整块属于**数据管理**（数据集目录、行情源/历史源、同步作业），归入 Settings 的「数据管理」分组（`/settings/data`）；旧 `/data` 重定向并保留查询参数。查询侧的标的、图表、自选、覆盖留在 Markets。

已落地（Phase 2）：

- Factors 独立为一级模块（`/factors`、`/factors?view=pools`、`/factors/health`）。
- 旧 `/research/factors`、`/research/health`、`/research/indicators` 永久重定向到新路径，查询参数保留；`/factors`、`/health`、`/indicators` 也兼容。
- Home 收敛为单页仪表盘，去掉 Portfolio / Strategies / Factors / Jobs 四个副本子页；`/home?view=…` 重定向到所属模块。
- 一级栏为 **7 个**：Home / Markets / Factors / Strategies / Trading / Tasks / Settings。

已落地（Phase 3）：

- **Indicators 并回 Markets**：指标挂在行情图表上，参考 TradingView，不再作为一级模块。
  `/markets` 默认打开图表工作台（多指标、多周期、回放、实时行情、策略叠加）；
  指标库/自定义指标通过图表内「Manage indicators」弹窗进入，信号预警通过图表右上角抽屉进入。
  `/indicators` 及 `/research/indicators` 重定向到 `/markets`（`?view=alerts|library|custom` 映射为 `panel=alerts|indicators`）。
- Markets 子菜单：Chart / Screener / Watchlist / Instrument coverage；图表 `?symbol=` 深链可直接打开标的。

待完成：

- 中间栏改为「内容/实体列表」（QuantDinger 模式），而不是页面菜单。
- 统一视觉系统（浅色 56px 页眉 + 240px 导航列、PageHeader / ContextBar / FilterBar / DataTable 等基础件）。
- 常驻 ContextBar（市场 / 股票池 / 周期，可重置）与每页单一主操作。
- 统一创建抽屉，并把剩余的作业入口全部收口到 Tasks。

## 市场（market）与标的

按 QuantDinger 的词汇，**`market` 是资产类别**，`universe` 才是股票池；旧的「market = 股票池」用法已彻底改名为 `universe`。

| market | 显示名 | universe | 数据来源 | 状态 |
|---|---|---|---|---|
| `cn_a` | CNStock | `all` / `stocks` / `csi300` | `daily_bar`（应用只读） | 已接入 |
| `us` | USStock | `all` | `market_bars`（Eastmoney） | 可同步 |
| `hk` | HKStock | `all` | `market_bars` | 待接入 |
| `crypto` | Crypto | `all` | `market_bars`（Binance/OKX，本机不可达） | 待接入 |
| `forex` | Forex | `all` | `market_bars`（Eastmoney） | 可同步 |
| `futures` | Futures | `all` | `market_bars`（Eastmoney，COMEX/NYMEX/CBOT） | 可同步 |

- 标的标识：`instrument_id = "market:SYMBOL"`（`us:AAPL`、`forex:EURUSD`、`cn_a:600000.SH`）。
- 周期：图表开放 `1m/5m/15m/30m/1H/1d`（cn_a、us、hk、forex、futures 走 Eastmoney 分钟线，
  存入 `market_bars`；A 股日线仍来自 `daily_bar`），crypto 另有 `4H/1w`；策略与回测仍只跑 `1d`。
  分钟线按交易日复用日线复权因子，保证 1H 与 1d 同一价格口径。
- 交易规则集中在 `backend/markets/spec.py` 的 `MarketSpec`：手数、T+1、涨跌停、成本默认值、年化天数。策略/回测/交易只读它，不写死 A 股规则。
- 前端所有市场/股票池/周期下拉来自 `GET /api/markets/catalog`，新增市场不需要改页面。
- 非 A 股数据用 `scripts/sync_market_bars.py` 写入 AlphaForge 自己的库；A 股的 `daily_bar` 由应用只读消费。

## 各模块边界

### Factors（因子）

因子 = 一条表达式字符串。元数据、IC 汇总/时序、分析缓存都落 `alphaforge` 库；因子值不落库。研究层的产物是「信号」——供 Strategies 消费。

### Factor Pools（因子池）

一个因子池 = **一组因子 + 一个作用域（market / universe / interval）**，成员带权重与方向。
因子只在特定标的池内有效，所以池把「哪些因子、在哪个池子、怎么加权」固定成一个可复用对象；
后续的策略、优化、调仓都从池取合成信号。

- 表：`factor_pools`、`factor_pool_members`、`factor_pool_versions`。每次成员/权重变更追加版本，
  快照复制表达式与 processors，策略/回测固定 `factor_pool_version`，保证可复现。
- 合成：逐因子 `load_panel` → `evaluate_frame` → `panel.slice` → 成员 processors → 截面标准化
  （`cs_zscore`/`cs_rank`/`minmax`）→ 方向 → 加权求和。权重支持 equal / manual / IC / ICIR。
- 策略：`engine="pool"` + `factor_pool_id` + `factor_pool_version`；`compute_signal()` 取池的合成值后，
  完全复用现有 `target_weights()`（top-N/分位、权重、约束、成本）与回测/模拟盘。
- API：`/api/factor/pools`（CRUD、版本、restore、evaluate）。
- UI：Factors → **Factor mining** 展示矿工推送的 batch/source 运行；Factors → **Factor pools**；详情可看合成 IC、成员 IC、版本，并「Create strategy from this pool」。

后续：权重优化（风险平价/均值方差）、多池资金分配、池对比。

### Data（数据）

负责把数据**维护进来**：目录（TuShare 镜像）、provider（BaoStock / TuShare）、同步作业、自有调度器。产出两层数据：镜像层（原始表）与派生层（`daily_bar` 的 17 字段后复权价）。其余模块只读消费，不写。

### Indicators（指标）

前端位于 **Markets → Chart**（`/markets`），指标库与预警从图表内打开；后端仍是 `backend/indicators/` 独立包。

告警支持单标的或整个股票池（`universe`，最多扫描 `ALERT_UNIVERSE_LIMIT=500` 只（可通过环境变量调整）），规则可以是单条件，也可以是 2–4 个条件的 AND/OR 组合；触发按“组合状态由假转真”判定，同一标的同一 bar 只记一次事件。

单标的技术指标库，与因子引擎**分开**：

- 因子引擎的算子集被 Qlib 对拍闸门锁死，技术指标是另一套语言与惯例（TDX 递推 SMA、Wilder 平滑、KDJ/PSY 的 A 股口径），混在一起会让对拍失效。
- 每个指标在 `backend/indicators/catalog.py` 里有声明式定义：分类、参数、输出、公式，页面据此自动生成参数表单。
- 计算走当前市场的前复权价：A 股读 `daily_bar`，其余市场读 `market_bars`；图表 = K 线 + 多个指标 + 成交量 + 缩放。
- **多指标图表（TradingView 式）**：同一张图可叠加多个 overlay，并添加多个独立副图；
  每个指标实例有自己的参数、颜色、显隐和 panel 位置。图表一次请求
  `POST /api/indicator/values/batch` 批量计算，再统一对齐、下采样；布局按
  `market:symbol` 存在 `localStorage`，刷新后恢复，`Reset layout` 回到默认
  MA(20) overlay + MACD 副图。指标库和预警的「Add to chart / Open chart」都会
  往当前布局追加实例。同一指标 key 可重复添加（例如 MA(5) 与 MA(20)）。
- 图表页内置 TradingView 式**回放**（图表/日期选起点、播放/单步/速度/快捷键）、**预警抽屉**（按当前指标和标的）和**全屏**；
- 图表没有左侧栏：标的/市场/周期在图表顶部工具栏，指标与策略在图表左上角以
  TradingView 式图例行管理（颜色、名称/参数、最新值、显隐、⋯ 菜单里的设置/上下移/删除）；
  副图按图例顺序排在价格与成交量之间，隐藏副图后高度自动回收。
  图表默认加载最近一段历史并叠加实时行情，没有手动日期区间；缺失的历史会随图表按需下载
  （日线一年、日内按周期），最后一根 K 线用实时报价合成（报价 × 最近复权因子，
  因子随批量指标接口返回）。

当前内置指标：MA、EMA、WMA、BOLL、MACD、RSI、KDJ、WR、CCI、ROC、PSY、MFI、BIAS、ATR、STD、OBV、Volume MA，另有
Supertrend、Squeeze Momentum 等 TradingView 移植实现。TradingView 社区/内置脚本库（288 条）通过图表内的
「TradingView library」浏览；可移植的脚本用 `tradingview_ports.py` 映射到原生实现后即可加到图上，其余仅作元数据参考（不保存 Pine 源码）。

用户也可以用 Python 写指标：`backend/runtime/` 提供沙箱执行、版本、校验、激活与运行告警；图表的
「Python indicator」按钮打开编辑器，保存并激活后会出现在指标目录与添加弹窗中。

### Experiment Ledger（实验台账）

`backend/ledger/` 把每次回测汇总成 `experiment_ledger` 一行（策略、周期、参数、成本、净值指标、OOS 标记、
人工 verdict/notes），`make ledger-collect` 增量收集、`make ledger-summary` 输出日报。人工字段不会被采集覆盖。

### Strategies（策略）

把「因子表达式」或「Python 代码」变成「持仓规则」，一份定义同时给回测与交易用。另有一类
**用户 Python 策略脚本**（`/api/strategy/scripts`，Strategies 页的「Python strategy」弹窗）：沙箱执行、
版本/激活/回滚、独立回测；账户可以绑定 `python:<key>`，由交易 runner 取最新权重。

**表达式策略**（`engine=expression`）：

- **表达式**就是因子引擎的语言（`$close`、`Mean(...)`、`Ref(...)`），跨截面排序由策略层完成，表达式只负责产生信号值。
- **选择**：`top_n` 或 `quantile`；**方向**：higher/lower is long；**权重**：equal / score / inverse_vol；**调仓**：daily / weekly / monthly。
- **约束**：单票上限（按 capped simplex 投影，超上限部分留现金）、单行业上限（按 `stock_basic.industry` 分组，超限部分在行业间再分配，容量不足则留现金）、最大持仓数、最小成交额（流动性过滤）、涨跌停不可买/卖。
- **基准**：表达式和代码策略都可显式填写 benchmark（如 `000300.SH`），回测的 Beta/Alpha/信息比率和基准曲线都用它；留空时使用股票池等权。
- **成本模型**：佣金（含最低值）、印花税（仅卖出）、滑点，全部按 bps。

**代码策略**（`engine=code`，参考 QuantDinger Strategy API V2）：

```python
def initialize(context):
    g.universe = ["600000.SH", "000001.SZ"]
    context.set_universe(g.universe)
    context.set_benchmark("000300.SH")
    context.subscribe(frequency="1d", fields=["close"])
    context.set_warmup(20)

def handle_data(context, data):
    bars = get_history(21, "1d", "close", "600000.SH")
    if len(bars) < 21:
        return
    score = float(bars["close"].iloc[-1]) / float(bars["close"].iloc[0]) - 1
    order_target_percent("600000.SH", 0.5 if score > 0 else 0.0, reason="momentum")
```

- **可用 API**：`g`、`context.params`、`set_universe / set_benchmark / subscribe / set_warmup / set_metadata`、`run_daily / run_weekly / run_monthly`、`get_history`、`get_indicator`、`get_factor`、`context.pool`、`get_position`（`amount/shares/avg_cost/market_value`）、`order_target_percent(symbol, pct, reason)`、`print`（写入任务日志）。
- **引用指标/因子/因子池**：在 `initialize` 里显式声明，运行时才能拿到数据：
  `context.use_indicator("macd", {"fast": 12, "slow": 26, "signal": 9})`、
  `context.use_factor("a158_RESI10")`、`context.use_pool("pool-xxxx", version=1)`。
  声明写入 manifest；未声明的调用只记日志并返回空 DataFrame，不会中断整段回测。
  `get_indicator(key, symbol=None, params=None)` 返回指标输出 DataFrame（内置走指标库，
  `custom:<key>` 用当前公式）；`get_factor(name, symbol=None)` 和
  `context.pool(pool_id, symbol=None)` 返回 Series 或 `date × symbol` 面板。
  因子/池由父进程预计算后以派生数组传入子进程，子进程仍无数据库/网络。
- **限制**：当前只支持 `1d`、long-only，目标权重 `[0,1]` 且总和 ≤ 1；universe 上限 500 只。
- **编译/校验**：`POST /api/strategy/validate` 返回 `{valid, manifest, errors, warnings}`（总是 200）；manifest 记录 universe、benchmark、fields、warmup、schedules、codeHash。
- **执行隔离**：用户代码在独立子进程中运行（无数据库/网络句柄、rlimit、硬超时，父进程超时即 kill）。这是**进程隔离，不是 OS 沙箱**，只应对可信操作者开放，写操作需要 `register` scope。
- **回测**：代码在 `simulate` 的目标权重钩子里运行，`get_position` 看到真实持仓；成交仍由引擎的 T+1/整手/涨跌停/成本规则处理。
- **纸面交易**：单步决策时把账户真实现金与持仓传进去；`g` 不跨步骤保留，策略需无状态或从 `get_history` 重建。
- 表 `strategies`（`engine/code/code_hash/manifest/params`）；API `GET /api/strategy/schema|/`、`POST /`、`PUT|DELETE /{id}`、`POST /validate`、`POST /{id}/preview`（返回最近一次目标持仓）。

### Backtest（回测）

按日频回放策略：信号在调仓日收盘读取，委托在下一交易日开盘成交。

- **A 股约束**：整手 100、T+1（当日买入不卖）、±10% 涨跌停（涨停不买、跌停不卖）、停牌不可交易、现金不足按可用资金缩量。
- **成本**：佣金/印花税/滑点按策略的成本模型逐笔计入；未成交（涨停、停牌、无价）也会落一条 `skipped` 记录，便于解释。
- **指标**：总收益、CAGR、波动、Sharpe、Sortino、最大回撤/最长回撤天数/恢复天数、Calmar、胜率、上涨日占比、换手（年化）、平均持仓数、基准对比（超额、Beta、Alpha、信息比率）。
- **存储**：`backtest_runs`（指标 + 策略快照）、`backtest_equity`（逐日净值/现金/持仓数/回撤/基准/换手）、`backtest_trades`（逐笔，含 skipped 及原因）。
- **作业**：走共享的 `core/jobs.py`，`job_type='backtest'` 按 `JOB_CONCURRENCY_BACKTEST` 并发执行；`POST /api/backtest/cancel` 可指定 `job_id`，不传时取消该类型最新活跃任务。批量回测见 `/api/backtest/batch`。
- **价格口径**：回测用后复权价（收益口径正确，交易列表显示的是复权价）；模拟盘用原始价（见下）。

### Settings → Connections（券商/交易所账户）

参考 QuantDinger 的 Accounts 概念：在这里登记执行端要用的券商或交易所连接（`broker_accounts` 表），交易账户再引用其中一条。

- **密钥不落库**：连接只记录保存密钥的**环境变量名**（如 `BROKER_CITIC_KEY`），值留在进程环境或密钥管理器里。数据库和 git 里永远没有密文，换钥匙也不用改表。
- 字段：name、broker（paper / 中信 / 华泰 / 国信 / 东方财富 / CTP）、market、mode（paper / live）、credential_env、endpoint、status、note。
- **Check** 只做配置完备性检查：paper 直接 ready；live 检查环境变量是否存在，并明确报告「没有安装对应的实盘适配器」——配置过的连接不能假装能用。
- 交易账户可选绑定一条连接（创建时下拉选择），页面详情里显示；真正下单仍只有 paper。
- 权限：读取 `read`，增删改与检查 `trade`。

### Trading（交易）— 目前只有模拟盘

策略 → 委托 → 账户状态，只在系统内部成交，不连券商。

- **运行台**（Trading 默认页）：`GET /api/trading/fleet?mode=paper|live` 返回账户/实例/计划/委托计数、异常队列和实例快照；账户只是筛选维度，不承担默认入口。页面顶部的 Paper / Live 切换会过滤账户、实例、委托和计划；Live 当前锁定为「未安装 broker 适配器」，不能创建实盘账户。
- **实例舰队**：`GET /api/strategy/instances` 支持 `source_id/status/account_id/q/limit/offset`，Trading → Instances 可批量启停和立即计划。
- **账户**：`trade_accounts`（初始资金、现金、模式、绑定策略、单笔上限、持仓上限）；Accounts 页降为账户管理。
- **一步调仓**（`POST /api/trading/accounts/{id}/run`）：按最新交易日收盘价，把当前持仓调到策略目标权重；委托量取整手，卖出先于买入。
- **护栏**：只允许 `paper` 模式、账户必须 `active`、单笔金额受 `max_order_value` 限制、持仓数受 `max_positions` 限制，每个决策（成交/跳过/原因）都写 `trade_audit`。
- **价格口径**：成交价用 `raw_close`（不复权），因为那才是券商报价；复权价只用于研究。缺 `raw_close` 时回退到 `close`。
- **资金**：`POST /api/trading/accounts/{id}/cash` 支持入金/出金，写入 `trade_cash_flows`；收益率以“初始资金 + 净入金”为分母。
- **盈亏**：账户快照返回已实现盈亏（按成交回放）、浮动盈亏、总盈亏和净入金调整后收益率。
- **对账单**：`GET /api/trading/accounts/{id}/statement.csv` 导出成交与资金流水。
- **权限**：读用 `read`，建账户/下单/改状态/资金调整用 `trade`。
- 券商连接在 **Settings → Connections**（`/settings/connections`），不再放在交易台；实盘适配器要单独写，不走配置开关。
- 接真实券商前，必须先跑一段模拟盘并核对 `trade_audit`。

## 工程化能力（借鉴 QuantDinger）

| 能力 | 位置 | 说明 |
|---|---|---|
| 策略源码版本 | `strategy_source_versions` | 每次创建/更新追加一版；恢复会重新编译并记一版新的。 |
| 策略模板 | `strategies/templates.py` | 动量、反转、双均线、突破、RSI。 |
| 作者契约 | `GET /api/strategy/contract` | 函数签名、上下文对象、限制与示例，编辑器/Agent 共用。 |
| 运行日志 / 通知 | `strategy_logs`、`strategy_notifications` | 回测与纸面步骤写入；失败、成交、计划事件通知。 |
| 权益快照 | `strategy_equity_snapshots` | 每次纸面步骤一行；`GET /api/trading/accounts/{id}/equity`。 |
| 调仓计划 | `rebalance_plans` | `planned → approved → executed`；`notify_only` 只审计，`paper` 调 runner。 |
| 持仓预留 | `position_reservations` | 预留给手工持仓的股数，纸面卖出不会动它。 |
| 指标信号预警 | `indicator_alerts` / `indicator_alert_events` | `above`/`below` 阈值穿越、指纹去重、手动/批量检查。 |
| 自选列表 | `watchlist` | 跨市场标的收藏。 |
| 幂等键 | `idempotency_keys` | `Idempotency-Key` 头用于回测、纸面步骤和 Agent 写操作。 |
| 事件 outbox | `event_log` | PostgreSQL 版事件流，记录策略/计划/交易事件。 |
| Agent Gateway | `/api/agent/v1` | 契约、编译、保存源码、提交回测、读作业。 |
| MCP server | `mcp_server/server.py` | 7 个 stdio 工具，复用同一套 scope 与幂等键。 |
| 外部 worker | `WORKER_MODE=external` + `scripts/run_worker.py` | API 只入队，worker 按 `--types` 领取任意类型任务；同机多开进程扩容。 |
| 任务中心 | `/tasks`、`/api/jobs` | 跨模块查看 queued/running/completed/failed、进度、日志、取消/重试、批次聚合。 |
| 批量回测 | `POST /api/backtest/batch`、`job_batches` | `{字段: [取值]}` 笛卡尔积，每个组合一个子任务，结果按 `batch_id` 聚合。 |

## 建设顺序与现状

1. **Indicators** — 已完成（17 个指标的库与图表）。
2. **Strategies** — 已完成（注册表 + 跨截面选股 + 权重 + 约束）。
3. **Backtest** — 已完成（日频回放、A 股约束、成本模型、指标与交易明细落库）。
4. **Trading** — 已完成模拟盘；真实券商适配器未做，是下一步的前置。

尚未覆盖（按优先级）：

- 因子归因与风格暴露（行业权重上限已支持，但还没有 Barra 类风险模型和 Brinson 归因）
- 交易模块的定时调仓（现在是一次手动 `Run` 或显式计划执行；接调度器后可每日自动跑）
- 真实券商适配器（必须先有模拟盘运行记录与人工复核流程）
- PIT 基本面快照（目录已有 income/balancesheet 等数据集，等待 provider 接通）

每一步都遵守既有约束：行情只读、数据写入只走 `datafeed/store.py`、作业复用 `core/jobs.py`、UI 全英文。

## QuantDinger 领域模型对齐

- **策略两层**：`strategies`（source，含 `strategy_source_versions`）→ `strategy_instances`（部署：market/universe/interval/account/mode/status/source_version）。回测与纸面都解析 instance 并锁定 source 版本；`backtest_runs` 记录 `instance_id/source_id/source_version`。
- **订单生命周期**：`trade_order_intents` → `trade_orders`（pending/partial/filled/cancelled）→ `trade_fills`。纸面 step 逐笔写 intent/order/fill；支持取消与部分成交，`trade_audit` 保留决策原因。
- **挂单撮合**：`trading/matcher.py` 在订单交易日之后的**下一根 bar** 按开盘价撮合，支持限价、成交量参与率上限、预留股数、过期撤单；`scripts/run_trader.py` 每轮先撮合再执行到期实例，也可手动 `POST /api/trading/accounts/{id}/match`。
- **定时运行**：`trading/runtime.py` 的 `tick()` 先撮合，再为每个到期的 running 实例生成并执行计划；`AUTO_PLAN_MODE` 默认 `paper_pending`。实例的 `config.schedule_time`（默认 18:30）决定 `next_run_at`，周末自动顺延；`POST /api/trading/tick` 和 `POST /api/trading/instances/{id}/plan` 可手动触发。
- **计划模式**：`notify_only` / `paper`（请求内成交）/ `paper_pending`（提交挂单，由撮合器成交）。
- **持仓分层**：`trade_positions`（账户视角）与 `strategy_positions`（实例视角）同时更新；权益快照带 `instance_id`。
- **计划逐单**：`rebalance_plan_orders` 一单一行，执行时更新 filled/skipped/notified、订单号、实际数量/价格/错误。
- **组合计划**：`portfolio_plans` + `portfolio_plan_legs`，一个 header 下每个账户一个 leg；审批/执行按 leg 记录状态，跨账户不是原子事务。
- **执行适配器**：`adapters.py` 定义 `BrokerAdapter`；当前只实现 paper，live/第三方 broker 会显式报错，不会静默回退纸面。
- **指标版本**：`custom_indicator_versions`；更新公式追加版本；`indicator_alerts.indicator_version` 绑定创建时版本，调度器按 `next_check_at` 检查并写站内通知。
- **进程角色**：API 只处理请求；`scripts/run_worker.py` 跑 evaluator（回测）；`scripts/run_trader.py` 跑纸面实例循环。evaluator 不创建订单。

## 并发任务模型

- **队列**：`compute_jobs` 是唯一的持久队列。旧的「每个 slot 只能有一个活跃任务」索引已删除；并发度由 `JOB_CONCURRENCY_*` 按任务类型控制，worker 用 `FOR UPDATE SKIP LOCKED` 领取。
- **任务字段**：`priority`、`attempts/max_attempts`、`available_at`、`dedupe_key`、`parent_id`、`project`、`result`。失败任务按 `max_attempts` 退避重排；排队任务只在 `JOB_QUEUE_TTL_HOURS`（默认 24h）后过期。
- **执行角色**：生产环境 API 只入队（`WORKER_MODE=external`）；`scripts/run_worker.py --types …` 起执行进程，一个进程同一时间跑一个任务，靠多开进程扩展 CPU 型回测。开发环境 `WORKER_MODE=inline` 保留单线程兜底。
- **调度器**：数据同步、指标预警、保留、健康监控使用 `core/leader.py` 的会话级 advisory lock，只有 leader 进程运行；指标预警还会用租约领取到期行，手动检查与调度器不会重复触发。
- **交易**：`scripts/run_trader.py` 只负责每 5 秒入队一个去重的 `trading_tick`；worker 先撮合再为到期实例生成计划。`instances.claim_due` 用 10 分钟租约领取，两个 trader 不会重复计划同一实例。手工 `/run`、`/match`、`/tick`、`/plans/{id}/execute` 默认返回 `202 {job_id}`，`?sync=true` 保留同步行为。
- **策略预览**：代码策略的 `POST /{id}/preview` 返回 `202 {job_id}`，结果写入 job 的 `result`；表达式预览保持同步并带 60 秒缓存。
- **指标**：`/values` 结果缓存 30 秒并支持 `points` 下采样；`POST /alerts/run` 入队 `indicator_alerts`，按 `(market,symbol)` 分组只加载一次行情。
- **交易锁**：`runner.step`、`matcher.match_account` 把信号计算、K 线和实时行情移到账户行锁之外；锁内只做「重读现金/持仓 + 写入」，`trade_accounts.version` 用于识别并发修改。撮合和订单列表用批量 `next_bars_after` 消除 N+1。
