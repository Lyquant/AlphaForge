"""Extended tests for factor combiner — edge cases and weight optimization."""

import numpy as np
import pandas as pd
import pytest


class TestCombineFactorsEdgeCases:
    def test_combine_single_factor(self):
        from backend.factors.combiner import combine_factors
        dates = pd.date_range('2024-01-01', periods=10, freq='B')
        idx = pd.MultiIndex.from_product([dates, ['A', 'B']], names=['date', 'instrument'])
        df = pd.DataFrame({'f1': np.random.randn(len(idx))}, index=idx)

        combined = combine_factors(df, method='equal_weight')
        # Single factor should return normalized version
        assert len(combined) == len(df)

    def test_combine_empty(self):
        from backend.factors.combiner import combine_factors
        idx = pd.MultiIndex.from_tuples([], names=['date', 'instrument'])
        df = pd.DataFrame(index=idx)

        # Empty DataFrame may raise error or return empty - both are acceptable
        try:
            combined = combine_factors(df, method='equal_weight')
            assert len(combined) == 0
        except (ValueError, IndexError):
            pass  # Also acceptable for empty input

    def test_ic_weight_with_zero_scores(self):
        from backend.factors.combiner import combine_factors
        dates = pd.date_range('2024-01-01', periods=10, freq='B')
        idx = pd.MultiIndex.from_product([dates, ['A']], names=['date', 'instrument'])
        df = pd.DataFrame({'f1': [0.0] * len(idx), 'f2': [0.0] * len(idx)}, index=idx)

        ic_scores = {'f1': 0.0, 'f2': 0.0}
        combined = combine_factors(df, ic_scores=ic_scores, method='ic_weight')
        assert len(combined) == len(df)

    def test_ir_weight_method(self):
        from backend.factors.combiner import combine_factors
        dates = pd.date_range('2024-01-01', periods=10, freq='B')
        idx = pd.MultiIndex.from_product([dates, ['A']], names=['date', 'instrument'])
        df = pd.DataFrame({'f1': [1.0] * len(idx), 'f2': [2.0] * len(idx)}, index=idx)

        ic_scores = {'f1': 0.05, 'f2': -0.02}
        combined = combine_factors(df, ic_scores=ic_scores, method='ir_weight')
        assert len(combined) == len(df)


class TestOptimizeWeightsEdgeCases:
    def test_mvo_single_asset(self):
        from backend.factors.combiner import optimize_weights
        dates = pd.date_range('2024-01-01', periods=50, freq='B')
        df = pd.DataFrame({'f1': np.random.randn(50) * 0.01}, index=dates)

        weights = optimize_weights(df, method='mvo')
        assert len(weights) == 1
        assert abs(weights['f1'] - 1.0) < 0.01

    def test_mvo_correlated_assets(self):
        from backend.factors.combiner import optimize_weights
        dates = pd.date_range('2024-01-01', periods=100, freq='B')
        base = np.random.randn(100)
        df = pd.DataFrame({
            'f1': base * 0.01 + np.random.randn(100) * 0.001,
            'f2': base * 0.01 + np.random.randn(100) * 0.001,  # Highly correlated
        }, index=dates)

        weights = optimize_weights(df, method='mvo')
        assert abs(sum(weights.values()) - 1.0) < 0.01

    def test_equal_weight_method(self):
        from backend.factors.combiner import optimize_weights
        dates = pd.date_range('2024-01-01', periods=50, freq='B')
        df = pd.DataFrame({
            'f1': np.random.randn(50),
            'f2': np.random.randn(50),
        }, index=dates)

        weights = optimize_weights(df, method='equal_weight')
        assert len(weights) == 2
        assert abs(weights['f1'] - 0.5) < 0.01
        assert abs(weights['f2'] - 0.5) < 0.01


class TestCrossSectionalNormalize:
    def test_normalize_constant_series(self):
        from backend.factors.combiner import cross_sectional_normalize
        dates = pd.date_range('2024-01-01', periods=5, freq='B')
        instruments = ['A', 'B', 'C']
        idx = pd.MultiIndex.from_product([dates, instruments], names=['date', 'instrument'])
        df = pd.DataFrame({'f1': [1.0] * len(idx)}, index=idx)

        normalized = cross_sectional_normalize(df)
        # Constant values have zero std, should handle gracefully
        assert normalized is not None

    def test_normalize_preserves_index(self):
        from backend.factors.combiner import cross_sectional_normalize
        dates = pd.date_range('2024-01-01', periods=10, freq='B')
        instruments = ['X', 'Y', 'Z']
        idx = pd.MultiIndex.from_product([dates, instruments], names=['date', 'instrument'])
        df = pd.DataFrame({'f1': np.random.randn(len(idx))}, index=idx)

        normalized = cross_sectional_normalize(df)
        pd.testing.assert_index_equal(normalized.index, df.index)
