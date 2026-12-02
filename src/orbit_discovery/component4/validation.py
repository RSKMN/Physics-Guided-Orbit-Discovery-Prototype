"""Component 4 dataset validation.

Provides tools to verify the integrity, dimensions, finiteness, and split
isolation of generated datasets.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from orbit_discovery.component4.data_generation import (
    FEATURE_COLUMNS,
    SCHEMA_VERSION,
    TARGET_COLUMNS,
)


@dataclass
class ValidationReport:
    """Detailed results of a dataset validation pass."""

    dataset_name: str
    is_valid: bool
    errors: list[str]
    warnings: list[str]
    metrics: dict[str, Any]


def validate_dataset(dataset_dir: Path | str) -> ValidationReport:
    """Perform a comprehensive validation of a dataset directory.

    Checks:
    1. Presence of required files (train.csv, val.csv, test.csv, metadata.json).
    2. Metadata schema version and consistency.
    3. CSV dimensions and column names.
    4. Finiteness of all numerical values.
    5. Split isolation (trajectory IDs must not cross splits).
    6. Normalization reversibility.
    """

    dataset_dir = Path(dataset_dir)
    errors: list[str] = []
    warnings: list[str] = []
    metrics: dict[str, Any] = {}

    # 1. File Presence
    required_files = ["train.csv", "val.csv", "test.csv", "metadata.json", "normalization.json"]
    for f in required_files:
        if not (dataset_dir / f).exists():
            errors.append(f"Missing required file: {f}")

    if errors:
        return ValidationReport(
            dataset_name=dataset_dir.name,
            is_valid=False,
            errors=errors,
            warnings=warnings,
            metrics=metrics,
        )

    # 2. Metadata Load
    try:
        with (dataset_dir / "metadata.json").open("r", encoding="utf-8") as f:
            metadata = json.load(f)
    except Exception as exc:
        return ValidationReport(
            dataset_name=dataset_dir.name,
            is_valid=False,
            errors=[f"Failed to load metadata.json: {exc}"],
            warnings=warnings,
            metrics=metrics,
        )

    if metadata.get("schema_version") != SCHEMA_VERSION:
        errors.append(
            f"Schema version mismatch: expected {SCHEMA_VERSION}, "
            f"found {metadata.get('schema_version')}"
        )

    # 3. CSV Validation
    splits: dict[str, pd.DataFrame] = {}
    trajectory_sets: dict[str, set[str]] = {}

    for split_name in ["train", "val", "test"]:
        csv_path = dataset_dir / f"{split_name}.csv"
        try:
            df = pd.read_csv(csv_path)
            splits[split_name] = df
            metrics[f"{split_name}_rows"] = len(df)

            # Check Columns
            missing_features = [c for c in FEATURE_COLUMNS if c not in df.columns]
            missing_targets = [c for c in TARGET_COLUMNS if c not in df.columns]
            if missing_features:
                errors.append(f"{split_name}.csv is missing features: {missing_features}")
            if missing_targets:
                errors.append(f"{split_name}.csv is missing targets: {missing_targets}")

            # Check Finiteness
            numeric_cols = FEATURE_COLUMNS + TARGET_COLUMNS
            if not np.isfinite(df[numeric_cols].to_numpy()).all():
                errors.append(f"{split_name}.csv contains non-finite values.")

            # Record Trajectories
            if "trajectory_id" in df.columns:
                trajectory_sets[split_name] = set(df["trajectory_id"].unique())
            else:
                errors.append(f"{split_name}.csv is missing 'trajectory_id' column.")

        except Exception as exc:
            errors.append(f"Failed to process {split_name}.csv: {exc}")

    # 4. Split Isolation
    if len(trajectory_sets) == 3:
        train_trajs = trajectory_sets["train"]
        val_trajs = trajectory_sets["val"]
        test_trajs = trajectory_sets["test"]

        train_val_overlap = train_trajs.intersection(val_trajs)
        train_test_overlap = train_trajs.intersection(test_trajs)
        val_test_overlap = val_trajs.intersection(test_trajs)

        if train_val_overlap:
            errors.append(f"Leakage: Train and Val share trajectories: {train_val_overlap}")
        if train_test_overlap:
            errors.append(f"Leakage: Train and Test share trajectories: {train_test_overlap}")
        if val_test_overlap:
            errors.append(f"Leakage: Val and Test share trajectories: {val_test_overlap}")

        metrics["total_unique_trajectories"] = len(train_trajs | val_trajs | test_trajs)

    # 5. Normalization Sanity
    try:
        with (dataset_dir / "normalization.json").open("r", encoding="utf-8") as f:
            norm_stats = json.load(f)

        # Check if all features/targets have stats
        norm_keys = set(norm_stats.get("features", {}).keys()) | set(norm_stats.get("targets", {}).keys())
        for col in FEATURE_COLUMNS + TARGET_COLUMNS:
            if col not in norm_keys:
                errors.append(f"Missing normalization stats for column: {col}")

        # Verify reversible for a sample from train
        if "train" in splits and not splits["train"].empty:
            df_train = splits["train"].iloc[:10]
            for col in FEATURE_COLUMNS + TARGET_COLUMNS:
                # Need to look into 'features' then 'targets' for this column
                col_stats = norm_stats.get("features", {}).get(col) or norm_stats.get("targets", {}).get(col)
                if col_stats:
                    mean = col_stats["mean"]
                    std = col_stats["std"]
                    if std <= 0:
                        errors.append(f"Invalid std ({std}) for column: {col}")
                        continue

                    val = df_train[col].to_numpy()
                    norm = (val - mean) / std
                    denorm = (norm * std) + mean
                    if not np.allclose(val, denorm, rtol=1e-10):
                        errors.append(f"Normalization not reversible for {col}")

    except Exception as exc:
        errors.append(f"Normalization check failed: {exc}")

    return ValidationReport(
        dataset_name=dataset_dir.name,
        is_valid=(len(errors) == 0),
        errors=errors,
        warnings=warnings,
        metrics=metrics,
    )
