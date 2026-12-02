"""Tests for Component 4 dataset validation."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from orbit_discovery.component4.validation import validate_dataset


def _write_dataset(dataset_dir: Path, n_rows: int = 20, valid: bool = True) -> None:
    """Write a minimal valid dataset directory."""

    dataset_dir.mkdir(parents=True, exist_ok=True)

    rng = np.random.default_rng(3)
    cols = [
        "example_id", "t0_years", "trajectory_id", "t0_index",
        "state_rx_au", "state_ry_au", "state_rz_au",
        "state_vx_au_per_year", "state_vy_au_per_year", "state_vz_au_per_year",
        "dt_years",
        "target_x_au", "target_y_au", "target_z_au",
        "target_vx_au_per_year", "target_vy_au_per_year", "target_vz_au_per_year",
    ]

    for split in ["train", "val", "test"]:
        rows = []
        for i in range(n_rows):
            # Use unique trajectory IDs per split in the valid case
            traj_id = f"traj_{split}_{i // 5}"
            row = {
                "example_id": i,
                "t0_years": float(i),
                "trajectory_id": traj_id,
                "t0_index": i,
            }
            row.update({c: float(rng.normal(0, 1)) for c in cols[4:]})
            rows.append(row)
        pd.DataFrame(rows, columns=cols).to_csv(dataset_dir / f"{split}.csv", index=False)

    metadata = {
        "dataset_name": "test_dataset",
        "schema_version": "c4-v1.0",
        "feature_columns": ["state_rx_au", "state_ry_au", "state_rz_au",
                            "state_vx_au_per_year", "state_vy_au_per_year",
                            "state_vz_au_per_year", "dt_years"],
        "target_columns": ["target_x_au", "target_y_au", "target_z_au",
                           "target_vx_au_per_year", "target_vy_au_per_year",
                           "target_vz_au_per_year"],
        "number_of_examples": n_rows,
    }
    (dataset_dir / "metadata.json").write_text(json.dumps(metadata))

    normalization = {
        "method": "standardization",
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
    (dataset_dir / "normalization.json").write_text(json.dumps(normalization))


def test_validate_valid_dataset(tmp_path):
    dataset_dir = tmp_path / "good"
    _write_dataset(dataset_dir)

    report = validate_dataset(dataset_dir)
    assert report.is_valid is True
    assert report.errors == []
    assert report.metrics["train_rows"] == 20


def test_validate_missing_file(tmp_path):
    dataset_dir = tmp_path / "missing_file"
    _write_dataset(dataset_dir)
    (dataset_dir / "val.csv").unlink()

    report = validate_dataset(dataset_dir)
    assert report.is_valid is False
    assert any("val.csv" in e for e in report.errors)


def test_validate_non_finite_values(tmp_path):
    dataset_dir = tmp_path / "non_finite"
    _write_dataset(dataset_dir)
    df = pd.read_csv(dataset_dir / "train.csv")
    df.loc[0, "state_rx_au"] = np.nan
    df.to_csv(dataset_dir / "train.csv", index=False)

    report = validate_dataset(dataset_dir)
    assert report.is_valid is False
    assert any("non-finite" in e for e in report.errors)


def test_validate_schema_mismatch(tmp_path):
    dataset_dir = tmp_path / "schema"
    _write_dataset(dataset_dir)
    metadata_path = dataset_dir / "metadata.json"
    metadata = json.loads(metadata_path.read_text())
    metadata["schema_version"] = "wrong-version"
    metadata_path.write_text(json.dumps(metadata))

    report = validate_dataset(dataset_dir)
    assert report.is_valid is False
    assert any("Schema version" in e for e in report.errors)


def test_validate_split_leakage(tmp_path):
    dataset_dir = tmp_path / "leak"
    _write_dataset(dataset_dir)

    # Make train and val share a trajectory id.
    train = pd.read_csv(dataset_dir / "train.csv")
    val = pd.read_csv(dataset_dir / "val.csv")
    val["trajectory_id"] = train["trajectory_id"].iloc[0]
    val.to_csv(dataset_dir / "val.csv", index=False)

    report = validate_dataset(dataset_dir)
    assert report.is_valid is False
    assert any("Leakage" in e for e in report.errors)


def test_validate_zero_std(tmp_path):
    dataset_dir = tmp_path / "zerostd"
    _write_dataset(dataset_dir)
    norm_path = dataset_dir / "normalization.json"
    norm = json.loads(norm_path.read_text())
    norm["features"]["state_rx_au"]["std"] = 0.0
    norm_path.write_text(json.dumps(norm))

    report = validate_dataset(dataset_dir)
    assert report.is_valid is False
    assert any("std" in e for e in report.errors)
