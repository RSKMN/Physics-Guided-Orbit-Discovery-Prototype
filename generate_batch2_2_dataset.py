import numpy as np
from pathlib import Path
from orbit_discovery.component4.data_generation import (
    generate_varied_source_runs,
    generate_examples,
    write_dataset,
)
from orbit_discovery.component4.dataset import split_by_trajectory_id
from orbit_discovery.component4.preprocessing import fit_normalization
import pandas as pd
import sys

# Ensure imports work from repo root
sys.path.append(str(Path.cwd() / "src"))

# Configuration
OUTPUT_ROOT = Path("data/c4/datasets")
DATASET_NAME = "c4_expanded_20000_seed42"
N_TRAJECTORIES = 100
N_T0_PER_TRAJECTORY = 250
RANDOM_SEED = 42

# Expanded ranges for orbital diversity
SEMI_MAJOR_AXIS_RANGE = (1.0, 4.0)
ECCENTRICITY_RANGE = (0.0, 0.7)
INCLINATION_RANGE = (0.0, 25.0)

def main():
    # 1. Generate source runs
    print(f"Generating {N_TRAJECTORIES} source runs...")
    trajectory_ids = generate_varied_source_runs(
        output_root=OUTPUT_ROOT / "sources",
        n_trajectories=N_TRAJECTORIES,
        random_seed=RANDOM_SEED,
        semi_major_axis_range=SEMI_MAJOR_AXIS_RANGE,
        eccentricity_range=ECCENTRICITY_RANGE,
        inclination_range=INCLINATION_RANGE,
    )

    # 2. Generate examples
    print("Generating examples...")
    result = generate_examples(
        trajectory_ids=trajectory_ids,
        runs_root=OUTPUT_ROOT / "sources",
        n_t0_per_trajectory=N_T0_PER_TRAJECTORY,
        dt_values=[0.1, 0.5, 1.0, 2.0],
        random_seed=RANDOM_SEED,
    )
    print(f"Generated {len(result.examples)} examples.")

    # 3. Create trajectory-isolated split
    df = pd.DataFrame(result.examples)
    split_result = split_by_trajectory_id(df, train_fraction=0.7, val_fraction=0.15, test_fraction=0.15, seed=RANDOM_SEED)

    # 4. Fit normalization on train only
    train_trajectories = set(split_result.split_metadata["train_trajectories"])
    normalization = fit_normalization(split_result.train)

    # 5. Write dataset
    print(f"Writing dataset to {DATASET_NAME}...")
    split_dict = split_result.split_metadata
    write_dataset(
        dataset_name=DATASET_NAME,
        result=result,
        split=split_dict,
        normalization=normalization,
        output_root=OUTPUT_ROOT,
        random_seed=RANDOM_SEED,
    )
    print("Dataset generation complete.")

if __name__ == "__main__":
    main()
