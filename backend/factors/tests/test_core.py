"""Tests for the factor evaluator."""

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

