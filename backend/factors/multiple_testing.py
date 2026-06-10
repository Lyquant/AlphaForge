"""Multiple testing correction for factor research.

When screening hundreds of factor candidates, naive p-value thresholds
(0.05) produce too many false discoveries. This module implements:

- Benjamini-Hochberg (BH) procedure — controls False Discovery Rate (FDR)
- Bonferroni correction — conservative, controls Family-Wise Error Rate (FWER)
- Storey's q-value — adaptive FDR estimation

Usage:
    # After mining 200 factors with p-values:
    significant = benjamini_hochberg(p_values, alpha=0.05)
    # significant[i] == True means factor i survives FDR correction
"""

from __future__ import annotations

import numpy as np


def benjamini_hochberg(
    p_values: list[float],
    alpha: float = 0.05,
) -> list[bool]:
    """Benjamini-Hochberg FDR correction.

    Procedure:
    1. Sort p-values: p_(1) ≤ p_(2) ≤ ... ≤ p_(m)
    2. Find largest k such that p_(k) ≤ k/m * α
    3. Reject H_0 for all i ≤ k

    Args:
        p_values: Raw p-values for each hypothesis test.
        alpha: Target FDR level (default 0.05).

    Returns:
        List of booleans — True if hypothesis survives correction.
    """
    m = len(p_values)
    if m == 0:
        return []

    # Sort p-values, keeping track of original indices
    indexed = sorted(enumerate(p_values), key=lambda x: x[1])
    sorted_indices = [i for i, _ in indexed]
    sorted_p = [p for _, p in indexed]

    # Find rejection threshold
    thresholds = [(i + 1) / m * alpha for i in range(m)]
    rejected = [False] * m

    # Find largest k where p_(k) ≤ k/m * α
    k_max = -1
    for i in range(m - 1, -1, -1):
        if sorted_p[i] <= thresholds[i]:
            k_max = i
            break

    if k_max >= 0:
        for i in range(k_max + 1):
            rejected[sorted_indices[i]] = True

    return rejected


def bonferroni(
    p_values: list[float],
    alpha: float = 0.05,
) -> list[bool]:
    """Bonferroni correction — controls FWER.

    Adjusted p-value: p_adj = min(p * m, 1.0)

    Args:
        p_values: Raw p-values.
        alpha: Significance level.

    Returns:
        List of booleans — True if hypothesis survives correction.
    """
    m = len(p_values)
    if m == 0:
        return []
    threshold = alpha / m
    return [p <= threshold for p in p_values]


def holm_bonferroni(
    p_values: list[float],
    alpha: float = 0.05,
) -> list[bool]:
    """Holm-Bonferroni step-down procedure — uniformly more powerful than Bonferroni.

    Args:
        p_values: Raw p-values.
        alpha: Significance level.

    Returns:
        List of booleans — True if hypothesis survives correction.
    """
    m = len(p_values)
    if m == 0:
        return []

    indexed = sorted(enumerate(p_values), key=lambda x: x[1])
    sorted_indices = [i for i, _ in indexed]
    sorted_p = [p for _, p in indexed]

    rejected = [False] * m
    for i in range(m):
        threshold = alpha / (m - i)
        if sorted_p[i] <= threshold:
            rejected[sorted_indices[i]] = True
        else:
            break  # Step-down: stop at first non-rejection

    return rejected


def compute_q_values(
    p_values: list[float],
    pi0: float | None = None,
) -> list[float]:
    """Compute Storey-style q-values (adjusted p-values for FDR).

    q_i = min over j>=i of (π₀ * m * p_(j) / j)

    Args:
        p_values: Raw p-values.
        pi0: Proportion of true null hypotheses. If None, estimated from data.

    Returns:
        List of q-values (FDR-adjusted p-values).
    """
    m = len(p_values)
    if m == 0:
        return []

    # Estimate π₀ if not provided
    if pi0 is None:
        pi0 = _estimate_pi0(p_values)

    # Sort p-values
    indexed = sorted(enumerate(p_values), key=lambda x: x[1])
    sorted_p = np.array([p for _, p in indexed])

    # Compute q-values
    q_sorted = np.zeros(m)
    q_sorted[-1] = min(pi0 * m * sorted_p[-1] / m, 1.0)
    for i in range(m - 2, -1, -1):
        q_sorted[i] = min(
            pi0 * m * sorted_p[i] / (i + 1),
            q_sorted[i + 1],
        )

    # Map back to original order
    q_values = np.zeros(m)
    for orig_idx, _ in indexed:
        q_values[orig_idx] = q_sorted[
            [i for i, (oi, _) in enumerate(indexed) if oi == orig_idx][0]
        ]

    return q_values.tolist()


def _estimate_pi0(p_values: list[float], lambda_val: float = 0.5) -> float:
    """Estimate proportion of true null hypotheses.

    Uses the bootstrap estimator at a given λ.

    Args:
        p_values: Raw p-values.
        lambda_val: Tuning parameter (0 < λ < 1). Default 0.5.

    Returns:
        Estimated π₀ in [0, 1].
    """
    m = len(p_values)
    if m == 0:
        return 1.0
    arr = np.array(p_values)
    # π₀(λ) = #{p_i > λ} / (m * (1 - λ))
    pi0 = float(np.sum(arr > lambda_val)) / (m * (1 - lambda_val))
    return min(max(pi0, 0.0), 1.0)


def apply_fdr_to_mining_results(
    candidates,
    alpha: float = 0.05,
) -> list:
    """Apply FDR correction to factor mining results.

    Computes p-values from t-statistics, then applies BH procedure.
    Marks candidates with `fdr_significant` attribute.

    Args:
        candidates: List of FactorCandidate objects.
        alpha: Target FDR level.

    Returns:
        Same list with fdr_significant and q_value attributes set.
    """
    if not candidates:
        return candidates

    # Compute p-values from t-statistics (two-tailed)
    from scipy import stats as scipy_stats

    t_stats = [getattr(c, "t_stat", 0.0) for c in candidates]
    df = max(30, len(candidates) - 1)  # Approximate degrees of freedom

    p_values = []
    for t in t_stats:
        # Two-tailed p-value
        p = float(2 * (1 - scipy_stats.t.cdf(abs(t), df=df)))
        p_values.append(p)

    # Apply BH correction
    significant = benjamini_hochberg(p_values, alpha=alpha)

    # Compute q-values
    q_values = compute_q_values(p_values)

    for i, c in enumerate(candidates):
        c.fdr_significant = significant[i]
        c.q_value = round(q_values[i], 4)
        c.raw_p_value = round(p_values[i], 6)

    return candidates
