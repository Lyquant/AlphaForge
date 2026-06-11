"""Tests for FactorSynthesizer — expression parsing and AST sandbox validation."""

import numpy as np
import pandas as pd
import pytest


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


class TestSynthesizerExpressionValidation:
    """Test AST-based expression validation prevents sandbox escape."""

    def test_valid_basic_expression(self):
        from backend.factors.synthesizer import _validate_synthesis_expression
        _validate_synthesis_expression('(f1 + f2) / 2')

    def test_valid_with_functions(self):
        from backend.factors.synthesizer import _validate_synthesis_expression
        _validate_synthesis_expression('rank(f1) + abs(f2)')
        _validate_synthesis_expression('sqrt(f1) * log(f2)')

    def test_invalid_import(self):
        from backend.factors.synthesizer import _validate_synthesis_expression
        with pytest.raises(ValueError):
            _validate_synthesis_expression('__import__("os")')

    def test_invalid_class_access(self):
        from backend.factors.synthesizer import _validate_synthesis_expression
        with pytest.raises(ValueError):
            _validate_synthesis_expression('().__class__.__bases__')

    def test_invalid_subclasses(self):
        from backend.factors.synthesizer import _validate_synthesis_expression
        with pytest.raises(ValueError):
            _validate_synthesis_expression('[].__class__.__bases__[0].__subclasses__()')

    def test_invalid_lambda(self):
        from backend.factors.synthesizer import _validate_synthesis_expression
        with pytest.raises(ValueError):
            _validate_synthesis_expression("lambda x: x + 1")

    def test_invalid_assign(self):
        from backend.factors.synthesizer import _validate_synthesis_expression
        with pytest.raises(ValueError):
            _validate_synthesis_expression("x = 42")

    def test_invalid_for_loop(self):
        from backend.factors.synthesizer import _validate_synthesis_expression
        with pytest.raises(ValueError):
            _validate_synthesis_expression("for i in range(10): print(i)")

    def test_invalid_exec_call(self):
        from backend.factors.synthesizer import _validate_synthesis_expression
        with pytest.raises(ValueError):
            _validate_synthesis_expression("exec('import os')")


class TestSynthesizerParseFactors:
    def test_parse_simple_expression(self):
        from backend.factors.synthesizer import FactorSynthesizer
        df = _make_sample_df(['f1', 'f2'])
        s = FactorSynthesizer(df)
        factors = s._parse_factors('(f1 + f2) / 2')
        assert 'f1' in factors
        assert 'f2' in factors

    def test_parse_with_functions(self):
        from backend.factors.synthesizer import FactorSynthesizer
        df = _make_sample_df(['vol_20d', 'vol_60d'])
        s = FactorSynthesizer(df)
        factors = s._parse_factors('rank(vol_20d) + abs(vol_60d)')
        assert 'vol_20d' in factors
        assert 'vol_60d' in factors
        assert 'rank' not in factors
        assert 'abs' not in factors

    def test_generate_candidates(self):
        from backend.factors.synthesizer import FactorSynthesizer
        df = _make_sample_df(['f1', 'f2'])
        s = FactorSynthesizer(df)
        candidates = s.generate_candidates(['f1', 'f2'], operations=['mean', 'diff'])
        names = [c['name'] for c in candidates]
        assert 'mean_f1_f2' in names
        assert 'diff_f1_f2' in names


class TestSynthesizerEvaluate:
    def test_evaluate_missing_factor_raises(self):
        from backend.factors.synthesizer import FactorSynthesizer
        df = _make_sample_df(['f1'])
        s = FactorSynthesizer(df)
        with pytest.raises(ValueError):
            s.evaluate('f1 + missing_factor')
