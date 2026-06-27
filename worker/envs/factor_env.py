"""Factor computation environment — runs factor mining and compute on worker.

Supports two data source modes:
1. Direct PostgreSQL (when backend is on PYTHONPATH with DB access)
2. HTTP API (when running on remote worker without direct DB access)
"""

import gzip
import json
import logging
import time
from typing import Callable, Optional

logger = logging.getLogger(__name__)

# Check backend availability at module load time
try:
    from backend.core.db import query, execute as _exec
    HAS_BACKEND = True
except ImportError:
    HAS_BACKEND = False
    logger.warning("FactorEnv: backend package not available — will use HTTP API for data")


class FactorEnv:
    """Factor mining and computation pipeline for worker execution.

    Runs on the worker machine to execute heavy factor computation
    without blocking the main server.

    Usage (worker auto-creates this):
        env = FactorEnv(run_id=task_id)
        metrics, artifacts = env.run(params, progress_callback=cb)

    Params expected in `params`:
        action: "compute" | "mining"
        stock_pool: stock pool name (empty = all stocks)
        min_abs_ic: minimum |IC mean| threshold (mining only)
        min_ir: minimum |IC IR| threshold (mining only)
        min_symbols: minimum symbol count
        job_id: compute job ID for DB tracking
    """

    def __init__(self, run_id: str = "", server_url: str = "", auth_token: str = "", node_id: str = ""):
        self.run_id = run_id
        self.server_url = server_url.rstrip("/") if server_url else ""
        self.auth_token = auth_token
        self.node_id = node_id

    def _load_bar_data(self, stock_pool: str) -> "pd.DataFrame | None":
        """Load bar data: try direct DB first, fall back to HTTP API."""
        import pandas as pd

        # Try direct DB access first
        if HAS_BACKEND:
            try:
                from backend.core.db import query as _db_query
                return self._load_from_db(_db_query, stock_pool, pd)
            except Exception as e:
                logger.warning("Direct DB failed: %s — trying HTTP API", e)

        # Fall back to HTTP API
        if self.server_url and self.node_id:
            return self._load_from_http(stock_pool, pd)

        logger.error("No data source available (no DB access, no server_url)")
        return None

    def _load_from_db(self, query_fn, stock_pool: str, pd) -> "pd.DataFrame | None":
        """Load bar data from direct PostgreSQL connection."""
        if stock_pool:
            pool_rows = query_fn("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
            if pool_rows:
                symbols = pool_rows[0]["symbols"]
                if isinstance(symbols, str):
                    symbols = json.loads(symbols)
                symbols = symbols[:2000]
            else:
                symbols = []
            if symbols:
                placeholders = ",".join(["%s"] * len(symbols))
                rows = query_fn(
                    f"SELECT symbol, date, open, high, low, close, volume FROM daily_bars WHERE symbol IN ({placeholders}) ORDER BY symbol, date",
                    tuple(symbols),
                )
            else:
                rows = query_fn("SELECT symbol, date, open, high, low, close, volume FROM daily_bars ORDER BY symbol, date")
        else:
            rows = query_fn("SELECT symbol, date, open, high, low, close, volume FROM daily_bars ORDER BY symbol, date")

        if not rows:
            return None
        return pd.DataFrame(rows)

    def _load_from_http(self, stock_pool: str, pd) -> "pd.DataFrame | None":
        """Load bar data from backend HTTP API (gzipped JSON)."""
        import httpx

        url = f"{self.server_url}/api/training/nodes/{self.node_id}/mining-data"
        headers = {"Authorization": f"Bearer {self.auth_token}"}
        params = {"stock_pool": stock_pool} if stock_pool else {}

        logger.info("Fetching mining data from %s ...", url)
        try:
            resp = httpx.get(url, headers=headers, params=params, timeout=300)
            resp.raise_for_status()

            # Decompress gzip data
            raw = gzip.decompress(resp.content)
            data = json.loads(raw)

            logger.info("Received %d rows (%d bytes compressed)", len(data), len(resp.content))

            df = pd.DataFrame(data)
            # Convert date strings to datetime
            if "date" in df.columns:
                df["date"] = pd.to_datetime(df["date"])
            return df
        except Exception as e:
            logger.error("HTTP data fetch failed: %s", e)
            return None

    def run(self, params: dict, data_path: Optional[str] = None,
            progress_callback: Optional[Callable[[float], None]] = None) -> tuple[dict, list[str]]:
        """Execute factor mining or compute task."""
        if not HAS_BACKEND:
            return {"error": "Backend package not available — FactorEnv requires backend on PYTHONPATH"}, []

        action = params.get("action", "mining")
        stock_pool = params.get("stock_pool", "")
        job_id = params.get("job_id", f"wj-{self.run_id}")
        logger.info("FactorEnv.run(action=%s, pool=%s, task=%s)", action, stock_pool, self.run_id)

        try:
            import pandas as pd
        except ImportError:
            return {"error": "pandas not available"}, []

        # Load data: try direct DB first, fall back to HTTP API
        bar_df = self._load_bar_data(stock_pool)
        if bar_df is None:
            return {"error": "No bar data available"}, []

        if bar_df.empty:
            return {"error": "Empty bar data"}, []

        logger.info("Loaded %d bar rows, %d symbols", len(bar_df), bar_df["symbol"].nunique())

        # Compute forward returns
        bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
        bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
        fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]

        if action == "mining":
            return self._run_mining(bar_df, fwd, params, progress_callback)
        elif action == "genetic_mining":
            return self._run_genetic_mining(bar_df, fwd, params, progress_callback)
        elif action == "compute":
            return self._run_compute(bar_df, fwd, params, progress_callback, job_id, stock_pool)
        else:
            return {"error": f"Unknown action: {action}"}, []

    def _run_mining(self, bar_df, fwd, params: dict,
                    progress_callback: Optional[Callable] = None) -> tuple[dict, list[str]]:
        """Run factor mining — parameter space exploration with IC screening."""
        from backend.factors.miner import FactorMiner

        min_abs_ic = params.get("min_abs_ic", 0.015)
        min_ir = params.get("min_ir", 0.1)
        min_symbols = params.get("min_symbols", 50)
        train_ratio = params.get("train_ratio", 0.6)

        if progress_callback:
            progress_callback(10)

        miner = FactorMiner()
        results = miner.mine(
            bar_df=bar_df,
            fwd=fwd,
            min_abs_ic=min_abs_ic,
            min_ir=min_ir,
            min_symbols=min_symbols,
            train_ratio=train_ratio,
        )

        if progress_callback:
            progress_callback(90)

        passed = [r for r in results if r.passed]
        overfit = [r for r in results if getattr(r, "is_overfit", False)]
        return {
            "total_candidates": len(results),
            "passed": len(passed),
            "overfit_detected": len(overfit),
            "top_factors": [
                {
                    "name": r.name, "ic_mean": r.ic_mean, "ic_ir": r.ic_ir,
                    "ic_mean_train": getattr(r, "ic_mean_train", r.ic_mean),
                    "ic_mean_test": getattr(r, "ic_mean_test", r.ic_mean),
                    "ic_decay_ratio": getattr(r, "ic_decay_ratio", 1.0),
                    "is_overfit": getattr(r, "is_overfit", False),
                    "score": r.score(),
                }
                for r in sorted(results, key=lambda x: x.score(), reverse=True)[:20]
            ],
        }, []

    def _run_genetic_mining(self, bar_df, fwd, params: dict,
                            progress_callback: Optional[Callable] = None) -> tuple[dict, list[str]]:
        """Run genetic factor mining — evolve new factors from existing ones."""
        from backend.core.db import query
        from backend.factors.genetic_miner import GeneticFactorMiner
        import pandas as pd

        base_factor_names = params.get("base_factors", [])
        stock_pool = params.get("stock_pool", "")
        n_generations = params.get("n_generations", 20)
        population_size = params.get("population_size", 50)

        # Resolve stock pool symbols
        pool_symbols = []
        if stock_pool:
            pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
            if pool_rows:
                pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

        # If no base factors provided, load top-IC factors from registry
        if not base_factor_names:
            top_rows = query(
                "SELECT factor_name FROM factor_metrics ORDER BY ABS(ic_mean) DESC LIMIT 20"
            )
            base_factor_names = [r["factor_name"] for r in (top_rows or [])[:15]]

        if not base_factor_names:
            return {"error": "No base factors available for genetic mining"}, []

        # Load factor values
        ph = ",".join(["%s"] * len(base_factor_names))
        where = f"WHERE factor_name IN ({ph})"
        factor_params = list(base_factor_names)
        if pool_symbols:
            where += " AND instrument = ANY(%s)"
            factor_params.append(pool_symbols)

        rows = query(
            f"SELECT instrument, date, factor_name, factor_value FROM factor_values {where}",
            tuple(factor_params),
        )
        if not rows:
            return {"error": f"No factor data found for base factors: {base_factor_names}"}, []

        factor_df = pd.DataFrame(rows)
        pivot = factor_df.pivot_table(index=["date", "instrument"], columns="factor_name", values="factor_value")

        # Align with forward returns
        common_idx = pivot.index.intersection(fwd.index)
        pivot = pivot.loc[common_idx]
        fwd_aligned = fwd.loc[common_idx]

        if progress_callback:
            progress_callback(10)

        miner = GeneticFactorMiner(pivot, fwd_aligned, pool_name=stock_pool)
        results = miner.evolve(
            generations=n_generations,
            population_size=population_size,
        )

        if progress_callback:
            progress_callback(95)

        # Save evolved factors to factor_values
        saved = 0
        if results:
            from backend.core.db import execute as _exec, transaction
            for r in results:
                try:
                    expr_name = r["name"]
                    # Evaluate expression and save (simplified — in production, re-evaluate on full dataset)
                    _exec(
                        "INSERT INTO factor_registry (factor_id, factor_name, category, description, source, factor_type) "
                        "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (factor_name) DO NOTHING",
                        (f"GEN-{expr_name[:8].upper()}", expr_name, "genetic",
                         f"Genetically evolved: {r['expression']}", "genetic_mining", "cross_sectional"),
                    )
                    saved += 1
                except Exception:
                    pass

        if progress_callback:
            progress_callback(100)

        return {
            "total_evolved": len(results),
            "saved": saved,
            "generations": n_generations,
            "population_size": population_size,
            "base_factors": base_factor_names,
            "top_factors": results[:10],
            "evolution_history": miner.history,
        }, []

    def _run_compute(self, bar_df, fwd, params: dict,
                     progress_callback: Optional[Callable],
                     job_id: str, stock_pool: str) -> tuple[dict, list[str]]:
        """Run full factor computation with IC evaluation and analysis precompute."""
        from backend.core.db import execute as _exec, query
        from backend.factors.pipeline import FactorPipeline
        import json
        import numpy as np
        import pandas as pd
        import warnings
        warnings.filterwarnings("ignore", category=UserWarning, module="pandas")
        warnings.filterwarnings("ignore", category=RuntimeWarning)

        start_time = time.time()
        pool_name = stock_pool or ""

        def _progress(pct: int):
            if progress_callback:
                try:
                    progress_callback(float(pct))
                except Exception:
                    pass

        def _log(msg: str):
            logger.info("[compute] %s", msg)

        def _elapsed(start: float) -> str:
            elapsed = time.time() - start
            if elapsed < 60:
                return f"{elapsed:.1f}s"
            return f"{elapsed/60:.1f}m"

        try:
            # Create job row
            _exec(
                "INSERT INTO compute_jobs (id, library_id, library_name, stock_pool, status, started_at) "
                "VALUES (%s, %s, %s, %s, 'running', NOW())",
                (job_id, "", pool_name, pool_name),
            )

            # ── Phase 0: Data Inspection (0-10%) ──
            _log("Phase 0/4: Data Inspection")
            _progress(2)

            min_date_row = query("SELECT date FROM factor_values ORDER BY date ASC LIMIT 1")
            max_date_row = query("SELECT date FROM factor_values ORDER BY date DESC LIMIT 1")
            total_factors_rows = query("SELECT COUNT(DISTINCT factor_name) as cnt FROM factor_values")
            has_existing_data = False
            existing_max_date = None
            existing_min_date = None
            total_factor_names_count = int(total_factors_rows[0]["cnt"]) if total_factors_rows else 0
            if min_date_row and max_date_row and max_date_row[0]["date"]:
                has_existing_data = True
                existing_max_date = pd.Timestamp(max_date_row[0]["date"])
                existing_min_date = pd.Timestamp(min_date_row[0]["date"])

            _progress(5)

            bars_max_row = query("SELECT date FROM daily_bars ORDER BY date DESC LIMIT 1")
            bars_max_date = pd.Timestamp(bars_max_row[0]["date"]) if bars_max_row and bars_max_row[0]["date"] else None

            if not bars_max_date:
                _log("No bar data available — cannot compute factors")
                _exec(
                    "UPDATE compute_jobs SET status='failed', error='No bar data', completed_at=NOW() WHERE id=%s",
                    (job_id,),
                )
                return {"error": "No bar data available"}, []

            bars_sym_cnt = query("SELECT COUNT(DISTINCT symbol) as cnt FROM daily_bars")
            bars_sym_count = int(bars_sym_cnt[0]["cnt"]) if bars_sym_cnt else 0
            bars_recent_cnt = query("SELECT COUNT(DISTINCT date) as cnt FROM daily_bars WHERE date >= (SELECT date FROM daily_bars ORDER BY date DESC LIMIT 1) - INTERVAL '90 days'")
            bars_recent_date_count = int(bars_recent_cnt[0]["cnt"]) if bars_recent_cnt else 0

            _log(f"Bars: ~{bars_recent_date_count}d x {bars_sym_count}s, factors: {total_factor_names_count}")
            _progress(10)

            # Determine compute plan
            need_full = not has_existing_data
            date_gap = (bars_max_date - existing_max_date).days if has_existing_data and existing_max_date else 0
            need_incremental = has_existing_data and date_gap > 0
            _log(f"Plan: {'FULL' if need_full else ('INCREMENTAL' if need_incremental else 'UP-TO-DATE')}" + (f" (+{date_gap}d)" if date_gap > 0 else ""))

            # ── Phase 1: Factor Computation (10-30%) ──
            pipeline = FactorPipeline()
            _log("Phase 1/4: Factor Computation")
            phase_start = time.time()

            compute_symbols = None  # full universe
            summary = pipeline.compute_universe_factors(
                symbols=compute_symbols,
                save=True,
                progress_callback=lambda c, t, s: _progress(10 + int(c / t * 20)),
                factor_batch_size=None,
            )

            if not summary or not summary.get("factor_names"):
                _log("No factor data computed")
                _exec(
                    "UPDATE compute_jobs SET status='completed', progress=100, computed_factors=0, completed_at=NOW() WHERE id=%s",
                    (job_id,),
                )
                return {"factor_count": 0, "instrument_count": 0, "date_count": 0}, []

            factor_count = len(summary["factor_names"])
            inst_count = summary["instrument_count"]
            date_count = summary["date_count"]
            incremental = summary.get("incremental", False)
            _log(f"Phase 1/4 done ({_elapsed(phase_start)}): {factor_count}f x {inst_count}s x {date_count}d")
            _progress(30)

            # Get actual instruments and IC symbols
            actual_instruments = summary["symbols"]
            ic_symbols = sorted(set(actual_instruments).intersection(
                json.loads(query("SELECT symbols FROM stock_pools WHERE name = %s", (pool_name,))[0]["symbols"])
                if pool_name else actual_instruments
            )) if pool_name else actual_instruments

            # Build forward returns for IC eval
            bar_rows = query("SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s) ORDER BY symbol, date", (ic_symbols,))
            ic_bar_df = pd.DataFrame(bar_rows) if bar_rows else pd.DataFrame()
            if not ic_bar_df.empty:
                ic_bar_df["next_close"] = ic_bar_df.groupby("symbol")["close"].shift(-1)
                ic_bar_df["forward_return"] = ic_bar_df["next_close"] / ic_bar_df["close"] - 1
                ic_fwd = ic_bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]
            else:
                ic_fwd = pd.Series(dtype=float)

            _progress(40)

            # ── Phase 2: IC Evaluation (40-80%) ──
            all_names = sorted(summary["factor_names"])

            # Determine which factors need IC eval
            if incremental:
                ic_factor_names = []
                for fname in all_names:
                    new_rows = query(
                        "SELECT COUNT(*) as cnt FROM factor_values WHERE factor_name = %s AND date > %s",
                        (fname, str(existing_max_date)),
                    )
                    if new_rows and int(new_rows[0]["cnt"]) > 0:
                        ic_factor_names.append(fname)
            else:
                ic_factor_names = all_names

            _log(f"Phase 2/4: IC Evaluation for {len(ic_factor_names)} factors")
            phase_start = time.time()

            ic_results = pipeline.compute_factor_ic_incremental(
                factor_names=ic_factor_names,
                symbols=ic_symbols,
                fwd=ic_fwd,
                stock_pool=pool_name,
                progress_callback=lambda c, t, f: _progress(40 + int(c / t * 40)),
            )

            # Persist IC metrics and cache
            for i, fname in enumerate(ic_factor_names):
                result = ic_results.get(fname)
                if result is None:
                    continue

                ic_mean = result["ic_mean"]
                ic_std = result["ic_std"]
                ic_ir = result["ic_ir"]
                ic_positive = result["ic_positive_ratio"]
                sym_count = result["symbol_count"]
                date_cnt = result["date_count"]
                ic_ts = result["ic_series"]

                _exec(
                    "INSERT INTO factor_ic_metrics (factor_name, stock_pool, ic_mean, ic_std, ic_ir, ic_positive_ratio, symbol_count, date_count, computed_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW()) "
                    "ON CONFLICT (factor_name, stock_pool) DO UPDATE SET "
                    "ic_mean=EXCLUDED.ic_mean, ic_std=EXCLUDED.ic_std, ic_ir=EXCLUDED.ic_ir, "
                    "ic_positive_ratio=EXCLUDED.ic_positive_ratio, "
                    "symbol_count=EXCLUDED.symbol_count, date_count=EXCLUDED.date_count, computed_at=NOW()",
                    (fname, pool_name, ic_mean, ic_std, ic_ir, ic_positive, sym_count, date_cnt),
                )

                # Write IC cache
                try:
                    from backend.factors.routes import _write_ic_cache, _write_economic_cache, _compute_group_returns
                    ic_series_list = [{"date": str(d), "ic": round(float(v), 4)} for d, v in ic_ts.dropna().items()]
                    ic_vals = ic_ts.dropna().values
                    ic_min = float(ic_vals.min()) if len(ic_vals) > 0 else 0.0
                    ic_max = float(ic_vals.max()) if len(ic_vals) > 0 else 0.0
                    ic_abs_mean = float(ic_vals.abs().mean()) if len(ic_vals) > 0 else 0.0
                    t_stat = ic_mean / (ic_std / np.sqrt(len(ic_ts)) + 1e-8) if ic_std > 0 else 0.0

                    hist_bins = np.linspace(-0.1, 0.1, 12)
                    hist_counts, hist_edges = np.histogram(ic_vals, bins=hist_bins)
                    ic_histogram = [
                        {"bin": f"{round(float(hist_edges[j]), 3)}", "count": int(hist_counts[j])}
                        for j in range(len(hist_counts)) if hist_counts[j] > 0
                    ]

                    _write_ic_cache(fname, pool_name, {
                        "factor_name": fname,
                        "symbol_count": sym_count,
                        "date_count": date_cnt,
                        "ic_stats": {
                            "ic_mean": round(ic_mean, 4), "ic_ir": round(ic_ir, 2), "ic_std": round(ic_std, 4),
                            "ic_positive_ratio": round(ic_positive, 4), "ic_abs_mean": round(ic_abs_mean, 4),
                            "t_stat": round(t_stat, 2), "monotonicity": 0, "quality_score": 0,
                            "ic_min": round(ic_min, 4), "ic_max": round(ic_max, 4),
                        },
                        "ic_series": ic_series_list,
                        "ic_histogram": ic_histogram,
                        "decay": [],
                        "period_stats": [],
                    })

                    # Economic Value
                    fac_rows = query(
                        "SELECT instrument, date, factor_value FROM factor_values "
                        "WHERE factor_name = %s AND instrument = ANY(%s)",
                        (fname, actual_instruments),
                    )
                    if fac_rows:
                        fac_df = pd.DataFrame(fac_rows)
                        fac_df["date"] = pd.to_datetime(fac_df["date"])
                        fac_pivot = fac_df.set_index(["date", "instrument"])[["factor_value"]].rename(columns={"factor_value": fname})
                        grp = _compute_group_returns(fac_pivot, ic_fwd, fname)
                        del fac_df, fac_pivot
                    else:
                        grp = {"group_summary": [], "ls_cumulative": [], "nav": [], "n_groups": 5, "signal_stability": {}}

                    _write_economic_cache(fname, pool_name, {
                        "group_summary": grp.get("group_summary", []),
                        "ls_cumulative": grp.get("ls_cumulative", []),
                        "nav": grp.get("nav", []),
                        "signal_stability": grp.get("signal_stability", {}),
                        "n_groups": grp.get("n_groups", 5),
                        "stats": {
                            "total_dates": date_cnt,
                            "n_groups": grp.get("n_groups", 5),
                            "ls_annualized": float(grp.get("stats", {}).get("ls_annualized", 0)),
                            "ls_sharpe": float(grp.get("stats", {}).get("ls_sharpe", 0)),
                            "max_drawdown": float(grp.get("stats", {}).get("max_drawdown", 0)),
                            "mean_ls_return": float(grp.get("stats", {}).get("mean_ls_return", 0)),
                            "hit_rate": float(grp.get("stats", {}).get("hit_rate", 0)),
                        },
                    })
                except Exception:
                    logger.warning("Failed to write cache for %s/%s", fname, pool_name)

                if i == 0 or (i + 1) % max(1, len(ic_factor_names) // 10) == 0:
                    _log(f"  [{i+1}/{len(ic_factor_names)}] {fname} IC={ic_mean:.4f} IR={ic_ir:.2f}")

            _log(f"Phase 2/4 done ({_elapsed(phase_start)})")
            _progress(80)

            # ── Phase 3: Analysis Precompute (80-100%) ──
            # Light — decay and period_stats are deferred to on-demand in analyze_factor
            _log("Phase 3/4: Analysis Precompute (light — on-demand for heavy ops)")
            _progress(95)

            # Update peer correlation for top factors
            try:
                from backend.factors.routes import _compute_peer_correlation, _write_peer_correlation
                top_factors = sorted(ic_factor_names, key=lambda f: abs(ic_results.get(f, {}).get("ic_mean", 0)), reverse=True)[:5]
                for fname in top_factors:
                    peer_corr = _compute_peer_correlation(factor_name=fname, stock_pool=pool_name, symbols=actual_instruments[:100])
                    if peer_corr:
                        _write_peer_correlation(fname, pool_name, peer_corr)
            except Exception:
                pass

            _progress(100)

            duration = time.time() - start_time
            _exec(
                "UPDATE compute_jobs SET status='completed', progress=100, computed_factors=%s, "
                "completed_at=NOW(), duration_seconds=%s WHERE id=%s",
                (len(ic_factor_names), round(duration, 1), job_id),
            )

            _log(f"Compute completed in {_elapsed(start_time)}: {len(ic_factor_names)} factors")

            return {
                "factor_count": factor_count,
                "instrument_count": inst_count,
                "date_count": date_count,
                "ic_evaluated": len(ic_factor_names),
                "duration_seconds": round(duration, 1),
            }, []

        except Exception as e:
            logger.exception("Factor compute failed")
            duration = time.time() - start_time
            try:
                _exec(
                    "UPDATE compute_jobs SET status='failed', error=%s, completed_at=NOW(), duration_seconds=%s WHERE id=%s",
                    (str(e), round(duration, 1), job_id),
                )
            except Exception:
                pass
            return {"error": str(e)}, []
