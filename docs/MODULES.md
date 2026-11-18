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
| Data | Data | 已实现 | `backend/datafeed/` | `/api/data` |
| Indicators | Indicators | 已实现 | `backend/indicators/` | `/api/indicator` |
| Strategies | Strategies | 已规划（占位页） | — | — |
| Backtest | Backtest | 已规划（占位页） | — | — |
| Trading | Trading | 已规划（占位页） | — | — |
| Settings | Settings | 已实现 | `backend/system/` | `/api/system` |

一级菜单 = 模块，二级菜单 = 该模块的页面。侧边栏只显示当前模块的页面，底部竖排显示当前模块名。

## 各模块边界

### Factors（因子）

因子 = 一条表达式字符串。元数据、IC 汇总/时序、分析缓存都落 `alphaforge` 库；因子值不落库。研究层的产物是「信号」——供 Strategies 消费。

### Data（数据）

负责把数据**维护进来**：目录（TuShare 镜像）、provider（BaoStock / TuShare）、同步作业、自有调度器。产出两层数据：镜像层（原始表）与派生层（`qlib_cn.daily_bar` 的 17 字段后复权价）。其余模块只读消费，不写。

### Indicators（指标）

单标的技术指标库，与因子引擎**分开**：

- 因子引擎的算子集被 Qlib 对拍闸门锁死，技术指标是另一套语言与惯例（TDX 递推 SMA、Wilder 平滑、KDJ/PSY 的 A 股口径），混在一起会让对拍失效。
- 每个指标在 `backend/indicators/catalog.py` 里有声明式定义：分类、参数、输出、公式，页面据此自动生成参数表单。
- 计算走 `daily_bar` 的后复权价；图表 = K 线 + 指标线 + 成交量 + 缩放。

当前 17 个指标：MA、EMA、WMA、BOLL、MACD、RSI、KDJ、WR、CCI、ROC、PSY、MFI、BIAS、ATR、STD、OBV、Volume MA。

### Strategies（策略）— 待建

把「因子表达式 / 指标输出」变成「持仓规则」：排序选股、阈值信号、权重方式、调仓频率、约束（单票上限、行业中性、流动性过滤）。策略定义存一份，回测与实盘复用同一份，带版本历史。

### Backtest（回测）— 待建

按日频向量化回放策略，输出净值曲线、回撤、换手、交易明细与因子归因。A 股约束是一等公民：T+1、整手 100、±10% 涨跌停、停牌处理，以及可配置的佣金/印花税/滑点模型。回测结果落库，可与因子注册表互相引用。

### Trading（交易）— 待建

策略 → 委托 → 账户状态。先做模拟盘（复用回测的行情与成本模型），审核过模拟结果后再接券商适配器。沿用 QuantDinger 的实盘护栏：授权、人工复核、限额、审计日志，操作优先级高于便利性。

## 建设顺序

1. **Indicators**（已完成）— 最便宜，且是策略与回测的输入。
2. **Strategies** — 因子与指标已经有表达形式，需要的是一层规则与参数。
3. **Backtest** — 依赖策略定义；先做向量化日频回放与成本模型。
4. **Trading** — 依赖回测验证过的策略；先模拟盘，再谈实盘。

每一步都遵守既有约束：行情只读、数据写入只走 `datafeed/store.py`、作业复用 `core/jobs.py`、UI 全英文。
