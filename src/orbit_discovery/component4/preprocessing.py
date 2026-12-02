"""Component 4 dataset preprocessing.

Provides feature/target extraction, standardization normalization fitted on
the training split only, and serialization of normalization statistics for
inference reuse.

The module is deliberately free of PyTorch so that preprocessing can be used
independently of model training.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from orbit_discovery.component4.data_generation import (
    FEATURE_COLUMNS,
    TARGET_COLUMNS,
)

#: Default file name for the serialized normalization statistics.
NORMALIZATION_FILE_NAME = "normalization.json"

#: Small constant used to guard against zero-variance columns.
ZERO_VARIANCE_GUARD = 1e-12


class PreprocessingError(ValueError):
    """Raised when preprocessing cannot proceed."""


def extract_features(
    df: pd.DataFrame, feature_columns: list[str] | None = None
) -> np.ndarray:
    """Extract the feature matrix from a dataset dataframe.

    Parameters
    ----------
    df : pandas.DataFrame
        Dataset split dataframe containing the feature columns.
    feature_columns : list of str, optional
        Feature column names. Defaults to ``FEATURE_COLUMNS``.

    Returns
    -------
    numpy.ndarray of shape (n_examples, n_features)
    """

    if feature_columns is None:
        feature_columns = list(FEATURE_COLUMNS)

    missing = [c for c in feature_columns if c not in df.columns]
    if missing:
        raise PreprocessingError(f"Missing feature columns: {missing}")

    return df[feature_columns].to_numpy(dtype=float)


def extract_targets(
    df: pd.DataFrame, target_columns: list[str] | None = None
) -> np.ndarray:
    """Extract the target matrix from a dataset dataframe."""

    if target_columns is None:
        target_columns = list(TARGET_COLUMNS)

    missing = [c for c in target_columns if c not in df.columns]
    if missing:
        raise PreprocessingError(f"Missing target columns: {missing}")

    return df[target_columns].to_numpy(dtype=float)


def fit_normalization(
    train_df: pd.DataFrame,
    feature_columns: list[str] | None = None,
    target_columns: list[str] | None = None,
) -> dict[str, Any]:
    """Fit standardization statistics on the training split only.

    Computes per-column ``mean`` and ``std`` for every feature and target
    column.  Columns with zero variance are assigned ``std = 1.0`` so that
    they are left unscaled rather than producing division-by-zero.

    Returns a dict of the form::

        {
            "features": {
                "state_rx_au": {"mean": ..., "std": ...},
                ...
            },
            "targets": {
                "target_x_au": {"mean": ..., "std": ...},
                ...
            },
            "method": "standardization",
        }
    """

    if feature_columns is None:
        feature_columns = list(FEATURE_COLUMNS)
    if target_columns is None:
        target_columns = list(TARGET_COLUMNS)

    missing_features = [c for c in feature_columns if c not in train_df.columns]
    missing_targets = [c for c in target_columns if c not in train_df.columns]
    if missing_features:
        raise PreprocessingError(f"Missing feature columns in train split: {missing_features}")
    if missing_targets:
        raise PreprocessingError(f"Missing target columns in train split: {missing_targets}")

    def _stats(columns: list[str]) -> dict[str, dict[str, float]]:
        stats: dict[str, dict[str, float]] = {}
        for col in columns:
            values = train_df[col].to_numpy(dtype=float)
            mean = float(np.mean(values))
            std = float(np.std(values))
            if not math.isfinite(std) or std < ZERO_VARIANCE_GUARD:
                std = 1.0
            stats[col] = {"mean": mean, "std": std}
        return stats

    import math  # noqa: E402  (local import keeps the top-of-file block clean)

    return {
        "method": "standardization",
        "features": _stats(feature_columns),
        "targets": _stats(target_columns),
    }


def apply_normalization(
    df: pd.DataFrame,
    normalization: dict[str, Any],
    feature_columns: list[str] | None = None,
    target_columns: list[str] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Apply training-fit normalization to a dataframe.

    Uses the statistics stored in ``normalization`` (fitted on the training
    split) to standardize both features and targets of any split (train,
    val, test) or of inference-time inputs.

    Returns ``(X_norm, y_norm)`` as float arrays.
    """

    if feature_columns is None:
        feature_columns = list(FEATURE_COLUMNS)
    if target_columns is None:
        target_columns = list(TARGET_COLUMNS)

    feature_stats = normalization.get("features", {})
    target_stats = normalization.get("targets", {})

    X = extract_features(df, feature_columns).copy()
    y = extract_targets(df, target_columns).copy()

    for j, col in enumerate(feature_columns):
        stat = feature_stats.get(col)
        if stat is None:
            raise PreprocessingError(f"Normalization missing feature stat for '{col}'")
        X[:, j] = (X[:, j] - float(stat["mean"])) / float(stat["std"])

    for j, col in enumerate(target_columns):
        stat = target_stats.get(col)
        if stat is None:
            raise PreprocessingError(f"Normalization missing target stat for '{col}'")
        y[:, j] = (y[:, j] - float(stat["mean"])) / float(stat["std"])

    return X, y


def inverse_normalize_features(
    X_norm: np.ndarray,
    normalization: dict[str, Any],
    feature_columns: list[str] | None = None,
) -> np.ndarray:
    """Inverse-transform normalized features back to physical units."""

    if feature_columns is None:
        feature_columns = list(FEATURE_COLUMNS)

    X = np.array(X_norm, dtype=float, copy=True)
    feature_stats = normalization.get("features", {})

    for j, col in enumerate(feature_columns):
        stat = feature_stats.get(col)
        if stat is None:
            raise PreprocessingError(f"Normalization missing feature stat for '{col}'")
        X[:, j] = X[:, j] * float(stat["std"]) + float(stat["mean"])

    return X


def inverse_normalize_targets(
    y_norm: np.ndarray,
    normalization: dict[str, Any],
    target_columns: list[str] | None = None,
) -> np.ndarray:
    """Inverse-transform normalized targets back to physical units."""

    if target_columns is None:
        target_columns = list(TARGET_COLUMNS)

    y = np.array(y_norm, dtype=float, copy=True)
    target_stats = normalization.get("targets", {})

    for j, col in enumerate(target_columns):
        stat = target_stats.get(col)
        if stat is None:
            raise PreprocessingError(f"Normalization missing target stat for '{col}'")
        y[:, j] = y[:, j] * float(stat["std"]) + float(stat["mean"])

    return y


def save_normalization(
    normalization: dict[str, Any], output_path: Path | str
) -> Path:
    """Serialize normalization statistics to JSON."""

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(normalization, f, indent=4)
    return output_path


def load_normalization(input_path: Path | str) -> dict[str, Any]:
    """Load normalization statistics from JSON."""

    input_path = Path(input_path)
    if not input_path.exists():
        raise PreprocessingError(f"Normalization file not found: {input_path}")
    with input_path.open("r", encoding="utf-8") as f:
        normalization = json.load(f)
    if "features" not in normalization or "targets" not in normalization:
        raise PreprocessingError(
            f"Normalization file {input_path} missing 'features' or 'targets'."
        )
    return normalization
