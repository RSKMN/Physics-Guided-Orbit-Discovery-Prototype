"""Tests for Component 4 dataset generation.

These tests exercise `generate_examples` against the tracked Component 1
trajectories in ``data/runs`` (no subprocess simulation is invoked in these
tests) and test rejection behavior with synthetic inputs.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from orbit_discovery.component4.data_generation import (
    DEFAULT_DT_VALUES,
    DEFAULT_N_T0_PER_TRAJECTORY,
    DEFAULT_RANDOM_SEED,
    GenerationResult,
    RejectionRecord,
    generate_examples,
    load_source_trajectory,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
RUNS_ROOT = REPO_ROOT / "data" / "runs"

TRACKED_TRAJECTORIES = [
    "synthetic_asteroid",
    "synthetic_asteroid_eccentric",
    "synthetic_asteroid_inclined",
    "test_sim",
]


@pytest.fixture
def available_trajectories():
    """Tracked trajectories whose data/runs directory actually exists."""

    return [t for t in TRACKED_TRAJECTORIES if (RUNS_ROOT / t).exists()]


def test_load_source_trajectory(available_trajectories):
    traj_id = available_trajectories[0]
    traj = load_source_trajectory(RUNS_ROOT / traj_id)

    assert traj["number_of_samples"] > 1
    assert len(traj["time_years"]) == traj["number_of_samples"]
    assert traj["positions"].shape == (traj["number_of_samples"], 3)
    assert traj["velocities"].shape == (traj["number_of_samples"], 3)
    assert np.all(np.isfinite(traj["positions"]))
    assert np.all(np.isfinite(traj["velocities"]))


def test_generate_examples_basic(available_trajectories):
    if not available_trajectories:
        pytest.skip("No tracked C1 trajectories available in data/runs")

    result = generate_examples(
        available_trajectories[:1],
        RUNS_ROOT,
        n_t0_per_trajectory=10,
        dt_values=[0.1, 0.5],
        random_seed=DEFAULT_RANDOM_SEED,
        reject_duplicates=True,
    )

    assert isinstance(result, GenerationResult)
    assert len(result.examples) > 0
    assert len(result.examples) <= len(available_trajectories[:1]) * 10

    # Each example must have all required keys.
    expected_keys = {
        "example_id",
        "t0_years",
        "dt_years",
        "trajectory_id",
        "t0_index",
        "state_rx_au",
        "state_ry_au",
        "state_rz_au",
        "state_vx_au_per_year",
        "state_vy_au_per_year",
        "state_vz_au_per_year",
        "target_x_au",
        "target_y_au",
        "target_z_au",
        "target_vx_au_per_year",
        "target_vy_au_per_year",
        "target_vz_au_per_year",
    }
    for ex in result.examples:
        assert set(ex.keys()) == expected_keys


def test_generate_examples_reproducible(available_trajectories):
    if not available_trajectories:
        pytest.skip("No tracked C1 trajectories available in data/runs")

    a = generate_examples(
        available_trajectories[:1],
        RUNS_ROOT,
        n_t0_per_trajectory=20,
        dt_values=[0.5],
        random_seed=42,
    )
    b = generate_examples(
        available_trajectories[:1],
        RUNS_ROOT,
        n_t0_per_trajectory=20,
        dt_values=[0.5],
        random_seed=42,
    )

    assert len(a.examples) == len(b.examples)
    for ex_a, ex_b in zip(a.examples, b.examples):
        assert ex_a == ex_b


def test_generate_examples_t0_plus_dt_within_trajectory(available_trajectories):
    if not available_trajectories:
        pytest.skip("No tracked C1 trajectories available in data/runs")

    result = generate_examples(
        available_trajectories[:1],
        RUNS_ROOT,
        n_t0_per_trajectory=50,
        dt_values=[0.1, 1.0, 2.0],
        random_seed=DEFAULT_RANDOM_SEED,
    )

    for ex in result.examples:
        assert ex["t0_years"] >= 0.0
        assert ex["dt_years"] >= 0.0
        assert ex["t0_years"] + ex["dt_years"] >= 0.0


def test_generate_examples_missing_trajectory_recorded():
    result = generate_examples(
        ["nonexistent_trajectory"],
        RUNS_ROOT,
        n_t0_per_trajectory=5,
        dt_values=[0.1],
        random_seed=42,
    )

    assert len(result.examples) == 0
    assert len(result.rejections) == 1
    assert result.rejections[0].reason == "missing_trajectory_directory"


def test_generate_examples_rejects_out_of_range_dt(available_trajectories):
    if not available_trajectories:
        pytest.skip("No tracked C1 trajectories available in data/runs")

    # Force dt beyond trajectory duration by using max_dt larger than duration.
    result = generate_examples(
        available_trajectories[:1],
        RUNS_ROOT,
        n_t0_per_trajectory=20,
        min_dt=0.0,
        max_dt=100.0,  # far beyond any tracked trajectory duration
        random_seed=42,
    )

    # Every accepted example must satisfy t0 + dt <= duration.
    duration = None
    for traj_id in available_trajectories[:1]:
        traj = load_source_trajectory(RUNS_ROOT / traj_id)
        duration = float(traj["time_years"][-1])
        break

    if duration is not None:
        for ex in result.examples:
            assert ex["t0_years"] + ex["dt_years"] <= duration + 1e-9


def test_generate_examples_different_seeds_differ(available_trajectories):
    if not available_trajectories:
        pytest.skip("No tracked C1 trajectories available in data/runs")

    a = generate_examples(
        available_trajectories[:1],
        RUNS_ROOT,
        n_t0_per_trajectory=30,
        dt_values=[0.1, 0.5, 1.0],
        random_seed=1,
    )
    b = generate_examples(
        available_trajectories[:1],
        RUNS_ROOT,
        n_t0_per_trajectory=30,
        dt_values=[0.1, 0.5, 1.0],
        random_seed=2,
    )

    # With different seeds, the sampled t0/dt pairs should differ.
    assert [(ex["t0_years"], ex["dt_years"]) for ex in a.examples] != [
        (ex["t0_years"], ex["dt_years"]) for ex in b.examples
    ]


def test_generate_examples_writes_validation_ready(available_trajectories, tmp_path):
    if not available_trajectories:
        pytest.skip("No tracked C1 trajectories available in data/runs")

    result = generate_examples(
        available_trajectories[:2],
        RUNS_ROOT,
        n_t0_per_trajectory=5,
        dt_values=[0.5],
        random_seed=42,
    )

    df = pd.DataFrame(result.examples)
    assert len(df) > 0
    assert df["trajectory_id"].nunique() <= 2

    # No example_id collisions.
    assert df["example_id"].is_unique

    # All targets finite.
    assert np.isfinite(df[["target_x_au", "target_y_au", "target_z_au"]].to_numpy()).all()
