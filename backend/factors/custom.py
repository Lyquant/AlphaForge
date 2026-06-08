"""Custom factor expression engine — allows users to define factors via formulas.

Supports basic arithmetic operators, rolling windows, and built-in transforms.
Expressions are parsed and evaluated against daily bar data.

Usage:
    from backend.factors.custom import compute_custom_factor
    result = compute_custom_factor(
        expression="close / rolling_mean(close, 20) - 1",
        symbols=["000001", "000002"],
        start_date="2023-01-01",
        end_date="2024-01-01",
    )
"""

import logging
import re
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


# ── Expression parser ───────────────────────────────────────────────────

def compute_custom_factor(
    expression: str,
    symbols: list[str],
    start_date: str = "",
    end_date: str = "",
    factor_name: str = "",
) -> pd.DataFrame:
    """Evaluate a custom factor expression and return factor values.

    Supported operations:
    - Fields: close, open, high, low, volume, amount, adjusted_close
    - Arithmetic: +, -, *, /, **, %, abs()
    - Rolling: rolling_mean(x, w), rolling_std(x, w), rolling_min(x, w),
               rolling_max(x, w), rolling_sum(x, w), rolling_corr(x, y, w)
    - Lag: lag(x, n), shift(x, n)
    - EWM: ewm_mean(x, span)
    - Transform: pct_change(x, n), sign(x), log(x), sqrt(x)
    - Ranking: rank(x), zscore(x)

    Args:
        expression: Factor formula string
        symbols: List of stock codes
        start_date: Start date (YYYY-MM-DD)
        end_date: End date (YYYY-MM-DD)
        factor_name: Optional name for the result column

    Returns:
        DataFrame with columns: instrument, date, factor_name, factor_value
    """
    from backend.core.db import query

    if not symbols:
        return pd.DataFrame()

    # Load bar data
    sym_filter = " AND symbol = ANY(%s)"
    date_filter = ""
    params: list = [symbols]
    if start_date:
        date_filter += " AND date >= %s"
        params.append(start_date)
    if end_date:
        date_filter += " AND date <= %s"
        params.append(end_date)

    rows = query(
        f"SELECT symbol, date, open, high, low, close, volume, amount, adjusted_close "
        f"FROM daily_bars WHERE 1=1{sym_filter}{date_filter} ORDER BY symbol, date",
        tuple(params),
    )
    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index(["date", "symbol"]).sort_index()

    # Build namespace with OHLCV data as 2D arrays
    all_dates = df.index.get_level_values(0).unique()
    all_symbols = df.index.get_level_values(1).unique()

    namespace: dict[str, np.ndarray] = {}
    for col in ["open", "high", "low", "close", "volume", "amount"]:
        if col in df.columns:
            namespace[col] = df[col].unstack(level="symbol").values.astype(np.float64)
    if "adjusted_close" in df.columns:
        namespace["adjusted_close"] = df["adjusted_close"].unstack(level="symbol").values.astype(np.float64)

    # Evaluate expression
    result = _evaluate_expression(expression, namespace)

    if result is None or result.size == 0:
        return pd.DataFrame()

    # Convert back to (instrument, date, factor_value) format
    result_df = pd.DataFrame(
        result.flatten(),
        index=pd.MultiIndex.from_product(
            [all_dates, all_symbols], names=["date", "instrument"]
        ),
        columns=[factor_name or expression[:50]],
    ).dropna().reset_index()
    result_df.columns = ["date", "instrument", "factor_name"]
    result_df["factor_name"] = factor_name or expression[:50]
    result_df.columns = ["date", "instrument", "factor_name", "factor_value"]

    return result_df


def _evaluate_expression(expr: str, ns: dict[str, np.ndarray]) -> np.ndarray:
    """Safely evaluate a factor expression string against 2D array namespace."""
    # Validate expression: only allow known patterns
    _validate_expression(expr)

    # Replace function calls with numpy equivalents
    safe_expr = expr

    # Replace rolling functions
    safe_expr = re.sub(
        r'rolling_mean\((\w+),\s*(\d+)\)',
        r'_rolling_mean(\1, \2)',
        safe_expr,
    )
    safe_expr = re.sub(
        r'rolling_std\((\w+),\s*(\d+)\)',
        r'_rolling_std(\1, \2)',
        safe_expr,
    )
    safe_expr = re.sub(
        r'rolling_min\((\w+),\s*(\d+)\)',
        r'_rolling_min(\1, \2)',
        safe_expr,
    )
    safe_expr = re.sub(
        r'rolling_max\((\w+),\s*(\d+)\)',
        r'_rolling_max(\1, \2)',
        safe_expr,
    )
    safe_expr = re.sub(
        r'rolling_sum\((\w+),\s*(\d+)\)',
        r'_rolling_sum(\1, \2)',
        safe_expr,
    )
    safe_expr = re.sub(
        r'lag\((\w+),\s*(\d+)\)',
        r'_shift(\1, \2)',
        safe_expr,
    )
    safe_expr = re.sub(
        r'shift\((\w+),\s*(\d+)\)',
        r'_shift(\1, \2)',
        safe_expr,
    )
    safe_expr = re.sub(
        r'ewm_mean\((\w+),\s*(\d+)\)',
        r'_ewm_mean(\1, \2)',
        safe_expr,
    )
    safe_expr = re.sub(
        r'rank\((\w+)\)',
        r'_rank(\1)',
        safe_expr,
    )
    safe_expr = re.sub(
        r'zscore\((\w+)\)',
        r'_zscore(\1)',
        safe_expr,
    )
    safe_expr = re.sub(
        r'pct_change\((\w+)(?:,\s*(\d+))?\)',
        r'_pct_change(\1, \2)',
        safe_expr,
    )
    safe_expr = re.sub(
        r'rolling_corr\((\w+),\s*(\w+),\s*(\d+)\)',
        r'_rolling_corr(\1, \2, \3)',
        safe_expr,
    )
    safe_expr = re.sub(
        r'sign\((\w+)\)',
        r'np.sign(\1)',
        safe_expr,
    )
    safe_expr = re.sub(
        r'abs\((\w+)\)',
        r'np.abs(\1)',
        safe_expr,
    )
    safe_expr = re.sub(
        r'log\((\w+)\)',
        r'np.log(\1)',
        safe_expr,
    )
    safe_expr = re.sub(
        r'sqrt\((\w+)\)',
        r'np.sqrt(\1)',
        safe_expr,
    )

    # Build safe namespace
    safe_ns = {k: v for k, v in ns.items() if isinstance(v, np.ndarray)}
    safe_ns["np"] = np
    safe_ns["_rolling_mean"] = lambda x, w: _rolling_mean(x, w)
    safe_ns["_rolling_std"] = lambda x, w: _rolling_std(x, w)
    safe_ns["_rolling_min"] = lambda x, w: _rolling_min(x, w)
    safe_ns["_rolling_max"] = lambda x, w: _rolling_max(x, w)
    safe_ns["_rolling_sum"] = lambda x, w: _rolling_sum(x, w)
    safe_ns["_shift"] = lambda x, n: _shift(x, n)
    safe_ns["_ewm_mean"] = lambda x, s: _ewm_mean(x, s)
    safe_ns["_rank"] = lambda x: _rank_2d(x)
    safe_ns["_zscore"] = lambda x: _zscore_2d(x)
    safe_ns["_pct_change"] = lambda x, n=1: _pct_change(x, n)
    safe_ns["_rolling_corr"] = lambda x, y, w: _rolling_corr(x, y, w)

    try:
        result = eval(safe_expr, {"__builtins__": {}}, safe_ns)  # noqa: S307
    except Exception as e:
        logger.error(f"Expression evaluation failed: {expr} — {e}")
        return np.full((1, 1), np.nan)

    if isinstance(result, np.ndarray):
        return result
    return np.array(result)


def _validate_expression(expr: str):
    """AST-based validation: reject anything beyond allowed arithmetic/rolling ops.

    Replaces the old regex + keyword blacklist approach, which was bypassable
    via Python introspection (e.g. [().__class__.__bases__...]).
    """
    import ast

    ALLOWED_NAMES = {
        "close", "open", "high", "low", "volume", "amount", "adjusted_close",
        "np", "nan",
        # Also allow function names — they appear as Name nodes in the AST
        "rolling_mean", "rolling_std", "rolling_min", "rolling_max",
        "rolling_sum", "rolling_corr",
        "lag", "shift", "ewm_mean",
        "pct_change", "sign", "abs", "log", "sqrt",
        "rank", "zscore",
    }
    ALLOWED_FUNCTIONS = {
        "rolling_mean", "rolling_std", "rolling_min", "rolling_max",
        "rolling_sum", "rolling_corr",
        "lag", "shift", "ewm_mean",
        "pct_change", "sign", "abs", "log", "sqrt",
        "rank", "zscore",
    }

    tree = ast.parse(expr, mode="eval")

    class _ExprChecker(ast.NodeVisitor):
        def __init__(self):
            self.errors: list[str] = []

        def visit_Attribute(self, node: ast.Attribute):
            # Block all attribute access (no obj.attr — prevents __class__, __import__, etc.)
            self.errors.append(f"Attribute access not allowed: .{node.attr}")

        def visit_Name(self, node: ast.Name):
            if node.id not in ALLOWED_NAMES and node.id not in ("True", "False", "None"):
                self.errors.append(f"Unknown name: {node.id}")

        def visit_Call(self, node: ast.Call):
            if isinstance(node.func, ast.Name):
                if node.func.id not in ALLOWED_FUNCTIONS:
                    self.errors.append(f"Unknown function: {node.func.id}")
            self.generic_visit(node)

        def visit_Import(self, node: ast.Import):
            self.errors.append("Import not allowed")

        def visit_ImportFrom(self, node: ast.ImportFrom):
            self.errors.append("Import not allowed")

        def visit_Lambda(self, node: ast.Lambda):
            self.errors.append("Lambda not allowed")

        def visit_Exec(self, node: ast.Exec):
            self.errors.append("Exec not allowed")

        def visit_Constant(self, node: ast.Constant):
            # Allow numeric/string constants
            pass

        def visit_Expr(self, node: ast.Expr):
            self.generic_visit(node)

    checker = _ExprChecker()
    checker.visit(tree)
    if checker.errors:
        raise ValueError(f"Expression validation failed: {'; '.join(checker.errors)}")


# ── NumPy rolling operations ────────────────────────────────────────────

def _rolling_mean(arr: np.ndarray, window: int) -> np.ndarray:
    """Rolling mean along axis=0 (dates)."""
    cumsum = np.cumsum(arr, axis=0)
    cumsum = np.concatenate([np.zeros((1, arr.shape[1])), cumsum], axis=0)
    result = (cumsum[window:] - cumsum[:-window]) / window
    return np.concatenate([np.full((window - 1, arr.shape[1]), np.nan), result], axis=0)


def _rolling_std(arr: np.ndarray, window: int) -> np.ndarray:
    """Rolling std along axis=0."""
    cumsum = np.nancumsum(arr, axis=0)
    cumsum_sq = np.nancumsum(arr ** 2, axis=0)
    cumsum = np.concatenate([np.zeros((1, arr.shape[1])), cumsum], axis=0)
    cumsum_sq = np.concatenate([np.zeros((1, arr.shape[1])), cumsum_sq], axis=0)
    mean = (cumsum[window:] - cumsum[:-window]) / window
    mean_sq = (cumsum_sq[window:] - cumsum_sq[:-window]) / window
    var = mean_sq - mean ** 2
    var = np.maximum(var, 0)  # Avoid negative due to floating point
    result = np.sqrt(var)
    return np.concatenate([np.full((window - 1, arr.shape[1]), np.nan), result], axis=0)


def _rolling_min(arr: np.ndarray, window: int) -> np.ndarray:
    """Rolling min along axis=0 using pandas for NaN handling."""
    df = pd.DataFrame(arr)
    return df.rolling(window, min_periods=1).min().values


def _rolling_max(arr: np.ndarray, window: int) -> np.ndarray:
    """Rolling max along axis=0."""
    df = pd.DataFrame(arr)
    return df.rolling(window, min_periods=1).max().values


def _rolling_sum(arr: np.ndarray, window: int) -> np.ndarray:
    """Rolling sum along axis=0."""
    df = pd.DataFrame(arr)
    return df.rolling(window, min_periods=1).sum().values


def _shift(arr: np.ndarray, n: int) -> np.ndarray:
    """Shift array down by n rows (lag)."""
    result = np.full_like(arr, np.nan)
    result[n:] = arr[:-n]
    return result


def _ewm_mean(arr: np.ndarray, span: int) -> np.ndarray:
    """Exponential weighted mean along axis=0."""
    df = pd.DataFrame(arr)
    return df.ewm(span=span, adjust=False).mean().values


def _rank_2d(arr: np.ndarray) -> np.ndarray:
    """Cross-sectional rank (by column, i.e., across symbols per date)."""
    result = np.full_like(arr, np.nan)
    for i in range(arr.shape[0]):
        row = arr[i]
        valid = ~np.isnan(row)
        if valid.sum() > 0:
            from scipy.stats import rankdata
            result[i][valid] = rankdata(row[valid])
    return result


def _zscore_2d(arr: np.ndarray) -> np.ndarray:
    """Cross-sectional z-score per date."""
    result = np.full_like(arr, np.nan)
    for i in range(arr.shape[0]):
        row = arr[i]
        valid = ~np.isnan(row)
        if valid.sum() > 1:
            mean = np.mean(row[valid])
            std = np.std(row[valid])
            if std > 1e-10:
                result[i][valid] = (row[valid] - mean) / std
    return result


def _pct_change(arr: np.ndarray, n: int = 1) -> np.ndarray:
    """Percentage change along axis=0 with n-period lag."""
    result = np.full_like(arr, np.nan)
    result[n:] = (arr[n:] - arr[:-n]) / (arr[:-n] + 1e-10)
    return result


def _rolling_corr(x: np.ndarray, y: np.ndarray, window: int) -> np.ndarray:
    """Rolling correlation between two 2D arrays along axis=0."""
    result = np.full((x.shape[0], x.shape[1]), np.nan)
    for j in range(x.shape[1]):
        x_col = x[:, j]
        y_col = y[:, j]
        for i in range(window - 1, x.shape[0]):
            x_win = x_col[i - window + 1:i + 1]
            y_win = y_col[i - window + 1:i + 1]
            valid = ~np.isnan(x_win) & ~np.isnan(y_win)
            if valid.sum() > 2:
                from scipy.stats import pearsonr
                try:
                    result[i, j], _ = pearsonr(x_win[valid], y_win[valid])
                except Exception:
                    pass
    return result
