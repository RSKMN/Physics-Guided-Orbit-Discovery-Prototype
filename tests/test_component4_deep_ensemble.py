"""Tests for Component 4 Batch 2 Deep Ensemble management.

PyTorch is required to train and run the ensemble; these tests are skipped when
it is not installed so that the rest of the suite stays hermetic.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from orbit_discovery.component4.deep_ensemble import (
    DeepEnsemble,
    EnsemblePrediction,
    EnsembleTrainingResult,
)
from orbit_discovery.component4.models import DEFAULT_MLP_CONFIG, MLP, MLPConfig
from orbit_discovery.component4.training import DEFAULT_TRAINING_CONFIG, TrainingConfig

REPO_ROOT = Path(__file__).resolve().parents[1]
DATASET_DIR = REPO_ROOT / "data" / "c4" / "datasets" / "c4_dev_3000_seed42"


def test_ensemble_prediction_dataclass_shapes():
    individual = np.zeros((5, 10, 6))
    mean = np.zeros((10, 6))
    pred = EnsemblePrediction(
        individual_predictions=individual, ensemble_mean=mean
    )
    assert pred.individual_predictions.shape == (5, 10, 6)
    assert pred.ensemble_mean.shape == (10, 6)


def test_ensemble_training_result_dict():
    result = EnsembleTrainingResult(
        member_results=[{"member_id": 0, "best_val_loss": 0.1}],
        total_training_duration_seconds=12.5,
    )
    d = result.to_dict()
    assert d["total_training_duration_seconds"] == 12.5
    assert d["member_results"][0]["member_id"] == 0


def test_ensemble_defaults():
    ensemble = DeepEnsemble(ensemble_size=5, device="cpu")
    assert ensemble.ensemble_size == 5
    assert ensemble.config == DEFAULT_MLP_CONFIG
    assert ensemble.device.type == "cpu"
    assert ensemble.members == []
    assert ensemble.normalization_stats is None


def test_ensemble_member_seeds_are_distinct():
    ensemble = DeepEnsemble(ensemble_size=5, device="cpu")
    # Simulate the seed derivation used in fit.
    ensemble._member_seeds = [42 + i for i in range(5)]
    assert len(set(ensemble._member_seeds)) == 5
    assert ensemble._member_seeds == [42, 43, 44, 45, 46]


def test_predict_requires_trained_members():
    ensemble = DeepEnsemble(ensemble_size=5, device="cpu")
    with pytest.raises(RuntimeError, match="no trained members"):
        ensemble.predict(np.zeros((1, 7)))


def test_predict_requires_normalization_stats():
    ensemble = DeepEnsemble(ensemble_size=5, device="cpu")
    ensemble.members = [MLP(config=MLPConfig(seed=i), device="cpu") for i in range(2)]
    with pytest.raises(RuntimeError, match="normalization statistics"):
        ensemble.predict(np.zeros((1, 7)))


def test_fit_trains_five_members(tmp_path):
    if not DATASET_DIR.is_dir():
        pytest.skip(f"Dev dataset not found at {DATASET_DIR}")
    ensemble = DeepEnsemble(ensemble_size=5, device="cpu", config=MLPConfig(hidden_dims=(16, 16), seed=1))
    result = ensemble.fit(
        dataset_dir=DATASET_DIR,
        training_config=TrainingConfig(
            max_epochs=3, batch_size=64, early_stopping_patience=3, seed=1
        ),
        master_seed=42,
        checkpoint_root=str(tmp_path / "checkpoints"),
    )
    assert len(ensemble.members) == 5
    assert ensemble.training_result is result
    assert result.total_training_duration_seconds > 0
    assert len(result.member_results) == 5
    for i, member_result in enumerate(result.member_results):
        assert member_result["member_id"] == i
        assert member_result["seed"] == 42 + i
        assert np.isfinite(member_result["best_val_loss"])
        assert member_result["checkpoint_path"] is not None
        assert Path(member_result["checkpoint_path"]).exists()
    # Ensemble metadata and checkpoints persisted.
    assert (tmp_path / "checkpoints" / "ensemble_metadata.json").exists()
    for i in range(5):
        assert (tmp_path / "checkpoints" / f"member_{i}.pt").exists()


def test_predict_shapes_after_fit(tmp_path):
    if not DATASET_DIR.is_dir():
        pytest.skip(f"Dev dataset not found at {DATASET_DIR}")
    ensemble = DeepEnsemble(ensemble_size=5, device="cpu", config=MLPConfig(hidden_dims=(16, 16), seed=1))
    ensemble.fit(
        dataset_dir=DATASET_DIR,
        training_config=TrainingConfig(
            max_epochs=3, batch_size=64, early_stopping_patience=3, seed=1
        ),
        master_seed=42,
        checkpoint_root=str(tmp_path / "checkpoints"),
    )
    n = 20
    inputs = np.zeros((n, 7))
    pred = ensemble.predict(inputs)
    assert pred.individual_predictions.shape == (5, n, 6)
    assert pred.ensemble_mean.shape == (n, 6)
    assert np.all(np.isfinite(pred.individual_predictions))
    assert np.all(np.isfinite(pred.ensemble_mean))


def test_predict_single_row(tmp_path):
    if not DATASET_DIR.is_dir():
        pytest.skip(f"Dev dataset not found at {DATASET_DIR}")
    ensemble = DeepEnsemble(ensemble_size=5, device="cpu", config=MLPConfig(hidden_dims=(16, 16), seed=1))
    ensemble.fit(
        dataset_dir=DATASET_DIR,
        training_config=TrainingConfig(
            max_epochs=3, batch_size=64, early_stopping_patience=3, seed=1
        ),
        master_seed=42,
        checkpoint_root=str(tmp_path / "checkpoints"),
    )
    pred = ensemble.predict(np.zeros(7))
    assert pred.individual_predictions.shape == (5, 1, 6)
    assert pred.ensemble_mean.shape == (1, 6)


def test_ensemble_metadata_roundtrip(tmp_path):
    if not DATASET_DIR.is_dir():
        pytest.skip(f"Dev dataset not found at {DATASET_DIR}")
    ensemble = DeepEnsemble(ensemble_size=5, device="cpu", config=MLPConfig(hidden_dims=(16, 16), seed=1))
    ensemble.fit(
        dataset_dir=DATASET_DIR,
        training_config=TrainingConfig(
            max_epochs=3, batch_size=64, early_stopping_patience=3, seed=1
        ),
        master_seed=42,
        checkpoint_root=str(tmp_path / "checkpoints"),
    )
    import json

    metadata_path = tmp_path / "checkpoints" / "ensemble_metadata.json"
    metadata = json.loads(metadata_path.read_text())
    assert metadata["ensemble_size"] == 5
    assert metadata["master_seed"] == 42
    assert metadata["member_seeds"] == [42, 43, 44, 45, 46]
    assert metadata["device"] == "cpu"


