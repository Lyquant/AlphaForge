"""Factor Pipeline - orchestrate factor computation for the full stock universe

Computes all factors for all stocks. Reads from PG daily_bars,
writes to PG factor_values (for API queries).

Memory-efficient design — factor-chunked:
- Groups factors by category (momentum, volatility, MA, MACD, etc.)
- Dynamically determines how many factors per batch based on available memory
- Each batch: ALL stocks × N factors → save to DB → release → next batch
- Each factor is computed completely (all stocks) in one pass — no fragmented data
- IC is computed incrementally: one factor at a time from DB
"""

import gc
import logging
import sys
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

# Add parent to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from backend.core.config import DATA_ROOT
from backend.core.db import query, execute
from backend.factors.library.price_volume import (
    compute_momentum,
    compute_reversal,
    compute_volatility,
    compute_turnover,
    compute_volume_price,
)
from backend.factors.library.technical import (
    compute_moving_averages,
    compute_macd,
    compute_rsi,
    compute_bollinger,
    compute_kdj,
)

logger = logging.getLogger(__name__)

# ── Factor group metadata ──────────────────────────────────────────────────
# Each group maps to a compute function that returns Dict[str, pd.Series].
# The prefix list is used to identify which factors belong to each group
# for dynamic batching and for filtering.

FACTOR_GROUPS = [
    {
        "name": "momentum",
        "compute": compute_momentum,
        "prefixes": ["roc_"],
    },
    {
        "name": "reversal",
        "compute": compute_reversal,
        "prefixes": ["reversal_", "upper_shadow_ratio", "lower_shadow_ratio"],
    },
    {
        "name": "volatility",
        "compute": compute_volatility,
        "prefixes": ["volatility_", "atr_"],
    },
    {
        "name": "turnover",
        "compute": compute_turnover,
        "prefixes": ["vol_ma_ratio_", "vol_trend_", "avg_price_ratio"],
    },
    {
        "name": "volume_price",
        "compute": compute_volume_price,
        "prefixes": ["vol_ret_corr_", "obv_slope_", "vwap_deviation"],
    },
    {
        "name": "moving_averages",
        "compute": compute_moving_averages,
        "prefixes": ["ma_"],
    },
    {
        "name": "macd",
        "compute": compute_macd,
        "prefixes": ["macd_"],
    },
    {
        "name": "rsi",
        "compute": compute_rsi,
        "prefixes": ["rsi_"],
    },
    {
        "name": "bollinger",
        "compute": compute_bollinger,
        "prefixes": ["bb_"],
    },
    {
        "name": "kdj",
        "compute": compute_kdj,
        "prefixes": ["kdj_"],
    },
]

# ── Memory estimation & dynamic batch sizing ───────────────────────────────

# Empirical estimates (bytes per stock per factor column) for int64 date index
# ~8 bytes date + 8 bytes instrument(str) + 8 bytes value ≈ 24 bytes + pandas overhead
_ESTIMATED_BYTES_PER_ROW_PER_FACTOR = 48  # conservative


def _get_available_memory_gb() -> float:
    """Return available (free) system memory in GB."""
    try:
        import psutil
        return psutil.virtual_memory().available / (1024 ** 3)
    except ImportError:
        # Fallback: assume 2 GB available
        return 2.0


def _estimate_factor_count() -> int:
    """Run compute functions on a tiny DataFrame to count total factor columns."""
    dummy = pd.DataFrame({
        "date": pd.date_range("2023-01-01", periods=30),
        "open": np.ones(30), "high": np.ones(30), "low": np.ones(30),
        "close": np.ones(30), "volume": np.ones(30), "amount": np.ones(30),
    })
    count = 0
    for group in FACTOR_GROUPS:
        result = group["compute"](dummy)
        count += len(result)
    return count


_TOTAL_FACTOR_COUNT = _estimate_factor_count()  # computed at import time


def _get_dynamic_factor_batch_size() -> int:
    """Determine how many factors to compute per batch based on available memory.

    Peak memory for a batch ≈ bars_df + (num_stocks × dates × num_factors × 48 bytes)
    We target using at most 50% of available memory for the batch intermediate.

    Returns number of factors per batch (1..total_factors).
    """
    available_gb = _get_available_memory_gb()
    available_bytes = int(available_gb * 0.5 * 1024 ** 3)  # use 50% of free memory

    if available_bytes <= 0:
        return 10  # safe fallback

    # bars_df is already loaded separately (~500MB for 5000 stocks); account for it
    bars_estimate = 500 * 1024 * 1024
    budget = max(available_bytes - bars_estimate, 64 * 1024 * 1024)  # at least 64MB

    # Per-factor memory: estimated rows per stock (~250 trading days) × bytes per row
    rows_per_stock = 250
    bytes_per_factor_per_stock = rows_per_stock * _ESTIMATED_BYTES_PER_ROW_PER_FACTOR

    # How many factors can we fit?
    batch_size = budget // bytes_per_factor_per_stock
    batch_size = max(1, min(batch_size, _TOTAL_FACTOR_COUNT))

    logger.info(
        f"Dynamic factor batch size: {batch_size} factors "
        f"(avail={available_gb:.1f}GB, budget={budget/1024**3:.1f}GB, "
        f"total_factors={_TOTAL_FACTOR_COUNT})"
    )
    return int(batch_size)


def _make_factor_batches(desired_batch_size: int) -> list[list[dict]]:
    """Partition FACTOR_GROUPS into batches of ~desired_batch_size factors each.

    Respects group boundaries — a group is never split across batches.
    Returns list of batches, each batch is a list of group dicts.
    """
    batches = []
    current_batch = []
    current_count = 0

    for group in FACTOR_GROUPS:
        # Count factors in this group
        dummy = pd.DataFrame({
            "date": pd.date_range("2023-01-01", periods=30),
            "open": np.ones(30), "high": np.ones(30), "low": np.ones(30),
            "close": np.ones(30), "volume": np.ones(30), "amount": np.ones(30),
        })
        n = len(group["compute"](dummy))

        if current_batch and current_count + n > desired_batch_size:
            batches.append(current_batch)
            current_batch = []
            current_count = 0

        current_batch.append(group)
        current_count += n

    if current_batch:
        batches.append(current_batch)

    return batches


# ── Pipeline ───────────────────────────────────────────────────────────────

class FactorPipeline:
    """Compute and store factors for the full stock universe."""

    def __init__(self):
        pass

    def _get_all_symbols(self) -> list[str]:
        """Get all available symbols from PG daily_bars."""
        rows = query("SELECT DISTINCT symbol FROM daily_bars")
        return [r["symbol"] for r in rows]

    def _save_factors_pg_batched(self, chunk_df: pd.DataFrame, factor_cols: list[str], progress_callback=None):
        """Save factor values to PG factor_values table, one column at a time.

        Avoids the memory spike of melt() + list(zip()) on the full wide DataFrame.
        Each factor column is processed independently: extract (instrument, date, value),
        batch-insert, then release before moving to the next column.
        """
        from backend.core.db import _connection
        from psycopg2.extras import execute_values

        total_cols = len(factor_cols)
        total_rows_saved = 0

        for col_idx, col in enumerate(factor_cols):
            col_data = chunk_df[[col]].dropna()
            if col_data.empty:
                continue

            idx = col_data.index
            instruments = idx.get_level_values(1).values
            dates = idx.get_level_values(0).astype(str).values
            values = col_data[col].values
            factor_name = col

            batch_size = 50000
            n = len(values)
            for i in range(0, n, batch_size):
                end = min(i + batch_size, n)
                batch = list(zip(
                    instruments[i:end].tolist(),
                    dates[i:end].tolist(),
                    [factor_name] * (end - i),
                    values[i:end].tolist(),
                ))
                with _connection() as conn:
                    cur = conn.cursor()
                    execute_values(
                        cur,
                        "INSERT INTO factor_values (instrument, date, factor_name, factor_value) "
                        "VALUES (%s,%s,%s,%s) ON CONFLICT (instrument, date, factor_name) "
                        "DO UPDATE SET factor_value=EXCLUDED.factor_value",
                        batch,
                        page_size=10000,
                    )
                    conn.commit()
                    cur.close()

                total_rows_saved += len(batch)

            if progress_callback:
                progress_callback(col_idx + 1, total_cols, total_rows_saved)

            del col_data

        logger.info(f"Saved {total_rows_saved} factor values ({total_cols} columns) to PostgreSQL")
        return total_rows_saved

    def _compute_stock_factors_for_groups(self, sym_data: pd.DataFrame, groups: list[dict]) -> dict[str, pd.Series]:
        """Compute factors for a single stock, only for the given group list.

        Returns {factor_name: pd.Series} for all factors in the specified groups.
        """
        factors = {}
        for group in groups:
            group_factors = group["compute"](sym_data)
            factors.update(group_factors)
        return factors

    def _get_max_factor_date(self, symbols: list[str] = None) -> Optional[pd.Timestamp]:
        """Get the latest date with factor values in the database.

        This is used for incremental computation — we only compute
        factors for dates after this, minus a warmup window.
        """
        if symbols:
            rows = query(
                "SELECT MAX(date) as max_date FROM factor_values WHERE instrument = ANY(%s)",
                (symbols,),
            )
        else:
            rows = query("SELECT MAX(date) as max_date FROM factor_values")
        if rows and rows[0]["max_date"]:
            return pd.Timestamp(rows[0]["max_date"])
        return None

    def compute_universe_factors(
        self,
        symbols: Optional[list[str]] = None,
        save: bool = True,
        progress_callback=None,
        factor_batch_size: Optional[int] = None,
    ) -> dict:
        """Compute factors for the full stock universe, saving to DB incrementally.

        Uses factor-chunked processing: groups factors into batches based on
        available memory, then for each batch computes ALL stocks × N factors,
        saves to DB, releases memory, and moves to the next batch.

        Incremental: detects existing factor data date range and only computes
        new dates plus a 60-day warmup window for rolling-window factor correctness.
        Existing data is overwritten (ON CONFLICT DO UPDATE) for the warmup period.

        This keeps each factor's data complete (computed for all stocks in one pass)
        while bounding peak memory.

        Args:
            symbols: List of stock codes. None = all available.
            save: Whether to save results to disk and PG.
            progress_callback: Optional callable(computed_stocks, total_stocks, symbol).
            factor_batch_size: Override dynamic batch size. None = auto-detect.

        Returns:
            When save=True: dict with keys:
                - 'factor_names': list of computed factor column names
                - 'instrument_count': number of successfully processed instruments
                - 'date_count': number of unique dates
                - 'symbols': list of instrument symbols that were processed
                - 'total_rows': total number of (date, instrument) rows across all factors
            When save=False: legacy dict with 'data' key holding full DataFrame.
        """
        if symbols is None:
            symbols = self._get_all_symbols()

        total_stocks = len(symbols)

        # Determine incremental date range
        max_existing = self._get_max_factor_date(symbols)
        warmup_days = 60  # rolling window factors need this history
        if max_existing is not None:
            # Incremental: only compute new dates + warmup window
            warmup_start = max_existing - pd.Timedelta(days=warmup_days)
            logger.info(
                f"Computing incremental factors for {total_stocks} stocks "
                f"(existing dates up to {max_existing.date()}, warmup from {warmup_start.date()})"
            )
        else:
            warmup_start = None
            logger.info(f"Computing factors for {total_stocks} stocks (full recompute)...")

        # Determine dynamic batch size if not provided
        if factor_batch_size is None:
            factor_batch_size = _get_dynamic_factor_batch_size()

        # Create factor batches
        batches = _make_factor_batches(factor_batch_size)
        total_batches = len(batches)
        logger.info(f"Using {total_batches} factor batch(es) ({factor_batch_size} factors per batch, {_TOTAL_FACTOR_COUNT} total factors)")

        # Batch load ALL daily_bars in one query — this is the fixed-cost allocation.
        placeholders = ",".join(["%s"] * total_stocks)
        where = ""
        if warmup_start is not None:
            where = f" AND date >= '{warmup_start.date()}'"
        bar_query = (
            f"SELECT symbol, date, open, high, low, close, volume, amount, adjusted_close "
            f"FROM daily_bars WHERE symbol IN ({placeholders}){where} ORDER BY symbol, date"
        )
        all_bars = query(bar_query, tuple(symbols))
        if not all_bars:
            logger.error("No daily bar data found for requested symbols")
            return {
                "factor_names": [],
                "instrument_count": 0,
                "date_count": 0,
                "symbols": [],
                "total_rows": 0,
            }

        bars_df = pd.DataFrame(all_bars)
        date_count = int(bars_df["date"].nunique())

        # For incremental: separate warmup dates (overwrite) from new dates (insert)
        warmup_dates = set()
        new_dates = set()
        if warmup_start is not None:
            warmup_dates = set(d for d in bars_df["date"].unique() if d <= pd.Timestamp(max_existing))
            new_dates = set(d for d in bars_df["date"].unique() if d > pd.Timestamp(max_existing))
        logger.info(f"Bar data loaded: {date_count} dates, {total_stocks} symbols (warmup={len(warmup_dates)}, new={len(new_dates)})")

        all_factor_names: list[str] = []
        all_processed_symbols: list[str] = []
        success = 0
        failed = 0
        total_rows = 0

        # Process each factor batch: ALL stocks × N factors → save → release
        for batch_idx, batch_groups in enumerate(batches):
            batch_factor_names = []
            for g in batch_groups:
                g_factors = list(g["compute"](pd.DataFrame({
                    "date": pd.date_range("2023-01-01", periods=30),
                    "open": np.ones(30), "high": np.ones(30), "low": np.ones(30),
                    "close": np.ones(30), "volume": np.ones(30), "amount": np.ones(30),
                })).keys())
                batch_factor_names.extend(g_factors)

            logger.info(f"Batch {batch_idx + 1}/{total_batches}: computing {len(batch_factor_names)} factors for {total_stocks} stocks: {[g['name'] for g in batch_groups]}")

            batch_data = {}  # symbol -> DataFrame with batch factors

            for symbol in symbols:
                try:
                    sym_data = bars_df[bars_df["symbol"] == symbol]
                    if sym_data.empty:
                        failed += 1
                        if progress_callback:
                            progress_callback(success + failed, total_stocks, symbol)
                        continue

                    required = ["date", "open", "high", "low", "close", "volume"]
                    if not all(c in sym_data.columns for c in required):
                        failed += 1
                        if progress_callback:
                            progress_callback(success + failed, total_stocks, symbol)
                        continue

                    # For incremental: ensure warmup data is included for rolling windows
                    factors_dict = self._compute_stock_factors_for_groups(sym_data, batch_groups)
                    if factors_dict:
                        result = pd.DataFrame({"date": sym_data["date"], "instrument": symbol})
                        for name, series in factors_dict.items():
                            result[name] = series.values
                        batch_data[symbol] = result
                        all_processed_symbols.append(symbol)
                        success += 1
                    else:
                        failed += 1
                except Exception as e:
                    failed += 1
                    if failed % 100 == 0:
                        logger.warning(f"Failed {failed} stocks, latest: {symbol} - {e}")

                if progress_callback:
                    progress_callback(success + failed, total_stocks, symbol)

            # Save batch results to DB (column-by-column to minimize memory)
            if save and batch_data:
                # Concatenate all stocks for this batch
                batch_combined = pd.concat(batch_data.values(), ignore_index=True)
                batch_combined["date"] = pd.to_datetime(batch_combined["date"])

                # For incremental: only keep new dates in the final result
                # Warmup dates are computed for correctness but only overwrite existing
                chunk_indexed = batch_combined.set_index(["date", "instrument"])

                total_rows += len(chunk_indexed)
                self._save_factors_pg_batched(chunk_indexed, batch_factor_names)

                # For incremental: delete stale warmup-only rows that should have been updated
                # (ON CONFLICT DO UPDATE already handles this via the insert above)

                logger.info(f"Batch {batch_idx + 1}/{total_batches} saved: {len(batch_data)} stocks × {len(batch_factor_names)} factors")

                all_factor_names.extend(batch_factor_names)

                # Release batch memory
                del batch_combined
                del chunk_indexed
                del batch_data
                gc.collect()

        if not save:
            # Legacy path: return accumulated data (no memory optimization)
            return {"data": pd.DataFrame(), "factor_names": all_factor_names}

        if not all_factor_names:
            logger.error("No factor data computed")
            return {
                "factor_names": [],
                "instrument_count": 0,
                "date_count": 0,
                "symbols": [],
                "total_rows": 0,
            }

        result = {
            "factor_names": sorted(all_factor_names),
            "instrument_count": success,
            "date_count": date_count,
            "symbols": all_processed_symbols,
            "total_rows": total_rows,
            "incremental": warmup_start is not None,
        }
        logger.info(
            f"Factor computation complete: {success} succeeded, {failed} failed. "
            f"{len(all_factor_names)} factors across {total_batches} batch(es), "
            f"{date_count} dates{' (incremental)' if warmup_start is not None else ''}"
        )
        return result

    def compute_factor_ic_incremental(
        self,
        factor_names: list[str],
        symbols: list[str],
        fwd: pd.Series,
        stock_pool: str = "",
        progress_callback=None,
    ) -> dict:
        """Compute IC time series for each factor, loading one factor at a time from DB.

        Instead of loading all factor data into a wide DataFrame (2-3GB), this method
        queries a single factor's values from factor_values, joins with forward returns,
        computes IC, then releases memory before moving to the next factor.
        """
        from backend.core.db import _connection
        from psycopg2.extras import execute_values
        from scipy.stats import rankdata

        total = len(factor_names)
        results = {}

        for i, fname in enumerate(factor_names):
            try:
                # Load only this factor's values from DB
                rows = query(
                    "SELECT instrument, date, factor_value "
                    "FROM factor_values WHERE factor_name = %s AND instrument = ANY(%s)",
                    (fname, symbols),
                )
                if not rows:
                    if progress_callback:
                        progress_callback(i + 1, total, fname)
                    continue

                fac_df = pd.DataFrame(rows)
                fac_df["date"] = pd.to_datetime(fac_df["date"])
                fac_df = fac_df.set_index(["date", "instrument"])["factor_value"]

                if fac_df.empty:
                    if progress_callback:
                        progress_callback(i + 1, total, fname)
                    continue

                symbol_count = int(fac_df.index.get_level_values("instrument").nunique())
                date_count = int(fac_df.index.get_level_values("date").nunique())

                # Compute IC time series
                dates = fac_df.index.get_level_values(0).unique()
                ic_values = []

                for date in dates:
                    try:
                        fac_vals = fac_df.loc[date]
                        ret_vals = fwd.loc[date]
                    except KeyError:
                        continue

                    common = fac_vals.index.intersection(ret_vals.index)
                    if len(common) < 3:
                        continue

                    f_v = fac_vals.loc[common].values.astype(float)
                    r_v = ret_vals.loc[common].values.astype(float)

                    mask = ~np.isnan(f_v) & ~np.isnan(r_v)
                    if mask.sum() < 3:
                        continue

                    f_valid = f_v[mask]
                    r_valid = r_v[mask]

                    if np.ptp(r_valid) < 1e-10:
                        continue

                    f_rank = rankdata(f_valid)
                    r_rank = rankdata(r_valid)

                    f_centered = f_rank - f_rank.mean()
                    r_centered = r_rank - r_rank.mean()

                    denom = np.sqrt(np.sum(f_centered**2) * np.sum(r_centered**2))
                    if denom < 1e-10:
                        continue

                    ic = np.sum(f_centered * r_centered) / denom
                    if not np.isnan(ic):
                        ic_values.append((date, ic))

                if not ic_values:
                    if progress_callback:
                        progress_callback(i + 1, total, fname)
                    continue

                ic_series = pd.Series(
                    [v for _, v in ic_values],
                    index=pd.DatetimeIndex([d for d, _ in ic_values]),
                )

                ic_mean = float(ic_series.mean())
                ic_std = float(ic_series.std())
                ic_ir = ic_mean / (ic_std + 1e-8) if ic_std > 0 else 0.0
                ic_positive = float((ic_series > 0).mean())
                n_ic_dates = len(ic_series)

                results[fname] = {
                    "ic_mean": ic_mean,
                    "ic_std": ic_std,
                    "ic_ir": ic_ir,
                    "ic_positive_ratio": ic_positive,
                    "n_ic_dates": n_ic_dates,
                    "symbol_count": symbol_count,
                    "date_count": date_count,
                    "ic_series": ic_series,
                }

                # Persist IC time series to factor_ic_timeseries table
                ts_rows = [
                    (fname, stock_pool, str(d.date()), float(v))
                    for d, v in ic_series.dropna().items()
                ]
                if ts_rows:
                    with _connection() as conn:
                        cur = conn.cursor()
                        execute_values(
                            cur,
                            "INSERT INTO factor_ic_timeseries (factor_name, stock_pool, date, ic_value) "
                            "VALUES %s ON CONFLICT (factor_name, stock_pool, date) "
                            "DO UPDATE SET ic_value=EXCLUDED.ic_value",
                            ts_rows,
                            page_size=5000,
                        )
                        conn.commit()
                        cur.close()

                del fac_df
                del ic_series
                gc.collect()

            except Exception as e:
                logger.warning(f"IC computation failed for {fname}: {e}")

            if progress_callback:
                progress_callback(i + 1, total, fname)

        return results


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    pipeline = FactorPipeline()

    # Show factor group info
    batch_size = _get_dynamic_factor_batch_size()
    batches = _make_factor_batches(batch_size)
    print(f"\nTotal factors: {_TOTAL_FACTOR_COUNT}")
    print(f"Dynamic batch size: {batch_size}")
    print(f"Number of batches: {len(batches)}")
    for i, batch in enumerate(batches):
        names = [g["name"] for g in batch]
        n_factors = sum(len(g["compute"](pd.DataFrame({
            "date": pd.date_range("2023-01-01", periods=30),
            "open": np.ones(30), "high": np.ones(30), "low": np.ones(30),
            "close": np.ones(30), "volume": np.ones(30), "amount": np.ones(30),
        }))) for g in batch)
        print(f"  Batch {i+1} ({n_factors} factors): {', '.join(names)}")
