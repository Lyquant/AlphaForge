"""Factor synthesis routes — combine factors via mathematical expressions.

Endpoints:
    POST /factor/synthesis/evaluate — Evaluate a factor expression
    POST /factor/synthesis/generate-candidates — Generate synthetic factor candidates
    POST /factor/synthesis/save — Evaluate and save a synthetic factor
"""

import json
import logging

from fastapi import APIRouter, HTTPException

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/synthesis/evaluate")
def evaluate_expression(
    expression: str,
    factor_name: str = "synthetic",
    stock_pool: str = "",
):
    """Evaluate a factor expression and return synthetic factor values.

    Args:
        expression: Mathematical expression (e.g., '(momentum_20d + momentum_60d) / 2')
        factor_name: Name for the resulting synthetic factor
        stock_pool: Stock pool filter

    Supported operations:
        - Basic math: +, -, *, /, **
        - Functions: rank(), abs(), sqrt(), log(), exp(), sign(), zscore()
    """
    from backend.core.db import query
    from backend.factors.synthesizer import FactorSynthesizer
    import pandas as pd

    # Load factor values for referenced factors
    pool_symbols: list[str] = []
    if stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
        if pool_rows:
            pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

    # Parse expression to find referenced factors
    from backend.factors.synthesizer import FactorSynthesizer
    temp = FactorSynthesizer(pd.DataFrame())
    try:
        referenced = temp._parse_factors(expression)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid expression: {e}")

    if not referenced:
        raise HTTPException(status_code=400, detail="No factors referenced in expression")

    # Load factor values
    ph = ",".join(["%s"] * len(referenced))
    where = "WHERE factor_name IN ({ph})"
    params: list = list(referenced)
    if pool_symbols:
        where += " AND instrument = ANY(%s)"
        params.append(pool_symbols)

    rows = query(
        f"SELECT instrument, date, factor_name, factor_value FROM factor_values {where} ORDER BY date, instrument",
        tuple(params),
    )
    if not rows:
        raise HTTPException(status_code=404, detail="No factor data found for referenced factors")

    df = pd.DataFrame(rows)
    synthesizer = FactorSynthesizer(df)

    try:
        result = synthesizer.evaluate(expression, factor_name=factor_name)
        summary = {
            "factor_name": factor_name,
            "expression": expression,
            "referenced_factors": referenced,
            "row_count": len(result),
            "date_range": [str(result['date'].min()), str(result['date'].max())] if 'date' in result.columns else [],
            "instrument_count": result['instrument'].nunique() if 'instrument' in result.columns else 0,
            "stats": {
                "mean": float(result['factor_value'].mean()),
                "std": float(result['factor_value'].std()),
                "min": float(result['factor_value'].min()),
                "max": float(result['factor_value'].max()),
            },
        }
        return summary
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("Synthesis evaluation failed")
        raise HTTPException(status_code=500, detail=f"Evaluation failed: {e}")


@router.post("/synthesis/generate-candidates")
def generate_synthesis_candidates(
    base_factors: list[str],
    operations: list[str] = None,
):
    """Generate synthetic factor candidates from base factors."""
    from backend.factors.synthesizer import FactorSynthesizer

    synthesizer = FactorSynthesizer(pd.DataFrame())
    candidates = synthesizer.generate_candidates(base_factors, operations)

    return {
        "base_factors": base_factors,
        "candidates": candidates,
        "total": len(candidates),
    }


@router.post("/synthesis/save")
def save_synthetic_factor(
    expression: str,
    factor_name: str,
    stock_pool: str = "",
):
    """Evaluate and save a synthetic factor to factor_values."""
    from backend.core.db import query, execute, transaction
    from backend.factors.synthesizer import FactorSynthesizer
    import pandas as pd

    # Load factor values
    pool_symbols: list[str] = []
    if stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
        if pool_rows:
            pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

    # Parse expression
    from backend.factors.synthesizer import FactorSynthesizer
    temp = FactorSynthesizer(pd.DataFrame())
    referenced = temp._parse_factors(expression)

    ph = ",".join(["%s"] * len(referenced))
    where = f"WHERE factor_name IN ({ph})"
    params: list = list(referenced)
    if pool_symbols:
        where += " AND instrument = ANY(%s)"
        params.append(pool_symbols)

    rows = query(
        f"SELECT instrument, date, factor_name, factor_value FROM factor_values {where}",
        tuple(params),
    )
    if not rows:
        raise HTTPException(status_code=404, detail="No factor data found")

    df = pd.DataFrame(rows)
    synthesizer = FactorSynthesizer(df)

    try:
        result = synthesizer.evaluate(expression, factor_name=factor_name)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Save to factor_values
    saved = 0
    try:
        with transaction() as conn:
            cur = conn.cursor()
            values = [(row['instrument'], row['date'], factor_name, float(row['factor_value']))
                      for _, row in result.iterrows() if not pd.isna(row['factor_value'])]
            if values:
                from psycopg2.extras import execute_values
                execute_values(
                    cur,
                    "INSERT INTO factor_values (instrument, date, factor_name, factor_value) VALUES %s "
                    "ON CONFLICT (instrument, date, factor_name) DO UPDATE SET factor_value = EXCLUDED.factor_value",
                    values,
                    page_size=5000,
                )
                saved = len(values)
            conn.commit()
            cur.close()
    except Exception as e:
        logger.exception("Failed to save synthetic factor")
        raise HTTPException(status_code=500, detail=f"Save failed: {e}")

    # Register factor
    try:
        execute(
            "INSERT INTO factor_registry (factor_id, factor_name, category, description, source, source_detail, factor_type) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (factor_name) DO NOTHING",
            (f"SYN-{factor_name[:8].upper()}", factor_name, "synthetic",
             f"Synthetic: {expression}", "synthesis",
             json.dumps({"expression": expression, "referenced": referenced}),
             "time_series"),
        )
    except Exception:
        pass

    return {
        "factor_name": factor_name,
        "expression": expression,
        "rows_saved": saved,
        "referenced_factors": referenced,
    }


@router.post("/synthesis/evolve")
def evolve_factors(
    base_factors: list[str],
    stock_pool: str = "",
    n_generations: int = 20,
    population_size: int = 50,
):
    """Evolve synthetic factors using genetic programming.

    Args:
        base_factors: Base factor names to combine
        stock_pool: Stock pool filter
        n_generations: Number of generations (default 20)
        population_size: Population size (default 50)

    Returns:
        Top evolved factors sorted by |IC|
    """
    from backend.core.db import query
    from backend.factors.synthesizer import GeneticFactorSynthesizer
    import pandas as pd

    ph = ",".join(["%s"] * len(base_factors))
    pool_symbols: list[str] = []
    if stock_pool:
        pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s OR name = %s", (stock_pool, stock_pool))
        if pool_rows:
            pool_symbols = json.loads(pool_rows[0]["symbols"]) if isinstance(pool_rows[0]["symbols"], str) else []

    where = f"WHERE factor_name IN ({ph})"
    params: list = list(base_factors)
    if pool_symbols:
        where += " AND instrument = ANY(%s)"
        params.append(pool_symbols)

    rows = query(
        f"SELECT instrument, date, factor_name, factor_value FROM factor_values {where}",
        tuple(params),
    )
    if not rows:
        raise HTTPException(status_code=404, detail="No factor data found")

    df = pd.DataFrame(rows)
    synthesizer = GeneticFactorSynthesizer(df)

    # Build forward returns from daily_bars (real market returns, not synthetic)
    date_list = df['date'].unique().tolist()
    inst_list = df['instrument'].unique().tolist()
    bar_sql = "SELECT symbol, date, close FROM daily_bars WHERE symbol = ANY(%s) AND date = ANY(%s) ORDER BY symbol, date"
    bar_rows = query(bar_sql, (inst_list, date_list))
    if bar_rows:
        bar_df = pd.DataFrame(bar_rows)
        bar_df["next_close"] = bar_df.groupby("symbol")["close"].shift(-1)
        bar_df["forward_return"] = bar_df["next_close"] / bar_df["close"] - 1
        fwd = bar_df.dropna(subset=["forward_return"]).set_index(["date", "symbol"])["forward_return"]
    else:
        raise HTTPException(status_code=404, detail="No bar data available for forward return calculation")

    try:
        results = synthesizer.evolve(
            base_factors=base_factors,
            n_generations=n_generations,
            population_size=population_size,
            forward_returns=forward_returns,
        )
        return {
            "base_factors": base_factors,
            "generations": n_generations,
            "population_size": population_size,
            "top_factors": results,
            "total_evolved": len(results),
        }
    except Exception as e:
        logger.exception("Genetic evolution failed")
        raise HTTPException(status_code=500, detail=f"Evolution failed: {e}")
