# AlphaForge is now open source

**2026-11-29**

AlphaForge started as an internal problem: four different factor-mining projects, each with its own idea of where a factor lives and how its IC gets tracked. A factor found by one pipeline was invisible to the others, and its performance lived in someone's notebook.

So we built a registry. Today it's public: [github.com/Lyquant/AlphaForge](https://github.com/Lyquant/AlphaForge), MIT.

## What it actually is

Every mining project eventually reduces a factor to one expression string. AlphaForge stores that string plus the metadata around it, computes the factor against market data, backtests it, and tracks its IC over time.

The part worth explaining is that the expression engine is ours — no pyqlib dependency. Lexer, parser and evaluator live in `backend/factors/engine/` and run over a pandas panel. A-share daily bars come from a separate market database; other markets read a local `market_bars` table.

Two design choices that turned out to matter:

**`market` is an asset class, not a flag.** A-shares have round lots of 100, T+1 settlement, ±10% daily limits, stamp duty. Futures and forex don't. Those rules live in one `MarketSpec` object shared by the strategy layer, the backtester and paper trading — so a strategy can't be backtested under rules the trader won't honour.

**Idempotency is in the contract, not bolted on.** Batch registration and IC pushes carry a `batch_id`. Mining pipelines retry; nothing duplicates.

## What's in the box today

- **Factors** — registry, health view, IC monitoring from either locally computed values or values pushed by the mining side.
- **Data** — market data and fundamentals sync, read-only market database.
- **Indicators** — 17 of them (MA/EMA/WMA/BOLL/MACD/RSI/KDJ/WR/CCI/ROC/PSY/MFI/BIAS/ATR/STD/OBV/volume MA), declared in a catalog and rendered as charts.
- **Strategies** — expression → position rules: cross-sectional top-N or quantile selection, equal/factor/inverse-vol weighting, position caps, liquidity filters, limit-up and suspension handling.
- **Backtest** — daily replay: signals read at the close of the rebalance day, filled at the next open. Round lots, T+1, ±10% limits, suspensions and cash constraints are enforced, not assumed. Output is an equity curve, drawdown, metric cards and a per-trade log that includes unfilled orders and the reason.
- **Trading** — paper only. Moves an account to target weights at the latest close, caps order size and position count, writes an audit line per decision.

The UI is Vue 3; the API is FastAPI on Postgres. Three hundred and some tests, `make check` for lint and types.

## What's missing, honestly

- **Industry-neutral constraints and factor attribution.** Today you get beta and alpha against a benchmark. That's not enough to tell you whether a factor is earning anything beyond a sector bet.
- **Scheduled rebalancing.** The trading loop runs when you call it, not on a clock.
- **A real broker adapter.** Deliberately last. Paper trading has to accumulate a track record first — an adapter without one is just a faster way to lose money.
- **PIT fundamentals.** Datasets are catalogued, waiting on a provider that actually serves point-in-time data.

## Why open source it

Because the interesting part isn't the factor list — it's the constraints. How you model T+1, how you decide what a fill looks like when the stock is limit-up, how you keep two backtests comparable when the underlying data gets silently re-downloaded. Those are the decisions that separate a backtest you can trust from a backtest that flatters you.

Next posts in this log will be about those, with the numbers that made us change our minds.
