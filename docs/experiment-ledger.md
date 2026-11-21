# Experiment ledger

One row per backtest run, so a scan's result survives the chat that produced it.
Design: `~/.orca/bots/quantteam/notes/ledger-design.md` (Vega, 2026-11-21).

## Table

`experiment_ledger` lives in the same PostgreSQL database as the rest of
AlphaForge. `run_id` is the primary key, so ingest is an idempotent upsert.
`verdict` and `notes` are human fields — re-collection never overwrites them.

AlphaForge's runs are mapped by the `experiment_ledger_source` view, which is
also where later columns such as `batch_id` / `params` are picked up from
`backtest_runs` when they exist (via `to_jsonb(br)`).

| Ledger column | Source in `backtest_runs` |
|---|---|
| `source` / `workspace` | `'alphaforge'` |
| `strategy` | `strategies.strategy_name`, else `spec->>'name'` |
| `timeframe` | `interval` |
| `params` | `spec` (or `params` when that column exists and is non-empty) |
| `bars_count` | `count(backtest_equity)` |
| `costs` | `spec->'cost_model'` |
| `net_profit` | `metrics.end_value - metrics.start_value` |
| `max_dd_pct` | `abs(metrics.max_drawdown) * 100` |
| `trades_count` / `win_rate` / `sharpe` | same-named `metrics` keys |
| `batch_id` / `stage` | `spec->>'batch_id'` / `spec->>'stage'` (or the future columns) |
| `is_out_of_sample` / `oos_window` / `segments_tested` | `spec` keys of the same name |
| `status` | `completed → done`, `cancelled → aborted`, `queued/running → running` |
| `duration_sec` | `finished_at - created_at` |
| `run_at` | `created_at` |

`is_out_of_sample` is nullable in the ledger: `NULL` means the source did not
say, so a person's manual flag survives re-collection. `profit_factor` is
copied when a metric provides it; the current backtest engine does not compute
one, so it stays `NULL`.

## Collect

```bash
make db-init                     # idempotent; creates the table and view
make ledger-collect              # all runs
make ledger-collect ARGS="--since 2026-11-01"
make ledger-collect ARGS="--run-id bt-abc123"
```

Output is `{"inserted": N, "updated": M, "total": N+M}`. Running it twice
yields the same ledger; only machine-owned columns are refreshed.

New backtests need no hook: the next `collect` (or `summary`, which collects
first) picks them up from `backtest_runs`.

## Summarize

```bash
make ledger-summary                                  # yesterday, dual gates
make ledger-summary ARGS="--date 2026-11-20 --no-color"
make ledger-summary ARGS="--min-net-profit 50000 --max-dd-pct 20"
make ledger-summary ARGS="--json"
```

The report shows:

- runs added on the day and batches active that day, plus batches whose runs
  are all `done`
- the best `net_profit` per strategy among `done` runs that pass both the
  profit and drawdown gates (`max_dd_pct` is a positive percentage)
- conclusions (`verdict` set or `notes` written) without out-of-sample
  evidence — printed in red
- runs stuck in `running` longer than `--stagnant-hours` (default 2)
- failures in the last `--failed-lookback-days` (default 7), grouped by batch

## Scope

Only the local (`alphaforge`) half is implemented. Remote MT5 workspaces will
append the same fields to their own `experiments.jsonl` and be ingested into
the same table; the summary logic is source-agnostic.
