# Component 4 — Data Contracts

This document defines the data contracts, schemas, serialization formats and splitting conventions for Component 4 (ML-based active learning). It complements `docs/component-4-architecture.md`.

## 1. Prediction Target Decision

**Primary target: Option A — Future Cartesian States.**

The ML surrogate predicts the six-dimensional heliocentric Cartesian state at a future time offset:

- Input features: initial Cartesian state `[rx, ry, rz, vx, vy, vz]` at reference epoch `t0`, plus future time offset `dt` (years).
- Output target: future Cartesian state `[x, y, z, vx, vy, vz]` at epoch `t0 + dt`.

### Why Option A over Option B (observable RA/Dec)

| Concern | Option A (Cartesian state) | Option B (RA/Dec observables) |
|---|---|---|
| Physical consistency | Preserves physical meaning of ensemble variance | Mixes physical uncertainty with observer-geometry variation |
| Existing component compatibility | C3 already maps state → RA/Dec via `predict_apparent_coordinates` | Requires replicating observer geometry + frame conversion independently |
| Numerical stability | Linear, non-periodic state space | Angular periodicity / RA wrap at 0/360, Dec clipping at ±90 |
| Angular periodicity | None — no wrap issues | RA wrap and Dec pole singularities complicate training and ensemble spread |
| Dataset generation complexity | C1 generates states directly; C3 forward model derives observations | Must inject observer geometry, obliquity, light-time decisions into training targets |
| Active-learning usefulness | Disagreement in physical state space; observations derived consistently through C3 | Disagreement confounded by observer motion and frame conventions |

The RA/Dec observations needed for active-learning scoring are derived **after** the Cartesian prediction, using C3's existing `predict_apparent_coordinates(state, epochs, observer_config, obliquity_deg)` forward model, which reuses C2's observer geometry and frame conversion exactly. This guarantees that C4's predictions are physically consistent with C2/C3 conventions without reimplementing observer physics.

Option B is explicitly deferred and not introduced into the first experiment.

## 2. Dataset Schema

### 2.1 Core example (one row)

Each training example is one pair: an initial state at reference epoch `t0`, a future time offset `dt`, and the propagated future state.

| Field | Type | Shape | Unit | Description |
|---|---|---|---|---|
| `example_id` | int | scalar | — | Unique example identifier |
| `t0_years` | float | scalar | year | Reference epoch (elapsed simulation time) |
| `dt_years` | float | scalar | year | Future time offset from `t0` |
| `state_rx_au` | float | scalar | AU | Initial x position at `t0` |
| `state_ry_au` | float | scalar | AU | Initial y position at `t0` |
| `state_rz_au` | float | scalar | AU | Initial z position at `t0` |
| `state_vx_au_per_year` | float | scalar | AU/year | Initial x velocity at `t0` |
| `state_vy_au_per_year` | float | scalar | AU/year | Initial y velocity at `t0` |
| `state_vz_au_per_year` | float | scalar | AU/year | Initial z velocity at `t0` |
| `target_x_au` | float | scalar | AU | Future x position at `t0 + dt` |
| `target_y_au` | float | scalar | AU | Future y position at `t0 + dt` |
| `target_z_au` | float | scalar | AU | Future z position at `t0 + dt` |
| `target_vx_au_per_year` | float | scalar | AU/year | Future x velocity at `t0 + dt` |
| `target_vy_au_per_year` | float | scalar | AU/year | Future y velocity at `t0 + dt` |
| `target_vz_au_per_year` | float | scalar | AU/year | Future z velocity at `t0 + dt` |

### 2.2 Feature / target dimensions

- **Input feature dimension:** 7 (`rx, ry, rz, vx, vy, vz, dt`)
- **Output target dimension:** 6 (`x, y, z, vx, vy, vz`)

### 2.3 Metadata schema (per dataset file)

| Field | Type | Description |
|---|---|---|
| `dataset_name` | str | Human-readable dataset identifier |
| `schema_version` | str | Version of this data contract (e.g. `"c4-v1.0"`) |
| `created_utc` | str | ISO-8601 creation timestamp |
| `producer` | str | Component/module that generated the dataset |
| `producer_version` | str | Version of the producer |
| `number_of_examples` | int | Row count |
| `feature_columns` | list[str] | Ordered input feature column names |
| `target_columns` | list[str] | Ordered output target column names |
| `time_unit` | str | `"year"` |
| `position_unit` | str | `"AU"` |
| `velocity_unit` | str | `"AU/year"` |
| `coordinate_frame` | str | `"heliocentric_ecliptic_inertial"` |
| `reference_epoch` | str | `"t0 = elapsed simulation time from run start"` |
| `bodies` | list[str] | Gravitational bodies used for propagation |
| `integrator` | str | `"IAS15"` |
| `integrator_epsilon` | float | IAS15 tolerance |
| `random_seed` | int | Master RNG seed for reproducibility |
| `normalization` | dict | Normalization statistics (see Section 4) |
| `split` | dict | Train/validation/test sizes and split seed |
| `invalid_samples` | int | Count of examples rejected during generation |
| `source_runs` | list[str] | C1 run directories used as state sources |
| `truth_separated` | bool | `true` — no ground truth in training data |

## 3. Storage Format

### 3.1 Primary format: CSV

- One CSV file per split: `train.csv`, `val.csv`, `test.csv`.
- Header row with the column names from Section 2.1.
- No `true_*` columns (truth separation boundary — C4 never receives ground truth).
- Values written with sufficient precision (repr float formatting) to avoid round-trip loss.

### 3.2 Alternative format: NumPy `.npz`

- Arrays: `X` (n_examples, 7), `y` (n_examples, 6), `example_ids`, `t0`, `dt`.
- Companion JSON metadata file with the Section 2.3 fields.

### 3.3 Directory layout

```
data/c4/
  datasets/
    <dataset_name>/
      train.csv
      val.csv
      test.csv
      metadata.json
      normalization.json
```

Dataset names should be descriptive and versioned, e.g. `c4_dev_3000_seed42`.

## 4. Normalization Requirements

Normalization is **mandatory** because inputs and outputs span very different scales:

- Positions: AU (order 1–10).
- Velocities: AU/year (order ~2π for circular orbits, i.e. ~6.28).
- Time offset `dt`: years (order 0–10).

### 4.1 Normalization scheme

Standardize each feature/target column independently using statistics computed **only on the training split**:

```
x_norm = (x - mean_train) / std_train
```

Store `mean` and `std` per column in `normalization.json`, keyed by column name. Apply the same training statistics to val/test and to inference-time inputs.

### 4.2 Per-column rationale

| Column group | Scale | Reason for normalization |
|---|---|---|
| Position (AU) | O(1–10) | Brings positions to unit variance |
| Velocity (AU/yr) | O(2π) | Larger magnitude; without scaling, velocity dominates loss |
| Time offset `dt` (yr) | O(0–10) | Different physical unit from state; scale to unit variance |

### 4.3 Inverse transform

Predictions are inverse-transformed back to physical units before comparison with C3's forward model or before computing ensemble disagreement.

## 5. Invalid Sample Handling

During dataset generation, an example is **rejected** (not imputed) when any of the following holds:

| Check | Rejection reason |
|---|---|
| Propagated future state contains NaN/Inf | `non_finite_target` |
| Propagation failed (REBOUND integration error) | `propagation_failure` |
| Initial state contains NaN/Inf | `non_finite_input` |
| `dt < 0` or `dt` outside the future window | `out_of_window` |
| Duplicate `(t0, dt, initial_state)` within tolerance | `duplicate_example` |

Rejected examples are recorded in a per-dataset rejection log (example_id, reason, input hash) but are **not** included in train/val/test. The `invalid_samples` count in metadata records how many were dropped.

## 6. Train / Validation / Test Splitting

| Split | Fraction (initial dev set) | Purpose |
|---|---|---|
| Train | 70% | Model fitting |
| Validation | 15% | Early stopping, hyperparameter selection, α/β tuning |
| Test | 15% | Final held-out evaluation |

- Split is **stratified by source run** where practical so no run appears in more than one split (prevents leakage across simulations).
- Split seed recorded in metadata; split is deterministic given the seed.
- No shuffling that mixes temporal order across runs is required because examples are independent draws; the primary guard is run-level separation.

## 7. Reproducibility Strategy

1. **Master RNG seed** recorded in metadata; used for initial-state sampling, dt sampling, train/val/test split, and ensemble member initialization.
2. **C1 run snapshots:** dataset metadata records the source `data/runs/<run>/` directories (config + trajectory + metadata) used to draw initial states.
3. **Code revision:** git commit hash recorded (or build identifier when no git is available).
4. **Deterministic propagation:** C3's `propagate_trial_state` uses REBOUND IAS15 with fixed epsilon and sorted epoch integration; same inputs yield identical outputs.
5. **Normalization statistics** computed on train split and stored; inference reuses them exactly.
6. **No randomness in scoring:** acquisition scoring `A(t) = αD(t) + βU(t)` is deterministic given the ensemble and candidate set.

## 8. Integration with Existing Components

| Consumer | Contract consumed | Source |
|---|---|---|
| C4 dataset generator | C1 `trajectory.csv` + `metadata.json` (state at reference epochs) | `data/runs/<run>/` |
| C4 ML inference | C3 `OrbitState`, `propagate_trial_state`, `predict_apparent_coordinates` | `src/orbit_discovery/component3/` |
| C4 scoring | C3 retained `OrbitCandidate` ensemble (states + epochs) | `src/orbit_discovery/component3/candidates.py` |
| C4 future observation request | C2 observation generator `generate_observations` | `src/orbit_discovery/component2_observations/generator.py` |

C4 never reads `ground_truth.json` or any `true_*` column. Truth access is reserved for C5 (evaluation) through an explicit path.

## 9. Development vs Eventual Scale

| Phase | Example count | Purpose |
|---|---|---|
| Initial development dataset | 2,000–5,000 | Architecture validation, ensemble tuning, scoring prototyping |
| Eventual target | 20,000–50,000 | Full active-learning experiments, subject to computational feasibility |

The initial dev dataset is intentionally modest to keep iteration fast. Scaling to 20k–50k requires profiling the C3 forward-model cost per example (REBOUND integration dominates) before committing.

## 10. Unresolved Questions

- **Future window extent:** C1-R5 (future observation window beyond the last fitted observation) is not yet implemented in C1. The dataset generator needs a defined `dt` range; this is blocked until C1 defines a future window.
- **Observer geometry per example:** Since Option A predicts Cartesian states and derives RA/Dec through C3's model, observer geometry comes from C2/C3 metadata at inference time, not stored per training example. Confirm this is sufficient for all intended scoring modes.
- **dt sampling distribution:** Uniform vs log-spaced vs clustered near decision-relevant epochs; to be decided in Batch 1 experimentation.
- **Multi-body vs two-body propagation for dataset generation:** C3's N-body path is exact but expensive; a two-body fast path may be needed for generating 50k examples efficiently.
