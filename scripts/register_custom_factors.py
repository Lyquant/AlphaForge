"""Register and compute A-share optimized custom factors.

This script:
1. Registers 24 custom factors covering momentum, reversal, volatility, volume, quality, value
2. Computes each factor using the backend pipeline
3. Evaluates IC and reports top performers

Usage: DEV_MODE=true /opt/miniconda3/envs/af-backend/bin/python scripts/register_custom_factors.py
"""

import sys
import os
import json
import time
import uuid
import gc
import warnings
from datetime import datetime, date

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["DEV_MODE"] = "true"

warnings.filterwarnings("ignore")

# ── Custom Factor Definitions ────────────────────────────────────────────

CUSTOM_FACTORS = [
    # Momentum factors
    {
        "name": "momentum_risk_adj_20",
        "category": "Momentum",
        "description": "Risk-adjusted 20-day momentum: 20d return / 20d volatility",
        "formula": "ret_20 / vol_20",
    },
    {
        "name": "momentum_40",
        "category": "Momentum",
        "description": "40-day rate of change — medium-term A-share momentum sweet spot",
        "formula": "close / delay(close, 40) - 1",
    },
    {
        "name": "momentum_ma_cross_5_20",
        "category": "Momentum",
        "description": "MA(5)/MA(20) crossover ratio — trend following signal",
        "formula": "MA(5) / MA(20) - 1",
    },
    {
        "name": "momentum_ma_cross_10_30",
        "category": "Momentum",
        "description": "MA(10)/MA(30) crossover — medium-term trend strength",
        "formula": "MA(10) / MA(30) - 1",
    },
    {
        "name": "momentum_ewm_cross_10_30",
        "category": "Momentum",
        "description": "EMA(10)/EMA(30) exponential crossover — smoother trend signal",
        "formula": "EMA(10) / EMA(30) - 1",
    },
    # Reversal factors
    {
        "name": "reversal_volume_weighted_5",
        "category": "Reversal",
        "description": "Volume-weighted 5d reversal — stronger when volume confirms",
        "formula": "-ROC(5) * (Vol / VolMA20)",
    },
    {
        "name": "reversal_intraday_extreme",
        "category": "Reversal",
        "description": "Intraday extreme reversal: close near low after open high",
        "formula": "-daily_ret * (close-low)/(high-low)",
    },
    {
        "name": "reversal_week_20",
        "category": "Reversal",
        "description": "20d reversal amplified by proximity to range extremes",
        "formula": "-ROC(20) * (1 - range_position)",
    },
    {
        "name": "reversal_gap_1",
        "category": "Reversal",
        "description": "Overnight gap reversal — gap fill signal",
        "formula": "overnight_ret * intraday_ret",
    },
    # Volatility factors
    {
        "name": "cv_volatility_20",
        "category": "Volatility",
        "description": "Coefficient of variation — low CV = stable = quality signal",
        "formula": "std(close,20) / mean(close,20)",
    },
    {
        "name": "vol_inverse_10",
        "category": "Volatility",
        "description": "Inverse 10d volatility — stability score for quality screening",
        "formula": "1 / std(returns,10)",
    },
    {
        "name": "vol_range_10",
        "category": "Volatility",
        "description": "10-day high-low range relative to close (normalized volatility)",
        "formula": "(max_high_10 - min_low_10) / close",
    },
    {
        "name": "vol_variance_ratio_5_20",
        "category": "Volatility",
        "description": "Variance ratio — volatility regime change detection",
        "formula": "var(returns,5) / var(returns,20)",
    },
    # Volume factors
    {
        "name": "volume_surge_3",
        "category": "Volume",
        "description": "Ultra-short volume surge relative to 3-day MA",
        "formula": "Vol / MA(Vol, 3)",
    },
    {
        "name": "volume_divergence_10",
        "category": "Volume",
        "description": "Negative price-volume correlation over 10d — divergence signal",
        "formula": "-corr(close, volume, 10)",
    },
    {
        "name": "volume_divergence_20",
        "category": "Volume",
        "description": "Negative price-volume correlation over 20d — longer divergence",
        "formula": "-corr(close, volume, 20)",
    },
    {
        "name": "dollar_volume_trend_20",
        "category": "Volume",
        "description": "Dollar volume trend: 20d / 60d avg dollar volume - 1",
        "formula": "dv_20 / dv_60 - 1",
    },
    # Quality factors
    {
        "name": "quality_stability_20",
        "category": "Quality",
        "description": "Price stability: negative 20d return volatility (quality premium)",
        "formula": "-std(returns, 20)",
    },
    {
        "name": "quality_up_volume_ratio_20",
        "category": "Quality",
        "description": "Up-volume / down-volume ratio over 20 days",
        "formula": "sum(up_vol, 20) / sum(down_vol, 20)",
    },
    # Value factors
    {
        "name": "value_range_position_20",
        "category": "Value",
        "description": "Price position in 20-day range (0=near low, 1=near high)",
        "formula": "(close - min_20) / (max_20 - min_20)",
    },
    {
        "name": "value_range_position_40",
        "category": "Value",
        "description": "Price position in 40-day range (broader value perspective)",
        "formula": "(close - min_40) / (max_40 - min_40)",
    },
    # Combined / Specialty factors
    {
        "name": "combo_mom_rev_10_5",
        "category": "Combined",
        "description": "Momentum x Reversal interaction for A-share dual nature",
        "formula": "rank(ret_10) * rank(-ret_5)",
    },
    {
        "name": "combo_breakout_20",
        "category": "Combined",
        "description": "Close relative to 20d high — breakout proximity signal",
        "formula": "close / max_high_20 - 1",
    },
    {
        "name": "serial_correlation_5",
        "category": "Momentum",
        "description": "5-day return serial correlation — momentum persistence measure",
        "formula": "corr(ret, lag(ret, 1), 5)",
    },
]


def register_factors():
    """Register all custom factors in factor_registry."""
    from backend.core.db import query, execute

    registered = []
    for f in CUSTOM_FACTORS:
        name = f["name"]
        existing = query("SELECT factor_id FROM factor_registry WHERE factor_name = %s", (name,))
        if existing:
            print(f"  ALREADY EXISTS: {name}")
            registered.append({"factor_name": name, "id": existing[0]["factor_id"]})
            continue

        factor_id = f"FAC-{uuid.uuid4().hex[:8].upper()}"
        source_detail = json.dumps({
            "source_type": "custom_ashare",
            "formula": f["formula"],
            "registered_at": datetime.now().isoformat(),
            "registered_by": "script",
        })
        execute(
            "INSERT INTO factor_registry (factor_id, factor_name, category, description, source, source_detail) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (factor_id, name, f["category"], f["description"], "custom_ashare", source_detail),
        )
        print(f"  REGISTERED: {name} ({f['category']}) — {f['description']}")
        registered.append({"factor_name": name, "id": factor_id})

    return registered


def compute_all_custom_factors():
    """Compute all custom factors and their IC values."""
    from backend.core.db import query as db_query, execute as db_execute
    from backend.factors.routes_compute import _compute_one_factor

    print("\n=== Loading bar data ===")
    rows = db_query(
        "SELECT symbol, date, open, high, low, close, volume, amount, adjusted_close "
        "FROM daily_bars ORDER BY symbol, date"
    )
    if not rows:
        print("ERROR: No bar data found")
        return None

    bars_df = pd.DataFrame(rows).set_index(["date", "symbol"]).sort_index()
    all_dates = bars_df.index.get_level_values(0).unique()
    all_symbols_list = bars_df.index.get_level_values(1).unique().tolist()
    n_dates, n_symbols = len(all_dates), len(all_symbols_list)
    print(f"Loaded {n_dates:,} dates x {n_symbols:,} symbols")

    # Build numpy arrays
    cols = {}
    for col in ["open", "high", "low", "volume"]:
        cols[col] = bars_df[col].unstack(level="symbol").values.astype(np.float64)
    if "adjusted_close" in bars_df.columns:
        adj = bars_df["adjusted_close"].unstack(level="symbol")
        cols["close"] = adj.values.astype(np.float64) if adj.notna().sum().sum() > 0 else bars_df["close"].unstack(level="symbol").values.astype(np.float64)
    else:
        cols["close"] = bars_df["close"].unstack(level="symbol").values.astype(np.float64)
    if "amount" in bars_df.columns:
        cols["amount"] = bars_df["amount"].unstack(level="symbol").values.astype(np.float64)

    del rows, bars_df
    gc.collect()

    # Load forward returns for IC
    fwd_rows = db_query("SELECT symbol, date, close FROM daily_bars ORDER BY symbol, date")
    fwd_df = pd.DataFrame(fwd_rows) if fwd_rows else pd.DataFrame()
    if not fwd_df.empty:
        fwd_df["next_close"] = fwd_df.groupby("symbol")["close"].shift(-1)
        fwd_df["forward_return"] = fwd_df["next_close"] / fwd_df["close"] - 1
        ic_fwd = fwd_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]
    else:
        ic_fwd = pd.Series(dtype=float)
    del fwd_rows, fwd_df

    results = []
    factor_names = [f["name"] for f in CUSTOM_FACTORS]

    print(f"\n=== Computing {len(factor_names)} custom factors ===")
    for idx, name in enumerate(factor_names, 1):
        try:
            arr = _compute_one_factor(name, cols)
        except Exception as e:
            print(f"  [{idx}/{len(factor_names)}] {name}: COMPUTE ERROR — {e}")
            continue

        if arr is None or np.all(np.isnan(arr)):
            print(f"  [{idx}/{len(factor_names)}] {name}: ALL NaN — skipped")
            continue

        # Save factor values
        idx_multi = pd.MultiIndex.from_product([all_dates, all_symbols_list], names=["date", "instrument"])
        series = pd.Series(arr.flatten(), index=idx_multi)
        df = pd.DataFrame({name: series}, index=idx_multi)
        df.index.names = ["date", "instrument"]

        # Delete existing values first, then insert
        db_execute("DELETE FROM factor_values WHERE factor_name = %s", (name,))
        # Batch insert
        batch_size = 50000
        values = df.dropna().reset_index()
        if len(values) == 0:
            print(f"  [{idx}/{len(factor_names)}] {name}: No valid values — skipped")
            continue

        total_rows = 0
        for start in range(0, len(values), batch_size):
            batch = values.iloc[start:start + batch_size]
            placeholders = ",".join(["(%s,%s,%s,%s)"] * len(batch))
            flat_params = []
            for _, row in batch.iterrows():
                flat_params.extend([name, row["instrument"], str(row["date"]).split()[0], float(row[name])])
            db_execute(
                f"INSERT INTO factor_values (factor_name, instrument, date, factor_value) VALUES {placeholders}",
                tuple(flat_params),
            )
            total_rows += len(batch)

        # Compute IC
        fv_series = values.set_index(["date", "instrument"])[name]
        from scipy.stats import spearmanr

        aligned = pd.DataFrame({"factor": fv_series, "fwd": ic_fwd}).dropna()
        dates_unique = aligned.index.get_level_values("date").unique()
        ics = []
        for d in dates_unique:
            day_data = aligned.loc[(slice(d, d), slice(None)), :]
            if len(day_data) < 10:
                continue
            try:
                ic_val, _ = spearmanr(day_data["factor"], day_data["fwd"])
                if not np.isnan(ic_val):
                    ics.append(ic_val)
            except Exception:
                continue

        if ics:
            ic_arr = np.array(ics)
            ic_mean = float(np.mean(ic_arr))
            ic_std = float(np.std(ic_arr))
            ic_ir = float(np.mean(ic_arr) / (np.std(ic_arr) + 1e-12)) if ic_std > 0 else 0.0
            ic_pos = float(np.mean(ic_arr > 0))

            # Save IC metrics
            db_execute(
                "INSERT INTO factor_ic_metrics (factor_name, stock_pool, ic_mean, ic_std, ic_ir, ic_positive_ratio, symbol_count, date_count, computed_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW()) "
                "ON CONFLICT (factor_name, stock_pool) DO UPDATE SET "
                "ic_mean=EXCLUDED.ic_mean, ic_std=EXCLUDED.ic_std, ic_ir=EXCLUDED.ic_ir, "
                "ic_positive_ratio=EXCLUDED.ic_positive_ratio, "
                "symbol_count=EXCLUDED.symbol_count, date_count=EXCLUDED.date_count, computed_at=NOW()",
                (name, "all", ic_mean, ic_std, ic_ir, ic_pos, len(all_symbols_list), len(dates_unique)),
            )

            # Quality score (0-100)
            quality = min(abs(ic_mean) / 0.1, 1.0) * 30 + min(abs(ic_ir) / 2.0, 1.0) * 30 + min(ic_pos, 1.0) * 40

            results.append({
                "factor_name": name,
                "ic_mean": round(ic_mean, 4),
                "ic_std": round(ic_std, 4),
                "ic_ir": round(ic_ir, 3),
                "ic_positive_ratio": round(ic_pos, 4),
                "n_dates": len(dates_unique),
                "n_symbols": len(all_symbols_list),
                "quality_score": round(quality, 1),
            })
            print(f"  [{idx}/{len(factor_names)}] {name}: IC={ic_mean:.4f}, IR={ic_ir:.3f}, {ic_pos*100:.1f}%+, {total_rows:,} rows")
        else:
            print(f"  [{idx}/{len(factor_names)}] {name}: No IC computed, {total_rows:,} rows")
            results.append({
                "factor_name": name,
                "ic_mean": 0.0,
                "ic_ir": 0.0,
                "ic_positive_ratio": 0.0,
                "n_dates": 0,
                "n_symbols": 0,
                "quality_score": 0.0,
                "note": "No IC data (insufficient observations)",
            })

        del arr, series, df, values, fv_series
        gc.collect()

    return results


def print_results(results):
    """Print factor results sorted by absolute IC."""
    if not results:
        print("\nNo results to report.")
        return

    print(f"\n{'='*100}")
    print(f"RESULTS: {len(results)} Custom Factors Evaluated")
    print(f"{'='*100}")

    # Sort by |IC| descending
    sorted_results = sorted(results, key=lambda r: abs(r["ic_mean"]), reverse=True)

    print(f"\n{'Rank':<5} {'Factor Name':<32} {'IC':<9} {'IR':<8} {'IC+%':<8} {'Quality':<9} {'Dates':<7} {'Symbols':<8}")
    print(f"{'-'*5} {'-'*32} {'-'*9} {'-'*8} {'-'*8} {'-'*9} {'-'*7} {'-'*8}")

    for rank, r in enumerate(sorted_results, 1):
        abs_ic = abs(r["ic_mean"])
        ic_str = f"{r['ic_mean']:.4f}"
        if abs_ic > 0.03:
            ic_str += "*"  # Meeting target
        print(f"{rank:<5} {r['factor_name']:<32} {ic_str:<9} {r['ic_ir']:<8} {r['ic_positive_ratio']*100:<7.1f}% {r['quality_score']:<9.1f} {r['n_dates']:<7} {r['n_symbols']:<8}")

    # Count factors meeting IC > 0.03 target
    above_target = [r for r in sorted_results if abs(r["ic_mean"]) > 0.03]
    print(f"\nSummary: {len(above_target)}/{len(results)} factors meet IC > 0.03 target")
    print(f"Best IC: {sorted_results[0]['factor_name']} (IC={sorted_results[0]['ic_mean']})")
    print(f"Best Quality: {max(sorted_results, key=lambda r: r['quality_score'])['factor_name']} ({max(sorted_results, key=lambda r: r['quality_score'])['quality_score']})")

    # Print top 10
    print(f"\n{'='*100}")
    print(f"TOP 10 FACTORS BY ABSOLUTE IC")
    print(f"{'='*100}")
    print(f"{'Rank':<5} {'Factor Name':<32} {'Category':<15} {'IC':<9} {'IR':<8} {'IC+%':<8}")
    print(f"{'-'*5} {'-'*32} {'-'*15} {'-'*9} {'-'*8} {'-'*8}")

    for rank, r in enumerate(sorted_results[:10], 1):
        cat = next((f["category"] for f in CUSTOM_FACTORS if f["name"] == r["factor_name"]), "?")
        print(f"{rank:<5} {r['factor_name']:<32} {cat:<15} {r['ic_mean']:<9.4f} {r['ic_ir']:<8.3f} {r['ic_positive_ratio']*100:<7.1f}%")

    return sorted_results


def main():
    print("=" * 80)
    print("A-SHARE OPTIMIZED CUSTOM FACTOR REGISTRATION & COMPUTATION")
    print("=" * 80)
    print(f"Start time: {datetime.now().isoformat()}")
    print(f"Total factors: {len(CUSTOM_FACTORS)}")
    print(f"\nCategories: ")
    cats = {}
    for f in CUSTOM_FACTORS:
        cats[f["category"]] = cats.get(f["category"], 0) + 1
    for cat, count in cats.items():
        print(f"  {cat}: {count} factors")
    print()

    # Phase 1: Register
    print("Phase 1: Registering factors...")
    registered = register_factors()
    print(f"Registered {len(registered)} factors\n")

    # Phase 2: Compute
    print("Phase 2: Computing factors and IC...")
    start = time.time()
    results = compute_all_custom_factors()
    elapsed = time.time() - start
    print(f"\nComputation completed in {elapsed:.1f}s")

    # Phase 3: Print results
    if results:
        sorted_results = print_results(results)

    print(f"\nDone at {datetime.now().isoformat()}")


if __name__ == "__main__":
    main()
