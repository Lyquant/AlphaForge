# 数据接入架构

回答一个问题:**"这个市场的价格数据从哪来?"**——按用途分两条管道,按职责分四层。
看完本文应该能定位任何一次改动的落点。

## 一、两条管道

### 历史K线(落库,可复现)

```
BaoStock/TuShare     Eastmoney      Binance/Gate     Exness(签名)
     │                  │               │                │
     ▼                  ▼               ▼                ▼
Data 模块            providers/*.py(纯取数客户端,无状态)
datafeed/                 │
  │ A股: 镜像表+调整层      │ 其他市场
  ▼                       ▼
market DB: daily_bar    app DB: market_bars        app DB: market_ticks
(A股17字段,应用只读)      (唯一写者 markets/store.py)  (quote级,按月,HistData)
     │                        │
     └───────────┬────────────┘
                 ▼
   bars.py 统一分发: cn_a+1d → daily_bar;其余 → market_bars
   (因子引擎 / 回测 / 图表 / paper撮合 全走这一个入口)
```

- **A 股日线**走 Data 模块(`datafeed/`):数据集目录(`catalog.py`)定义 TuShare 形状
  的数据集,BaoStock/TuShare provider 同步,写自己的镜像层并推导调整层。
- **其他一切**走 `history_feeds`(`markets/history.py`):每个市场一条 feed 配置,
  同步以 `market_sync` job 进队列,逐品种拉取写入 `market_bars`。
- 实时报价**从不落库**(下一节)。

### 实时快照(不落库)

```
quote_feeds 配置(每市场一个 enabled)
        │
        ▼
quotes.snapshot() ── 3秒缓存,失败逐品种隔离,按 _FALLBACKS 链回落
        │
        ├── 图表价格条(10秒轮询 + SSE)
        ├── 手动调仓 "Rebalance at close"
        └── 账户估值(优先账户绑定的 feed,见下)
```

撮合器不走快照:`paper_pending` 按 `market_bars` 下一根 bar 的开盘价成交,
和回测保持同一口径。

## 二、四层职责

| 层 | 位置 | 回答的问题 | 例子 |
|---|---|---|---|
| **Provider 注册表** | `markets/providers/registry.py` | 谁能服务哪个市场、凭证变量名 | exness: forex, quotes+history, `EXNESS_*` 三个变量 |
| **取数客户端** | `markets/providers/*.py` | 怎么发请求、怎么解析 | `exness.py`(Ed25519 签名)、`eastmoney.py` |
| **Feed 配置** | `history_feeds` / `quote_feeds` 表 | 这个市场实际用谁、拉多少 | forex 历史 feed: provider=exness |
| **凭证登记** | `broker_accounts` + `.env` | 密钥放哪、是否有效 | Exness 连接: Check 真实验签 |

判断口诀:

- **要历史** → 查 `history_feeds`(A股除外,A股是 Data 模块)
- **要现价** → 账户绑定的 feed(`trade_accounts.quote_feed_id`)优先,否则 `quote_feeds` 的 enabled feed
- **要凭证** → 环境变量;连接页只登记变量名并 Check
- **加一个供应商** → 写 `providers/<name>.py` + 注册表加一行 `Provider(...)`,其余模块全部派生

## 三、为什么两张 feed 表不合并

`history_feeds`(排队、分页、lookback、逐品种重试,目标是可复现的落库)和
`quote_feeds`(3秒缓存、单 flight 去重、每市场单 enabled,目标是低延迟快照)
机制完全不同——合并成一张表只会让每行配置带一半互斥字段。它们只是**指向同一个
provider**;provider 层的统一由注册表完成。

## 四、账户与行情的关系

行情数据本身(`market_bars`、因子、回测)是账户无关的全局数据;账户绑定的只是
**定价来源**:

```
trade_accounts.quote_feed_id ──► resolve_feed(market, feed_id)
                                     ├─ 绑定了 → 用它(不受市场全局 enabled 影响)
                                     └─ 没绑/无效 → 市场的 enabled feed
```

估值、快照、撮合重估、手动调仓都走这条解析。一个 Exness 账户按 Exness 的
bid/ask 估值,A 股账户继续用东财,互不影响。

## 五、常见操作对照

| 想做什么 | 动哪里 |
|---|---|
| 接入新数据供应商 | `providers/<name>.py` + `registry.py` 一行 |
| 给某市场换历史源 | Settings → Data → Historical data 改 feed 的 provider |
| 给某市场换实时源 | Settings → Data → 实时行情源(新 feed 自动停掉旧的) |
| 账户用自己的行情定价 | Trading → Accounts 的「行情源」下拉 |
| 登记并验证 API 密钥 | Settings → Connections 建连接,点 Check |
| 手动补一段历史 | `scripts/sync_market_bars.py --market … --symbols …` |
