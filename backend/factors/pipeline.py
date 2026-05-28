"""Factor Pipeline - orchestrate factor computation for the full stock universe

Computes all factors for all stocks. Reads from PG daily_bars,
writes to PG factor_values (for API queries).
"""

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
from backend.factors.library.price_volume import compute_all_price_volume
from backend.factors.library.technical import compute_all_technical

logger = logging.getLogger(__name__)


class FactorPipeline:
    """Compute and store factors for the full stock universe."""

    def __init__(self):
        pass

    def _load_daily_data(self, symbol: str) -> Optional[pd.DataFrame]:
        """Load daily data from PG daily_bars."""
        rows = query(
            "SELECT symbol, date, open, high, low, close, volume, amount, adjusted_close "
            "FROM daily_bars WHERE symbol = %s ORDER BY date",
            (symbol,),
        )
        if not rows:
            return None
        return pd.DataFrame(rows)

    def _get_all_symbols(self) -> list[str]:
        """Get all available symbols from PG daily_bars."""
        rows = query("SELECT DISTINCT symbol FROM daily_bars")
        return [r["symbol"] for r in rows]

    def _save_factors_pg(self, factor_data: pd.DataFrame, progress_callback=None):
        """Save factor values to PG factor_values table using bulk insert."""
        from backend.core.db import execute_values

        logger.info(f"Saving {len(factor_data)} factor records to PostgreSQL...")
        records = factor_data.reset_index()
        total_rows = len(records)
        total_values = 0

        # Flatten to (instrument, date, factor_name, factor_value) tuples
        # Use vectorized approach: melt the DataFrame
        melted = records.melt(id_vars=["instrument", "date"], var_name="factor_name", value_name="factor_value")
        melted.dropna(subset=["factor_value"], inplace=True)
        rows = list(zip(melted["instrument"], melted["date"].astype(str), melted["factor_name"], melted["factor_value"]))

        if not rows:
            logger.info("No factor values to save")
            return

        batch_size = 50000
        for i in range(0, len(rows), batch_size):
            batch = rows[i:i + batch_size]
            execute_values(
                "INSERT INTO factor_values (instrument, date, factor_name, factor_value) "
                "VALUES (%s,%s,%s,%s) ON CONFLICT (instrument, date, factor_name) DO UPDATE SET factor_value=EXCLUDED.factor_value",
                batch,
                page_size=10000,
            )
            total_values += len(batch)
            if progress_callback:
                pct = int((i + len(batch)) / len(rows) * 100)
                progress_callback(pct, total_values)

        logger.info(f"Saved {total_values} factor values to PostgreSQL")

    def compute_stock_factors(self, symbol: str) -> Optional[pd.DataFrame]:
        """Compute all factors for a single stock.

        Args:
            symbol: Stock code (e.g., "000001")

        Returns:
            DataFrame with date and all factor columns
        """
        df = self._load_daily_data(symbol)
        if df is None or df.empty:
            return None

        # Ensure required columns
        required = ["date", "open", "high", "low", "close", "volume"]
        if not all(c in df.columns for c in required):
            logger.warning(f"Stock {symbol} missing required columns: {df.columns.tolist()}")
            return None

        # Compute factors
        pv_factors = compute_all_price_volume(df)
        tech_factors = compute_all_technical(df)

        # Merge
        result = pv_factors.merge(tech_factors, on="date", how="outer", suffixes=("", "_tech"))

        # Deduplicate columns
        result = result.loc[:, ~result.columns.duplicated()]

        return result

    def compute_universe_factors(
        self,
        symbols: Optional[list[str]] = None,
        save: bool = True,
        progress_callback=None,
    ) -> pd.DataFrame:
        """Compute factors for the full stock universe.

        Args:
            symbols: List of stock codes. None = all available.
            save: Whether to save results to disk and PG.
            progress_callback: Optional callable(computed, total, symbol) for progress updates.

        Returns:
            Combined MultiIndex DataFrame (date, instrument) x factors
        """
        if symbols is None:
            symbols = self._get_all_symbols()

        total = len(symbols)
        logger.info(f"Computing factors for {total} stocks...")

        # Batch load ALL daily_bars in one query — avoids N database round trips.
        placeholders = ",".join(["%s"] * total)
        all_bars = query(
            f"SELECT symbol, date, open, high, low, close, volume, amount, adjusted_close "
            f"FROM daily_bars WHERE symbol IN ({placeholders}) ORDER BY symbol, date",
            tuple(symbols),
        )
        if not all_bars:
            logger.error("No daily bar data found for requested symbols")
            return pd.DataFrame()

        bars_df = pd.DataFrame(all_bars)

        all_data = []
        success = 0
        failed = 0

        for i, symbol in enumerate(symbols):
            if (i + 1) % 100 == 0:
                logger.info(f"Progress: {i+1}/{total}")

            try:
                sym_data = bars_df[bars_df["symbol"] == symbol]
                if sym_data.empty:
                    failed += 1
                    if progress_callback:
                        progress_callback(i + 1, total, symbol)
                    continue

                required = ["date", "open", "high", "low", "close", "volume"]
                if not all(c in sym_data.columns for c in required):
                    failed += 1
                    if progress_callback:
                        progress_callback(i + 1, total, symbol)
                    continue

                pv_factors = compute_all_price_volume(sym_data)
                tech_factors = compute_all_technical(sym_data)
                result = pv_factors.merge(tech_factors, on="date", how="outer", suffixes=("", "_tech"))
                result = result.loc[:, ~result.columns.duplicated()]

                if result is not None and not result.empty:
                    result["instrument"] = symbol
                    all_data.append(result)
                    success += 1
                else:
                    failed += 1
            except Exception as e:
                failed += 1
                if failed % 100 == 0:
                    logger.warning(f"Failed {failed} stocks, latest: {symbol} - {e}")

            if progress_callback:
                progress_callback(i + 1, total, symbol)

        if not all_data:
            logger.error("No factor data computed")
            return pd.DataFrame()

        combined = pd.concat(all_data, ignore_index=True)

        # Convert to MultiIndex format (date, instrument)
        combined["date"] = pd.to_datetime(combined["date"])
        combined = combined.set_index(["date", "instrument"])

        # Separate factor columns (non-instrument columns)
        factor_cols = [c for c in combined.columns if c != "instrument"]
        factor_data = combined[factor_cols]

        if save and len(factor_data) > 0:
            self._save_factors(factor_data)
            logger.info(f"Saved factor data: {factor_data.shape}")

        logger.info(f"Factor computation complete: {success} succeeded, {failed} failed")
        return factor_data

    def _save_factors(self, factor_data: pd.DataFrame):
        """Save factor data to PostgreSQL factor_values table."""
        self._save_factors_pg(factor_data)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    pipeline = FactorPipeline()

    # Test with a few stocks
    test_symbols = pipeline._get_all_symbols()[:20]
    result = pipeline.compute_universe_factors(symbols=test_symbols, save=True)
    print(f"\nFactor data shape: {result.shape}")
    print(f"Factors: {list(result.columns)[:10]}...")
