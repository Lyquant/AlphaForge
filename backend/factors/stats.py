"""Statistical corrections for multiple testing in factor research.

When evaluating many factors simultaneously, some will appear significant
by chance alone. These corrections control for that inflation.
"""

import numpy as np
from typing import Optional


def p_value_from_ic(ic_values: np.ndarray) -> float:
    """Two-sided p-value from an IC time series using t-distribution.

    Tests H0: IC_mean = 0 using a one-sample t-test.

    Args:
        ic_values: Array of daily IC values.

    Returns:
        Two-sided p-value.
    """
    n = len(ic_values)
    if n < 3:
        return 1.0
    mean = np.mean(ic_values)
    std = np.std(ic_values, ddof=1)
    if std < 1e-10:
        return 1.0 if abs(mean) < 1e-10 else 0.0
    t_stat = mean / (std / np.sqrt(n))
    # Approximate using normal for large n (n > 30)
    if n > 30:
        from scipy.stats import norm
        return float(2 * (1 - norm.cdf(abs(t_stat))))
    from scipy.stats import t as t_dist
    return float(2 * (1 - t_dist.cdf(abs(t_stat), df=n - 1)))


def bonferroni_correction(
    p_values: list[float],
    alpha: float = 0.05,
) -> dict:
    """Bonferroni multiple testing correction.

    The most conservative correction: rejects H0 only if
    p < alpha / n_tests.

    Args:
        p_values: List of raw p-values.
        alpha: Family-wise error rate target.

    Returns:
        Dict with 'adjusted_p_values', 'significant', 'n_significant',
        'n_tests', 'alpha'.
    """
    n = len(p_values)
    adjusted = [min(1.0, p * n) for p in p_values]
    significant = [p <= alpha for p in adjusted]
    return {
        "adjusted_p_values": [round(p, 6) for p in adjusted],
        "significant": significant,
        "n_significant": sum(significant),
        "n_tests": n,
        "alpha": alpha,
        "method": "bonferroni",
    }


def fdr_correction(
    p_values: list[float],
    alpha: float = 0.05,
    method: str = "bh",
) -> dict:
    """False Discovery Rate correction (Benjamini-Hochberg or Benjamini-Yekutieli).

    BH controls FDR under independence or positive dependence.
    BY is more conservative and valid for arbitrary dependence.

    Args:
        p_values: List of raw p-values.
        alpha: Target FDR level.
        method: "bh" (Benjamini-Hochberg) or "by" (Benjamini-Yekutieli).

    Returns:
        Dict with 'adjusted_p_values' (q-values), 'significant',
        'n_significant', 'n_tests', 'alpha', 'method'.
    """
    n = len(p_values)
    if n == 0:
        return {"adjusted_p_values": [], "significant": [], "n_significant": 0,
                "n_tests": 0, "alpha": alpha, "method": method}

    # Sort p-values
    sorted_indices = np.argsort(p_values)
    sorted_p = [p_values[i] for i in sorted_indices]

    # Compute critical values
    if method == "by":
        # Benjamini-Yekutieli: more conservative
        c_alpha = sum(1.0 / (i + 1) for i in range(1, n + 1))
        thresholds = [(i + 1) / n * alpha / c_alpha for i in range(n)]
    else:
        # Benjamini-Hochberg (default)
        thresholds = [(i + 1) / n * alpha for i in range(n)]

    # Find the largest k where sorted_p[k] <= threshold[k]
    q_values = [1.0] * n
    for i in range(n - 1, -1, -1):
        # q-value = min over all j >= i of (n/j * p_sorted[j])
        q_values[sorted_indices[i]] = min(
            1.0,
            min(n / (j + 1) * sorted_p[j] for j in range(i, n))
        )

    # Ensure monotonicity (q-values should be non-decreasing with p-values)
    for i in range(n - 2, -1, -1):
        idx = sorted_indices[i]
        idx_next = sorted_indices[i + 1]
        q_values[idx] = min(q_values[idx], q_values[idx_next])

    significant = [q <= alpha for q in q_values]

    return {
        "adjusted_p_values": [round(q, 6) for q in q_values],
        "significant": significant,
        "n_significant": sum(significant),
        "n_tests": n,
        "alpha": alpha,
        "method": method,
    }
