# 模块地图（Module Map）

AlphaForge 的左侧一级菜单按 **QuantDinger 的功能划分** 来组织：行情数据 → 指标 → 策略 → 回测 → 实盘交易，加上 AlphaForge 自己的因子研究层与设置。

```
┌──────────────────────────────────────────────────────────────┐
│  Factors        因子研究：表达式注册、IC、漂移监控            │
│  Data           行情/参考/财务取数（TuShare 形状镜像）        │
│  Indicators     技术指标库（MA/MACD/KDJ/BOLL… 单标的图表）    │
│  Strategies     信号生成器：因子+指标 → 持仓规则               │
│  Backtest       历史回测：净值、回撤、交易明细、归因           │
│  Trading        交易：账户、持仓、委托、风控与审计             │
│  Settings       系统与因子设置                                │
└──────────────────────────────────────────────────────────────┘
```

| 模块 | 页面 | 状态 | 后端 | API 前缀 |
|---|---|---|---|---|
| Factors | Factors、Factor Health | 已实现 | `backend/factors/` | `/api/factor` |
| Data | Data | 已实现 | `backend/datafeed/`、`backend/markets/` | `/api/data`、`/api/markets` |
| Indicators | Indicators | 已实现 | `backend/indicators/` | `/api/indicator` |
| Strategies | Strategies | 已实现 | `backend/strategies/` | `/api/strategy` |
| Backtest | Backtest | 已实现 | `backend/backtest/` | `/api/backtest` |
| Trading | Trading | 已实现（模拟盘） | `backend/trading/` | `/api/trading` |
| Settings | Settings、Accounts | 已实现 | `backend/system/`、`backend/trading/brokers.py` | `/api/system`、`/api/trading/brokers` |

一级菜单 = 模块。中间侧边栏显示的是**该模块的内容本身**，不再重复模块名：

- **Factors** → 页面导航（Factors / Factor Health）
- **Strategies** → 已有策略列表，点一条看详情
- **Indicators** → 指标库（按趋势/动量/波动/量能分组），点一个看图表
- **Backtest** → 策略列表（右侧带最近一次收益率），选中策略后主区直接给出运行表单与回测记录
- **Trading** → 账户列表，点一个看持仓/委托/审计
- **Settings** → 页面导航（Settings / Accounts）
- **Data** → 单页模块，内容本身足够，不显示侧边栏，页面占满宽度

实现：页面通过 `stores/sidebar.ts` 发布条目（`publish`/`clear`），布局负责渲染；没有发布内容的单页模块自动隐藏侧边栏。

## 市场（market）与标的

按 QuantDinger 的词汇，**`market` 是资产类别**，`universe` 才是股票池；旧的「market = 股票池」用法已彻底改名为 `universe`。

| market | 显示名 | universe | 数据来源 | 状态 |
|---|---|---|---|---|
| `cn_a` | CNStock | `all` / `stocks` / `csi300` | 外部只读 `qlib_cn.daily_bar` | 已接入 |
| `us` | USStock | `all` | `market_bars`（Eastmoney） | 可同步 |
| `hk` | HKStock | `all` | `market_bars` | 待接入 |
| `crypto` | Crypto | `all` | `market_bars`（Binance/OKX，本机不可达） | 待接入 |
| `forex` | Forex | `all` | `market_bars`（Eastmoney） | 可同步 |
| `futures` | Futures | `all` | `market_bars`（Eastmoney，COMEX/NYMEX/CBOT） | 可同步 |

- 标的标识：`instrument_id = "market:SYMBOL"`（`us:AAPL`、`forex:EURUSD`、`cn_a:600000.SH`）。
- 周期：模型支持 `1m…1w`，当前只装日线；A 股只开放 `1d`。
- 交易规则集中在 `backend/markets/spec.py` 的 `MarketSpec`：手数、T+1、涨跌停、成本默认值、年化天数。策略/回测/交易只读它，不写死 A 股规则。
- 前端所有市场/股票池/周期下拉来自 `GET /api/markets/catalog`，新增市场不需要改页面。
- 非 A 股数据用 `scripts/sync_market_bars.py` 写入 AlphaForge 自己的库；A 股永远只读外部库。

## 各模块边界

### Factors（因子）

因子 = 一条表达式字符串。元数据、IC 汇总/时序、分析缓存都落 `alphaforge` 库；因子值不落库。研究层的产物是「信号」——供 Strategies 消费。

### Data（数据）

负责把数据**维护进来**：目录（TuShare 镜像）、provider（BaoStock / TuShare）、同步作业、自有调度器。产出两层数据：镜像层（原始表）与派生层（`qlib_cn.daily_bar` 的 17 字段后复权价）。其余模块只读消费，不写。

### Indicators（指标）

单标的技术指标库，与因子引擎**分开**：

- 因子引擎的算子集被 Qlib 对拍闸门锁死，技术指标是另一套语言与惯例（TDX 递推 SMA、Wilder 平滑、KDJ/PSY 的 A 股口径），混在一起会让对拍失效。
- 每个指标在 `backend/indicators/catalog.py` 里有声明式定义：分类、参数、输出、公式，页面据此自动生成参数表单。
- 计算走当前市场的前复权价：A 股读 `qlib_cn.daily_bar`，其余市场读 `market_bars`；图表 = K 线 + 指标线 + 成交量 + 缩放。

当前 17 个指标：MA、EMA、WMA、BOLL、MACD、RSI、KDJ、WR、CCI、ROC、PSY、MFI、BIAS、ATR、STD、OBV、Volume MA。

### Strategies（策略）

把「因子表达式」变成「持仓规则」，一份定义同时给回测与交易用。

- **表达式**就是因子引擎的语言（`$close`、`Mean(...)`、`Ref(...)`），跨截面排序由策略层完成，表达式只负责产生信号值。
- **选择**：`top_n` 或 `quantile`；**方向**：higher/lower is long；**权重**：equal / score / inverse_vol；**调仓**：daily / weekly / monthly。
- **约束**：单票上限（按 capped simplex 投影，超上限部分留现金）、最大持仓数、最小成交额（流动性过滤）、涨跌停不可买/卖。
- **成本模型**：佣金（含最低值）、印花税（仅卖出）、滑点，全部按 bps。
- 表 `strategies`；API `GET /api/strategy/schema|/`、`POST /`、`PUT|DELETE /{id}`、`POST /{id}/preview`（返回最近一次目标持仓）。

### Backtest（回测）

按日频回放策略：信号在调仓日收盘读取，委托在下一交易日开盘成交。

- **A 股约束**：整手 100、T+1（当日买入不卖）、±10% 涨跌停（涨停不买、跌停不卖）、停牌不可交易、现金不足按可用资金缩量。
- **成本**：佣金/印花税/滑点按策略的成本模型逐笔计入；未成交（涨停、停牌、无价）也会落一条 `skipped` 记录，便于解释。
- **指标**：总收益、CAGR、波动、Sharpe、最大回撤、Calmar、胜率、换手（年化）、平均持仓数、基准对比（超额、Beta、Alpha、信息比率）。
- **存储**：`backtest_runs`（指标 + 策略快照）、`backtest_equity`（逐日净值/现金/持仓数/回撤/基准/换手）、`backtest_trades`（逐笔，含 skipped 及原因）。
- **作业**：走共享的 `core/jobs.py`，独立 slot=2，长回测不会阻塞因子计算；`POST /api/backtest/cancel` 只取消回测那条 lane。
- **价格口径**：回测用后复权价（收益口径正确，交易列表显示的是复权价）；模拟盘用原始价（见下）。

### Settings → Accounts（券商/交易所账户）

参考 QuantDinger 的 Accounts 概念：在这里登记执行端要用的券商或交易所连接（`broker_accounts` 表），交易账户再引用其中一条。

- **密钥不落库**：连接只记录保存密钥的**环境变量名**（如 `BROKER_CITIC_KEY`），值留在进程环境或密钥管理器里。数据库和 git 里永远没有密文，换钥匙也不用改表。
- 字段：name、broker（paper / 中信 / 华泰 / 国信 / 东方财富 / CTP）、market、mode（paper / live）、credential_env、endpoint、status、note。
- **Check** 只做配置完备性检查：paper 直接 ready；live 检查环境变量是否存在，并明确报告「没有安装对应的实盘适配器」——配置过的连接不能假装能用。
- 交易账户可选绑定一条连接（创建时下拉选择），页面详情里显示；真正下单仍只有 paper。
- 权限：读取 `read`，增删改与检查 `trade`。

### Trading（交易）— 目前只有模拟盘

策略 → 委托 → 账户状态，只在系统内部成交，不连券商。

- **账户**：`trade_accounts`（初始资金、现金、模式、绑定策略、单笔上限、持仓上限）。
- **一步调仓**（`POST /api/trading/accounts/{id}/run`）：按最新交易日收盘价，把当前持仓调到策略目标权重；委托量取整手，卖出先于买入。
- **护栏**：只允许 `paper` 模式、账户必须 `active`、单笔金额受 `max_order_value` 限制、持仓数受 `max_positions` 限制，每个决策（成交/跳过/原因）都写 `trade_audit`。
- **价格口径**：成交价用 `raw_close`（不复权），因为那才是券商报价；复权价只用于研究。缺 `raw_close` 时回退到 `close`。
- **权限**：读用 `read`，建账户/下单/改状态用新 scope `trade`。
- 接真实券商前，必须先跑一段模拟盘并核对 `trade_audit`；实盘适配器要单独写，不走配置开关。

## 建设顺序与现状

1. **Indicators** — 已完成（17 个指标的库与图表）。
2. **Strategies** — 已完成（注册表 + 跨截面选股 + 权重 + 约束）。
3. **Backtest** — 已完成（日频回放、A 股约束、成本模型、指标与交易明细落库）。
4. **Trading** — 已完成模拟盘；真实券商适配器未做，是下一步的前置。

尚未覆盖（按优先级）：

- 策略/回测的行业中性约束与因子归因（当前只有基准对比的 Beta/Alpha）
- 交易模块的定时调仓（现在是一次手动 `Run`；接调度器后可每日自动跑）
- 真实券商适配器（必须先有模拟盘运行记录与人工复核流程）

每一步都遵守既有约束：行情只读、数据写入只走 `datafeed/store.py`、作业复用 `core/jobs.py`、UI 全英文。
