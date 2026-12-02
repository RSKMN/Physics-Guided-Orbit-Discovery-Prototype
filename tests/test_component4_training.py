"""Tests for Component 4 Batch 2 MLP training pipeline.

PyTorch is required to train; these tests are skipped when it is not
installed so that the rest of the suite stays hermetic.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from orbit_discovery.component4.data_generation import FEATURE_COLUMNS, TARGET_COLUMNS
from orbit_discovery.component4.models import DEFAULT_MLP_CONFIG, MLP, MLPConfig
from orbit_discovery.component4.preprocessing import (
    extract_features,
    extract_targets,
    fit_normalization,
    apply_normalization,
)
from orbit_discovery.component4.training import (
    DEFAULT_TRAINING_CONFIG,
    TrainingConfig,
    TrainingError,
    train_model,
)


def _make_train_val(n_train=64, n_val=32, seed=0):
    """Build small synthetic train/val dataframes matching C4 conventions."""
    rng = np.random.default_rng(seed)

    def _df(n):
        rows = []
        for i in range(n):
            row = {col: float(rng.normal(0.0, 1.0)) for col in FEATURE_COLUMNS}
            row.update({col: float(rng.normal(0.0, 1.0)) for col in TARGET_COLUMNS})
            rows.append(row)
        import pandas as pd

        return pd.DataFrame(rows)

    return _df(n_train), _df(n_val)


def _make_normalization(train_df):
    norm = fit_normalization(train_df)
    X_train, y_train = apply_normalization(train_df, norm)
    X_val, y_val = apply_normalization(train_df, norm)  # reuse for val shape
    return norm, X_train, y_train, X_val, y_val


def test_training_runs_and_records_history():
    train_df, val_df = _make_train_val(seed=1)
    norm = fit_normalization(train_df)
    mlp = MLP(config=MLPConfig(seed=11), device="cpu")
    result = train_model(
        model=mlp,
        train_df=train_df,
        val_df=val_df,
        config=TrainingConfig(
            max_epochs=5, batch_size=16, early_stopping_patience=5, seed=11
        ),
        normalization=norm,
        device="cpu",
    )

    assert result.best_epoch >= 1
    assert result.best_epoch <= 5
    assert math.isfinite(result.best_val_loss)
    assert len(result.history["train_loss"]) == 5
    assert len(result.history["val_loss"]) == 5
    assert result.device == "cpu"
    assert result.checkpoint_path is None
    assert result.config["learning_rate"] == 1e-3


def test_early_stopping_halts_before_max_epochs():
    train_df, val_df = _make_train_val(seed=2)
    norm = fit_normalization(train_df)
    mlp = MLP(config=MLPConfig(seed=12), device="cpu")
    # Tiny patience forces early stopping immediately.
    result = train_model(
        model=mlp,
        train_df=train_df,
        val_df=val_df,
        config=TrainingConfig(
            max_epochs=50, batch_size=16, early_stopping_patience=1, seed=12
        ),
        normalization=norm,
        device="cpu",
    )
    assert result.best_epoch < 50
    assert len(result.history["val_loss"]) < 50


def test_best_checkpoint_saved_and_restored(tmp_path):
    train_df, val_df = _make_train_val(seed=3)
    norm = fit_normalization(train_df)
    ckpt = tmp_path / "member.pt"
    mlp = MLP(config=MLPConfig(seed=13), device="cpu")
    result = train_model(
        model=mlp,
        train_df=train_df,
        val_df=val_df,
        config=TrainingConfig(max_epochs=10, batch_size=16, early_stopping_patience=10, seed=13),
        normalization=norm,
        device="cpu",
        checkpoint_path=str(ckpt),
    )
    assert ckpt.exists()
    assert result.checkpoint_path == str(ckpt)

    # The restored model should equal the saved state dict.
    saved = torch.load(ckpt, map_location="cpu")
    for key in saved:
        assert torch.equal(saved[key], mlp.module.state_dict()[key])


def test_reproducibility_same_seed_same_result():
    train_df, val_df = _make_train_val(seed=4)
    norm = fit_normalization(train_df)

    results = []
    for _ in range(2):
        mlp = MLP(config=MLPConfig(seed=21), device="cpu")
        res = train_model(
            model=mlp,
            train_df=train_df,
            val_df=val_df,
            config=TrainingConfig(max_epochs=8, batch_size=16, early_stopping_patience=8, seed=21),
            normalization=norm,
            device="cpu",
        )
        results.append(res)

    assert results[0].best_val_loss == results[1].best_val_loss
    assert results[0].history == results[1].history


def test_unsupported_optimizer_raises():
    train_df, val_df = _make_train_val(seed=5)
    norm = fit_normalization(train_df)
    mlp = MLP(config=MLPConfig(seed=14), device="cpu")
    with pytest.raises(TrainingError, match="Unsupported optimizer"):
        train_model(
            model=mlp,
            train_df=train_df,
            val_df=val_df,
            config=TrainingConfig(optimizer="sgd"),
            normalization=norm,
            device="cpu",
        )


def test_unsupported_loss_raises():
    train_df, val_df = _make_train_val(seed=6)
    norm = fit_normalization(train_df)
    mlp = MLP(config=MLPConfig(seed=15), device="cpu")
    with pytest.raises(TrainingError, match="Unsupported loss"):
        train_model(
            model=mlp,
            train_df=train_df,
            val_df=val_df,
            config=TrainingConfig(loss="mae"),
            normalization=norm,
            device="cpu",
        )


def test_missing_normalization_raises():
    train_df, val_df = _make_train_val(seed=7)
    mlp = MLP(config=MLPConfig(seed=16), device="cpu")
    with pytest.raises(TrainingError, match="Normalization statistics are required"):
        train_model(
            model=mlp,
            train_df=train_df,
            val_df=val_df,
            normalization=None,
            device="cpu",
        )


def test_training_result_to_dict():
    train_df, val_df = _make_train_val(seed=8)
    norm = fit_normalization(train_df)
    mlp = MLP(config=MLPConfig(seed=17), device="cpu")
    result = train_model(
        model=mlp,
        train_df=train_df,
        val_df=val_df,
        config=TrainingConfig(max_epochs=3, batch_size=16, early_stopping_patience=3, seed=17),
        normalization=norm,
        device="cpu",
    )
    d = result.to_dict()
    assert set(d) == {
        "member_id",
        "seed",
        "best_epoch",
        "best_val_loss",
        "history",
        "training_duration_seconds",
        "device",
        "checkpoint_path",
        "config",
    }
    assert d["device"] == "cpu"
    assert math.isfinite(d["best_val_loss"])
