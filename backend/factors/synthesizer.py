"""Factor synthesis engine — combines existing factors via mathematical expressions.

Supports expressions like:
  - (momentum_20d + momentum_60d) / 2
  - volatility_20d * -1  (inverse volatility)
  - (rank(ma_ratio_5d) + rank(volume_ratio_10d)) / 2
  - factor_a - factor_b  (spread)

Operations:
  - Basic math: +, -, *, /, **
  - Functions: rank(), abs(), sqrt(), log(), exp(), sign()
  - Aggregation: mean(), max(), min() over multiple factors
"""

import ast
import logging
import re

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# ── Expression validation (AST-based) ─────────────────────────────────

_ALLOWED_FUNC_NAMES = frozenset({
    "rank", "abs", "sqrt", "log", "exp", "sign", "mean", "max", "min", "zscore",
})
_ALLOWED_AST_NODES = frozenset({
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.USub, ast.UAdd,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.Mod,
    ast.Call, ast.Name, ast.Load, ast.Constant, ast.Attribute,
    ast.List, ast.Tuple,
    # Subscript for array indexing: factor[0]
    ast.Subscript, ast.Index, ast.Slice,
})
_BLOCKED_ATTRIBUTES = frozenset({
    "__class__", "__bases__", "__subclasses__", "__globals__",
    "__builtins__", "__import__", "__dict__", "__code__",
    "__func__", "__self__", "__module__",
})


def _validate_synthesis_expression(expression: str) -> None:
    """AST-based validation: reject anything beyond allowed arithmetic/func calls.

    Prevents sandbox escape via Python introspection
    (e.g. [().__class__.__bases__[0].__subclasses__()]).
    """
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as e:
        raise ValueError(f"Invalid expression syntax: {e}")

    for node in ast.walk(tree):
        if type(node) not in _ALLOWED_AST_NODES:
            raise ValueError(
                f"Expression contains disallowed syntax: {type(node).__name__} "
                f"at line {node.lineno if hasattr(node, 'lineno') else '?'}"
            )
        # Block attribute access to dunder names
        if isinstance(node, ast.Attribute) and node.attr in _BLOCKED_ATTRIBUTES:
            raise ValueError(f"Attribute access to '{node.attr}' is not allowed")
        # Ensure function calls are to allowed functions only
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id not in _ALLOWED_FUNC_NAMES:
                raise ValueError(f"Function '{node.func.id}' is not allowed in factor expressions")


class FactorSynthesizer:
    """Combine factor values using mathematical expressions."""

    # Allowed functions
    ALLOWED_FUNCS = {'rank', 'abs', 'sqrt', 'log', 'exp', 'sign', 'mean', 'max', 'min', 'zscore'}

    def __init__(self, factor_data: pd.DataFrame):
        """Initialize with factor values DataFrame.

        Args:
            factor_data: DataFrame with columns [date, instrument, factor_name, factor_value]
        """
        self.factor_data = factor_data
        self._pivot = factor_data.pivot_table(
            index=['date', 'instrument'], columns='factor_name', values='factor_value'
        )

    def evaluate(self, expression: str, factor_name: str = "synthetic") -> pd.DataFrame:
        """Evaluate a factor expression and return synthetic factor values.

        Args:
            expression: Mathematical expression referencing factor names
            factor_name: Name for the resulting synthetic factor

        Returns:
            DataFrame with [date, instrument, factor_name, factor_value]
        """
        # Parse expression to find referenced factors
        referenced = self._parse_factors(expression)
        missing = [f for f in referenced if f not in self._pivot.columns]
        if missing:
            raise ValueError(f"Factors not found: {missing}")

        # Evaluate expression
        result = self._evaluate_expr(expression, self._pivot)

        # Convert back to long format
        result.name = factor_name
        return result.reset_index().rename(columns={0: 'factor_value'})

    def _parse_factors(self, expression: str) -> list[str]:
        """Extract factor names from expression."""
        # Remove function calls and operators
        cleaned = re.sub(r'\b(rank|abs|sqrt|log|exp|sign|mean|max|min|zscore)\s*\(', ' ', expression)
        cleaned = re.sub(r'[+\-*/()^]', ' ', cleaned)
        # Extract identifiers
        factors = re.findall(r'\b[a-zA-Z_][a-zA-Z0-9_]*\b', cleaned)
        return [f for f in factors if f not in self.ALLOWED_FUNCS]

    def _evaluate_expr(self, expression: str, pivot: pd.DataFrame) -> pd.Series:
        """Safely evaluate expression using factor values."""
        # Validate expression AST before evaluation
        _validate_synthesis_expression(expression)

        # Create namespace with factor values
        namespace = {}
        for col in pivot.columns:
            namespace[col] = pivot[col]

        # Add functions
        namespace['rank'] = lambda x: x.groupby(level=0).rank(pct=True)
        namespace['abs'] = np.abs
        namespace['sqrt'] = np.sqrt
        namespace['log'] = np.log
        namespace['exp'] = np.exp
        namespace['sign'] = np.sign
        namespace['zscore'] = lambda x: (x - x.groupby(level=0).transform('mean')) / x.groupby(level=0).transform('std')

        # Replace ^ with ** for power
        expression = expression.replace('^', '**')

        try:
            result = eval(expression, {"__builtins__": {}}, namespace)
            return result
        except Exception as e:
            raise ValueError(f"Expression evaluation failed: {e}")

    def batch_evaluate(self, expressions: dict[str, str]) -> pd.DataFrame:
        """Evaluate multiple expressions and combine results.

        Args:
            expressions: Dict of {factor_name: expression}

        Returns:
            Combined DataFrame with all synthetic factors
        """
        results = []
        for name, expr in expressions.items():
            try:
                df = self.evaluate(expr, factor_name=name)
                results.append(df)
            except Exception as e:
                logger.warning(f"Failed to evaluate '{name}': {e}")

        if not results:
            return pd.DataFrame()

        return pd.concat(results, ignore_index=True)

    def generate_candidates(self, base_factors: list[str], operations: list[str] = None) -> list[dict]:
        """Generate synthetic factor candidates from base factors.

        Args:
            base_factors: List of base factor names to combine
            operations: List of operations to apply (default: all)

        Returns:
            List of {name, expression, description} dicts
        """
        if operations is None:
            operations = ['mean', 'diff', 'ratio', 'product', 'inverse']

        candidates = []

        # Mean combinations (pairs)
        if 'mean' in operations:
            for i, f1 in enumerate(base_factors):
                for f2 in base_factors[i+1:]:
                    candidates.append({
                        'name': f'mean_{f1}_{f2}',
                        'expression': f'({f1} + {f2}) / 2',
                        'description': f'Equal-weight combo of {f1} and {f2}',
                    })

        # Differences
        if 'diff' in operations:
            for i, f1 in enumerate(base_factors):
                for f2 in base_factors[i+1:]:
                    candidates.append({
                        'name': f'diff_{f1}_{f2}',
                        'expression': f'{f1} - {f2}',
                        'description': f'Spread: {f1} minus {f2}',
                    })

        # Ratios
        if 'ratio' in operations:
            for i, f1 in enumerate(base_factors):
                for f2 in base_factors[i+1:]:
                    candidates.append({
                        'name': f'ratio_{f1}_{f2}',
                        'expression': f'{f1} / ({f2} + 1e-8)',
                        'description': f'Ratio: {f1} divided by {f2}',
                    })

        # Products
        if 'product' in operations:
            for i, f1 in enumerate(base_factors):
                for f2 in base_factors[i+1:]:
                    candidates.append({
                        'name': f'prod_{f1}_{f2}',
                        'expression': f'{f1} * {f2}',
                        'description': f'Interaction: {f1} times {f2}',
                    })

        # Inverse
        if 'inverse' in operations:
            for f in base_factors:
                candidates.append({
                    'name': f'inv_{f}',
                    'expression': f'-{f}',
                    'description': f'Inverse of {f}',
                })
                candidates.append({
                    'name': f'rank_{f}',
                    'expression': f'rank({f})',
                    'description': f'Cross-sectional rank of {f}',
                })

        return candidates


class GeneticFactorSynthesizer(FactorSynthesizer):
    """Genetic programming for factor synthesis.

    Evolves factor expressions using:
    - Population of candidate expressions
    - Fitness = |IC| on train set
    - Crossover: swap sub-expressions
    - Mutation: replace random factor/operation
    """

    def __init__(self, factor_data: pd.DataFrame):
        super().__init__(factor_data)
        self._pivot_cache = {}

    def evolve(
        self,
        base_factors: list[str],
        n_generations: int = 20,
        population_size: int = 50,
        mutation_rate: float = 0.1,
        forward_returns: pd.Series = None,
    ) -> list[dict]:
        """Evolve synthetic factors using genetic programming.

        Args:
            base_factors: Base factor names to combine
            n_generations: Number of generations
            population_size: Population size per generation
            mutation_rate: Probability of mutation per gene
            forward_returns: Forward returns for IC calculation

        Returns:
            Top evolved factors sorted by |IC|
        """
        import random
        random.seed(42)

        if forward_returns is None:
            return []

        # Initialize population
        population = self._init_population(base_factors, population_size)

        best_individuals = []

        for gen in range(n_generations):
            # Evaluate fitness
            fitness = []
            for ind in population:
                try:
                    ic = self._evaluate_fitness(ind, forward_returns)
                    fitness.append((ind, abs(ic)))
                except Exception:
                    fitness.append((ind, 0))

            # Sort by fitness
            fitness.sort(key=lambda x: x[1], reverse=True)
            best_individuals.append({
                'generation': gen,
                'expression': fitness[0][0],
                'ic': fitness[0][1],
            })

            # Selection (tournament)
            selected = self._tournament_selection(fitness, population_size)

            # Crossover
            new_population = []
            for i in range(0, len(selected) - 1, 2):
                if random.random() < 0.7:  # Crossover rate
                    child1, child2 = self._crossover(selected[i], selected[i + 1])
                    new_population.extend([child1, child2])
                else:
                    new_population.extend([selected[i], selected[i + 1]])

            # Mutation
            new_population = [
                self._mutate(ind, base_factors, mutation_rate)
                for ind in new_population
            ]

            population = new_population[:population_size]

        # Return top individuals from last generation
        final_fitness = []
        for ind in population:
            try:
                ic = self._evaluate_fitness(ind, forward_returns)
                final_fitness.append({'expression': ind, 'ic': round(ic, 4), 'abs_ic': round(abs(ic), 4)})
            except Exception:
                pass

        final_fitness.sort(key=lambda x: x['abs_ic'], reverse=True)
        return final_fitness[:10]

    def _init_population(self, base_factors: list[str], size: int) -> list[str]:
        """Initialize random population."""
        import random
        ops = ['+', '-', '*', '/']
        funcs = ['rank(', 'abs(', 'zscore(']

        population = []
        for _ in range(size):
            f1, f2 = random.sample(base_factors, min(2, len(base_factors)))
            op = random.choice(ops)
            if random.random() < 0.3:
                f1 = random.choice(funcs) + f1 + ')'
            expr = f'({f1} {op} {f2})'
            population.append(expr)
        return population

    def _evaluate_fitness(self, expression: str, forward_returns: pd.Series) -> float:
        """Evaluate expression IC as fitness."""
        try:
            result = self._evaluate_expr(expression, self._pivot)
            # Align with forward returns
            common = result.index.intersection(forward_returns.index)
            if len(common) < 10:
                return 0
            ic = result.loc[common].corr(forward_returns.loc[common])
            return ic if not np.isnan(ic) else 0
        except Exception:
            return 0

    def _tournament_selection(self, fitness: list, size: int, k: int = 3) -> list[str]:
        import random
        selected = []
        for _ in range(size):
            tournament = random.sample(fitness, min(k, len(fitness)))
            selected.append(max(tournament, key=lambda x: x[1])[0])
        return selected

    def _crossover(self, parent1: str, parent2: str) -> tuple[str, str]:
        """Swap sub-expressions between parents."""
        import random
        # Simple crossover: swap random factor
        factors1 = self._parse_factors(parent1)
        factors2 = self._parse_factors(parent2)
        if not factors1 or not factors2:
            return parent1, parent2

        f1 = random.choice(factors1)
        f2 = random.choice(factors2)
        child1 = parent1.replace(f1, f2, 1)
        child2 = parent2.replace(f2, f1, 1)
        return child1, child2

    def _mutate(self, individual: str, base_factors: list[str], rate: float) -> str:
        import random
        if random.random() > rate:
            return individual

        # Mutation: replace random factor with another
        factors = self._parse_factors(individual)
        if not factors:
            return individual

        old_f = random.choice(factors)
        new_f = random.choice(base_factors)
        return individual.replace(old_f, new_f, 1)
