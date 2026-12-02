"""Tests for Component 4 Batch 2 MLP model architecture.

PyTorch is required to construct and run the MLP; these tests are skipped when
it is not installed so that the rest of the suite stays hermetic.
"""

from __future__ import annotations

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from orbit_discovery.component4.models import (
    DEFAULT_MLP_CONFIG,
    MLP,
    MLPConfig,
    build_model,
)


def test_mlp_config_defaults():
    config = MLPConfig()
    assert config.input_dim == 7
    assert config.output_dim == 6
    assert config.hidden_dims == (128, 128, 64)
    assert config.activation == "relu"
    assert config.seed == 42


def test_default_mlp_config():
    assert DEFAULT_MLP_CONFIG.input_dim == 7
    assert DEFAULT_MLP_CONFIG.output_dim == 6
    assert DEFAULT_MLP_CONFIG.hidden_dims == (128, 128, 64)


def test_build_model_shapes():
    config = MLPConfig(input_dim=7, output_dim=6, hidden_dims=(16, 16), seed=1)
    model = build_model(config)
    x = torch.randn(4, 7)
    y = model(x)
    assert y.shape == (4, 6)
    assert torch.isfinite(y).all()


def test_forward_propagation():
    config = MLPConfig(input_dim=7, output_dim=6, hidden_dims=(8, 8), seed=3)
    mlp = MLP(config=config, device="cpu")
    x = torch.randn(10, 7)
    y = mlp.forward(x)
    assert y.shape == (10, 6)
    assert torch.isfinite(y).all()


def test_deterministic_init_same_seed():
    config_a = MLPConfig(seed=7, hidden_dims=(16, 16))
    config_b = MLPConfig(seed=7, hidden_dims=(16, 16))
    model_a = build_model(config_a)
    model_b = build_model(config_b)
    for (na, pa), (nb, pb) in zip(
        model_a.named_parameters(), model_b.named_parameters()
    ):
        assert na == nb
        assert torch.equal(pa, pb)


def test_different_seed_different_weights():
    model_a = build_model(MLPConfig(seed=1, hidden_dims=(16, 16)))
    model_b = build_model(MLPConfig(seed=2, hidden_dims=(16, 16)))
    different = any(
        not torch.equal(pa, pb)
        for (_, pa), (_, pb) in zip(
            model_a.named_parameters(), model_b.named_parameters()
        )
    )
    assert different


def test_config_validation_bad_activation():
    with pytest.raises(ValueError, match="Unsupported activation"):
        build_model(MLPConfig(activation="gelu"))


def test_config_validation_nonpositive_dims():
    with pytest.raises(ValueError, match="positive"):
        build_model(MLPConfig(input_dim=0))
    with pytest.raises(ValueError, match="positive"):
        build_model(MLPConfig(output_dim=0))
    with pytest.raises(ValueError, match="positive"):
        build_model(MLPConfig(hidden_dims=(0, 16)))


def test_count_parameters():
    config = MLPConfig(input_dim=7, output_dim=6, hidden_dims=(8, 8), seed=1)
    mlp = MLP(config=config, device="cpu")
    expected = sum(
        p.numel() for p in mlp.module.parameters() if p.requires_grad
    )
    assert mlp.count_parameters() == expected
    assert expected > 0


def test_to_eval_train_modes():
    mlp = MLP(device="cpu")
    mlp.train()
    assert mlp.module.training is True
    mlp.eval()
    assert mlp.module.training is False


def test_state_dict_roundtrip():
    mlp = MLP(config=MLPConfig(seed=5), device="cpu")
    original = mlp.state_dict()
    # Perturb weights, then reload.
    with torch.no_grad():
        for p in mlp.module.parameters():
            p.add_(torch.randn_like(p) * 0.1)
    mlp.load_state_dict(original)
    reloaded = mlp.state_dict()
    for key in original:
        assert torch.equal(original[key], reloaded[key])
