"""Component 4 dataset generation.

Generates training examples of the form:

    input  = [rx, ry, rz, vx, vy, vz, dt]   (Cartesian state at t0 + future offset)
    output = [x, y, z, vx, vy, vz]           (Cartesian state at t0 + dt)

using existing Component 1 trajectories as the source of physically valid
states.  No orbital propagation is reimplemented here: initial and future
states are both extracted from C1-produced ``trajectory.csv`` files, and new
source trajectories are produced by reusing C1's
``configurable_simulator.generate_trajectory``.

The module is deliberately free of PyTorch and ML dependencies so that the
dataset infrastructure can be used independently of model training.
"""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

# Reuse Component 1's trajectory loader for validation of trajectory files.
from orbit_discovery.component2_observations.loader import load_trajectory  # noqa: E402

#: Default range of semi-major axes (AU) for generating varied source runs.
DEFAULT_SEMI_MAJOR_AXIS_RANGE = (1.5, 3.5)

#: Default range of eccentricities for generating varied source runs.
DEFAULT_ECCENTRICITY_RANGE = (0.05, 0.55)

#: Default range of inclinations (degrees) for generating varied source runs.
DEFAULT_INCLINATION_RANGE = (0.0, 15.0)

#: Default future time offsets (years) to sample per initial state.
DEFAULT_DT_VALUES = [0.1, 0.5, 1.0, 2.0]

#: Default number of initial states (t0) to sample per trajectory.
DEFAULT_N_T0_PER_TRAJECTORY = 250

#: Default random seed.
DEFAULT_RANDOM_SEED = 42

#: Default dataset name prefix.
DEFAULT_DATASET_NAME = "c4_dev"

#: Schema version for the dataset metadata.
SCHEMA_VERSION = "c4-v1.0"

#: Columns that every generated example CSV must contain.
FEATURE_COLUMNS = [
    "state_rx_au",
    "state_ry_au",
    "state_rz_au",
    "state_vx_au_per_year",
    "state_vy_au_per_year",
    "state_vz_au_per_year",
    "dt_years",
]

TARGET_COLUMNS = [
    "target_x_au",
    "target_y_au",
    "target_z_au",
    "target_vx_au_per_year",
    "target_vy_au_per_year",
    "target_vz_au_per_year",
]

METADATA_COLUMNS = ["example_id", "t0_years", "trajectory_id", "t0_index"]


class DatasetGenerationError(ValueError):
    """Raised when dataset generation cannot proceed."""


@dataclass
class RejectionRecord:
    """A single rejected example with its reason."""

    example_id: int
    reason: str
    input_hash: str | None = None
    detail: str | None = None


@dataclass
class GenerationResult:
    """Outcome of a dataset generation run."""

    examples: list[dict[str, Any]]
    rejections: list[RejectionRecord]
    source_runs: list[str]
    metadata: dict[str, Any]


def _example_hash(example: dict[str, Any]) -> str:
    """Stable hash of an example's input fields for duplicate detection."""

    key = "|".join(
        f"{k}={example[k]:.12e}" for k in sorted(FEATURE_COLUMNS) if k in example
    )
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _initial_conditions_from_elements(
    semi_major_axis_au: float,
    eccentricity: float,
    inclination_deg: float,
) -> dict[str, Any]:
    """Build an ``initial_conditions`` block matching C1's ``orbital_elements`` mode."""

    return {
        "mode": "orbital_elements",
        "semi_major_axis_au": float(semi_major_axis_au),
        "eccentricity": float(eccentricity),
        "inclination_deg": float(inclination_deg),
        "longitude_ascending_node_deg": 0.0,
        "argument_periapsis_deg": 0.0,
        "mean_anomaly_deg": 0.0,
    }


def generate_varied_source_runs(
    output_root: Path,
    n_trajectories: int,
    random_seed: int = DEFAULT_RANDOM_SEED,
    semi_major_axis_range: tuple[float, float] = DEFAULT_SEMI_MAJOR_AXIS_RANGE,
    eccentricity_range: tuple[float, float] = DEFAULT_ECCENTRICITY_RANGE,
    inclination_range: tuple[float, float] = DEFAULT_INCLINATION_RANGE,
    duration_years: float = 5.0,
    bodies: list[str] | None = None,
) -> list[str]:
    """Generate ``n_trajectories`` C1 source runs with varied initial conditions.

    Each trajectory is produced by writing a temporary JSON config and invoking
    C1's ``configurable_simulator.generate_trajectory`` as a subprocess, exactly
    as the existing test suite does.  Trajectory directories are named
    ``c4_source_<index>`` under ``output_root``.

    Returns the list of trajectory directory names (trajectory IDs).
    """

    if bodies is None:
        bodies = ["Sun", "Mercury", "Venus", "Earth", "Jupiter"]

    rng = np.random.default_rng(random_seed)
    output_root = Path(output_root)
    output_root.mkdir(parents=True, exist_ok=True)

    trajectory_ids: list[str] = []

    for i in range(n_trajectories):
        sim_name = f"c4_source_{i}"
        traj_dir = output_root / sim_name

        config = {
            "simulation_name": sim_name,
            "initial_conditions": _initial_conditions_from_elements(
                float(rng.uniform(*semi_major_axis_range)),
                float(rng.uniform(*eccentricity_range)),
                float(rng.uniform(*inclination_range)),
            ),
            "simulation": {
                "duration_years": duration_years,
                "output_interval_days": 1.82625,
                "integrator": "ias15",
                "integrator_epsilon": 1e-12,
            },
            "gravitational_bodies": list(bodies),
            "units": {
                "distance": "AU",
                "time": "year",
                "mass": "solar_mass",
            },
            "output": {
                "directory": str(traj_dir),
                "save_plot": False,
            },
        }

        config_path = output_root / f"{sim_name}.json"
        with config_path.open("w", encoding="utf-8") as f:
            json.dump(config, f, indent=4)

        repo_root = Path(__file__).resolve().parents[3]
        simulator = repo_root / "src" / "configurable_simulator.py"

        result = subprocess.run(
            [sys.executable, str(simulator), str(config_path)],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )

        if result.returncode != 0:
            raise DatasetGenerationError(
                f"C1 trajectory generation failed for {sim_name}:\n"
                f"{result.stdout}\n{result.stderr}"
            )

        trajectory_ids.append(sim_name)

    return trajectory_ids


def load_source_trajectory(run_dir: Path | str) -> dict[str, Any]:
    """Load and validate a C1 trajectory from ``run_dir/trajectory.csv``.

    Returns a dict with time arrays, position/velocity arrays, run metadata
    and the directory used as the source.
    """

    run_dir = Path(run_dir)
    csv_path = run_dir / "trajectory.csv"

    trajectory = load_trajectory(csv_path)

    metadata_path = run_dir / "metadata.json"
    metadata: dict[str, Any] = {}
    if metadata_path.exists():
        with metadata_path.open("r", encoding="utf-8") as f:
            metadata = json.load(f)

    return {
        "time_years": trajectory["time_years"],
        "time_days": trajectory["time_days"],
        "positions": trajectory["positions"],
        "velocities": trajectory["velocities"],
        "number_of_samples": trajectory["number_of_samples"],
        "run_dir": str(run_dir),
        "metadata": metadata,
    }


def _sample_dt_values(
    rng: np.random.Generator,
    n: int,
    dt_values: list[float] | None,
    min_dt: float | None,
    max_dt: float | None,
) -> np.ndarray:
    """Sample ``n`` future time offsets in years."""

    if dt_values is not None:
        if len(dt_values) == 0:
            raise DatasetGenerationError("dt_values must be non-empty if provided.")
        return np.asarray(
            [float(rng.choice(dt_values)) for _ in range(n)], dtype=float
        )

    if min_dt is None or max_dt is None:
        raise DatasetGenerationError(
            "Provide either dt_values or both min_dt and max_dt."
        )
    if min_dt < 0:
        raise DatasetGenerationError("min_dt must be >= 0.")
    if max_dt <= min_dt:
        raise DatasetGenerationError("max_dt must be > min_dt.")

    return rng.uniform(min_dt, max_dt, size=n)


def generate_examples(
    trajectory_ids: list[str],
    runs_root: Path | str,
    n_t0_per_trajectory: int = DEFAULT_N_T0_PER_TRAJECTORY,
    dt_values: list[float] | None = None,
    min_dt: float | None = None,
    max_dt: float | None = None,
    random_seed: int = DEFAULT_RANDOM_SEED,
    reject_duplicates: bool = True,
) -> GenerationResult:
    """Generate dataset examples from C1 source trajectories.

    For each trajectory, initial states are sampled uniformly across the
    trajectory duration such that ``t0 + dt`` stays within the recorded span.
    A future state is then extracted at ``t0 + dt`` from the same trajectory.

    Parameters
    ----------
    trajectory_ids : list of str
        Names of C1 run directories under ``runs_root``.
    runs_root : str or Path
        Directory containing the C1 run directories (default: repo
        ``data/runs``).
    n_t0_per_trajectory : int
        Number of initial states to sample per trajectory.
    dt_values : list of float, optional
        Discrete set of future time offsets (years) to sample from.
    min_dt, max_dt : float, optional
        Continuous range for sampling dt if ``dt_values`` is not given.
    random_seed : int
        Master RNG seed.
    reject_duplicates : bool
        Whether to reject examples whose normalized input matches a previous
        example within tolerance.

    Returns
    -------
    GenerationResult
        Generated examples, rejection records, source run ids and metadata.
    """

    runs_root = Path(runs_root)
    rng = np.random.default_rng(random_seed)

    examples: list[dict[str, Any]] = []
    rejections: list[RejectionRecord] = []
    seen_hashes: set[str] = set()

    example_id = 0

    for traj_id in trajectory_ids:
        run_dir = runs_root / traj_id
        if not run_dir.exists():
            rejections.append(
                RejectionRecord(
                    example_id=example_id,
                    reason="missing_trajectory_directory",
                    detail=f"Run directory not found: {run_dir}",
                )
            )
            example_id += 1
            continue

        try:
            traj = load_source_trajectory(run_dir)
        except Exception as exc:  # noqa: BLE001 — record and continue
            rejections.append(
                RejectionRecord(
                    example_id=example_id,
                    reason="trajectory_load_failed",
                    detail=str(exc),
                )
            )
            example_id += 1
            continue

        time_years = traj["time_years"]
        positions = traj["positions"]
        velocities = traj["velocities"]
        n_samples = len(time_years)
        duration = float(time_years[-1])

        if n_samples < 2:
            rejections.append(
                RejectionRecord(
                    example_id=example_id,
                    reason="trajectory_too_short",
                    detail=f"Trajectory {traj_id} has only {n_samples} samples.",
                )
            )
            example_id += 1
            continue

        effective_max_dt = (
            max(dt_values) if dt_values else (max_dt if max_dt is not None else duration)
        )

        # Initial states must leave room for at least the smallest dt.
        min_dt_eff = (
            min(dt_values) if dt_values else (min_dt if min_dt is not None else 0.0)
        )
        t0_max = duration - min_dt_eff
        if t0_max <= 0:
            rejections.append(
                RejectionRecord(
                    example_id=example_id,
                    reason="trajectory_too_short_for_dt",
                    detail=(
                        f"Trajectory {traj_id} duration {duration} yr cannot "
                        f"accommodate min dt {min_dt_eff} yr."
                    ),
                )
            )
            example_id += 1
            continue

        # Sample t0 uniformly over [0, t0_max], then map to trajectory indices.
        t0_samples = rng.uniform(0.0, t0_max, size=n_t0_per_trajectory)
        dt_samples = _sample_dt_values(
            rng, n_t0_per_trajectory, dt_values, min_dt, max_dt
        )

        # Clip dt so t0 + dt never exceeds the trajectory duration.
        dt_samples = np.minimum(dt_samples, duration - t0_samples)

        t0_indices = np.searchsorted(time_years, t0_samples, side="left")
        t0_indices = np.clip(t0_indices, 0, n_samples - 1)

        for k in range(n_t0_per_trajectory):
            idx0 = int(t0_indices[k])
            t0 = float(time_years[idx0])
            dt = float(dt_samples[k])

            if dt < 0 or not math.isfinite(dt):
                rejections.append(
                    RejectionRecord(
                        example_id=example_id,
                        reason="invalid_dt",
                        detail=f"dt={dt} for trajectory {traj_id}.",
                    )
                )
                example_id += 1
                continue

            future_time = t0 + dt
            if future_time > duration + 1e-9:
                rejections.append(
                    RejectionRecord(
                        example_id=example_id,
                        reason="future_beyond_trajectory",
                        detail=f"t0+dt={future_time} > duration={duration}.",
                    )
                )
                example_id += 1
                continue

            # Locate the future state index nearest to t0 + dt.
            idx1 = int(np.searchsorted(time_years, future_time, side="left"))
            idx1 = np.clip(idx1, 0, n_samples - 1)

            # Prefer the exact sample if within half an output interval; otherwise
            # keep the nearest index (the trajectory is dense, so error is small).
            if idx1 > 0 and abs(time_years[idx1] - future_time) > abs(
                time_years[idx1 - 1] - future_time
            ):
                idx1 = idx1 - 1

            initial_state = positions[idx0]
            initial_velocity = velocities[idx0]
            future_state = positions[idx1]
            future_velocity = velocities[idx1]

            initial_full = np.concatenate([initial_state, initial_velocity])
            future_full = np.concatenate([future_state, future_velocity])

            # Validate finiteness.
            if not np.all(np.isfinite(initial_full)):
                rejections.append(
                    RejectionRecord(
                        example_id=example_id,
                        reason="non_finite_input",
                        detail=f"Non-finite initial state at t0={t0}.",
                    )
                )
                example_id += 1
                continue
            if not np.all(np.isfinite(future_full)):
                rejections.append(
                    RejectionRecord(
                        example_id=example_id,
                        reason="non_finite_target",
                        detail=f"Non-finite future state at t0+dt={future_time}.",
                    )
                )
                example_id += 1
                continue

            # Duplicate detection by hashed input.
            if reject_duplicates:
                ex_hash = _example_hash(
                    {
                        "state_rx_au": initial_full[0],
                        "state_ry_au": initial_full[1],
                        "state_rz_au": initial_full[2],
                        "state_vx_au_per_year": initial_full[3],
                        "state_vy_au_per_year": initial_full[4],
                        "state_vz_au_per_year": initial_full[5],
                        "dt_years": dt,
                    }
                )
                if ex_hash in seen_hashes:
                    rejections.append(
                        RejectionRecord(
                            example_id=example_id,
                            reason="duplicate_example",
                            input_hash=ex_hash,
                            detail="Duplicate (t0, dt, initial_state).",
                        )
                    )
                    example_id += 1
                    continue
                seen_hashes.add(ex_hash)

            examples.append(
                {
                    "example_id": example_id,
                    "t0_years": t0,
                    "dt_years": dt,
                    "trajectory_id": traj_id,
                    "t0_index": idx0,
                    "state_rx_au": float(initial_full[0]),
                    "state_ry_au": float(initial_full[1]),
                    "state_rz_au": float(initial_full[2]),
                    "state_vx_au_per_year": float(initial_full[3]),
                    "state_vy_au_per_year": float(initial_full[4]),
                    "state_vz_au_per_year": float(initial_full[5]),
                    "target_x_au": float(future_full[0]),
                    "target_y_au": float(future_full[1]),
                    "target_z_au": float(future_full[2]),
                    "target_vx_au_per_year": float(future_full[3]),
                    "target_vy_au_per_year": float(future_full[4]),
                    "target_vz_au_per_year": float(future_full[5]),
                }
            )
            example_id += 1

    return GenerationResult(
        examples=examples,
        rejections=rejections,
        source_runs=list(trajectory_ids),
        metadata={},
    )


def build_dataset_metadata(
    dataset_name: str,
    result: GenerationResult,
    split: dict[str, Any],
    normalization: dict[str, Any],
    random_seed: int,
    repo_root: Path | str | None = None,
) -> dict[str, Any]:
    """Assemble the per-dataset metadata dictionary (Section 2.3 of the data contract)."""

    repo_root = Path(repo_root) if repo_root is not None else Path.cwd()

    try:
        git_hash = (
            subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(repo_root))
            .decode("utf-8")
            .strip()
        )
    except Exception:  # noqa: BLE001 — git may not be available
        git_hash = None

    return {
        "dataset_name": dataset_name,
        "schema_version": SCHEMA_VERSION,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "producer": "orbit_discovery.component4.data_generation",
        "producer_version": "0.1.0-batch1",
        "number_of_examples": len(result.examples),
        "feature_columns": FEATURE_COLUMNS,
        "target_columns": TARGET_COLUMNS,
        "time_unit": "year",
        "position_unit": "AU",
        "velocity_unit": "AU/year",
        "coordinate_frame": "heliocentric_ecliptic_inertial",
        "reference_epoch": "t0 = elapsed simulation time from run start",
        "bodies": ["Sun", "Mercury", "Venus", "Earth", "Jupiter"],
        "integrator": "IAS15",
        "integrator_epsilon": 1e-12,
        "random_seed": random_seed,
        "normalization": normalization,
        "split": split,
        "invalid_samples": len(result.rejections),
        "source_runs": result.source_runs,
        "truth_separated": True,
        "code_revision": git_hash,
    }


def write_dataset(
    dataset_name: str,
    result: GenerationResult,
    split: dict[str, Any],
    normalization: dict[str, Any],
    output_root: Path | str,
    random_seed: int,
    repo_root: Path | str | None = None,
    trajectory_column: str = "trajectory_id",
) -> dict[str, Path]:
    """Write a generated dataset to disk.

    Layout:

        <output_root>/<dataset_name>/
            train.csv
            val.csv
            test.csv
            metadata.json
            normalization.json
            rejections.json

    Examples are assigned to train/val/test based on the trajectory lists
    found in ``split`` (keys ``train_trajectories``, ``val_trajectories``,
    ``test_trajectories``).  This keeps the generation step decoupled from the
    splitting step while guaranteeing run-level isolation on disk.

    Returns a dict mapping split name to CSV path.
    """

    output_root = Path(output_root)
    dataset_dir = output_root / dataset_name
    dataset_dir.mkdir(parents=True, exist_ok=True)

    examples = result.examples

    # Build full column order: metadata + features + targets.
    all_columns = METADATA_COLUMNS + FEATURE_COLUMNS + TARGET_COLUMNS

    def _frame(subset: list[dict[str, Any]]) -> pd.DataFrame:
        rows = []
        for ex in subset:
            row = {col: ex.get(col) for col in all_columns}
            rows.append(row)
        return pd.DataFrame(rows, columns=all_columns) if rows else pd.DataFrame(columns=all_columns)

    train_trajectories = set(split.get("train_trajectories", []))
    val_trajectories = set(split.get("val_trajectories", []))
    test_trajectories = set(split.get("test_trajectories", []))

    train_examples = [
        ex for ex in examples if ex.get(trajectory_column) in train_trajectories
    ]
    val_examples = [
        ex for ex in examples if ex.get(trajectory_column) in val_trajectories
    ]
    test_examples = [
        ex for ex in examples if ex.get(trajectory_column) in test_trajectories
    ]

    paths: dict[str, Path] = {}
    for split_name, subset in (("train", train_examples), ("val", val_examples), ("test", test_examples)):
        df = _frame(subset)
        csv_path = dataset_dir / f"{split_name}.csv"
        df.to_csv(csv_path, index=False, float_format="%.17g")
        paths[split_name] = csv_path

    metadata = build_dataset_metadata(
        dataset_name,
        result,
        split,
        normalization,
        random_seed,
        repo_root=repo_root,
    )
    with (dataset_dir / "metadata.json").open("w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=4)

    with (dataset_dir / "normalization.json").open("w", encoding="utf-8") as f:
        json.dump(normalization, f, indent=4)

    rejections_serializable = [
        {
            "example_id": r.example_id,
            "reason": r.reason,
            "input_hash": r.input_hash,
            "detail": r.detail,
        }
        for r in result.rejections
    ]
    with (dataset_dir / "rejections.json").open("w", encoding="utf-8") as f:
        json.dump(rejections_serializable, f, indent=4)

    return paths
