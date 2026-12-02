"""Tests for Component 4 preprocessing (normalization, feature/target extraction).

No PyTorch dependency is required.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from orbit_discovery.component4.preprocessing import (
    extract_features,
    extract_targets,
    fit_normalization,
    apply_normalization,
    inverse_normalize_features,
    inverse_normalize_targets,
    load_normalization,
    save_normalization,
    PreprocessingError,
)
from orbit_discovery.component4.data_generation import FEATURE_COLUMNS, TARGET_COLUMNS


def _make_df(n: int = 50) -> pd.DataFrame:
    """Build a synthetic dataset dataframe matching C4 column conventions."""

    rng = np.random.default_rng(7)
    rows = []
    for i in range(n):
        row = {
            "example_id": i,
            "t0_years": float(i),
            "trajectory_id": f"traj_{i % 3}",
            "t0_index": i,
        }
        row.update(
            {col: float(rng.normal(0.0, 10.0)) for col in FEATURE_COLUMNS}
        )
        row.update(
            {col: float(rng.normal(0.0, 5.0)) for col in TARGET_COLUMNS}
        )
        rows.append(row)
    return pd.DataFrame(rows)


def test_extract_features_and_targets_shapes():
    df = _make_df(20)
    X = extract_features(df)
    y = extract_targets(df)
    assert X.shape == (20, len(FEATURE_COLUMNS))
    assert y.shape == (20, len(TARGET_COLUMNS))


def test_extract_raises_on_missing_columns():
    df = _make_df(10).drop(columns=["state_rx_au"])
    with pytest.raises(PreprocessingError):
        extract_features(df)
    df2 = _make_df(10).drop(columns=["target_x_au"])
    with pytest.raises(PreprocessingError):
        extract_targets(df2)


def test_normalization_fit_applies_inverse():
    train_df = _make_df(100)
    val_df = _make_df(50)

    norm = fit_normalization(train_df)

    X_train, y_train = apply_normalization(train_df, norm)
    X_val, y_val = apply_normalization(val_df, norm)

    # Normalized outputs should be near zero mean, unit variance on train.
    assert np.allclose(np.mean(X_train, axis=0), 0.0, atol=1e-8)
    assert np.allclose(np.std(X_train, axis=0), 1.0, atol=1e-6)
    assert np.allclose(np.mean(y_train, axis=0), 0.0, atol=1e-8)
    assert np.allclose(np.std(y_train, axis=0), 1.0, atol=1e-6)

    # Inverse transforms should recover original values exactly.
    X_back = inverse_normalize_features(X_train, norm)
    y_back = inverse_normalize_targets(y_train, norm)
    assert np.allclose(X_back, extract_features(train_df), rtol=1e-10, atol=1e-10)
    assert np.allclose(y_back, extract_targets(train_df), rtol=1e-10, atol=1e-10)


def test_normalization_guard_against_zero_variance():
    df = _make_df(20)
    df["state_rx_au"] = 5.0  # zero variance
    norm = fit_normalization(df)
    assert norm["features"]["state_rx_au"]["std"] == 1.0

    X, _ = apply_normalization(df, norm)
    # Constant column maps to zeros (not NaN).
    assert np.all(X[:, FEATURE_COLUMNS.index("state_rx_au")] == 0.0)


def test_normalization_save_load_roundtrip(tmp_path):
    train_df = _make_df(50)
    norm = fit_normalization(train_df)

    path = tmp_path / "normalization.json"
    save_normalization(norm, path)
    assert path.exists()

    loaded = load_normalization(path)
    assert loaded["method"] == norm["method"]
    assert set(loaded["features"].keys()) == set(FEATURE_COLUMNS)
    assert set(loaded["targets"].keys()) == set(TARGET_COLUMNS)


def test_normalization_missing_column_raises():
    train_df = _make_df(20)
    norm = fit_normalization(train_df)

    bad_df = train_df.drop(columns=["state_rx_au"])
    with pytest.raises(PreprocessingError):
        apply_normalization(bad_df, norm)
