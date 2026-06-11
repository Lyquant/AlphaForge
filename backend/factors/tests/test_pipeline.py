"""Tests for FactorPipeline — factor computation pipeline."""

import numpy as np
import pandas as pd
import pytest


class TestFactorPipeline:
    def test_pipeline_initialization(self):
        from backend.factors.pipeline import FactorPipeline
        pipeline = FactorPipeline()
        assert pipeline is not None

    def test_pipeline_has_compute_universe_factors(self):
        """Pipeline should expose compute_universe_factors method."""
        from backend.factors.pipeline import FactorPipeline
        pipeline = FactorPipeline()
        assert hasattr(pipeline, 'compute_universe_factors')

    def test_pipeline_has_symbol_method(self):
        """Pipeline should have method to get available symbols."""
        from backend.factors.pipeline import FactorPipeline
        pipeline = FactorPipeline()
        assert hasattr(pipeline, '_get_all_symbols')


class TestPipelineConfig:
    def test_pipeline_batch_size(self):
        """Pipeline module should have batch size configuration."""
        from backend.factors.pipeline import _get_dynamic_factor_batch_size
        batch_size = _get_dynamic_factor_batch_size()
        assert isinstance(batch_size, int)
        assert batch_size > 0

    def test_pipeline_estimate_factor_count(self):
        """Pipeline should have factor count estimation."""
        from backend.factors.pipeline import _estimate_factor_count
        count = _estimate_factor_count()
        assert isinstance(count, int)

    def test_pipeline_batch_creation(self):
        """Pipeline should be able to create factor batches."""
        from backend.factors.pipeline import _make_factor_batches
        batches = _make_factor_batches(10)
        assert isinstance(batches, list)
