"""Tests for Component 4 dataset splitting by trajectory ID."""

from __future__ import annotations

import pandas as pd
import pytest

from orbit_discovery.component4.dataset import (
    DEFAULT_SPLIT_SEED,
    DEFAULT_TRAIN_FRACTION,
    DEFAULT_VAL_FRACTION,
    DEFAULT_TEST_FRACTION,
    SplitResult,
    add_internal_split_key,
    build_column_order,
    load_dataset,
    load_split,
    remove_internal_split_key,
    split_by_trajectory_id,
    validate_split_isolation,
)


def _make_df(n_trajectories: int = 6, examples_per_trajectory: int = 10):
    rows = []
    example_id = 0
    for t in range(n_trajectories):
        for _ in range(examples_per_trajectory):
            rows.append(
                {
                    "example_id": example_id,
                    "t0_years": float(example_id),
                    "trajectory_id": f"traj_{t}",
                    "t0_index": example_id,
                    "state_rx_au": 1.0,
                    "state_ry_au": 2.0,
                    "state_rz_au": 3.0,
                    "state_vx_au_per_year": 4.0,
                    "state_vy_au_per_year": 5.0,
                    "state_vz_au_per_year": 6.0,
                    "dt_years": 0.5,
                    "target_x_au": 7.0,
                    "target_y_au": 8.0,
                    "target_z_au": 9.0,
                    "target_vx_au_per_year": 10.0,
                    "target_vy_au_per_year": 11.0,
                    "target_vz_au_per_year": 12.0,
                }
            )
            example_id += 1
    return pd.DataFrame(rows)


def test_split_by_trajectory_id_fractions():
    df = _make_df(n_trajectories=10, examples_per_trajectory=10)
    result = split_by_trajectory_id(
        df,
        train_fraction=DEFAULT_TRAIN_FRACTION,
        val_fraction=DEFAULT_VAL_FRACTION,
        test_fraction=DEFAULT_TEST_FRACTION,
        seed=DEFAULT_SPLIT_SEED,
    )

    assert isinstance(result, SplitResult)
    total = len(result.train) + len(result.val) + len(result.test)
    assert total == len(df)
    assert len(result.train) > 0
    assert len(result.val) > 0
    assert len(result.test) > 0


def test_split_isolation_enforced():
    df = _make_df(n_trajectories=6, examples_per_trajectory=5)
    result = split_by_trajectory_id(df, seed=42)
    validate_split_isolation(result)  # must not raise


def test_split_no_trajectory_in_multiple_splits():
    df = _make_df(n_trajectories=6, examples_per_trajectory=5)
    result = split_by_trajectory_id(df, seed=42)

    train_ids = set(result.train["trajectory_id"].unique())
    val_ids = set(result.val["trajectory_id"].unique())
    test_ids = set(result.test["trajectory_id"].unique())

    assert train_ids.isdisjoint(val_ids)
    assert train_ids.isdisjoint(test_ids)
    assert val_ids.isdisjoint(test_ids)
    assert train_ids | val_ids | test_ids == set(df["trajectory_id"].unique())


def test_split_deterministic_given_seed():
    df = _make_df(n_trajectories=8, examples_per_trajectory=4)
    a = split_by_trajectory_id(df, seed=123)
    b = split_by_trajectory_id(df, seed=123)

    pd.testing.assert_frame_equal(a.train.sort_index().reset_index(drop=True),
                                  b.train.sort_index().reset_index(drop=True))
    pd.testing.assert_frame_equal(a.val.sort_index().reset_index(drop=True),
                                  b.val.sort_index().reset_index(drop=True))
    pd.testing.assert_frame_equal(a.test.sort_index().reset_index(drop=True),
                                  b.test.sort_index().reset_index(drop=True))


def test_split_different_seed_different_assignment():
    df = _make_df(n_trajectories=8, examples_per_trajectory=4)
    a = split_by_trajectory_id(df, seed=1)
    b = split_by_trajectory_id(df, seed=2)

    assert set(a.train["trajectory_id"].unique()) != set(b.train["trajectory_id"].unique())


def test_split_fractions_must_sum_to_one():
    df = _make_df(n_trajectories=6, examples_per_trajectory=5)
    with pytest.raises(ValueError):
        split_by_trajectory_id(
            df,
            train_fraction=0.5,
            val_fraction=0.5,
            test_fraction=0.5,
        )


def test_split_missing_trajectory_column_raises():
    df = _make_df(n_trajectories=4, examples_per_trajectory=3).drop(columns=["trajectory_id"])
    with pytest.raises(ValueError):
        split_by_trajectory_id(df)


def test_internal_split_key_add_and_remove():
    df = _make_df(n_trajectories=2, examples_per_trajectory=2)
    tagged = add_internal_split_key(df, "train")
    assert "_split" in tagged.columns
    assert (tagged["_split"] == "train").all()

    untagged = remove_internal_split_key(tagged)
    assert "_split" not in untagged.columns


def test_build_column_order():
    cols = build_column_order()
    assert "example_id" in cols
    assert "state_rx_au" in cols
    assert "target_vz_au_per_year" in cols
    assert len(cols) == 4 + 7 + 6  # metadata + features + targets


def test_load_split_and_dataset(tmp_path):
    dataset_dir = tmp_path / "my_dataset"
    dataset_dir.mkdir()

    df = _make_df(n_trajectories=4, examples_per_trajectory=3)
    # Write naive splits manually for load tests.
    df.to_csv(dataset_dir / "train.csv", index=False)
    df.to_csv(dataset_dir / "val.csv", index=False)
    df.to_csv(dataset_dir / "test.csv", index=False)

    metadata = {"dataset_name": "my_dataset", "schema_version": "c4-v1.0"}
    import json
    (dataset_dir / "metadata.json").write_text(json.dumps(metadata))

    train = load_split(dataset_dir, "train")
    assert len(train) == len(df)

    loaded = load_dataset(dataset_dir)
    assert loaded.metadata["dataset_name"] == "my_dataset"
    assert loaded.normalization is None
    assert len(loaded.train) == len(df)
    assert len(loaded.val) == len(df)
    assert len(loaded.test) == len(df)
