"""Genetic Factor Mining — evolve new factors via genetic programming.

Combines existing factors through mathematical operations to discover
alpha factors that outperform their parents. Uses standard GP approach:
1. Select high-IC factors as initial population
2. Apply crossover (combine sub-expressions) and mutation (modify operations)
3. Evaluate offspring IC against forward returns
4. Keep top performers, repeat
"""
from __future__ import annotations

import logging
import random
import uuid
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.stats import rankdata

from backend.factors.numpy_ops import (
    rolling_mean, rolling_std, rolling_corr,
    pct_change, ewm_mean,
)
from backend.factors.evaluator import FactorEvaluator

logger = logging.getLogger(__name__)

# ── Genetic Operations ────────────────────────────────────────────────────

@dataclass
class FactorExpression:
    """A factor expression tree node."""
    name: str
    # Tree: either a leaf (factor_name) or an operation (op + children)
    op: str | None = None       # "abs", "neg", "log", "rank", "add", "sub", "mul", "div", "corr", "diff"
    children: list = field(default_factory=list)
    params: dict = field(default_factory=dict)  # window, etc.

    def __hash__(self):
        return hash(self._key())

    def _key(self):
        if self.op is None:
            return f"leaf({self.name})"
        return f"{self.op}({','.join(c._key() for c in self.children)})"

    def display(self) -> str:
        """Human-readable expression."""
        if self.op is None:
            return self.name
        if len(self.children) == 1:
            child = self.children[0].display()
            if self.op in ("abs", "neg", "log"):
                return f"{self.op}({child})"
            return f"{self.op}({child})"
        left = self.children[0].display()
        right = self.children[1].display()
        return f"({left} {self.op} {right})"


# ── GP Engine ─────────────────────────────────────────────────────────────

class GeneticFactorMiner:
    """Genetic programming for factor evolution."""

    UNARY_OPS = ["abs", "neg", "rank", "log", "sign"]
    BINARY_OPS = ["add", "sub", "mul", "div", "corr"]
    WINDOW_OPS = ["rolling_mean", "rolling_std", "rolling_corr"]
    WINDOWS = [5, 10, 20, 30, 60]

    def __init__(self, factor_data: pd.DataFrame, forward_returns: pd.Series,
                 pool_name: str = ""):
        """
        Args:
            factor_data: DataFrame indexed by (date, instrument) with factor columns
            forward_returns: Series indexed by (date, instrument)
            pool_name: Stock pool name for logging
        """
        self.factor_data = factor_data
        self.forward_returns = forward_returns
        self.pool_name = pool_name
        self.population: list[tuple[FactorExpression, float]] = []  # (expr, ic_mean)
        self.history: list[dict] = []

    def _compute_expression(self, expr: FactorExpression) -> np.ndarray | None:
        """Compute factor values for an expression across all (date, instrument)."""
        if expr.op is None:
            # Leaf: return existing factor
            if expr.name in self.factor_data.columns:
                return self.factor_data[expr.name].values
            return None

        if len(expr.children) == 0:
            return None

        if len(expr.children) == 1:
            child_val = self._compute_expression(expr.children[0])
            if child_val is None:
                return None

            if expr.op == "abs":
                return np.abs(child_val)
            elif expr.op == "neg":
                return -child_val
            elif expr.op == "rank":
                # Cross-sectional rank per date
                return self._cs_rank(child_val)
            elif expr.op == "log":
                safe = np.abs(child_val) + 1e-8
                return np.log(safe)
            elif expr.op == "sign":
                return np.sign(child_val)
            elif expr.op == "rolling_mean":
                # Not applicable to single array without date boundaries
                return child_val
            return None

        if len(expr.children) == 2:
            left = self._compute_expression(expr.children[0])
            right = self._compute_expression(expr.children[1])
            if left is None or right is None:
                return None

            if expr.op == "add":
                return left + right
            elif expr.op == "sub":
                return left - right
            elif expr.op == "mul":
                return left * right
            elif expr.op == "div":
                safe_right = np.where(np.abs(right) < 1e-10, 1e-10, right)
                return left / safe_right
            elif expr.op == "corr":
                # Rolling correlation
                w = expr.params.get("window", 20)
                return self._rolling_corr(left, right, w)
            return None

        return None

    def _cs_rank(self, values: np.ndarray) -> np.ndarray:
        """Cross-sectional rank — rank within each date."""
        # For 1D array, just return rank (simplified — in production, need date grouping)
        valid = ~np.isnan(values)
        result = np.full_like(values, np.nan)
        result[valid] = rankdata(values[valid]) / (valid.sum() + 1e-8)
        return result

    def _rolling_corr(self, a: np.ndarray, b: np.ndarray, window: int) -> np.ndarray:
        """Rolling correlation on 1D array (simplified)."""
        n = len(a)
        result = np.full(n, np.nan)
        for i in range(window, n):
            wa = a[i-window:i]
            wb = b[i-window:i]
            valid = ~(np.isnan(wa) | np.isnan(wb))
            if valid.sum() >= window // 2:
                wa_v = wa[valid]
                wb_v = wb[valid]
                if wa_v.std() > 1e-10 and wb_v.std() > 1e-10:
                    result[i] = np.corrcoef(wa_v, wb_v)[0, 1]
        return result

    def _evaluate_factor(self, expr: FactorExpression) -> float | None:
        """Evaluate a factor's IC mean against forward returns."""
        values = self._compute_expression(expr)
        if values is None:
            return None

        # Build aligned DataFrame
        idx = self.factor_data.index
        valid = ~np.isnan(values) & ~np.isnan(self.forward_returns.values)
        if valid.sum() < 30:
            return None

        dates = idx.get_level_values(0)
        factor_df = pd.DataFrame(
            {"factor": values},
            index=idx,
        )
        factor_df["forward_return"] = self.forward_returns.values

        evaluator = FactorEvaluator()
        try:
            results = evaluator.evaluate(
                factor_df[["factor"]],
                pd.DataFrame({"forward_return": self.forward_returns.values}, index=idx),
            )
            if results:
                return results[0].ic_mean
        except Exception:
            pass

        # Fallback: simple IC computation
        fac = values[valid]
        fwd = self.forward_returns.values[valid]
        if np.ptp(fac) < 1e-10 or np.ptp(fwd) < 1e-10:
            return None
        return float(np.corrcoef(rankdata(fac), rankdata(fwd))[0, 1])

    def _random_unary(self) -> str:
        return random.choice(self.UNARY_OPS)

    def _random_binary(self) -> str:
        return random.choice(self.BINARY_OPS)

    def _random_leaf(self) -> FactorExpression:
        return FactorExpression(name=random.choice(self.factor_data.columns.tolist()))

    def _random_expression(self, max_depth: int = 3) -> FactorExpression:
        """Generate a random factor expression."""
        if max_depth <= 0 or random.random() < 0.5:
            return self._random_leaf()

        op_type = random.choice(["unary", "binary"])
        if op_type == "unary":
            return FactorExpression(
                op=self._random_unary(),
                children=[self._random_expression(max_depth - 1)],
            )
        else:
            op = self._random_binary()
            params = {}
            if op == "corr":
                params["window"] = random.choice(self.WINDOWS)
            return FactorExpression(
                op=op,
                children=[
                    self._random_expression(max_depth - 1),
                    self._random_expression(max_depth - 1),
                ],
                params=params,
            )

    def _crossover(self, parent1: FactorExpression, parent2: FactorExpression) -> FactorExpression:
        """Crossover: swap subtrees between parents."""
        def _pick_subtree(expr: FactorExpression) -> FactorExpression:
            if random.random() < 0.5 or not expr.children:
                return expr
            return _pick_subtree(random.choice(expr.children))

        subtree = _pick_subtree(parent2)
        # Create a copy of parent1 with one subtree replaced
        def _replace(expr: FactorExpression, target_op: str | None) -> FactorExpression:
            new_children = [_replace(c, target_op) for c in expr.children]
            if expr.op == target_op:
                return subtree  # replace here
            return FactorExpression(op=expr.op, children=new_children, params=expr.params, name=expr.name)

        # 50% chance to just copy parent
        if random.random() < 0.5:
            return parent1
        return _replace(parent1, parent2.op if parent2.op else "leaf")

    def _mutate(self, expr: FactorExpression) -> FactorExpression:
        """Mutation: randomly modify a subtree."""
        if random.random() < 0.3:
            return self._random_expression(max_depth=2)

        if not expr.children:
            return self._random_leaf()

        idx = random.randint(0, len(expr.children) - 1)
        new_children = list(expr.children)
        new_children[idx] = self._mutate(expr.children[idx])
        return FactorExpression(op=expr.op, children=new_children, params=expr.params, name=expr.name)

    def evolve(self, generations: int = 20, population_size: int = 50,
               mutation_rate: float = 0.2, elite_fraction: float = 0.1) -> list[dict]:
        """Run genetic evolution.

        Returns list of evolved factors with their IC metrics.
        """
        logger.info("Genetic evolution: gen=%d, pop=%d, mutation=%.1f",
                      generations, population_size, mutation_rate)

        # Initialize population with random expressions
        self.population = []
        for _ in range(population_size):
            expr = self._random_expression(max_depth=3)
            ic = self._evaluate_factor(expr)
            if ic is not None and not np.isnan(ic):
                self.population.append((expr, ic))

        # Sort by absolute IC
        self.population.sort(key=lambda x: abs(x[1]), reverse=True)

        elite_count = max(1, int(population_size * elite_fraction))
        best_overall = None

        for gen in range(generations):
            new_population = []

            # Elitism: keep top performers
            for expr, ic in self.population[:elite_count]:
                new_population.append((expr, ic))
                if best_overall is None or abs(ic) > abs(best_overall[1]):
                    best_overall = (expr, ic)

            # Generate offspring
            attempts = 0
            while len(new_population) < population_size and attempts < population_size * 2:
                attempts += 1

                # Tournament selection
                candidates = random.sample(self.population, min(3, len(self.population)))
                parent1 = max(candidates, key=lambda x: abs(x[1]))[0]
                candidates = random.sample(self.population, min(3, len(self.population)))
                parent2 = max(candidates, key=lambda x: abs(x[1]))[0]

                # Crossover
                child = self._crossover(parent1, parent2)

                # Mutation
                if random.random() < mutation_rate:
                    child = self._mutate(child)

                # Evaluate
                ic = self._evaluate_factor(child)
                if ic is not None and not np.isnan(ic):
                    new_population.append((child, ic))

            # Sort and keep best
            new_population.sort(key=lambda x: abs(x[1]), reverse=True)
            self.population = new_population[:population_size]

            gen_best = self.population[0] if self.population else None
            gen_avg = np.mean([abs(ic) for _, ic in self.population]) if self.population else 0

            gen_info = {
                "generation": gen,
                "best_ic": round(gen_best[1], 6) if gen_best else None,
                "best_expr": gen_best[0].display() if gen_best else None,
                "avg_abs_ic": round(gen_avg, 6),
                "population_size": len(self.population),
            }
            self.history.append(gen_info)
            logger.info("Gen %d: best IC=%.6f, avg IC=%.6f, pop=%d",
                       gen, gen_info["best_ic"], gen_info["avg_abs_ic"], gen_info["population_size"])

        # Return top factors
        self.population.sort(key=lambda x: abs(x[1]), reverse=True)
        results = []
        for expr, ic in self.population[:20]:
            if abs(ic) > 0.005:
                results.append({
                    "expression": expr.display(),
                    "name": f"genetic_{uuid.uuid4().hex[:8]}",
                    "ic_mean": round(ic, 6),
                    "category": "genetic",
                })

        return results
