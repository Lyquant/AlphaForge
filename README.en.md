# AlphaForge

**A multi-market factor research and registry platform.** AlphaForge is the single place where factors from several in-house mining projects (Qlib, AlphaGPT, AlphaGen, …) are registered, computed, backtested and traded.

Build log: [docs/devlog](docs/devlog/README.md).

A-shares are the default market and have the most complete data; US equities, forex, metals and futures are supported through the same interfaces. Crypto and HK are declared but waiting on data providers.

## Why a registry

A factor mined by any pipeline eventually reduces to one expression string. AlphaForge stores that string, the metadata around it and its IC history — so a factor found in one project is immediately usable by every other project, and its performance is tracked over time instead of living in someone's notebook.

- **Expression engine, no pyqlib dependency** — parsing and evaluation live in `backend/factors/engine/`. A-share daily bars come from the market database; other markets read `market_bars`.
- **`market` = asset class, `universe` = stock pool** — lot size, T+1, price limits, costs and annualisation days are defined once in `MarketSpec` and shared by strategy, backtest and trading.
- **Two sources of IC** — computed locally (`POST /compute`) or pushed by a mining pipeline (`PUT /{name}/ic`); both land in the same table.
- **Idempotent by construction** — batch registration and IC pushes carry a `batch_id`, so retries never duplicate rows.
- **Per-caller identity** — every caller holds an API token whose scope controls register / ingest / read / data / trade.

## Data flow

```
Mining side: Qlib · AlphaGPT · AlphaGen · …
expressions (+ optional pushed IC)
        │  POST /api/factor/batch
        │  PUT  /api/factor/{name}/ic
        ▼
   AlphaForge  ──  FastAPI :8200 · Vue 3 :3001
   engine/ (lexer → parser → evaluator over a pandas panel)
        │ metadata + IC            │ read-only bars
        ▼                          ▼
  alphaforge (PostgreSQL)     market (PostgreSQL)
  factors, IC, jobs           daily_bar, stock_basic
```

## Modules

The left nav is the module; the sidebar shows that module's own content — strategies, indicator library, backtest history, trading accounts.

| Module | Status | Backend |
|---|---|---|
| Factors — registry, health, IC monitoring | done | `backend/factors/` |
| Data — market data, fundamentals, sync | done | `backend/datafeed/`, `backend/markets/` |
| Indicators — 17 indicators with charts | done | `backend/indicators/` |
| Strategies — expression → position rules | done | `backend/strategies/` |
| Backtest — daily replay with A-share constraints | done | `backend/backtest/` |
| Trading — paper trading with order lifecycle | done (paper only) | `backend/trading/` |
| Settings — accounts, tokens, system | done | `backend/system/` |

**Backtest** replays daily bars: signals are read at the close of the rebalance day and filled at the next open. Round lots of 100, T+1, ±10% price limits, suspensions and cash constraints are all enforced. Output is an equity/drawdown curve, metric cards (Sharpe, max drawdown, CAGR, hit rate, alpha) and a per-trade log including unfilled orders and why.

**Trading** is paper-only today. It moves an account to the strategy's target weights at the latest close, caps order size and position count, and writes an audit line for every decision. Live broker adapters are deliberately not implemented yet.

## Quick start

```bash
createdb alphaforge
make install        # create .venv and install dependencies
make db-init        # create tables (idempotent)
make seed           # register the Alpha158 demo expressions (idempotent)
make dev-backend    # FastAPI on :8200
```

The Vue frontend lives in `frontend/vue` and runs on `:3001`.

```bash
make check          # lint + typecheck
make test           # pytest
```

## Status and scope

This is an active research platform, not a product. The factor engine, strategy layer, backtester and paper-trading loop work end to end on A-share data. Known gaps, in priority order:

- industry-neutral constraints and factor attribution (today only beta/alpha vs a benchmark);
- scheduled rebalancing for the trading module (currently a manual run or an explicit plan);
- a real broker adapter (deliberately last — paper-trading history comes first);
- PIT fundamentals (datasets are catalogued, waiting on a provider).

Build logs and design notes are shared as the work happens.

## License

MIT — see [LICENSE](LICENSE).
