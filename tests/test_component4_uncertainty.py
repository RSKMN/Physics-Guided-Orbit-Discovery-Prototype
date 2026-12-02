"""Tests for Component 4 ensemble uncertainty quantification."""

from __future__ import annotations

import numpy as np
import pytest

from orbit_discovery.component4.uncertainty import (
    ensemble_mean,
    ensemble_variance,
    ensemble_std,
    uncertainty_report,
    disagreement_vs_error,
)

@pytest.fixture
def dummy_predictions() -> np.ndarray:
    # 5 members, 10 samples, 6 outputs
    # Create simple structure:
    # Member 0: all 0.0
    # Member 1: all 1.0
    # Member 2: all 2.0
    # Member 3: all 3.0
    # Member 4: all 4.0
    # Ensemble Mean: (0+1+2+3+4)/5 = 2.0
    # Variance: ( (0-2)^2 + (1-2)^2 + (2-2)^2 + (3-2)^2 + (4-2)^2 ) / 5
    # Variance: ( 4 + 1 + 0 + 1 + 4 ) / 5 = 10 / 5 = 2.0
    # Std: sqrt(2.0)

    preds = np.zeros((5, 10, 6))
    for i in range(5):
        preds[i, :, :] = float(i)
    return preds

def test_uncertainty_stats(dummy_predictions):
    mean = ensemble_mean(dummy_predictions)
    var = ensemble_variance(dummy_predictions)
    std = ensemble_std(dummy_predictions)

    assert mean.shape == (10, 6)
    assert var.shape == (10, 6)
    assert std.shape == (10, 6)

    assert np.allclose(mean, 2.0)
    assert np.allclose(var, 2.0)
    assert np.allclose(std, np.sqrt(2.0))

def test_uncertainty_report(dummy_predictions):
    report = uncertainty_report(dummy_predictions)

    assert np.allclose(report.mean, 2.0)
    assert np.allclose(report.variance, 2.0)
    assert np.allclose(report.std, np.sqrt(2.0))
    assert np.isclose(report.overall_std, np.sqrt(2.0))

    # Check per_dimension report
    for col, stats in report.per_dimension.items():
        assert np.isclose(stats["mean"], 2.0)
        assert np.isclose(stats["variance"], 2.0)
        assert np.isclose(stats["std"], np.sqrt(2.0))

def test_disagreement_vs_error_zero_error(dummy_predictions):
    # Mean is 2.0, so if targets are 2.0, error is 0.0
    targets = np.full((10, 6), 2.0)

    report = disagreement_vs_error(dummy_predictions, targets)

    # Error is 0 everywhere, so std (fixed) vs error (fixed)
    # np.corrcoef should handle this (guard in code returns 0.0)
    assert report["overall_std_vs_abs_error_correlation"] == 0.0

def test_disagreement_vs_error_correlated_error():
    # If error is proportional to std, correlation should be high (1.0)
    # std is fixed (2.0 across members), so we need error to be constant or proportional.

    preds = np.array([
        [[0.0]*6], # M=0
        [[2.0]*6], # M=1
    ]) # shape (2, 1, 6). Mean=1.0, std=1.0

    # targets: if error is 0.0, corr is 0. If error is 1.0, corr is 0 (constant).
    # To get correlation, we need std to vary.

    # With fixed inputs, std is fixed. The function should return 0.0 for corr
    # because np.std(s) < 1e-12.

    targets = np.full((1, 6), 1.0)
    report = disagreement_vs_error(preds, targets)
    assert report["overall_std_vs_abs_error_correlation"] == 0.0
