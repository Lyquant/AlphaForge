"""Factors — factor computation, evaluation, and research.

Modules:
- library/: Factor implementations (price-volume, technical)
- pipeline.py: Batch factor computation
- evaluator.py: IC/IR/monotonicity evaluation
- combiner.py: Factor combination
- research.py: Deep factor analysis workbench
"""

from backend.factors.evaluator import FactorEvaluator, FactorMetrics
from backend.factors.research import FactorResearch
from backend.factors.pipeline import FactorPipeline
from backend.factors.combiner import (
    cross_sectional_normalize,
    neutralize_market_cap,
    combine_factors,
)

__all__ = [
    "FactorEvaluator", "FactorMetrics",
    "FactorResearch", "FactorPipeline",
    "cross_sectional_normalize", "neutralize_market_cap", "combine_factors",
]
