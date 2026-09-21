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
│  - Data ingestion & storage        │
│  - System management               │
└────────────────┬───────────────────┘
                 │ HTTP (pull)
                 ▼
┌────────────────────────────────────┐
│    Market Data Sources              │
│  - BaoStock (fetcher)              │
│  - TuShare (validator)             │
│  - AkShare (financial + fallback)  │
└────────────────────────────────────┘
```

**Key Design Principle**: The platform is a research system. It ingests historical market data, computes and evaluates factors, and runs factor backtests — it never places orders.

---

## 2. Factor Module (Reference Design) — Grade: B+

### Design Pattern
- **list→detail with persistent jobs**: Every analysis type saves results to DB, shows history list, click to view saved result
- **ResearchWorkflowNav**: 6-stage navigation on every page (Compute→Screen→Analyze→Portfolio→Validate→Production)
- **AnalysisQuickJump**: Cross-page navigation component
- **Filter presets + favorites**: Save named filter configs, star important factors
- **useListData/usePolling composables**: Free search, pagination, auto-refresh

### Strengths
- 11 analysis types, all following consistent pattern
- Factor screening is best-in-class with multi-dimensional filtering
- Robust validation (walk-forward, risk metrics, multiple testing)
- Publish-to-production workflow (discovery→evaluation→backtest→approved→production)

### Remaining Gaps
- No collaboration features (sharing, comments, audit trail)
- FactorAnalysis page inconsistent (no job history, re-computes each load)
- No factor versioning UI

---

## 3. Data Module — Grade: C+

### Architecture
- BaoStock is the primary source for daily bars, stock lists, and stock status; AkShare is the configured fallback and the source for financial reports
- Sync jobs run as background threads; progress lives in an in-process state dict and each run is recorded in `sync_run_history`
- Bars land in PostgreSQL (`daily_bars`), queried via psycopg2
- Minute/tick ingestion is not implemented — factor research and backtesting are daily-frequency

### Remaining Gaps
- TuShare validation is sampled, not exhaustive, so most rows remain `unchecked`; raising `sample_pct` costs rate-limit budget
- No incremental-sync watermark; long ranges re-fetch in full
- The validation gate covers a sample only; a mismatch is recorded but does not block or re-fetch the row

---

## 4. System Module — Grade: B+

### What Works
- Health monitoring: server + database + registered endpoints
- Settings center: 3 tabs (Data/Factor/System), 30+ configurable parameters
- User management: RBAC with per-module permissions (factor, data, system)

### Remaining Gaps
- No audit log for settings changes
- No backup/restore UI
- No system log viewer

---

## 5. Production Readiness Summary

| Module | Grade | Notes |
|--------|-------|-------|
| Factor | B+ | Workflow API, SQL injection fix |
| Data | C+ | Sync works, settings unified, daily-frequency only |
| System | B+ | Settings center, migration fixes |

### Remaining P1/P2 Items
1. Factor documentation system
2. Collaboration features (sharing, comments)
3. Factor versioning UI
4. Incremental sync watermark
5. Full-coverage validation (currently sampled)

---

## 6. Test Coverage

- Unit tests under `backend/factors/tests/` and `backend/core/tests/`
- Covers factor evaluator, combiner, orchestrator, pipeline, synthesizer, and DB layer
- Runtime tests via `scripts/test_production.sh` (public API endpoints against a deployed server)
