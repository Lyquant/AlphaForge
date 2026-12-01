# 模块地图（Module Map）

AlphaForge 的左侧一级菜单按 **QuantDinger 的功能划分** 来组织：行情数据 → 指标 → 策略 → 回测 → 实盘交易，加上 AlphaForge 自己的因子研究层与设置。

```
┌──────────────────────────────────────────────────────────────┐
│  Charts         图表工作台：多图表标签（每标签一个标的）+ 回放/预警│
│  Factors        因子研究：表达式注册、IC、漂移、因子池        │
│  Strategies     信号生成器：因子+指标 → 持仓规则               │
│  Trading        交易：账户、持仓、委托、计划、风控与审计       │
│  ⚙ Settings     底部齿轮；Data 与 Jobs（任务队列）都在这里    │
└──────────────────────────────────────────────────────────────┘
```

| 模块 | 页面 | 状态 | 后端 | API 前缀 |
|---|---|---|---|---|
| Charts | 图表标签栏（每个标签一个市场/标的/周期，`+` 新建、`×` 关闭）；指标研究工作台：多指标、指标组合、回放、预警；**每个图表标签自带研究助手**（中列抽屉，读 K 线/指标/报价） | 已实现 | `backend/markets/`、`backend/indicators/`、`backend/agent/` | `/api/markets`、`/api/indicator`、`/api/chart` |
| Factors | Library（列表显示健康徽标）、Screener、Mining runs、Factor pools；因子详情含概览/IC 分析/健康 | 已实现 | `backend/factors/` | `/api/factor` |
| Strategies | **策略会话**（一条会话 = 一个策略工作台，`?id=`，列在左侧栏会话区；`+` 打开浏览会话、`×` 关闭）；**中列抽屉 = 当前会话的内置研究助手聊天**（`/{id}/assistant`），可伸缩；画布是 Overview / Backtests / Source & versions / Deployments / Activity；浏览会话里含搜索、来源筛选、Python 策略、All backtests、Portfolios | 已实现 | `backend/strategies/`、`backend/backtest/`、`backend/agent/` | `/api/strategy`、`/api/backtest` |
| Trading | Operations、Instances、Orders、Plans、Activity、Accounts | 已实现（模拟盘） | `backend/trading/` | `/api/trading` |
| Settings | **General（界面语言 English / 中文）**、Factor defaults、Data（含 Data quality）、**Assistant（Agent 定义 / 模型服务 / 技能 / 知识库 / 调度 / 用量 / 通用）**、Connections、Jobs（All tasks / Job batches）、System & Health；入口是左侧栏底部齿轮 | 已实现 | `backend/system/`、`backend/datafeed/`、`backend/core/`、`backend/agent/` | `/api/system`、`/api/data`、`/api/jobs`、`/api/agent` |

**工作区状态在服务端**：打开的策略/图表会话是一条项目级记录（`workspace_state`，`rev` 乐观写），
`GET|PUT /api/system/workspace`，`composables/useWorkspaceSync.ts` 负责读写，localStorage 只当启动缓存；
web 与桌面壳共享同一份会话列表，写输的一方按 `rev` 重读而不是覆盖。`/api/system/info` 附带
`api_version`（schema 版本，当前 33）与 `min_client_version`，供客户端做版本门禁。

外壳是标准三列：248px 左侧栏（模块菜单 + **会话列表**）+ **中间抽屉** + 内容区。侧边栏顶部是
模块菜单（图标 + 文字，Settings 常驻底部），菜单下面是**会话管理**：每个打开的策略工作台和每个
图表都是一条会话，按 Strategies / Charts 分组列出（标题 + 内页或 market · interval、Agent 圆点、
关闭按钮、每组一个 `+`）。会话行只是 `stores/strategyTabs.ts` 与 `stores/charts.ts` 的视图，
URL（`?id=` / `?chart=`）仍是唯一事实来源，切换/关闭都过 `canLeaveTab()`。≤900px 侧边栏收成
60px 图标栏、会话列表隐藏，改由页头的会话下拉框 + `+` 承担。
侧边栏可以**整体收起**：右上角按钮组里除了「隐藏内容区」的面板图标，还有一个同款但左边栏实心的
图标，点击后整条侧栏（模块菜单 + 会话列表）消失，画布占满窗口，再点一次恢复；状态记在
`stores/layout.ts` 的 `af.layout`，刷新后保留。

抽屉里是当前模块的**实体列表**
（因子列表 / 策略列表 / 账户与实例 / 因子池）：页面保留数据与渲染，`WorkbenchLayout.vue` 用
Teleport 把列表送进抽屉的 `#af-drawer-body`，所以中间列就是列表本身，而不是页面菜单。Settings
没有实体列表，抽屉回退为页面菜单（`navigation.ts` 的 `sections` 缩进列出，用 `?view=` 选择）。
抽屉 `components/PageMenuDrawer.vue` 贯穿窗口全高、可拖宽（最多占侧边栏之外主体宽度的 2/3，
至少给画布留 240px）、可完全收起，开合与按模式记忆的宽度在**所有模块间共享**
（`stores/drawer.ts`，写入 `localStorage`）；≤900px 变覆盖浮层并默认关闭。内容区顶部**只有一个
页头**：页面型模块由 `components/ModuleBar.vue` 给出页面标签（因子库/筛选器/挖掘批次/因子池、
运行台/实例/账户）；会话型模块（策略、图表）不要壳层栏，由**工件自己提供页头** —— 策略给出名称、
内页切换、一个主操作和 `⋯` 菜单，图表给出标的/周期/实时价/回放/指标等工具条。页头还承载抽屉
开合按钮，≤900px 时承载会话下拉框（`SessionSwitcher.vue`）；会话名只出现一次（侧栏会话行与
助手头部已标注）。Settings 没有工件头，仍由模块栏显示当前页标题，菜单在抽屉里。

- **Charts** → 图表标签（`?chart=` + market/symbol/interval，标签栏右侧 `+` 新建、标签内 `×` 关闭；同一浏览器恢复上次标签）；每个图表标签在中列抽屉里自带研究助手
- **Factors** → Factor library / Screener / Mining runs / Factor pools；factor 详情 `?factor=`，画布内展示 IC 分析 / 概览 / 健康；健康状态直接显示在因子列表行上
- **Strategies** → 页头是**策略工件头**（策略名 + Overview / Backtests / Source & versions / Deployments / Activity + 运行回测 + `⋯` 菜单），`+` 在会话分组里打开浏览会话（`?id=browse`，含搜索/来源/Python 策略/全部回测/组合），`×` 关闭；中间抽屉是**当前策略的助手聊天**（仍可拖宽、可收起）；回测与参数扫描在策略详情的 Backtests 页签（Runs | Sweeps）；**概览是 run 对比画布**（一个 run 对最多 3 条基线（颜色区分、对齐共同区间并归一），默认取上一版本最佳 run；实线/虚线净值与回撤 + 指标差值 + **回测明细表**：版本 / 名称 / 区间 / 收益 / 夏普 / 最大回撤 / 卡玛 / 交易 / 胜率 / 状态，列可排序、可按版本筛选；点行选中，Shift+点击加入或移出对比，表内标出选中行与基线序号），在 Backtests 或明细表里点一个 run 即在本画布选中并切到概览，不再跳去总账；**参数研究属于版本内部**：批次按 `source_version` 归属（`job_batches` 从 runs 推导），所以只列**当前版本**的扫描：批次选择（网格与完成数，异常空批次隐藏）、指标选择、每参数一条敏感度曲线（最佳/均值）、双参数热力图（点格子选中 run）；**对比前 3** 把最佳 run 设为选中、次优两条设为基线；选批次时回测明细收窄到该批次并追加参数列，切走版本即清除批次范围；`参数扫描` 只在最新版本出现（批次固定跑最新源码）；**版本对比**：版本表列出每个版本的说明、回测数、最佳 run 的收益/夏普/最大回撤/卡玛（按所选指标取最佳，默认夏普）以及该指标相对上一版本的 Δ；点版本选中其最佳 run（冷启动默认最新版本的最佳 run），Shift+点击加入对比（最多 3 个版本，颜色区分、对齐共同区间并归一）；净值/回撤图与指标差值随选中变化；**回测明细表**默认列出当前版本的 run（可排序），`全部版本` 可放开到全量，选定参数扫描时收窄到该批次并追加参数列，点行选中、Shift+点击加入对比。概览不再展示单次 run 的行情/持仓/成交面板——对比版本与参数才是重点（成交明细在回测详情页）。**源码与版本合一**（版本选择器 → 该版本代码 + 相对上一版本的 spec/code hash diff + 恢复）；**部署状态优先**（运行中/总数 + 实例行，新建表单收在按钮后）；**动态折叠在概览底部**，不再是同级页签；跨策略总账 `/strategies/results`（含 `?view=batches`）仍可深链访问，但不出现在页头；内页由 `?tab=` 决定；Deployments 只读，实例启停/账户/计划在 Trading → Instances 管理
- **Trading** → Operations / Instances / Accounts；实例 = 策略版本 + 市场/股票池 + 账户 + 模式，实例详情顶部有该实例的净值曲线 + 每日盈亏柱状图（同一张 PerformanceChart，共享日期轴），并显示盈亏/总收益/最大回撤；下面为概览/计划/委托/持仓/动态，计划在实例内可直接批准/执行；账户的 Equity 页签同样使用这张图；计划、委托、动态不再占页头标签，跨实例台账保留为隐藏深链（从 Operations 的「查看全部」进入）；Operations 是默认仪表盘，账户 `?account=`，实例 `?instance=`
- **Settings** → General / Factor defaults / Data / Connections / Jobs / System & Health（从左侧栏底部齿轮进入；默认落在 **General**，界面语言 English / 中文 在这里切换，立即生效、存在浏览器本地；通知与面板开关仍在右上角）；Jobs 页内 tab 为 All tasks / Job batches，job 详情 `?job=`；Data 页内 tab 为 Overview / Datasets / Realtime / History / Sync runs / Data quality / Instrument coverage

前端大页开始按“页面壳 + 子组件”拆分：
- Strategies → 页面壳 `views/Strategies.vue`（抽屉 + 标签） + `views/strategies/StrategyWorkbench.vue`（单策略画布） + `components/strategies/StrategyBrowser|FormPanel|Overview|SourceTab|InstancesTab|VersionsTab|LogsTab|BacktestsTab|AssistantPanel`；标签状态在 `stores/strategyTabs.ts`
- Trading → `components/trading/TradingPlansPage|TradingLedgerPage|TradingAccountDetail`
- Backtest → `components/backtest/BacktestBatches|BacktestMetricsGrid|BacktestRiskPanels|BacktestMonthlyReturns|BacktestTradesTable`
- Factors → `components/factors/FactorOverview|FactorAnalysis|FactorHealthPanel|FactorCreateModal|FactorEditModal`
- Charts → `views/Markets.vue`（图表标签解析与 URL 同步）+ `views/markets/MarketChart.vue` + `components/indicators/IndicatorsLibrary|IndicatorsAlertsPanel|IndicatorsCreateModal|IndicatorsLibraryDialog|IndicatorSettingsDialog`；标签状态在 `stores/charts.ts`
图表主体由 `MarketChart.vue` 持有 ECharts 生命周期；指标库从图表内弹窗打开，信号预警在图表内的抽屉中打开，没有独立菜单项。

实体型模块的**实体列表就是外壳抽屉**：`WorkbenchLayout.vue` 把 `#browser` 插槽 Teleport 到
`#af-drawer-body`，页面继续拥有数据、搜索与分页，内容区只剩画布；`#toolbar` 行（可选）承载
Trading 的模拟盘/实盘、账户选择、新建账户，`#canvas` 是详情/图表。页头标签负责切换页面；
Screener / Mining / Portfolios 等没有列表的页面，抽屉自动隐藏、内容占满。≤900px 抽屉为覆盖浮层
并默认关闭。进入模块时按 URL → `af.last.<scope>` → 列表第一行恢复选中实体，避免空白画布。
因子是“因子列表 + IC 分析/概览/健康/动态画布”，因子池是“因子池列表 + 合成 IC/成员/版本画布”，策略是
“策略列表 + 净值优先的概览/回测/源码/部署/动态画布”，交易是“账户+实例列表 + Operations 仪表盘（组合权益/现金/市值、账户分配条、舰队异常）/账户/实例画布”。

画布默认**图优先**：Factors 默认 IC 分析（IC 时序、衰减、多空累计），Strategies 默认最新回测的
净值 + 回撤曲线，Trading 账户有净值历史时默认 Equity 页签，Charts 就是图表本身；
Screener 在排名表上方加信号分布条；Settings（含 Jobs）是系统区域，不强加图。
实体选择、搜索和分页都在页面主区完成（`TablePager` + 服务端 `q/limit/offset`；因子库的 IC 列也由服务端排序，因此翻页后排序仍然全局一致），
`?view=` 选择页面（页头标签；Settings 为抽屉菜单项），`?id/run/job/order/plan/batch/dataset/alert/factor/version/symbol` 选择实体，
`?tab=` 只用于详情页内部。旧的实体列表侧边栏（`stores/sidebar.ts`）已删除；实体列表以可折叠抽屉的形式回到外壳中间列。

## 前端信息架构（Phase 1 进度）

一级模块为 **Charts / Factors / Strategies / Trading / Settings**。

已落地（Phase 0 + Phase 1）：

- 页面减法：去掉重复的模块名 eyebrow；表格在 <1100px 按列优先级隐藏而不是裁切；首页分区加载（单区块失败/超时不再卡死整页）；术语统一为预警 / 回测记录 / 批次 / 券商连接 / 交易账户。
- Backtest 不再是独立一级模块：回测结果与参数扫描在 Strategies 下（`/strategies/results`、`/strategies/results?view=batches`），旧 `/backtest` 重定向并保留查询参数。
- 券商连接回到 Settings → Connections（`/settings/connections`）；旧 `/trading/brokers`、`/accounts` 重定向。
- 导航移除动作型/重复入口：「New strategy」「Compute jobs」「Job batches」；任务统一在 Settings → Jobs，业务页面深链过去（`/settings/jobs?job=`）。
- 实体之间不再有死链：首页、因子健康、策略回测记录、数据同步/任务行都可跳到对应详情。
- Data 不再是一级模块：它整块属于**数据管理**（数据集目录、行情源/历史源、同步作业），归入 Settings 的「数据管理」分组（`/settings/data`）；旧 `/data` 重定向并保留查询参数。查询侧的标的与图表留在 Charts（覆盖已在 Settings → Data）。

已落地（Phase 2）：

- Factors 独立为一级模块（`/factors`、`/factors?view=pools`、`/factors/health`）。
- 旧 `/research/factors`、`/research/health`、`/research/indicators` 永久重定向到新路径，查询参数保留；`/factors`、`/health`、`/indicators` 也兼容。
- Home 不再是模块：`/` 与 `/home` 重定向到 `/markets`，`/home?view=portfolio` 到 `/trading`；原首页的交易总览并入 Trading → Operations 的 Portfolio 卡片。
- 一级栏顶部为 **4 个**模块：Charts / Factors / Strategies / Trading；Settings 收为底部齿轮。

已落地（Phase 3）：

- **指标并回图表**：指标挂在行情图表上，参考 TradingView，不再作为独立页面。
  `/markets` 默认打开指标研究工作台（多指标、指标组合、多周期、回放、实时行情）；
  指标库/自定义指标通过图表内「Indicators」弹窗进入，信号预警通过图表内的 Alerts 抽屉进入；策略与回测不在行情里，只在 Strategies 模块。
  `/indicators` 及 `/research/indicators` 重定向到 `/markets`（`?view=alerts|library|custom` 映射为 `panel=alerts|indicators`）。
- 图表标签：每个标签是一个市场/标的/周期组合，`+` 新建、`×` 关闭；`?symbol=` 深链会打开或复用对应标签。Screener 归入 Factors，Instrument coverage 归入 Settings → Data。自选页已移除。

已落地（Phase 4）：

- **单层导航**：去掉 200px 二级功能侧栏，模块页面改为 44px 模块页签栏（`ModuleBar.vue`），
  一级栏顶部为 4 个模块，Settings 在底部齿轮。`?view=` 选择模块页签；Strategies 的详情页签不再改变模块页签。
- **内容优先的工作台**：Factors / Strategies / Trading / Charts 进入后自动恢复 URL → 上次实体 →
  第一行，画布不再默认是「Select …」空白卡。
- **两栏结构与图优先**：实体列表升级为全高、平铺、可折叠的列表栏；Factors 默认 IC 分析图，
  Strategies 默认最新回测净值 + 回撤，Trading 账户有净值历史时默认 Equity；Screener 增加信号分布条。
- **回测归入策略**：模块页签收敛为 Strategies | Portfolios；单次回测和参数扫描进入策略的
  Backtests 页签（`Runs | Sweeps`、`Parameter sweep`、`All runs`）；跨策略总账保留为隐藏路由/深链。
- **因子健康收进因子**：去掉独立的 Factor health 页签/页面；健康状态以徽标显示在因子列表行，
  详细漂移/告警放在因子详情的 Health 页签；`/factors/health` 重定向到 `/factors?tab=health`。
- **移除右侧工具坞**：Factors / Strategies / Trading 的右栏内容与画布重复，统一去掉；Markets 的预警回到
  抽屉；工作台收敛为“列表 + 画布”两栏。
- **任务不再是一级模块**：全局队列移到 Settings → Jobs（All tasks / Job batches），旧 `/tasks` 重定向；
  运行中的回测任务进度显示在策略的 Backtests 页签（3 秒轮询、可取消），因子计算进度在因子画布，
  数据同步进度在 Data 页——任务进度回到发起它的地方。
- 各页面去掉重复的 h2/副标题，操作移到列表或画布工具条；Settings/Backtest/Data 等页面同步收敛。

已落地（Phase 5）：

- **行情更名为指标**：模块显示名改为 Indicators（`/markets` 路径不变，保证深链），一级图标改为折线图；后续模块改名 **Charts / 图表**（路由与图标不变）。
- **图表标签**：模块页签栏改为图表标签栏，每个标签保存 market/symbol/interval；`+` 新建一个图表（默认标的为该市场默认标的），
  标签上 `×` 关闭（只剩一个时隐藏关闭按钮）；标签与当前标签写入 `localStorage`，URL 用 `?chart=<id>` 标识，
  刷新/深链可恢复；`?symbol=` 深链会复用或新建对应标签。
- **移除自选**：Watchlist 页签与页面删除，`/markets?view=watchlist` 与 `/indicators?view=watchlist` 重定向到图表；后端 `/api/markets/watchlist` 保留。

已落地（Phase 6）：

- **页面菜单抽屉**：外壳恢复标准三列（rail + 抽屉 + 内容），抽屉按当前模块列出页面，
  全高、可拖宽、可完全收起，开合跨模块共享；顶部内容页头用汉堡开合。

已落地（Phase 7）：

- **抽屉改为实体列表**：因子 / 策略 / 交易（以及因子池）的中间列直接放各自的实体列表，
  由 `WorkbenchLayout` 通过 Teleport 送入抽屉；内容区不再有第二列列表。
- **页面标签回到页头**：实体模块用页头标签切换页面（因子库/筛选器/…、全部策略/组合、
  运行台/实例/账户）；Settings 仍用抽屉页面菜单 + `sections`。

已落地（Phase 8）：

- **左侧栏改为模块菜单 + 会话管理**：72px 图标栏扩为 248px 侧边栏，模块以「图标 + 名称」列出，
  Settings 行固定在底部；菜单下方是会话列表，打开的策略工作台与图表同一处管理
  （`components/SessionList.vue`、`composables/useSessions.ts`）。
- **标签条并入会话**：页头不再有实体标签条，`+`/`×` 移到会话分组；Agent 跟随时打开/高亮的是
  会话而不是标签。
- **内容页头单一化（agent 驱动）**：会话型页面去掉壳层模块栏，由工件自己给出唯一页头 ——
  策略 = 名称 + 内页切换 + 主操作 + `⋯`，图表 = 标的/周期/实时价/回放/指标工具条；抽屉开合按钮
  与 ≤900px 会话下拉框上移到这个页头（`MainLayout.vue` 的 `#af-artifact-head` + 页面 Teleport）。
  画布去边距（`.content-session`），工件贴着栏边铺满。
- **≤900px**：侧边栏收成图标栏，会话列表隐藏，页头用会话下拉框 + `+` 保留切换与新建能力。
- **抽屉语义收窄**：它只放实体列表或当前会话的研究助手，宽度上限改为侧边栏之外主体宽度的 2/3，
  开合按钮文案改为 Show/Hide panel（与左侧栏区分）。

待完成：

- 统一视觉系统（PageHeader / FilterBar / DataTable 等基础件）与窄屏下的浏览器抽屉化。
- 常驻 ContextBar（市场 / 股票池 / 周期，可重置）与每页单一主操作。
- 统一创建抽屉，并把剩余的作业入口全部收口到 Settings → Jobs。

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
- 现货贵金属：`XAUUSD`（黄金/美元）、`XAGUSD`（白银/美元）登记在 `forex` 下，使用 Eastmoney 金属板块
  `122.XAU` / `122.XAG`（启动时 `seed_forex_extras()` 自动登记）；期货连续合约仍是 `futures` 的 `GC00Y` / `SI00Y`。
- 离岸人民币：`USDCNH` 等 20 个 CNH 交叉盘同样登记在 `forex`，使用 Eastmoney 的 `m:133` 板块（`133.<SYMBOL>`）。
- 周期：图表和回测开放 `1m/5m/15m/30m/1H/1d`（cn_a、us、hk、forex、futures 走 Eastmoney 分钟线，
  存入 `market_bars`；A 股日线仍来自 `daily_bar`），crypto 另有 `4H/1w`。策略回测得用市场
  `available_intervals` 里有的周期；模拟盘自动交易仍按日线调度。
  分钟线按交易日复用日线复权因子，保证 1H 与 1d 同一价格口径。
- 交易规则集中在 `backend/markets/spec.py` 的 `MarketSpec`：手数、T+1、涨跌停、成本默认值、年化天数。策略/回测/交易只读它，不写死 A 股规则。
- 前端所有市场/股票池/周期下拉来自 `GET /api/markets/catalog`，新增市场不需要改页面。
- 非 A 股数据用 `scripts/sync_market_bars.py` 写入 AlphaForge 自己的库；A 股的 `daily_bar` 由应用只读消费。

## 各模块边界

### Factors（因子）

因子 = 一条表达式字符串。元数据、IC 汇总/时序、分析缓存都落 `alphaforge` 库；因子值不落库。研究层的产物是「信号」——供 Strategies 消费。

IC 汇总（`factor_ic_metrics`）、IC 时序（`factor_ic_timeseries`）、分析缓存（`factor_analysis_cache`）和健康监控（`factor_monitoring_log`）都以 `interval` 为键的一部分：同一个因子在 `1d` 与 `1H` 上的结果互不覆盖，读取时省略 `interval` 默认 `1d`（监控接口 `interval=""` 表示不限定）。分析默认使用因子声明的 `forward_period`，详情页可切换并回显。

因子定义带版本：`factor_versions` 保存每次创建/改表达式/重新注册/恢复的快照，`factor_registry.current_version` 指向当前版本；IC 行同时记录 `version` 与 `expression_hash`，详情页用 `ic_stale` 标出“这条 IC 来自旧定义”。详情页的 **Versions** 页签可查看并恢复历史定义（恢复本身追加为新版本）。分析报告输出真实的分位分组收益与单调性，并按 `periods_per_year(market, interval)` 年化；同时给出滚动 IC、分年度 IC 与分组换手。

分析支持 `neutralize=none|industry|size|both`：行业用 `stock_basic.industry`（仅 A 股），市值优先用 `daily_basic.total_mv`，否则用 `stock_basic` 股本 × 原始收盘价。中性化只是分析视图，不改写已存储的 IC。

**Factor comparison**（`/factors?view=compare`）：选择 2–20 个因子，查看存储 IC 指标、t/p/BH q、IC 叠加图与 IC 相关性热力图；下方列出整个股票池的显著性（BH 校正）。后端为 `GET /api/factor/correlation`、`POST /api/factor/compare`、`GET /api/factor/significance`。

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
- 权重优化：`POST /api/factor/pools/{id}/optimize` 依据池作用域内的已存储 IC 序列给出 `max_icir`（IC 协方差切点，权重非负）或 `risk_parity`（逆波动率）权重；`apply=true` 以 `weighting=manual` 写入并追加一个池版本。因子池详情页提供“Optimize weights”预览/应用。
- 变换：池可设置 `transform`（`none` / `orthogonalize_sequential` / `orthogonalize_symmetric`），在标准化之前对成员信号做截面正交化；随版本快照。Compare 页正交化结果可一键创建带该变换的池。
- 参数扫描：`engine=pool` 的策略可在回测 batch 的 grid 中用 `factor_pool_version` 扫描不同池版本（例如优化前后），与其它参数扫描走同一 runner。
- UI：Factors → **Factor mining** 展示矿工推送的 batch/source 运行；Factors → **Factor pools**；详情可看合成 IC、成员 IC、版本，并「Create strategy from this pool」。

后续：权重优化（风险平价/均值方差）、多池资金分配、池对比。

### Data（数据）

负责把数据**维护进来**：目录（TuShare 镜像）、provider（BaoStock / TuShare）、同步作业、自有调度器。产出两层数据：镜像层（原始表）与派生层（`daily_bar` 的 17 字段后复权价）。其余模块只读消费，不写。

### Indicators（指标）

前端位于 **Charts**（`/markets`），图表标签在内容页头，指标库与预警从图表内打开；后端仍是 `backend/indicators/` 独立包。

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
  悬浮在图表左上角的 TradingView 式透明图例（颜色、名称/参数、最新值；悬停显示显隐与 ⋯ 菜单里的设置/上下移/删除）；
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

页面是**一个策略一个标签**：一个标签就是一个策略的工作台（`?id=<strategy_id>`），不是新建表单；新建策略是
`id=new` 的草稿标签。三列结构不变，但中列不再是策略列表，而是**这个标签自己的助手**（抽屉，可拖宽/收起）；
选择策略走图表模块那套——标签栏 `+` 打开选择器弹窗（`?pick=1`）。

**助手属于标签，不属于模块**：助手面板由标签组件自己挂载（`components/TabAssistantPanel.vue` 把内容
teleport 进抽屉并登记标题），所以「一个标签 = 一个项目，项目里自带助手」对任何标签式模块都成立——图表
标签同样有一个，只是工具集不同（读 K 线/指标/报价，只读）。后端用 `scope` 区分线程：
`strategy:<id>` / `chart:<market>:<symbol>`，工具 schema 里没有 scope 参数，由服务端注入。

**助手是一个标准 agent**（三个可配置面）：

- **模型**（Settings → Assistant）：可以配置**多个模型档案**（`agent_models`），各自 provider / model /
  base URL / 「存放密钥的环境变量名」，其中一个设为默认；聊天窗头部每个会话都能选。密钥永不落库，
  与 Connections 同一条规则；一条档案都没有时回退到 `AGENT_LLM_*` 环境变量。
  提供方来自 `settings.PROVIDER_CATALOG`（DeepSeek / OpenAI / Anthropic / OpenRouter / Moonshot /
  Qwen / 智谱 / **OpenCode Go** / Ollama / 自定义 OpenAI 兼容），每个带 wire `protocol` 与
  `requires_key`（本地网关 Ollama / OpenCode Go 不需要密钥，端点可用 `OPENCODE_GO_BASE_URL` 覆盖）；切换提供方会自动带出默认
  base URL、密钥变量名和默认模型，**「获取模型」一键拉取该提供方的 `/models` 列表**直接选，不用手打。
  删掉某个档案后引用它的地方自动回落到默认档案。
- **会话**（`agent_threads`）：一个项目可以开**多个会话**，抽屉里以标签呈现，每个会话独立跑自己的回合——
  两个任务可以并行；标题取第一条消息，可删可切。
- **Agent 定义**：每个模块一份（`agent_definitions`，一个模块只允许一份启用），含系统提示词、模型覆盖、
  步数/温度、以及**工具清单**（`backend/agent/catalog.py` 是唯一清单，Settings 里勾选）。回合开始时按
  「模块 → 启用的定义 → 工具 ∩ 该模块允许的工具」绑定；提示词只管人设，项目事实每轮由服务端拼装。
- **灵魂 + 技能**：定义里有 `soul`（身份与价值观，每轮前置）和 `skills`（`agent_skills` 技能库）。
  技能采用渐进披露：提示词里只放「名称 + 一行说明 + 怎么加载」，正文由 `use_skill` 按需取回；内置
  「回测复盘 / 参数扫描设计 / 图表结构」三个，可在 Settings 里增删改。
- **三层记忆**（`agent_memories`，按 layer × scope × 调用方 project 隔离）：
  `session`（本次会话，`thread:<id>`）、`project`（本策略/本标的）、`module`（整个模块的研究共识）。
  助手用 `remember(layer=…) / recall / forget` 读写，面板「项目记忆」里可以按层查看、增删、置顶；
  每轮按 **模块 → 项目 → 会话** 的顺序注入（置顶优先，条数可配）。
- **联网**：`web_search`（Tavily / Brave / SearXNG，未配置时用 DuckDuckGo 无密钥兜底）与
  `fetch_url`（只允许公网 http/https、禁跳转、限大小），用于查研究资料。
- **写代码的规范与校验**：策略 agent 有 `read_contract`（API 契约）、`list_templates`（可运行模板）、
  `check_code`（编译 + 规范体检，不保存）三个工具，外加内置技能「策略代码规范」。`check_code` 在
  编译之外按房规检查：没 `set_warmup` 就取历史、没设股票池就下单、权重越界、在 `initialize` 之外写
  `g`、裸 `except`、超 100 列等；`save_source` 落地前仍会再编译一次并拒绝错误代码。

**内置研究助手**（`backend/agent/assistant.py`，`/{id}/assistant`）：右侧面板，一次提问 = 一个
`agent_turn` 任务，LLM 通过工具循环读写**当前这一个策略**——工具 schema 里没有 `strategy_id`，作用域由
服务端注入，所以它读不到别的策略。可读源码/版本/回测/市场数据，可存新版本（自动追加，可回滚）、跑回测
与参数扫描；写入一律 `origin='agent'`、`actor='assistant:<project>'`。步骤落 `agent_steps`，触发器推送
`assistant` 主题，面板按 `thread_id` 增量拉取。模型由 `AGENT_LLM_PROVIDER/MODEL/API_KEY/BASE_URL`
配置（默认 DeepSeek / OpenAI 兼容），未配 key 时面板只提示、不影响其它功能。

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
- **限制**：代码策略 long-only（除非实例开启 `allow_short`），目标权重 `[0,1]` 且总和 ≤ 1；
  universe 上限 500 只；`get_history("1d")` 表示"跟随策略自身周期"。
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
- 字段：name、broker/adapter_key（注册表 key）、market、environment（paper / demo / live）、credential_env、endpoint、status、note。只有注册表里 `available` / `data_only` 的接入商可以创建连接；`planned` 的只展示、不可连接。
- **配置即行情源**：真实券商连接若声明了 `quotes`/`bars` 能力且 `use_for_data=true`，该市场的实时行情与历史 K 线优先走券商 API；否则优先显式 `quote_feeds` / `history_feeds`，最后回退到启动时自动创建的共享 `Eastmoney (default)` 连接（公开接口即可用，可选填 `EASTMONEY_API_KEY`，仅行情，可删除；删除状态会被记住，可在 Accounts 页点“恢复默认行情源”重建）。账户优先用自己的券商，其次显式行情源，最后市场默认。A 股日线仍由 Data 模块维护，只有真实（非默认）券商的 bars 能力才会覆盖。
- **Check** 调用接入商适配器的 `probe()`：paper 直接 ready；Exness 验证签名与 access point，但明确报告只支持行情、没有交易适配器。结果分为 `data_ok` / `trading_ok` / `verified`。
- 交易账户只存连接 id；模拟/实盘 mode 由连接的 environment 派生（paper/demo → paper，live → live）。demo/live 账户可以配置，但在适配器安装并验证前 `executable=false`、本地现金为 0。
- 权限：读取 `read`，增删改与检查 `trade`。

### Trading（交易）— 目前只有模拟盘

策略 → 委托 → 账户状态，只在系统内部成交，不连券商。

- **运行台**（Trading 默认页）：`GET /api/trading/fleet?mode=paper|live` 返回账户/实例/计划/委托计数、异常队列和实例快照；账户只是筛选维度，不承担默认入口。页面顶部的 Paper / Live 切换会过滤账户、实例、委托和计划；Live 账户可以配置但不可执行，直到注册表里的接入商有交易适配器并通过 probe。
- **实例舰队**：`GET /api/strategy/instances` 支持 `source_id/status/account_id/q/limit/offset`，Trading → Instances 可批量启停和立即计划。
- **账户**：`trade_accounts`（初始资金、现金、模式、绑定策略、单笔上限、持仓上限）；Accounts 页降为账户管理。
- **一步调仓**（`POST /api/trading/accounts/{id}/run`）：按最新交易日收盘价，把当前持仓调到策略目标权重；委托量取整手，卖出先于买入。
- **护栏**：内部 paper 撮合只接受 `environment=paper` 且 `executable=true` 的账户；账户必须 `active`，单笔金额受 `max_order_value` 限制，持仓数受 `max_positions` 限制，每个决策（成交/跳过/原因）都写 `trade_audit`。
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
| 自选列表 | `watchlist` | 跨市场标的收藏；后端保留，前端页面已移除。 |
| 幂等键 | `idempotency_keys` | `Idempotency-Key` 头用于回测、纸面步骤和 Agent 写操作。 |
| 事件 outbox | `event_log` | PostgreSQL 版事件流，记录策略/计划/交易事件。 |
| 外部 worker | `WORKER_MODE=external` + `scripts/run_worker.py` | API 只入队，worker 按 `--types` 领取任意类型任务；同机多开进程扩容。 |
| 任务中心 | Settings → Jobs（`/settings/jobs`）、`/api/jobs` | 跨模块查看 queued/running/completed/failed、进度、日志、取消/重试、批次聚合；回测/因子/同步的进度同时显示在各自页面。 |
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
- **执行适配器**：`brokers/base.py` 定义 `BrokerAdapter` 协议与 DTO；`brokers/registry.py` 是显式支持列表；`brokers/paper.py` 是内部纸面；`gateway.py` 负责 DTO → 本地账本；`reconcile.py` 负责券商快照对账。未注册/planned 的接入商不能创建连接，也不会静默回退纸面。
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
