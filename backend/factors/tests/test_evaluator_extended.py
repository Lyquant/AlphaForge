"""Extended tests for FactorEvaluator — boundary conditions and edge cases."""

import numpy as np
import pandas as pd
import pytest


class TestFactorEvaluatorEdgeCases:
    def test_compute_ic_empty_data(self):
        from backend.factors.evaluator import FactorEvaluator
        evaluator = FactorEvaluator()

        pivot = pd.DataFrame(index=pd.MultiIndex.from_tuples([], names=['date', 'instrument']))
        fwd = pd.Series(index=pd.MultiIndex.from_tuples([], names=['date', 'symbol']))

        result = evaluator.compute_ic(pivot, fwd.to_frame())
        assert isinstance(result, dict)

    def test_compute_ic_single_date(self):
        from backend.factors.evaluator import FactorEvaluator
        evaluator = FactorEvaluator()

        idx = pd.MultiIndex.from_product(
            [pd.DatetimeIndex(['2024-01-01']), ['A', 'B']],
            names=['date', 'instrument'],
        )
        pivot = pd.DataFrame({'f1': [0.5, -0.5]}, index=idx)
        fwd = pd.Series([0.01, -0.01], index=idx, name='forward_return')

        result = evaluator.compute_ic(pivot, fwd.to_frame())
        assert 'f1' in result

    def test_evaluate_returns_single_factor(self):
        from backend.factors.evaluator import FactorEvaluator
        evaluator = FactorEvaluator()

        dates = pd.date_range('2024-01-01', periods=20, freq='B')
        instruments = ['A', 'B', 'C']
        idx = pd.MultiIndex.from_product([dates, instruments], names=['date', 'instrument'])
        pivot = pd.DataFrame({'f1': np.random.randn(len(idx))}, index=idx)
        fwd = pd.Series(np.random.randn(len(idx)) * 0.01, index=idx, name='forward_return')

        results = evaluator.evaluate(pivot[['f1']], fwd.to_frame())
        assert len(results) >= 1
        r = results[0]
        assert r.factor_name == 'f1'

    def test_metrics_summary_format(self):
        from backend.factors.evaluator import FactorMetrics
        m = FactorMetrics(
            factor_name='test',
            ic_mean=0.05,
            ir=1.5,
            ic_positive_ratio=0.65,
            monotonicity=0.8,
            ls_sharpe=2.0,
            avg_turnover=0.15,
        )
        summary = m.summary()
        assert 'test' in summary
        assert 'IC=0.0500' in summary
        assert 'IR=1.5000' in summary


class TestFactorEvaluatorGroups:
    def test_n_groups_parameter(self):
        from backend.factors.evaluator import FactorEvaluator
        evaluator = FactorEvaluator(n_groups=3)
        assert evaluator.n_groups == 3

    def test_n_groups_default(self):
        from backend.factors.evaluator import FactorEvaluator
        evaluator = FactorEvaluator()
        assert evaluator.n_groups == 5
