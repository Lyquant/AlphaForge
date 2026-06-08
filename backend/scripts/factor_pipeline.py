#!/usr/bin/env python
"""Full factor pipeline: mining → IC evaluation → screening → portfolio backtest.

Output the best factor strategy config for frontend paper trading deployment.

Usage:
    # Run full pipeline with defaults
    python -m backend.scripts.factor_pipeline

    # Custom parameters
    python -m backend.scripts.factor_pipeline \
        --stock-pool "csi300" \
        --start-date "2023-01-01" \
        --end-date "2025-12-31" \
        --min-abs-ic 0.02 \
        --min-ir 0.3 \
        --top-n 5 \
        --capital 1000000

    # Skip mining (use existing factors)
    python -m backend.scripts.factor_pipeline --skip-mining
"""

from __future__ import annotations

import argparse
import json
import logging
import sys

import numpy as np
import pandas as pd

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("factor_pipeline")

# Ensure project root is on sys.path
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))


# ── Step 0: Data loading ───────────────────────────────────────────────

def load_bar_data(
    symbols: list[str] | None,
    start_date: str | None,
    end_date: str | None,
) -> pd.DataFrame:
    """Load daily bar data from PostgreSQL."""
    from backend.core.db import query

    where_clauses = []
    params: list = []

    if symbols:
        where_clauses.append("symbol = ANY(%s)")
        params.append(symbols)
    if start_date:
        where_clauses.append("date >= %s")
        params.append(start_date)
    if end_date:
        where_clauses.append("date <= %s")
        params.append(end_date)

    where_sql = " AND ".join(where_clauses) if where_clauses else "1=1"
    sql = f"SELECT symbol, date, open, high, low, close, volume, amount FROM daily_bars WHERE {where_sql} ORDER BY symbol, date"

    rows = query(sql, tuple(params))
    if not rows:
        raise RuntimeError("No daily bar data found for the requested range/pool")

    df = pd.DataFrame(rows)
    logger.info(f"Loaded {len(df)} bar rows, {df['symbol'].nunique()} symbols, {df['date'].nunique()} dates")
    return df


def build_forward_returns(bar_df: pd.DataFrame) -> pd.Series:
    """Build forward returns (next-day close return) from bar data."""
    df = bar_df.copy()
    df["next_close"] = df.groupby("symbol")["close"].shift(-1)
    df["forward_return"] = df["next_close"] / df["close"] - 1
    fwd = df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]
    logger.info(f"Built forward returns: {len(fwd)} observations")
    return fwd


# ── Step 1: Factor mining ──────────────────────────────────────────────

def run_factor_mining(
    bar_df: pd.DataFrame,
    fwd: pd.Series,
    min_abs_ic: float = 0.015,
    min_ir: float = 0.1,
    min_symbols: int = 50,
) -> pd.DataFrame:
    """Mine factor variants and return passing candidates sorted by score."""
    from backend.factors.miner import FactorMiner

    progress = {"current": 0, "total": 0}

    def on_progress(current, total):
        progress["current"] = current
        progress["total"] = total
        if current % 10 == 0 or current == total:
            logger.info(f"  Mining progress: {current}/{total}")

    results = []

    def on_result(candidate, current, total):
        results.append(candidate)
        if candidate.passed:
            logger.info(f"  [PASS] {candidate.name}: IC={candidate.ic_mean:.4f}, IR={candidate.ic_ir:.4f}, score={candidate.score():.1f}")

    miner = FactorMiner(progress_callback=on_progress)
    candidates = miner.mine(
        bar_df, fwd,
        min_abs_ic=min_abs_ic,
        min_ir=min_ir,
        min_symbols=min_symbols,
        result_callback=on_result,
    )

    passing = [c for c in candidates if c.passed]
    logger.info(f"Mining complete: {len(candidates)} candidates evaluated, {len(passing)} passed screening")
    return passing


# ── Step 2: Factor evaluation + screening ──────────────────────────────

def evaluate_and_screen(
    bar_df: pd.DataFrame,
    fwd: pd.Series,
    mined_factors: list | None = None,
    min_abs_ic: float = 0.02,
    min_ir: float = 0.3,
    min_monotonicity: float = 0.3,
    top_k: int = 10,
) -> list:
    """Evaluate existing factors (from DB) + mined factors, then screen for top-K.

    If mined_factors is provided, those are evaluated directly.
    Additionally, all factors in factor_values are evaluated and merged.
    """
    from backend.factors.evaluator import FactorEvaluator
    from backend.factors.research import FactorResearch
    from backend.core.db import query

    evaluator = FactorEvaluator()
    research = FactorResearch()
    all_metrics: list[dict] = []

    # --- Evaluate mined factors (already have IC from mining) ---
    if mined_factors:
        for c in mined_factors:
            all_metrics.append({
                "factor": c.name,
                "ic_mean": c.ic_mean,
                "ic_std": c.ic_std,
                "ir": c.ic_ir,
                "ic_positive_ratio": c.ic_positive_ratio,
                "t_stat": c.t_stat,
                "monotonicity": 0,  # Will compute below if needed
                "symbol_count": c.symbol_count,
                "date_count": c.date_count,
            })

    # --- Evaluate existing factors from DB ---
    factor_names = query("SELECT DISTINCT factor_name FROM factor_values LIMIT 100")
    if factor_names:
        names = [r["factor_name"] for r in factor_names]
        logger.info(f"Evaluating {len(names)} existing factors from DB...")

        # Load all factor values in one query (efficient for moderate universes)
        actual_symbols = sorted(bar_df["symbol"].unique().tolist())[:500]
        if actual_symbols:
            fv_rows = query(
                "SELECT instrument, date, factor_name, factor_value FROM factor_values "
                "WHERE factor_name = ANY(%s) AND instrument = ANY(%s)",
                (names[:50], actual_symbols),  # limit to first 50 to avoid OOM
            )
            if fv_rows:
                fv_df = pd.DataFrame(fv_rows)
                pivot = fv_df.pivot_table(
                    index=["date", "instrument"], columns="factor_name", values="factor_value"
                )

                for i, fname in enumerate(pivot.columns):
                    try:
                        fac_col = pivot[[fname]].dropna()
                        if len(fac_col) < 10:
                            continue
                        eval_results = evaluator.evaluate(fac_col, fwd.to_frame())
                        if eval_results:
                            fm = eval_results[0]
                            all_metrics.append({
                                "factor": fname,
                                "ic_mean": round(float(fm.ic_mean), 6),
                                "ic_std": round(float(fm.ic_std), 6),
                                "ir": round(float(fm.ir), 4),
                                "ic_positive_ratio": round(float(fm.ic_positive_ratio), 4),
                                "t_stat": round(float(fm.t_stat), 2),
                                "monotonicity": round(float(fm.monotonicity), 4),
                            })
                    except Exception:
                        pass

                    if (i + 1) % 10 == 0:
                        logger.info(f"  Evaluated {i + 1}/{len(pivot.columns)} factors")

    # --- Screen and rank ---
    if not all_metrics:
        logger.warning("No factors to screen")
        return []

    screened = research.screen(
        all_metrics,
        min_ic=min_abs_ic,
        min_ir=min_ir,
        min_monotonicity=min_monotonicity,
        sort_by="score",
        ascending=False,
    )

    # Deduplicate by factor name (keep highest score)
    seen = {}
    for fm in screened:
        name = fm["factor"] if isinstance(fm, dict) else fm.factor
        score = fm.get("score", 0) if isinstance(fm, dict) else fm.score
        if name not in seen or score > seen[name][1]:
            seen[name] = (fm, score)

    ranked = sorted(seen.values(), key=lambda x: x[1], reverse=True)
    top_factors = [fm for fm, _ in ranked[:top_k]]

    logger.info(f"\n{'='*60}")
    logger.info(f"Top {len(top_factors)} factors after screening:")
    logger.info(f"{'='*60}")
    for i, fm in enumerate(top_factors):
        if isinstance(fm, dict):
            logger.info(
                f"  {i+1}. {fm['factor']:30s}  IC={fm['ic_mean']:+.4f}  "
                f"IR={fm['ir']:+.2f}  Mono={fm.get('monotonicity', 0):.3f}  "
                f"Score={fm.get('score', 0):.1f}"
            )
        else:
            logger.info(
                f"  {i+1}. {fm.factor:30s}  IC={fm.ic_mean:+.4f}  "
                f"IR={fm.ir:+.2f}  Mono={fm.monotonicity:.3f}  "
                f"Score={fm.score:.1f}"
            )

    return top_factors


# ── Step 3: Factor combination + portfolio backtest ────────────────────

def build_and_backtest_portfolio(
    top_factors: list,
    bar_df: pd.DataFrame,
    fwd: pd.Series,
    symbols: list[str],
    method: str = "ic_weight",
    top_n: int = 5,
    initial_capital: float = 1_000_000.0,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """Combine top factors into composite signal, backtest as portfolio strategy."""
    from backend.core.db import query
    from backend.factors.combiner import combine_factors
    from backend.backtest.portfolio import Portfolio

    # Extract factor names
    factor_names = []
    for fm in top_factors:
        name = fm["factor"] if isinstance(fm, dict) else fm.factor
        factor_names.append(name)

    if not factor_names:
        raise RuntimeError("No factors to combine")

    logger.info(f"\nBuilding portfolio with {len(factor_names)} factors: {factor_names}")

    # Load factor values from DB
    actual_symbols = symbols if symbols else sorted(bar_df["symbol"].unique().tolist())[:500]
    fv_rows = query(
        "SELECT instrument, date, factor_name, factor_value FROM factor_values "
        "WHERE factor_name = ANY(%s) AND instrument = ANY(%s)",
        (factor_names, actual_symbols),
    )
    if not fv_rows:
        # Fallback: some mined factors may not yet be in DB; use the ones that are
        found_names = list(set(r["factor_name"] for r in fv_rows)) if fv_rows else []
        if not found_names:
            raise RuntimeError(
                f"No factor data in DB for {factor_names}. "
                "Run factor compute or mining first."
            )
        logger.warning(f"Only found factor data for: {found_names}")
        factor_names = found_names
        fv_rows = query(
            "SELECT instrument, date, factor_name, factor_value FROM factor_values "
            "WHERE factor_name = ANY(%s) AND instrument = ANY(%s)",
            (factor_names, actual_symbols),
        )

    fv_df = pd.DataFrame(fv_rows)
    pivot = fv_df.pivot_table(
        index=["date", "instrument"], columns="factor_name", values="factor_value"
    )

    # Compute IC scores for weighting
    ic_scores: dict[str, float] = {}
    evaluator = None
    if method in ("ic_weight", "ir_weight"):
        from backend.factors.evaluator import FactorEvaluator
        evaluator = FactorEvaluator()
        for fname in factor_names:
            if fname not in pivot.columns:
                continue
            col_data = pivot[[fname]].dropna()
            if col_data.empty or fwd.empty:
                continue
            try:
                result = evaluator.evaluate(col_data, fwd.to_frame())
                if result:
                    fm = result[0]
                    ic_scores[fname] = abs(float(fm.ir if method == "ir_weight" else fm.ic_mean))
            except Exception:
                ic_scores[fname] = 0.0

    # Combine factors
    available_cols = [c for c in factor_names if c in pivot.columns]
    composite = combine_factors(pivot[available_cols], ic_scores=ic_scores, method=method)
    logger.info(f"Combined {len(available_cols)} factors (method={method})")

    # Build price map from bar data
    bar_df_indexed = bar_df.set_index(["date", "symbol"]).sort_index()

    # Portfolio backtest
    portfolio = Portfolio(initial_capital=initial_capital)
    cost_model = {"cost_rate": 0.001}
    portfolio_values = []
    all_dates = sorted(composite.index.get_level_values(0).unique())

    if start_date:
        all_dates = [d for d in all_dates if str(d) >= start_date]
    if end_date:
        all_dates = [d for d in all_dates if str(d) <= end_date]

    for date in all_dates:
        portfolio.on_new_day(str(date))

        signals = composite.loc[date].dropna() if date in composite.index.get_level_values(0) else pd.Series(dtype=float)
        if signals.empty:
            continue

        # Get prices for this date
        date_bars = bar_df[bar_df["date"] == date]
        price_map = {}
        for _, row in date_bars.iterrows():
            price_map[row["symbol"]] = row["close"]

        # Pick top-N stocks
        top_stocks = signals.nlargest(top_n).index.tolist()

        # Sell positions not in target
        for symbol in list(portfolio.positions.keys()):
            if portfolio.positions[symbol].quantity > 0 and symbol not in top_stocks:
                if portfolio.positions[symbol].can_sell():
                    price = price_map.get(symbol, 0)
                    if price > 0:
                        portfolio.sell(symbol, portfolio.positions[symbol].quantity, price, cost_model, str(date))

        # Buy target stocks with equal dollar allocation
        if top_stocks:
            alloc_capital = portfolio.cash * 0.95
            per_stock = alloc_capital / len(top_stocks)
            for symbol in top_stocks:
                price = price_map.get(symbol, 0)
                if price > 0:
                    shares = int(per_stock / price)
                    portfolio.buy(symbol, shares, price, cost_model, str(date))

        # Mark to market
        value = portfolio.compute_market_value(price_map)
        portfolio_values.append({"date": str(date), "value": value})

    # Compute metrics
    if len(portfolio_values) < 10:
        return {"status": "insufficient_data", "days": len(portfolio_values)}

    pv = pd.DataFrame(portfolio_values)
    pv["date"] = pd.to_datetime(pv["date"])
    pv = pv.set_index("date").sort_index()
    pv["daily_return"] = pv["value"].pct_change()

    returns = pv["daily_return"].dropna()
    n_days = len(returns)
    total_return = float((1 + returns).prod() - 1)
    ann_return = float(((1 + returns).prod() ** (252 / n_days) - 1)) if n_days > 0 else 0.0
    sharpe = float(returns.mean() / (returns.std() + 1e-8) * (252 ** 0.5))
    cum = (1 + returns).cumprod()
    drawdown = (cum / cum.cummax() - 1)
    max_dd = float(drawdown.min())
    win_rate = float((returns > 0).mean())

    # Get recent signals
    recent_signals = []
    for date in all_dates[-5:]:
        if date not in composite.index.get_level_values(0):
            continue
        sig = composite.loc[date].dropna()
        top = sig.nlargest(top_n)
        recent_signals.append({
            "date": str(date),
            "stocks": [{"symbol": s, "score": round(float(v), 4)} for s, v in top.items()],
        })

    result = {
        "status": "completed",
        "factors_used": available_cols,
        "combination_method": method,
        "top_n": top_n,
        "initial_capital": initial_capital,
        "metrics": {
            "total_return": round(total_return, 4),
            "annual_return": round(ann_return, 4),
            "sharpe_ratio": round(sharpe, 4),
            "max_drawdown": round(max_dd, 4),
            "win_rate": round(win_rate, 4),
            "trading_days": n_days,
        },
        "portfolio_value": pv.reset_index().to_dict(orient="records")[-20:],
        "recent_signals": recent_signals,
        "trade_count": len(portfolio.trade_log),
    }

    logger.info(f"\n{'='*60}")
    logger.info(f"Portfolio Backtest Results:")
    logger.info(f"{'='*60}")
    logger.info(f"  Total Return:    {total_return:+.2%}")
    logger.info(f"  Annual Return:   {ann_return:+.2%}")
    logger.info(f"  Sharpe Ratio:    {sharpe:+.2f}")
    logger.info(f"  Max Drawdown:    {max_dd:.2%}")
    logger.info(f"  Win Rate:        {win_rate:.2%}")
    logger.info(f"  Trading Days:    {n_days}")
    logger.info(f"  Total Trades:    {len(portfolio.trade_log)}")

    return result


# ── Step 4: Output strategy config for frontend deployment ─────────────

def output_strategy_config(
    backtest_result: dict,
    top_factors: list,
    stock_pool: str = "",
    symbols: list[str] | None = None,
) -> dict:
    """Print strategy config for frontend paper trading deployment.

    The user should take this config and create a paper account via
    the frontend UI (模拟盘管理 page).
    """
    metrics = backtest_result.get("metrics", {})
    factors_used = backtest_result.get("factors_used", [])
    recent = backtest_result.get("recent_signals", [])

    # Build strategy config
    config = {
        "factors_used": factors_used,
        "combination_method": backtest_result.get("combination_method", "ic_weight"),
        "top_n": backtest_result.get("top_n", 5),
        "initial_capital": backtest_result.get("initial_capital", 1_000_000.0),
        "stock_pool": stock_pool,
        "symbols": symbols[:500] if symbols else [],
        "backtest_metrics": metrics,
    }

    if recent:
        config["latest_signals"] = recent[-5:]

    print(f"\n{'='*60}")
    print("Strategy Config (for frontend 模拟盘 deployment)")
    print(f"{'='*60}")
    print(f"  Factors:           {', '.join(factors_used)}")
    print(f"  Method:            {config['combination_method']}")
    print(f"  Hold Top-N:        {config['top_n']} stocks")
    print(f"  Initial Capital:   {config['initial_capital']:,.0f}")
    print(f"  Stock Pool:        {stock_pool or 'all'} ({len(config['symbols'])} symbols)")
    print(f"")
    print(f"  Backtest Metrics:")
    print(f"    Annual Return:   {metrics.get('annual_return', 0):+.2%}")
    print(f"    Sharpe Ratio:    {metrics.get('sharpe_ratio', 0):+.2f}")
    print(f"    Max Drawdown:    {metrics.get('max_drawdown', 0):.2%}")
    print(f"    Win Rate:        {metrics.get('win_rate', 0):.2%}")

    if recent:
        latest = recent[-1]
        print(f"")
        print(f"  Latest Target Positions ({latest['date']}):")
        for s in latest.get("stocks", []):
            print(f"    {s['symbol']:10s}  score={s['score']:.4f}")

    # Output full JSON for copy-paste
    config_path = Path("/tmp/af_strategy_config.json")
    with open(config_path, "w") as f:
        json.dump(config, f, indent=2, ensure_ascii=False, default=str)
    print(f"")
    print(f"  Config saved to:   {config_path}")

    return config


# ── Main pipeline ──────────────────────────────────────────────────────

def run_pipeline(args: argparse.Namespace):
    """Execute the full factor pipeline."""

    print("\n" + "=" * 60)
    print("AlphaForge Factor Pipeline")
    print("=" * 60)

    # ── Step 0: Load data ─────────────────────────────────────────────
    print("\n[Step 0] Loading data...")

    symbols = None
    if args.stock_pool:
        from backend.core.db import query
        pool_rows = query(
            "SELECT symbols FROM stock_pools WHERE id = %s OR name = %s",
            (args.stock_pool, args.stock_pool),
        )
        if pool_rows:
            symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []
            logger.info(f"Stock pool '{args.stock_pool}': {len(symbols)} symbols")
        else:
            logger.warning(f"Stock pool '{args.stock_pool}' not found, using all symbols")

    bar_df = load_bar_data(symbols, args.start_date, args.end_date)
    fwd = build_forward_returns(bar_df)

    all_symbols = sorted(bar_df["symbol"].unique().tolist())

    # ── Step 1: Factor mining (optional) ──────────────────────────────
    mined_factors = None
    if not args.skip_mining:
        print(f"\n[Step 1] Mining factors (min_abs_ic={args.min_abs_ic}, min_ir={args.min_ir})...")
        mined_factors = run_factor_mining(
            bar_df, fwd,
            min_abs_ic=args.min_abs_ic,
            min_ir=args.min_ir,
            min_symbols=args.min_symbols,
        )
    else:
        print("\n[Step 1] Skipping factor mining (--skip-mining)")

    # ── Step 2: Evaluation + screening ────────────────────────────────
    print(f"\n[Step 2] Evaluating & screening factors...")
    top_factors = evaluate_and_screen(
        bar_df, fwd,
        mined_factors=mined_factors,
        min_abs_ic=args.screen_min_ic,
        min_ir=args.screen_min_ir,
        min_monotonicity=args.screen_min_mono,
        top_k=args.top_k,
    )

    if not top_factors:
        logger.error("No factors passed screening. Try relaxing thresholds (--screen-min-ic, --screen-min-ir).")
        sys.exit(1)

    # ── Step 3: Portfolio backtest ────────────────────────────────────
    print(f"\n[Step 3] Building portfolio and backtesting...")
    backtest_result = build_and_backtest_portfolio(
        top_factors,
        bar_df, fwd,
        symbols=all_symbols,
        method=args.combination_method,
        top_n=args.top_n,
        initial_capital=args.capital,
        start_date=args.start_date,
        end_date=args.end_date,
    )

    if backtest_result.get("status") == "insufficient_data":
        logger.error("Insufficient data for backtest. Check date range and factor coverage.")
        sys.exit(1)

    # ── Step 4: Output strategy config for frontend ───────────────────
    print(f"\n[Step 4] Generating strategy config...")
    strategy_config = output_strategy_config(
        backtest_result,
        top_factors,
        stock_pool=args.stock_pool,
        symbols=all_symbols,
    )
    logger.info(f"\nTo deploy: go to frontend 模拟盘管理 page, create a new account, "
                f"and configure with the output above.")

    # ── Summary ───────────────────────────────────────────────────────
    print("\n" + "=" * 60)
    print("Pipeline Complete")
    print("=" * 60)

    metrics = backtest_result.get("metrics", {})
    print(f"  Factors used:      {', '.join(backtest_result.get('factors_used', []))}")
    print(f"  Annual Return:     {metrics.get('annual_return', 0):+.2%}")
    print(f"  Sharpe Ratio:      {metrics.get('sharpe_ratio', 0):+.2f}")
    print(f"  Max Drawdown:      {metrics.get('max_drawdown', 0):.2%}")
    print(f"  Strategy Config:   /tmp/af_strategy_config.json")

    return {
        "backtest": backtest_result,
        "strategy_config": strategy_config,
        "top_factors": [
            fm["factor"] if isinstance(fm, dict) else fm.factor
            for fm in top_factors
        ],
    }


def main():
    parser = argparse.ArgumentParser(
        description="AlphaForge Factor Pipeline: mining → screening → backtest → strategy output",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    # Data selection
    data_grp = parser.add_argument_group("Data Selection")
    data_grp.add_argument("--stock-pool", type=str, default="", help="Stock pool ID or name (empty = all)")
    data_grp.add_argument("--start-date", type=str, default="", help="Backtest start date (YYYY-MM-DD)")
    data_grp.add_argument("--end-date", type=str, default="", help="Backtest end date (YYYY-MM-DD)")

    # Mining
    mining_grp = parser.add_argument_group("Factor Mining")
    mining_grp.add_argument("--skip-mining", action="store_true", help="Skip factor mining, use existing factors")
    mining_grp.add_argument("--min-abs-ic", type=float, default=0.015, help="Min absolute IC for mining pass")
    mining_grp.add_argument("--min-ir", type=float, default=0.1, help="Min IR for mining pass")
    mining_grp.add_argument("--min-symbols", type=int, default=50, help="Min symbols for mining")

    # Screening
    screen_grp = parser.add_argument_group("Factor Screening")
    screen_grp.add_argument("--top-k", type=int, default=10, help="Number of top factors to select")
    screen_grp.add_argument("--screen-min-ic", type=float, default=0.02, help="Min |IC| for screening")
    screen_grp.add_argument("--screen-min-ir", type=float, default=0.3, help="Min IR for screening")
    screen_grp.add_argument("--screen-min-mono", type=float, default=0.3, help="Min monotonicity for screening")

    # Portfolio
    port_grp = parser.add_argument_group("Portfolio Construction")
    port_grp.add_argument("--combination-method", type=str, default="ic_weight",
                          choices=["equal_weight", "ic_weight", "ir_weight"],
                          help="Factor combination method")
    port_grp.add_argument("--top-n", type=int, default=5, help="Number of stocks to hold")
    port_grp.add_argument("--capital", type=float, default=1_000_000.0, help="Initial capital")

    args = parser.parse_args()
    result = run_pipeline(args)
    return result


if __name__ == "__main__":
    main()
