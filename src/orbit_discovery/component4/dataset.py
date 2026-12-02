"""Component 4 dataset loading and train/validation/test splitting.

Loads generated dataset CSVs and provides reproducible train/validation/test
splitting by trajectory ID so that no trajectory appears in more than one
split (preventing sample leakage across simulations).

The module is deliberately free of PyTorch so that dataset loading can be
used independently of model training.
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from orbit_discovery.component4.data_generation import (
    FEATURE_COLUMNS,
    METADATA_COLUMNS,
    TARGET_COLUMNS,
)

#: Default train/validation/test split fractions.
DEFAULT_TRAIN_FRACTION = 0.70
DEFAULT_VAL_FRACTION = 0.15
DEFAULT_TEST_FRACTION = 0.15

#: Default split seed.
DEFAULT_SPLIT_SEED = 42


class DatasetError(ValueError):
    """Raised when dataset loading or splitting cannot proceed."""


@dataclass
class SplitResult:
    """Outcome of a train/validation/test split."""

    train: pd.DataFrame
    val: pd.DataFrame
    test: pd.DataFrame
    split_metadata: dict[str, Any]


@dataclass
class LoadedDataset:
    """A loaded dataset with its metadata and normalization."""

    train: pd.DataFrame
    val: pd.DataFrame
    test: pd.DataFrame
    metadata: dict[str, Any]
    normalization: dict[str, Any] | None
    dataset_dir: Path


def _load_csv(dataset_dir: Path, split_name: str) -> pd.DataFrame:
    """Load one split CSV, requiring it to exist."""

    csv_path = dataset_dir / f"{split_name}.csv"
    if not csv_path.exists():
        raise DatasetError(f"Missing dataset split CSV: {csv_path}")
    df = pd.read_csv(csv_path)
    return df


def load_split(dataset_dir: Path | str, split_name: str) -> pd.DataFrame:
    """Load a single split (train/val/test) from a dataset directory."""

    return _load_csv(Path(dataset_dir), split_name)


def load_dataset(dataset_dir: Path | str) -> LoadedDataset:
    """Load all three splits plus metadata and (optional) normalization."""

    dataset_dir = Path(dataset_dir)
    if not dataset_dir.is_dir():
        raise DatasetError(f"Dataset directory not found: {dataset_dir}")

    train = _load_csv(dataset_dir, "train")
    val = _load_csv(dataset_dir, "val")
    test = _load_csv(dataset_dir, "test")

    metadata_path = dataset_dir / "metadata.json"
    if not metadata_path.exists():
        raise DatasetError(f"Missing metadata.json in {dataset_dir}")
    with metadata_path.open("r", encoding="utf-8") as f:
        metadata = json.load(f)

    normalization: dict[str, Any] | None = None
    normalization_path = dataset_dir / "normalization.json"
    if normalization_path.exists():
        with normalization_path.open("r", encoding="utf-8") as f:
            normalization = json.load(f)

    return LoadedDataset(
        train=train,
        val=val,
        test=test,
        metadata=metadata,
        normalization=normalization,
        dataset_dir=dataset_dir,
    )


def split_by_trajectory_id(
    df: pd.DataFrame,
    train_fraction: float = DEFAULT_TRAIN_FRACTION,
    val_fraction: float = DEFAULT_VAL_FRACTION,
    test_fraction: float = DEFAULT_TEST_FRACTION,
    seed: int = DEFAULT_SPLIT_SEED,
    trajectory_column: str = "trajectory_id",
) -> SplitResult:
    """Split a dataframe by trajectory ID.

    Trajectories are shuffled with the given seed and partitioned into
    train/validation/test by the given fractions.  Every example belonging to
    a trajectory goes entirely into one split, so no trajectory appears in
    more than one split and there is no sample leakage across simulations.

    Parameters
    ----------
    df : pandas.DataFrame
        Full dataset dataframe (all examples, all trajectories).
    train_fraction, val_fraction, test_fraction : float
        Fractions of trajectories (not examples) assigned to each split.
        Must sum to 1.0.
    seed : int
        Random seed for deterministic shuffling.
    trajectory_column : str
        Column holding the trajectory id for each example.

    Returns
    -------
    SplitResult
        The three split dataframes plus split metadata.
    """

    if trajectory_column not in df.columns:
        raise DatasetError(
            f"Column '{trajectory_column}' not found in dataframe."
        )

    total = train_fraction + val_fraction + test_fraction
    if not math.isclose(total, 1.0, rel_tol=1e-9, abs_tol=1e-12):
        raise DatasetError(
            f"Split fractions must sum to 1.0, got {total}."
        )

    trajectory_ids = (
        df[trajectory_column].dropna().unique().tolist()
    )
    if len(trajectory_ids) == 0:
        raise DatasetError("No trajectory ids found in dataframe.")

    rng = random.Random(seed)
    shuffled = list(trajectory_ids)
    rng.shuffle(shuffled)

    n = len(shuffled)
    n_train = int(round(train_fraction * n))
    n_val = int(round(val_fraction * n))

    # Guarantee every split is non-empty when fractions and trajectory count
    # allow it; remainder goes to train so all trajectories are assigned.
    if n >= 3:
        n_train = max(n_train, 1)
        n_val = max(n_val, 1)
        n_test = n - n_train - n_val
        if n_test < 1:
            # Rebalance: take one from train if possible.
            if n_train > 1:
                n_train -= 1
                n_test += 1
            elif n_val > 1:
                n_val -= 1
                n_test += 1
    else:
        # Fewer than 3 trajectories: assign one per split where possible,
        # extras to train.
        n_train = n
        n_val = 0
        n_test = 0

    train_ids = set(shuffled[:n_train])
    val_ids = set(shuffled[n_train : n_train + n_val])
    test_ids = set(shuffled[n_train + n_val :])

    train_df = df[df[trajectory_column].isin(train_ids)].copy()
    val_df = df[df[trajectory_column].isin(val_ids)].copy()
    test_df = df[df[trajectory_column].isin(test_ids)].copy()

    split_metadata = {
        "seed": seed,
        "train_fraction": train_fraction,
        "val_fraction": val_fraction,
        "test_fraction": test_fraction,
        "trajectory_column": trajectory_column,
        "number_of_trajectories": n,
        "train_trajectories": sorted(train_ids),
        "val_trajectories": sorted(val_ids),
        "test_trajectories": sorted(test_ids),
        "train_examples": int(len(train_df)),
        "val_examples": int(len(val_df)),
        "test_examples": int(len(test_df)),
        "train_trajectory_count": len(train_ids),
        "val_trajectory_count": len(val_ids),
        "test_trajectory_count": len(test_ids),
    }

    return SplitResult(
        train=train_df,
        val=val_df,
        test=test_df,
        split_metadata=split_metadata,
    )


def validate_split_isolation(split_result: SplitResult) -> None:
    """Assert that no trajectory id appears in more than one split."""

    train_ids = set(split_result.train["trajectory_id"].dropna().unique())
    val_ids = set(split_result.val["trajectory_id"].dropna().unique())
    test_ids = set(split_result.test["trajectory_id"].dropna().unique())

    overlaps = []
    for pair_name, a, b in (
        ("train/val", train_ids, val_ids),
        ("train/test", train_ids, test_ids),
        ("val/test", val_ids, test_ids),
    ):
        inter = a & b
        if inter:
            overlaps.append(f"{pair_name}: {sorted(inter)}")

    if overlaps:
        raise DatasetError(
            "Split isolation violated — trajectory id(s) appear in multiple splits:\n"
            + "\n".join(overlaps)
        )


def build_column_order() -> list[str]:
    """Return the canonical column order for dataset CSVs."""

    return list(METADATA_COLUMNS) + list(FEATURE_COLUMNS) + list(TARGET_COLUMNS)


def add_internal_split_key(df: pd.DataFrame, split_name: str) -> pd.DataFrame:
    """Add a private ``_split`` column to a dataframe (used during writing)."""

    df = df.copy()
    df["_split"] = split_name
    return df


def remove_internal_split_key(df: pd.DataFrame) -> pd.DataFrame:
    """Remove the private ``_split`` column if present."""

    if "_split" in df.columns:
        df = df.drop(columns=["_split"])
    return df
