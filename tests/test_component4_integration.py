"""End-to-end integration tests for Component 4 dataset infrastructure.

Covers: generation → splitting → normalization → writing → loading →
validation, verifying reproducibility, split isolation, and
normalization/inverse-normalization round trips.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from orbit_discovery.component4.data_generation import (
    DEFAULT_DT_VALUES,
    DEFAULT_RANDOM_SEED,
    generate_examples,
    write_dataset,
)
from orbit_discovery.component4.dataset import (
    split_by_trajectory_id,
    load_dataset,
    validate_split_isolation,
)
from orbit_discovery.component4.preprocessing import (
    fit_normalization,
    apply_normalization,
    inverse_normalize_targets,
    inverse_normalize_features,
)
from orbit_discovery.component4.validation import validate_dataset
from orbit_discovery.component4.preprocessing import extract_features, extract_targets

REPO_ROOT = Path(__file__).resolve().parents[1]
RUNS_ROOT = REPO_ROOT / "data" / "runs"


def _available_trajectories():
    return [t for t in ("synthetic_asteroid", "synthetic_asteroid_eccentric",
                        "synthetic_asteroid_inclined", "test_sim")
            if (RUNS_ROOT / t).exists()]


def test_full_pipeline_writes_reads_validates_dataset(tmp_path):
    trajectory_ids = _available_trajectories()
    if not trajectory_ids:
        pytest.skip("No tracked C1 trajectories available in data/runs")

    dataset_dir = tmp_path / "c4_datasets"
    dataset_name = "c4_dev_integration"

    # 1. Generate examples.
    result = generate_examples(
        trajectory_ids,
        RUNS_ROOT,
        n_t0_per_trajectory=20,
        dt_values=DEFAULT_DT_VALUES[:2],
        random_seed=DEFAULT_RANDOM_SEED,
        reject_duplicates=True,
    )
    assert len(result.examples) > 0
    assert len(result.rejections) >= 0

    # 2. Split by trajectory ID.
    df = pd.DataFrame(result.examples)
    split_result = split_by_trajectory_id(
        df,
        train_fraction=0.7,
        val_fraction=0.15,
        test_fraction=0.15,
        seed=DEFAULT_RANDOM_SEED,
    )
    validate_split_isolation(split_result)

    split_dict = {
        "train_fraction": 0.7,
        "val_fraction": 0.15,
        "test_fraction": 0.15,
        "seed": DEFAULT_RANDOM_SEED,
        **split_result.split_metadata,
    }

    # 3. Fit normalization on train split only.
    norm = fit_normalization(split_result.train)

    # 4. Apply normalization to all splits.
    X_train, y_train = apply_normalization(split_result.train, norm)
    X_val, y_val = apply_normalization(split_result.val, norm)
    X_test, y_test = apply_normalization(split_result.test, norm)

    assert X_train.shape[1] == 7
    assert y_train.shape[1] == 6

    # Train should be near zero mean / unit variance for non-constant columns.
    train_means = np.mean(X_train, axis=0)
    train_stds = np.std(X_train, axis=0)
    assert np.allclose(train_means, 0.0, atol=1e-8)
    # Zero-variance columns (e.g. z/vz for planar trajectories) are left at
    # std=1.0 by the normalization guard, so their normalized values are all
    # zero and their empirical std is 0. Constant columns are expected.
    non_constant = train_stds > 1e-6
    assert np.allclose(train_stds[non_constant], 1.0, atol=1e-6)
    assert np.allclose(train_means[~non_constant], 0.0, atol=1e-8)

    # 5. Inverse-normalize recovers original values.
    X_back = inverse_normalize_features(X_train, norm)
    y_back = inverse_normalize_targets(y_train, norm)

    # Proper check against raw extracted arrays.
    assert np.allclose(X_back, extract_features(split_result.train), rtol=1e-10, atol=1e-10)
    assert np.allclose(y_back, extract_targets(split_result.train), rtol=1e-10, atol=1e-10)

    # 6. Write dataset to disk.
    paths = write_dataset(
        dataset_name,
        result,
        split_dict,
        norm,
        dataset_dir,
        DEFAULT_RANDOM_SEED,
        repo_root=REPO_ROOT,
    )
    assert paths["train"].exists()
    assert paths["val"].exists()
    assert paths["test"].exists()
    assert (dataset_dir / dataset_name / "metadata.json").exists()
    assert (dataset_dir / dataset_name / "normalization.json").exists()
    assert (dataset_dir / dataset_name / "rejections.json").exists()

    # 7. Reload and validate.
    loaded = load_dataset(dataset_dir / dataset_name)
    assert len(loaded.train) > 0
    assert len(loaded.val) > 0
    assert len(loaded.test) > 0
    assert loaded.normalization is not None

    report = validate_dataset(dataset_dir / dataset_name)
    assert report.is_valid is True
    assert report.errors == []

    # 8. Reproducibility: regenerate with same seed yields same count.
    result2 = generate_examples(
        trajectory_ids,
        RUNS_ROOT,
        n_t0_per_trajectory=20,
        dt_values=DEFAULT_DT_VALUES[:2],
        random_seed=DEFAULT_RANDOM_SEED,
        reject_duplicates=True,
    )
    assert len(result2.examples) == len(result.examples)

    # 9. No trajectory id appears in more than one split on disk.
    train_ids = set(loaded.train["trajectory_id"].unique())
    val_ids = set(loaded.val["trajectory_id"].unique())
    test_ids = set(loaded.test["trajectory_id"].unique())
    assert train_ids.isdisjoint(val_ids)
    assert train_ids.isdisjoint(test_ids)
    assert val_ids.isdisjoint(test_ids)
