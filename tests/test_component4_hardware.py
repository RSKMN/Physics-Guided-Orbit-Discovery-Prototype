"""Tests for Component 4 Batch 2 hardware/device behavior.

CPU is always supported; CUDA tests are skipped unless
``torch.cuda.is_available()``.
"""

from __future__ import annotations

import numpy as np
import pytest
import torch

from orbit_discovery.component4.models import MLP, MLPConfig, build_model
from orbit_discovery.component4.deep_ensemble import DeepEnsemble


def test_cpu_model_forward():
    model = build_model(MLPConfig(seed=1, hidden_dims=(16, 16)))
    model = model.to("cpu")
    model.eval()
    x = torch.randn(8, 7)
    with torch.no_grad():
        y = model(x)
    assert y.shape == (8, 6)
    assert y.device.type == "cpu"
    assert torch.isfinite(y).all()


def test_cpu_ensemble_predict():
    ensemble = DeepEnsemble(ensemble_size=3, device="cpu")
    ensemble.members = [MLP(config=MLPConfig(seed=i), device="cpu") for i in range(3)]
    ensemble.normalization_stats = {
        "features": {
            "state_rx_au": {"mean": 0.0, "std": 1.0},
            "state_ry_au": {"mean": 0.0, "std": 1.0},
            "state_rz_au": {"mean": 0.0, "std": 1.0},
            "state_vx_au_per_year": {"mean": 0.0, "std": 1.0},
            "state_vy_au_per_year": {"mean": 0.0, "std": 1.0},
            "state_vz_au_per_year": {"mean": 0.0, "std": 1.0},
            "dt_years": {"mean": 0.0, "std": 1.0},
        },
        "targets": {
            "target_x_au": {"mean": 0.0, "std": 1.0},
            "target_y_au": {"mean": 0.0, "std": 1.0},
            "target_z_au": {"mean": 0.0, "std": 1.0},
            "target_vx_au_per_year": {"mean": 0.0, "std": 1.0},
            "target_vy_au_per_year": {"mean": 0.0, "std": 1.0},
            "target_vz_au_per_year": {"mean": 0.0, "std": 1.0},
        },
    }

    inputs = np.zeros((4, 7))
    pred = ensemble.predict(inputs)
    assert pred.individual_predictions.shape == (3, 4, 6)
    assert pred.ensemble_mean.shape == (4, 6)
    assert torch.isfinite(torch.tensor(pred.individual_predictions)).all()


@pytest.mark.skipif(not torch.cuda.is_available(), reason="CUDA not available")
def test_cuda_model_forward():
    model = build_model(MLPConfig(seed=1, hidden_dims=(16, 16)))
    model = model.to("cuda")
    model.eval()
    x = torch.randn(8, 7, device="cuda")
    with torch.no_grad():
        y = model(x)
    assert y.shape == (8, 6)
    assert y.device.type == "cuda"
    assert torch.isfinite(y).all()
