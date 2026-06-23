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
# numpy_compute is the NumPy-native equivalent for fast batch computation.

from backend.factors.library.price_volume_numpy import (
    compute_momentum_numpy, compute_reversal_numpy, compute_volatility_numpy,
    compute_turnover_numpy, compute_volume_price_numpy, compute_custom_research_numpy,
)
from backend.factors.library.technical_numpy import (
    compute_moving_averages_numpy, compute_macd_numpy, compute_rsi_numpy,
    compute_bollinger_numpy, compute_kdj_numpy,
)
from backend.factors.library.fundamental import (
    compute_valuation, compute_size, compute_quality,
    compute_growth, compute_leverage,
)
from backend.factors.library.fundamental_numpy import (
    compute_valuation_numpy, compute_size_numpy, compute_quality_numpy,
    compute_growth_numpy, compute_leverage_numpy,
)
from backend.factors.library.alpha101 import compute_alpha101
from backend.factors.library.alpha101_numpy import compute_alpha101_numpy

FACTOR_GROUPS = [
    {
        "name": "momentum",
        "compute": compute_momentum,
        "numpy_compute": compute_momentum_numpy,
        "prefixes": ["roc_"],
    },
    {
        "name": "reversal",
        "compute": compute_reversal,
        "numpy_compute": compute_reversal_numpy,
        "prefixes": ["reversal_", "upper_shadow_ratio", "lower_shadow_ratio"],
    },
    {
        "name": "volatility",
        "compute": compute_volatility,
        "numpy_compute": compute_volatility_numpy,
        "prefixes": ["volatility_", "atr_"],
    },
    {
        "name": "turnover",
        "compute": compute_turnover,
        "numpy_compute": compute_turnover_numpy,
        "prefixes": ["vol_ma_ratio_", "vol_trend_", "avg_price_ratio"],
    },
    {
        "name": "volume_price",
        "compute": compute_volume_price,
        "numpy_compute": compute_volume_price_numpy,
        "prefixes": ["vol_ret_corr_", "obv_slope_", "vwap_deviation"],
    },
    {
        "name": "moving_averages",
        "compute": compute_moving_averages,
        "numpy_compute": compute_moving_averages_numpy,
        "prefixes": ["ma_"],
    },
    {
        "name": "macd",
        "compute": compute_macd,
        "numpy_compute": compute_macd_numpy,
        "prefixes": ["macd_"],
    },
    {
        "name": "rsi",
        "compute": compute_rsi,
        "numpy_compute": compute_rsi_numpy,
        "prefixes": ["rsi_"],
    },
    {
        "name": "bollinger",
        "compute": compute_bollinger,
        "numpy_compute": compute_bollinger_numpy,
        "prefixes": ["bb_"],
    },
    {
        "name": "kdj",
        "compute": compute_kdj,
        "numpy_compute": compute_kdj_numpy,
        "prefixes": ["kdj_"],
    },
    # ── Custom research-based A-share factors (2024-2025 proven) ────────
    {
        "name": "custom_research",
        "compute": compute_momentum,
        "numpy_compute": compute_custom_research_numpy,
        "prefixes": ["day_night_mom_", "industry_mom_", "extreme_rev_", "residual_vol_", "bp_quantile"],
    },
    {
        "name": "custom_value",
        "compute": compute_valuation,
        "numpy_compute": compute_valuation_numpy,
        "prefixes": ["bp_quantile_"],
        "factor_type": "cross_sectional",
        "fundamental": True,
    },
    # ── Cross-sectional / fundamental factor groups ─────────────────────
    # These load data from fundamental tables (valuation, financial indicators)
    # and compute factors per date across all stocks.
    {
        "name": "valuation",
        "compute": compute_valuation,
        "numpy_compute": compute_valuation_numpy,
        "prefixes": ["pe_ratio", "pb_ratio", "ps_ratio", "dividend_yield", "inverse_pe"],
        "factor_type": "cross_sectional",
        "fundamental": True,
    },
    {
        "name": "size",
        "compute": compute_size,
        "numpy_compute": compute_size_numpy,
        "prefixes": ["market_cap", "ln_market_cap", "market_cap_rank"],
        "factor_type": "cross_sectional",
        "fundamental": True,
    },
    {
        "name": "quality",
        "compute": compute_quality,
        "numpy_compute": compute_quality_numpy,
        "prefixes": ["roe", "roa", "gross_margin", "net_margin", "asset_turnover"],
        "factor_type": "cross_sectional",
        "fundamental": True,
    },
    {
        "name": "growth",
        "compute": compute_growth,
        "numpy_compute": compute_growth_numpy,
        "prefixes": ["revenue_growth", "net_profit_growth", "roe_change"],
        "factor_type": "cross_sectional",
        "fundamental": True,
    },
    {
        "name": "leverage",
        "compute": compute_leverage,
        "numpy_compute": compute_leverage_numpy,
        "prefixes": ["debt_to_asset", "current_ratio", "quick_ratio"],
        "factor_type": "cross_sectional",
        "fundamental": True,
    },
    # ── Alpha101 factors (WorldQuant, Kakushadze 2016) ─────────────────
    # Note: Per-factor compute handles memory efficiently — no need to split.
    {
        "name": "alpha101",
        "compute": compute_alpha101,
        "numpy_compute": compute_alpha101_numpy,
        "prefixes": [f"alpha_{i:03d}" for i in range(1, 102)],
        "factor_type": "time_series",
        "fundamental": False,
    },
    # ── A-share Optimized Custom Factors ────────────────────────────────
    # Research-backed factors designed for concentrated portfolios (3-5 stocks)
    # with target IC > 0.03. Computed per-factor via _compute_one_factor.
    {
        "name": "custom_ashare",
        "compute": lambda df: {},
        "numpy_compute": lambda **kw: {},
        "prefixes": [
            "momentum_risk_adj_20",
            "momentum_40",
            "momentum_ma_cross_5_20",
            "momentum_ma_cross_10_30",
            "momentum_ewm_cross_10_30",
            "reversal_volume_weighted_5",
            "reversal_intraday_extreme",
            "reversal_week_20",
            "reversal_gap_1",
            "cv_volatility_20",
            "vol_inverse_10",
            "vol_range_10",
            "vol_variance_ratio_5_20",
            "volume_surge_3",
            "volume_divergence_10",
            "volume_divergence_20",
            "dollar_volume_trend_20",
            "quality_stability_20",
            "quality_up_volume_ratio_20",
            "value_range_position_20",
            "value_range_position_40",
            "combo_mom_rev_10_5",
            "combo_breakout_20",
            "serial_correlation_5",
        ],
        "factor_type": "time_series",
        "fundamental": False,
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
    Fundamental (cross-sectional) groups are excluded — they are handled separately.
    Returns list of batches, each batch is a list of group dicts.
    """
    batches = []
    current_batch = []
    current_count = 0

    for group in FACTOR_GROUPS:
        # Skip fundamental groups — they load from DB, not from dummy data
        if group.get("fundamental"):
            continue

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
        """Save factor values to PG factor_values table.

        Groups multiple factor columns into fewer transactions to reduce
        connection overhead. Each batch_size chunk writes all factor columns
        in a single connection/commit cycle.
        """
        from backend.core.db import _connection
        from psycopg2.extras import execute_values

        total_cols = len(factor_cols)
        total_rows_saved = 0
        batch_size = 50000  # rows per commit

        # Flatten all factor columns into (instrument, date, factor_name, value) tuples
        # Process in chunks to control memory
        for col_idx, col in enumerate(factor_cols):
            col_data = chunk_df[[col]].dropna()
            if col_data.empty:
                continue

            idx = col_data.index
            instruments = idx.get_level_values(1).values
            dates = idx.get_level_values(0).astype(str).values
            values = pd.to_numeric(col_data[col], errors="coerce").astype(float).values
            factor_name = col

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
                        "VALUES %s ON CONFLICT (instrument, date, factor_name) "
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
            max_date = pd.Timestamp(max_existing).date()
            warmup_dates = set(d for d in bars_df["date"].unique() if d <= max_date)
            new_dates = set(d for d in bars_df["date"].unique() if d > max_date)
        logger.info(f"Bar data loaded: {date_count} dates, {total_stocks} symbols (warmup={len(warmup_dates)}, new={len(new_dates)})")

        all_factor_names: list[str] = []
        all_processed_symbols: list[str] = []
        success = 0
        failed = 0
        total_rows = 0

        # Set bars_df to MultiIndex for vectorized operations
        bars_df = bars_df.set_index(["date", "symbol"]).sort_index()

        # Extract unique dates and symbols for 2D array reshaping
        all_dates = bars_df.index.get_level_values(0).unique()
        all_symbols = bars_df.index.get_level_values(1).unique()
        n_dates = len(all_dates)
        n_symbols = len(all_symbols)

        # Reshape columns to 2D arrays (n_dates, n_symbols)
        # Use adjusted_close as primary price when available (avoids split/dividend distortions)
        cols = {}
        for col_name in ["open", "high", "low", "volume"]:
            if col_name in bars_df.columns:
                series = bars_df[col_name].unstack(level="symbol")
                cols[col_name] = series.values.astype(np.float64)
        # Use adjusted_close for close price if available, fall back to close
        if "adjusted_close" in bars_df.columns:
            adj_series = bars_df["adjusted_close"].unstack(level="symbol")
            if adj_series.notna().sum().sum() > 0:
                cols["close"] = adj_series.values.astype(np.float64)
                logger.info("Using adjusted_close for factor computation")
            else:
                cols["close"] = bars_df["close"].unstack(level="symbol").values.astype(np.float64)
        else:
            cols["close"] = bars_df["close"].unstack(level="symbol").values.astype(np.float64)
        has_amount = "amount" in bars_df.columns
        if has_amount:
            cols["amount"] = bars_df["amount"].unstack(level="symbol").values.astype(np.float64)

        logger.info(f"Reshaped data to {n_dates} dates × {n_symbols} symbols")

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

            # NumPy-native: call compute functions on 2D arrays
            batch_combined_factors = {}
            try:
                for group in batch_groups:
                    np_compute = group.get("numpy_compute")
                    if np_compute:
                        # Call NumPy compute function with 2D arrays
                        if group["name"] == "momentum":
                            factors = np_compute(cols["close"])
                        elif group["name"] == "reversal":
                            factors = np_compute(cols["close"], cols["open"], cols["high"], cols["low"])
                        elif group["name"] == "volatility":
                            factors = np_compute(cols["close"], cols["high"], cols["low"])
                        elif group["name"] == "turnover":
                            factors = np_compute(cols["volume"], cols["close"], cols.get("amount"))
                        elif group["name"] == "volume_price":
                            factors = np_compute(cols["close"], cols["volume"], cols.get("amount"))
                        elif group["name"] == "moving_averages":
                            factors = np_compute(cols["close"])
                        elif group["name"] == "macd":
                            factors = np_compute(cols["close"])
                        elif group["name"] == "rsi":
                            factors = np_compute(cols["close"])
                        elif group["name"] == "bollinger":
                            factors = np_compute(cols["close"])
                        elif group["name"] == "kdj":
                            factors = np_compute(cols["high"], cols["low"], cols["close"])
                        elif group["name"] == "alpha101":
                            factors = np_compute(
                                cols["close"], cols["open"], cols["high"],
                                cols["low"], cols["volume"], cols.get("amount"),
                            )
                        elif group["name"] == "custom_research":
                            factors = np_compute(cols["close"], cols["open"], cols["high"], cols["low"])
                        else:
                            factors = {}

                        # Convert 2D arrays to Series with MultiIndex
                        for fname, arr in factors.items():
                            batch_combined_factors[fname] = pd.Series(
                                arr.flatten(),
                                index=pd.MultiIndex.from_product(
                                    [all_dates, all_symbols], names=["date", "symbol"]
                                ),
                            )
                    else:
                        # Fallback to pandas compute
                        group_factors = group["compute"](bars_df)
                        for fname, series in group_factors.items():
                            batch_combined_factors[fname] = series
            except Exception as e:
                logger.error(f"Batch {batch_idx + 1} compute failed: {e}")
                failed = total_stocks

            # Build result DataFrame from vectorized factors
            if batch_combined_factors:
                result_df = pd.DataFrame(batch_combined_factors, index=bars_df.index)
                result_df.index.names = ["date", "instrument"]
                success = total_stocks

                # Save batch results to DB
                if save:
                    total_rows += len(result_df)
                    self._save_factors_pg_batched(result_df, batch_factor_names)
                    all_processed_symbols = list(bars_df.index.get_level_values(1).unique())

                    logger.info(f"Batch {batch_idx + 1}/{total_batches} saved: {len(all_processed_symbols)} stocks × {len(batch_factor_names)} factors")

                    all_factor_names.extend(batch_factor_names)

                    del result_df
                    del batch_combined_factors
                    gc.collect()
            else:
                failed = total_stocks

        # ── Fundamental (cross-sectional) factors ───────────────────────────
        # Load fundamental data from DB and compute cross-sectional factors
        fundamental_groups = [g for g in FACTOR_GROUPS if g.get("fundamental")]
        if fundamental_groups and save:
            logger.info(f"Computing {len(fundamental_groups)} fundamental factor group(s) for {total_stocks} stocks...")
            try:
                from backend.factors.library.fundamental import (
                    _load_valuation, _load_indicators, _build_fundamental_index,
                )

                # Determine date range from bars_df
                fund_dates = bars_df.index.get_level_values(0).unique()
                fund_symbols = bars_df.index.get_level_values(1).unique()
                start_date = str(min(fund_dates).date())
                end_date = str(max(fund_dates).date())

                valuation = _load_valuation(list(fund_symbols), start_date, end_date)
                indicators = _load_indicators(list(fund_symbols))

                if not valuation.empty:
                    fund_idx = _build_fundamental_index(
                        pd.DatetimeIndex(sorted(fund_dates)), list(fund_symbols),
                        valuation, indicators,
                    )

                    for group in fundamental_groups:
                        group_factors = group["compute"](fund_idx)
                        group_factor_names = list(group_factors.keys())
                        factor_type = group.get("factor_type", "cross_sectional")

                        if group_factors:
                            result_df = pd.DataFrame(group_factors, index=fund_idx.index)
                            result_df.index.names = ["date", "instrument"]
                            total_rows += len(result_df)
                            self._save_factors_pg_batched(result_df, group_factor_names)

                            all_factor_names.extend(group_factor_names)
                            all_processed_symbols = list(fund_symbols)
                            success = total_stocks

                            logger.info(
                                f"Fundamental group '{group['name']}' saved: "
                                f"{len(group_factor_names)} factors, factor_type={factor_type}"
                            )

                            # Register factors with correct factor_type
                            for fname in group_factor_names:
                                from backend.factors.services import _infer_category, _describe_factor
                                category = _infer_category(fname)
                                desc = _describe_factor(fname)
                                execute(
                                    "INSERT INTO factor_registry (factor_id, factor_name, category, description, source, factor_type) "
                                    "VALUES (%s, %s, %s, %s, %s, %s) "
                                    "ON CONFLICT (factor_name) DO UPDATE SET "
                                    "category=EXCLUDED.category, description=EXCLUDED.description, factor_type=EXCLUDED.factor_type",
                                    (f"FAC-fund-{fname[:6].upper()}", fname, category, desc, "pipeline", factor_type),
                                )

                            del result_df
                            del group_factors
                            gc.collect()
            except Exception as e:
                logger.error(f"Fundamental factor computation failed: {e}")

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

        # Compute coverage per factor: fraction of (date × instrument) grid that has values
        coverage = {}
        total_grid = success * date_count
        if total_grid > 0:
            for fname in sorted(all_factor_names):
                rows = query(
                    "SELECT COUNT(*) as cnt FROM factor_values WHERE factor_name = %s",
                    (fname,),
                )
                actual = int(rows[0]["cnt"]) if rows else 0
                coverage[fname] = round(actual / total_grid, 4) if total_grid > 0 else 0.0

        result = {
            "factor_names": sorted(all_factor_names),
            "instrument_count": success,
            "date_count": date_count,
            "symbols": all_processed_symbols,
            "total_rows": total_rows,
            "incremental": warmup_start is not None,
            "coverage": coverage,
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
                fac_df["date"] = pd.to_datetime(fac_df["date"]).dt.date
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

                # Vectorized: pivot to 2D, reduce Python loop overhead
                try:
                    fac_mat = fac_df.unstack(level="instrument")
                    fwd_mat = fwd.unstack(level="instrument")
                    common_dates = fac_mat.index.intersection(fwd_mat.index)

                    if len(common_dates) >= 5:
                        fac_arr = fac_mat.loc[common_dates].values.astype(float)
                        ret_arr = fwd_mat.loc[common_dates].values.astype(float)
                        valid = ~np.isnan(fac_arr) & ~np.isnan(ret_arr)
                        fac_arr = np.where(valid, fac_arr, 0.0)
                        ret_arr = np.where(valid, ret_arr, 0.0)
                        valid_counts = valid.sum(axis=1)
                        date_mask = valid_counts >= 3

                        for idx, date in zip(np.where(date_mask)[0], common_dates[date_mask]):
                            m = valid[idx]
                            if m.sum() < 3:
                                continue
                            f_v = fac_arr[idx][m]
                            r_v = ret_arr[idx][m]
                            if np.ptp(r_v) < 1e-10:
                                continue
                            f_rank = rankdata(f_v)
                            r_rank = rankdata(r_v)
                            fc = f_rank - f_rank.mean()
                            rc = r_rank - r_rank.mean()
                            denom = np.sqrt(np.sum(fc**2) * np.sum(rc**2))
                            if denom < 1e-10:
                                continue
                            ic = np.sum(fc * rc) / denom
                            if not np.isnan(ic):
                                ic_values.append((date, ic))
                except Exception:
                    # Fallback to original date-by-date loop if pivot fails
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
    logger.info(f"Total factors: {_TOTAL_FACTOR_COUNT}")
    logger.info(f"Dynamic batch size: {batch_size}")
    logger.info(f"Number of batches: {len(batches)}")
    for i, batch in enumerate(batches):
        names = [g["name"] for g in batch]
        n_factors = sum(len(g["compute"](pd.DataFrame({
            "date": pd.date_range("2023-01-01", periods=30),
            "open": np.ones(30), "high": np.ones(30), "low": np.ones(30),
            "close": np.ones(30), "volume": np.ones(30), "amount": np.ones(30),
        }))) for g in batch)
        logger.info(f"  Batch {i+1} ({n_factors} factors): {', '.join(names)}")
