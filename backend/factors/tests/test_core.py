"""Tests for factor evaluator, combiner, and synthesizer."""

import numpy as np
import pandas as pd
import pytest

# ── Fixtures ──

@pytest.fixture
def sample_factor_data():
    """Create sample factor values DataFrame."""
    dates = pd.date_range('2024-01-01', periods=60, freq='B')
    instruments = ['000001.SZ', '000002.SZ', '000003.SZ', '000004.SZ', '000005.SZ']
    rows = []
    np.random.seed(42)
    for d in dates:
        for inst in instruments:
            rows.append({
                'date': d,
                'instrument': inst,
                'factor_name': 'momentum_20d',
                'factor_value': np.random.randn(),
            })
    return pd.DataFrame(rows)


@pytest.fixture
def sample_returns(sample_factor_data):
    """Create sample forward returns."""
    dates = sample_factor_data['date'].unique()
    instruments = sample_factor_data['instrument'].unique()
    rows = []
    np.random.seed(42)
    for d in dates:
        for inst in instruments:
            rows.append({
                'date': d,
                'symbol': inst,
                'forward_return': np.random.randn() * 0.02,
            })
    df = pd.DataFrame(rows)
    return df.set_index(['date', 'symbol'])['forward_return']


# ── Evaluator Tests ──

class TestFactorEvaluator:
    def test_compute_ic_basic(self, sample_factor_data, sample_returns):
        from backend.factors.evaluator import FactorEvaluator
        evaluator = FactorEvaluator()

        pivot = sample_factor_data.pivot_table(
            index=['date', 'instrument'], columns='factor_name', values='factor_value'
        )
        ic_dict = evaluator.compute_ic(pivot, sample_returns.to_frame())

        assert 'momentum_20d' in ic_dict
        ic_series = ic_dict['momentum_20d']
        assert len(ic_series) > 0
        assert -1 <= ic_series.mean() <= 1

    def test_evaluate_returns_metrics(self, sample_factor_data, sample_returns):
        from backend.factors.evaluator import FactorEvaluator
        evaluator = FactorEvaluator()

        pivot = sample_factor_data.pivot_table(
            index=['date', 'instrument'], columns='factor_name', values='factor_value'
        )
        results = evaluator.evaluate(pivot[['momentum_20d']], sample_returns.to_frame())

        assert len(results) == 1
        r = results[0]
        assert r.factor_name == 'momentum_20d'
        assert r.ic_mean is not None
        assert r.ir is not None
        assert r.monotonicity is not None

    def test_ic_positive_ratio_range(self, sample_factor_data, sample_returns):
        from backend.factors.evaluator import FactorEvaluator
        evaluator = FactorEvaluator()

        pivot = sample_factor_data.pivot_table(
            index=['date', 'instrument'], columns='factor_name', values='factor_value'
        )
        results = evaluator.evaluate(pivot[['momentum_20d']], sample_returns.to_frame())

        r = results[0]
        assert 0 <= r.ic_positive_ratio <= 1


# ── Combiner Tests ──

class TestFactorCombiner:
    def test_equal_weight(self):
        from backend.factors.combiner import combine_factors
        dates = pd.date_range('2024-01-01', periods=20, freq='B')
        instruments = ['A', 'B', 'C']
        idx = pd.MultiIndex.from_product([dates, instruments], names=['date', 'instrument'])
        df = pd.DataFrame({
            'f1': np.random.randn(len(idx)),
            'f2': np.random.randn(len(idx)),
        }, index=idx)

        combined = combine_factors(df, method='equal_weight')
        assert len(combined) == len(df)
        # Equal weight returns normalized mean, check it's a series with same index
        assert combined.index.equals(df.index)

    def test_ic_weight(self):
        from backend.factors.combiner import combine_factors
        dates = pd.date_range('2024-01-01', periods=20, freq='B')
        instruments = ['A', 'B', 'C']
        idx = pd.MultiIndex.from_product([dates, instruments], names=['date', 'instrument'])
        df = pd.DataFrame({
            'f1': np.random.randn(len(idx)),
            'f2': np.random.randn(len(idx)),
        }, index=idx)

        ic_scores = {'f1': 0.05, 'f2': 0.02}
        combined = combine_factors(df, ic_scores=ic_scores, method='ic_weight')
        assert len(combined) == len(df)

    def test_cross_sectional_normalize(self):
        from backend.factors.combiner import cross_sectional_normalize
        dates = pd.date_range('2024-01-01', periods=10, freq='B')
        instruments = ['A', 'B', 'C']
        idx = pd.MultiIndex.from_product([dates, instruments], names=['date', 'instrument'])
        df = pd.DataFrame({
            'f1': np.random.randn(len(idx)) * 100 + 50,  # Large values
        }, index=idx)

        normalized = cross_sectional_normalize(df)
        assert len(normalized) == len(df)
        # Each cross-section should be roughly standardized
        for d in dates:
            cross_section = normalized.loc[d]['f1']
            assert abs(cross_section.mean()) < 1  # Mean ~0

    def test_optimize_weights_mvo(self):
        from backend.factors.combiner import optimize_weights
        dates = pd.date_range('2024-01-01', periods=100, freq='B')
        df = pd.DataFrame({
            'f1': np.random.randn(100) * 0.01 + 0.001,
            'f2': np.random.randn(100) * 0.01 + 0.002,
            'f3': np.random.randn(100) * 0.01 + 0.0005,
        }, index=dates)

        weights = optimize_weights(df, method='mvo')
        assert len(weights) == 3
        assert abs(sum(weights.values()) - 1.0) < 0.01  # Sum ~1

    def test_optimize_weights_equal(self):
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


# ── Synthesizer Tests ──

def _make_sample_df(factors=None):
    """Create a sample factor values DataFrame."""
    if factors is None:
        factors = ['f1']
    dates = pd.date_range('2024-01-01', periods=10, freq='B')
    instruments = ['A', 'B']
    rows = []
    np.random.seed(42)
    for d in dates:
        for inst in instruments:
            for fname in factors:
                rows.append({
                    'date': d,
                    'instrument': inst,
                    'factor_name': fname,
                    'factor_value': np.random.randn(),
                })
    return pd.DataFrame(rows)


class TestFactorSynthesizer:
    def test_parse_factors(self):
        from backend.factors.synthesizer import FactorSynthesizer
        df = _make_sample_df(['momentum_20d', 'momentum_60d'])
        synthesizer = FactorSynthesizer(df)

        factors = synthesizer._parse_factors('(momentum_20d + momentum_60d) / 2')
        assert 'momentum_20d' in factors
        assert 'momentum_60d' in factors

    def test_parse_factors_with_functions(self):
        from backend.factors.synthesizer import FactorSynthesizer
        df = _make_sample_df(['vol_20d', 'vol_60d'])
        synthesizer = FactorSynthesizer(df)

        factors = synthesizer._parse_factors('rank(vol_20d) + abs(vol_60d)')
        assert 'vol_20d' in factors
        assert 'vol_60d' in factors
        assert 'rank' not in factors
        assert 'abs' not in factors

    def test_generate_candidates(self):
        from backend.factors.synthesizer import FactorSynthesizer
        df = _make_sample_df(['f1', 'f2'])
        synthesizer = FactorSynthesizer(df)

        candidates = synthesizer.generate_candidates(['f1', 'f2'], operations=['mean', 'diff'])
        names = [c['name'] for c in candidates]
        assert 'mean_f1_f2' in names
        assert 'diff_f1_f2' in names

    def test_evaluate_expression(self):
        from backend.factors.synthesizer import FactorSynthesizer
        dates = pd.date_range('2024-01-01', periods=10, freq='B')
        instruments = ['A', 'B']
        idx = pd.MultiIndex.from_product([dates, instruments], names=['date', 'instrument'])
        df = pd.DataFrame({
            'date': [d for d in dates for _ in instruments],
            'instrument': instruments * len(dates),
            'factor_name': ['f1'] * len(idx),
            'factor_value': np.arange(len(idx), dtype=float),
        })

        synthesizer = FactorSynthesizer(df)
        result = synthesizer.evaluate('f1 * 2', factor_name='doubled')

        # Result columns include date, instrument, and the factor name
        assert 'doubled' in result.columns
