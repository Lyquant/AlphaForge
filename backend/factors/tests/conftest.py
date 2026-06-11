"""Shared fixtures for factor module tests."""

import numpy as np
import pandas as pd
import pytest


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


@pytest.fixture
def multi_factor_data():
    """Create sample multi-factor values DataFrame."""
    dates = pd.date_range('2024-01-01', periods=30, freq='B')
    instruments = ['A', 'B', 'C']
    factors = ['momentum', 'volatility', 'size']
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
