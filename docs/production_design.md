# AlphaForge v2.0 — Production Module Design Report

## 1. System Architecture

```
┌────────────────────────────────────┐
│        Frontend (Browser)           │
│     Vue 3 + TypeScript + ECharts   │
└────────────────┬───────────────────┘
                 │ REST API
                 ▼
┌────────────────────────────────────┐
│       Backend (FastAPI, Linux)      │
│  - Factor module (complete)        │
│  - ML/Training module              │
│  - Live Trading monitoring         │
│  - Paper Trading simulation        │
│  - System management               │
└────────────────┬───────────────────┘
                 │ HTTP (pull)
                 ▼
┌────────────────────────────────────┐
│    QMT Trading Terminal (Windows)   │
│  - Real trade execution            │
│  - Paper trade execution           │
│  - Market data source              │
└────────────────────────────────────┘
                 │
                 ▼
┌────────────────────────────────────┐
│    Training Worker (GPU machine)    │
│  - RL, Qlib, Optuna, Factor envs   │
│  - HTTP polling backend for tasks  │
└────────────────────────────────────┘
```

**Key Design Principle**: Real trading execution happens ONLY on the QMT terminal. The backend/frontend handles configuration, monitoring, and analysis — never direct order execution.

---

## 2. Factor Module (Reference Design) — Grade: B+

### Design Pattern
- **list→detail with persistent jobs**: Every analysis type saves results to DB, shows history list, click to view saved result
- **ResearchWorkflowNav**: 6-stage navigation on every page (Compute→Screen→Analyze→Portfolio→Validate→Production)
- **AnalysisQuickJump**: Cross-page navigation component
- **Filter presets + favorites**: Save named filter configs, star important factors
- **useListData/usePolling composables**: Free search, pagination, auto-refresh

### Strengths
- 13+ analysis types, all following consistent pattern
- Factor screening is best-in-class with multi-dimensional filtering
- Robust validation (walk-forward, risk metrics, multiple testing)
- Publish-to-production workflow (discovery→evaluation→backtest→approved→production)

### Remaining Gaps
- No collaboration features (sharing, comments, audit trail)
- FactorAnalysis page inconsistent (no job history, re-computes each load)
- No real-time factor values for live trading

---

## 3. ML/Training Module — Grade: B (improved from C)

### Architecture
```
Frontend (Experiments, TrainingDetail, ModelDetail, StrategyStudio)
    ↓
Backend (/api/tasks, /api/training/envs, /api/ml, /api/strategies)
    ↓
Worker (RL, Qlib, Optuna, Factor envs with GPU training)
```

### What Works
- Worker: JWT auth, heartbeat, retry, GPU detection — solid
- QlibEnv: Real LightGBM + Ridge training with backtest metrics
- RLEnv: Real SB3 PPO/A2C training
- StrategyStudio: Full 3-step wizard (create→backtest→deploy)
- Task queue: PostgreSQL-backed, SELECT FOR UPDATE SKIP LOCKED
- Model registry: Real artifact storage and retrieval

### Bug Fixes Applied
- task_stats(): Fixed TaskStats model field mismatch
- Experiments.vue: Fixed response shape (array vs wrapped)
- TrainingDetail.vue: Fixed back button target
- ModelDetail.vue: Fixed Sharpe shown as percentage, replaced synthetic charts
- TrainingEnvs.vue: Added missing testEnv endpoint

### Remaining Gaps
- No auto-refresh for running experiments (added polling)
- No filter presets for experiments
- Experiment comparison not wired from experiments list
- Iteration tasks in service.py are in-memory (lost on restart)

---

## 4. Live Trading Module — Grade: B+ (improved from C+)

### Architecture
```
QMT Terminal (real execution via xtquant)
    ↓ QMT API (positions/orders/account)
Backend qmt_fetcher (30s polling)
    ↓ PostgreSQL (live_positions, live_orders, live_pnl, live_accounts)
Frontend (LiveTrading, LiveTradingDetail)
```

### What Works
- Data flow: QMT → fetcher → DB → frontend (pull-based, resilient)
- Connection health endpoint (terminal status + fetcher health)
- Proxy caching for terminal passthrough (15s TTL)

### Bug Fixes Applied
- Order deduplication: INSERT → UPSERT (prevents 28k duplicate rows/day)
- PnL snapshots: Now persisted on every fetch cycle (equity curve was empty)
- Connection health UI: Shows terminal connectivity + data age in header
- Alerting system: Connection drop/recovery + drawdown breach notifications

### Remaining Gaps
- No manual order entry UI
- No risk limit configuration UI
- 10s polling too slow for intraday (no WebSocket)
- No order reconciliation

---

## 5. Paper Trading Module — Grade: B+ (improved from C+)

### Architecture
```
Backend paper_engine (factor signal computation + simulation)
    ↓ PostgreSQL (paper_accounts, paper_orders, paper_positions, paper_pnl)
Frontend (PaperTradingManage — canonical page)
```

### What Works
- Factor portfolio deployment: one-click from research → paper
- Historical backfill: full replay of available data
- Live deploy: deploys to backend AND pushes config to QMT terminal
- Strategy execution: daily rebalance with A-share rules (T+1, 100-lot, fees)

### Bug Fixes Applied
- T+1 compliance: Positions track buy_date, only sell if bought before today
- Concurrency control: Per-account threading lock prevents read-modify-write races
- Page deduplication: MyStrategies + PaperTrading → redirect to PaperTradingManage

### Remaining Gaps
- No paper vs live comparison view
- No transaction cost breakdown
- No benchmark comparison (CSI 300 overlay)
- No strategy config versioning

---

## 6. System Module — Grade: B+

### What Works
- Health monitoring: 4 components checked (server, DB, QMT, workers)
- Settings center: 3 tabs (Data/Factor/System), 30+ configurable parameters
- User management: RBAC with per-module permissions
- Worker JWT auth: Per-node identity, 24h expiry

### Remaining Gaps
- No audit log for settings changes
- No backup/restore UI
- No system log viewer

---

## 7. Production Readiness Summary

| Module | Before | After | Critical Issues Fixed |
|--------|--------|-------|----------------------|
| Factor | B+ | B+ | Workflow API, SQL injection fix |
| ML | C | B | QlibEnv real training, charts, stats fix |
| Live | C+ | B+ | Order dedup, PnL, alerts, connection UI |
| Paper | C+ | B+ | T+1 compliance, concurrency lock, dedup |
| System | B | B+ | Settings center, migration fixes |
| Data | C | C+ | Sync works, settings unified |

### Remaining P1/P2 Items
1. Factor documentation system
2. Collaboration features (sharing, comments)
3. WebSocket for real-time trading updates
4. Paper vs live comparison view
5. Factor versioning UI

---

## 8. Test Coverage

- **77 unit tests** passing (imports, structure, business logic)
- **7 runtime tests** passing (API endpoint verification against production)
- Tests verify: QlibEnv training, task_stats SQL, SQL injection fix, paper locks, order dedup, alerting, T+1, workflow
