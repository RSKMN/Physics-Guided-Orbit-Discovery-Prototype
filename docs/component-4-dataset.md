# Component 4 — Dataset Infrastructure

This document describes the dataset generation, preprocessing, and validation infrastructure implemented in Batch 1 of Component 4.

## 1. Overview

The goal of the dataset infrastructure is to produce high-quality training examples for a machine learning surrogate that predicts future orbital states. The infrastructure is designed to be:
- **Physically Grounded:** Reuses Component 1's REBOUND-based simulator.
- **Reproducible:** Uses fixed random seeds and records all metadata.
- **Isolated:** Strictly separates ground truth from the ML training path.
- **Dependency-Light:** Does not require PyTorch or other ML frameworks for data handling.

## 2. Dataset Generation Pipeline (`data_generation.py`)

Datasets are generated from Component 1 trajectories.

1.  **Varied Source Generation:** Generates N new simulations with varying semi-major axis, eccentricity, and inclination using the `configurable_simulator`.
2.  **Sampling:**
    - Samples initial states ($t_0$) uniformly across the trajectory duration.
    - Samples future time offsets ($\Delta t$) from a discrete set (e.g., [0.1, 0.5, 1.0, 2.0] years).
3.  **Extraction:** Extracts the Cartesian state $(x, y, z, v_x, v_y, v_z)$ at $t_0$ and $t_0 + \Delta t$.
4.  **Rejection:** Filters out invalid samples (non-finite values, out-of-window requests, or duplicates).

## 3. Preprocessing and Normalization (`preprocessing.py`)

Because orbital coordinates and velocities span different magnitudes, normalization is essential for ML convergence.

- **Scheme:** Standardization (Z-score normalization).
- **Fitting:** Statistics (mean and standard deviation) are computed **strictly from the training split**.
- **Storage:** Stats are saved to `normalization.json` for consistent application to validation, testing, and future inference.

## 4. Dataset Management (`dataset.py`)

- **Storage Format:** CSV files for transparency and ease of inspection.
- **Splitting:**
    - 70% Train, 15% Validation, 15% Test.
    - **Trajectory-ID Isolation:** All examples from a single source trajectory are kept within the same split. This prevents the model from "cheating" by interpolating between nearby points in a known trajectory.
- **Directory Layout:**
  ```
  data/c4/datasets/<dataset_name>/
      train.csv
      val.csv
      test.csv
      metadata.json
      normalization.json
      rejections.json
  ```

## 5. Validation (`validation.py`)

Automated checks ensure dataset health:
- **Dimensions:** 7 input features, 6 output targets.
- **Finiteness:** No NaN or Infinite values.
- **Split Integrity:** Verification that no `trajectory_id` appears in more than one split.
- **Reversibility:** Verification that the normalization transform can be perfectly inverted.

## 6. How to Use

Example of generating a small development dataset:

```python
from pathlib import Path
from orbit_discovery.component4.data_generation import generate_varied_source_runs, generate_examples
from orbit_discovery.component4.dataset import split_dataset_by_trajectory
from orbit_discovery.component4.preprocessing import compute_normalization, apply_normalization
from orbit_discovery.component4.data_generation import write_dataset

# 1. Generate source trajectories
repo_root = Path("...")
source_dir = repo_root / "data" / "c4" / "sources"
ids = generate_varied_source_runs(source_dir, n_trajectories=5)

# 2. Generate examples
result = generate_examples(ids, source_dir, n_t0_per_trajectory=100)

# 3. Split
split_info = split_dataset_by_trajectory(result.examples)

# 4. Normalize
norm_stats = compute_normalization(result.examples)
apply_normalization(result.examples, norm_stats)

# 5. Write
write_dataset("c4_dev_v1", result, split_info, norm_stats, repo_root / "data" / "c4" / "datasets", random_seed=42)
```
