# Component 4 — Batch 2: MLP Deep Ensemble

This document describes the Batch 2 ML prediction engine for Component 4: a
five-member MLP Deep Ensemble that predicts future six-dimensional Cartesian
orbital states, plus ensemble-disagreement uncertainty quantification.

## 1. Overview

| Item | Value |
|---|---|
| Task | Predict future state `[x, y, z, vx, vy, vz]` from `[rx, ry, rz, vx, vy, vz, dt]` |
| Model | MLP Deep Ensemble (PyTorch) |
| Ensemble size | 5 independently initialized members |
| Architecture | 7 → 128 → 128 → 64 → 6, ReLU activations |
| Optimizer | Adam, lr=1e-3, weight_decay=1e-4 |
| Loss | MSELoss |
| Early stopping | Validation loss, patience=20, max 200 epochs |
| Normalization | Standardization (mean/std), fit on train split only |
| Device | CUDA if available, else CPU |
| Ground truth | Never used as model input (truth separation boundary) |

## 2. Modules

All modules live under `src/orbit_discovery/component4/`. Batch 2 modules import
PyTorch lazily so that Batch 1 (dataset infrastructure) remains usable without
an ML dependency.

| Module | Purpose |
|---|---|
| `models.py` | `MLPConfig`, `build_model`, `MLP` wrapper (deterministic init, parameter count, device placement) |
| `training.py` | `TrainingConfig`, `train_model`, `TrainingResult` (Adam + MSELoss, early stopping, best-checkpoint save) |
| `deep_ensemble.py` | `DeepEnsemble` (fit/predict/save/load), `EnsemblePrediction`, `EnsembleTrainingResult` |
| `uncertainty.py` | `ensemble_mean`, `ensemble_variance`, `ensemble_std`, `uncertainty_report`, `disagreement_vs_error` |

## 3. Model Architecture

The MLP is a fully connected feed-forward network:

```
input  (7):  [rx, ry, rz, vx, vy, vz, dt]   (physical units, standardized)
hidden 1: 128 units, ReLU
hidden 2: 128 units, ReLU
hidden 3:  64 units, ReLU
output (6):  [x, y, z, vx, vy, vz]         (standardized, inverse-normalized to physical units at inference)
```

Weights are initialized deterministically from `config.seed` via
`torch.manual_seed(config.seed)` at construction time, so each ensemble member
can be reproduced exactly given its seed.

Parameter count (default 128/128/64): ~23,000 trainable parameters.

## 4. Training Methodology

Each ensemble member is trained independently on the same dataset with the same
train/validation/test splits and the same normalization statistics, but from a
distinct random seed. Member `i` uses seed `master_seed + i`.

### Hyperparameters (default `TrainingConfig`)

| Hyperparameter | Value |
|---|---|
| Learning rate | 1e-3 |
| Batch size | 64 |
| Max epochs | 200 |
| Weight decay | 1e-4 |
| Optimizer | Adam |
| Loss | MSE |
| Early stopping patience | 20 |
| Seed | 42 |

### Procedure

1. Features and targets are standardized using normalization statistics fitted
   on the training split only (`fit_normalization` from Batch 1).
2. Training uses Adam + MSELoss on standardized targets.
3. Validation loss is recorded every epoch; the best state dict (lowest val
   loss) is saved as a checkpoint.
4. Training stops early if validation loss does not improve for `patience`
   consecutive epochs.
5. The test split is **never** used during training — it is held out for final
   evaluation only.
6. Best state dict is restored into the model before returning.

## 5. Ensemble Training

`DeepEnsemble.fit(dataset_dir, training_config, master_seed, checkpoint_root)`

- Loads the dataset from `dataset_dir` (Batch 1 output layout: `train.csv`,
  `val.csv`, `test.csv`, `normalization.json`, `metadata.json`).
- Trains `ensemble_size` members (default 5), each from seed `master_seed + i`.
- Saves each member's best state dict to
  `<checkpoint_root>/member_<i>.pt`.
- Writes `ensemble_metadata.json` recording ensemble size, config, training
  config, master seed, member seeds, dataset dir, normalization file,
  checkpoint dir, and device.

Default checkpoint root:
`<repo>/data/c4/models/deep_ensemble/run_<master_seed>`

## 6. Prediction Interface

`DeepEnsemble.predict(inputs) -> EnsemblePrediction`

- `inputs`: array of shape `(N, 7)` with rows `[rx, ry, rz, vx, vy, vz, dt]`
  in physical units (AU, AU/year, years). A single row `(7,)` is accepted.
- Returns `EnsemblePrediction` with:
  - `individual_predictions`: shape `(M, N, 6)`, physical units.
  - `ensemble_mean`: shape `(N, 6)`, physical units.

Features are normalized using the recorded training statistics; predictions are
run through every member in eval mode under `torch.no_grad()`; outputs are
inverse-normalized back to physical units.

## 7. Checkpointing

Each run directory contains:

```
data/c4/models/deep_ensemble/run_<master_seed>/
  member_0.pt      # best state dict for member 0
  member_1.pt
  member_2.pt
  member_3.pt
  member_4.pt
  ensemble_metadata.json   # ensemble config + training config + seeds
```

Checkpoints store only `torch.nn.Module.state_dict()` tensors — no arbitrary
object serialization (safe `torch.load` with `map_location`).

`DeepEnsemble.load(checkpoint_dir, device)` rebuilds an ensemble from a
checkpoint directory by loading `ensemble_metadata.json` and each
`member_<i>.pt` state dict.

## 8. Uncertainty Quantification

Ensemble disagreement is computed in physical units after inverse
normalization:

- **Mean:** `mu(x) = (1/M) * sum_m f_m(x)`
- **Variance:** `var(x) = (1/M) * sum_m (f_m(x) - mu(x))^2` (population, 1/M)
- **Std:** `std(x) = sqrt(var(x))`

`uncertainty_report(individual_predictions)` returns an `UncertaintyReport`
with mean, variance, std arrays plus per-dimension and overall summaries.

**Important:** Ensemble disagreement is an *uncertainty proxy*, not a
calibrated predictive confidence interval. Higher disagreement does not
necessarily imply higher prediction error. Calibration must be evaluated
separately via `disagreement_vs_error()` (correlation between ensemble std and
actual absolute error); it always reports `calibrated: False` in Batch 2.

## 9. Dataset Used

| Field | Value |
|---|---|
| Dataset | `c4_dev_3000_seed42` |
| Examples | 3,030 (1,493 train / 797 val / 740 test) |
| Source trajectories | 4 (`synthetic_asteroid`, `synthetic_asteroid_eccentric`, `synthetic_asteroid_inclined`, `test_sim`) |
| Split | 70/15/15 by trajectory ID, seed 42 |
| Normalization | Standardization, fit on train split only |
| Path | `data/c4/datasets/c4_dev_3000_seed42/` |

The split is trajectory-ID isolated: no trajectory appears in more than one
split, preventing sample leakage.

## 10. Training Results

Trained 5 members on CUDA (NVIDIA GeForce RTX 5070 Ti, CUDA 12.8):

| Member | Seed | Best Epoch | Best Val Loss | Duration |
|---|---|---|---|---|
| 0 | 42 | 38 | 0.772 | 2.1s |
| 1 | 43 | 43 | 0.706 | 2.0s |
| 2 | 44 | 18 | 0.684 | 1.3s |
| 3 | 45 | 99 | 0.723 | 4.2s |
| 4 | 46 | 53 | 0.725 | 2.4s |

Total wall-clock training time: ~12.0s (all members on CUDA).

## 11. Evaluation Results

Held-out test set (740 examples), errors in physical units:

### Ensemble mean test errors

| Dimension | RMSE | MAE | MSE |
|---|---|---|---|
| x (AU) | 1.153 | 0.958 | 1.330 |
| y (AU) | 0.615 | 0.471 | 0.378 |
| z (AU) | 0.011 | 0.009 | 0.000 |
| vx (AU/yr) | 1.252 | 0.832 | 1.567 |
| vy (AU/yr) | 1.302 | 1.016 | 1.696 |
| vz (AU/yr) | 0.024 | 0.020 | 0.001 |
| **Overall** | **0.910** | **0.551** | **0.829** |

- Position (x,y,z) RMSE: 0.754 AU
- Velocity (vx,vy,vz) RMSE: 1.043 AU/yr

### Individual member test RMSE

| Member | Overall RMSE | Position RMSE | Velocity RMSE |
|---|---|---|---|
| 0 | 0.952 | 0.780 | 1.097 |
| 1 | 0.909 | 0.755 | 1.040 |
| 2 | 0.923 | 0.774 | 1.051 |
| 3 | 0.862 | 0.708 | 0.993 |
| 4 | 0.952 | 0.777 | 1.099 |

### Uncertainty vs error diagnostic

| Dimension | Std vs abs-error correlation | Mean std | Mean abs error |
|---|---|---|---|
| x | 0.402 | 0.097 | 0.958 |
| y | -0.033 | 0.093 | 0.471 |
| z | 0.263 | 0.016 | 0.009 |
| vx | 0.168 | 0.195 | 0.832 |
| vy | 0.292 | 0.169 | 1.016 |
| vz | 0.218 | 0.022 | 0.020 |

- Overall std vs abs error correlation: 0.488
- Calibrated: False (disagreement is an uncalibrated proxy)

Full results saved to
`data/c4/models/deep_ensemble/run_42/evaluation_results.json`.

## 12. Tests

| Test module | Coverage |
|---|---|
| `tests/test_component4_models.py` | I/O dims, forward propagation, config validation, deterministic init, state dict roundtrip |
| `tests/test_component4_training.py` | Training execution, history recording, early stopping, best checkpoint, reproducibility, error handling |
| `tests/test_component4_deep_ensemble.py` | Five members, distinct seeds, prediction shapes, single-row input, metadata roundtrip |
| `tests/test_component4_uncertainty.py` | Mean/population-variance/std, known-array cases, non-finite handling, disagreement-vs-error |
| `tests/test_component4_serialization.py` | Checkpoint save/load, weight fidelity, missing metadata error |
| `tests/test_component4_hardware.py` | CPU forward/ensemble predict; CUDA forward (skipped if no GPU) |

All 69 Component 4 tests pass. Full project regression suite: 526 passed, 1
deselected (integration marker).

## 13. Limitations

- **Uncalibrated uncertainty:** Ensemble disagreement is a proxy only; it is
  not a calibrated confidence interval. Calibration (e.g. temperature scaling,
  conformal prediction) is deferred to a later batch.
- **Small dev dataset:** 3,030 examples is sufficient for architecture
  validation but modest for production active learning. Scaling to 20k–50k
  examples is planned for a future batch.
- **Single task/domain:** Trained on heliocentric ecliptic inertial Cartesian
  states with IAS15 propagation; generalization to other frames or integrators
  is untested.
- **No active learning yet:** Batch 2 provides the prediction engine only;
  acquisition scoring and observation selection belong to Batch 3+.
- **Deterministic but not guaranteed convergent:** Early stopping may halt
  before the global optimum; member variance reflects initialization diversity,
  not guaranteed coverage of the posterior.

## 14. Files Changed / Created

### New source modules
- `src/orbit_discovery/component4/models.py`
- `src/orbit_discovery/component4/training.py`
- `src/orbit_discovery/component4/deep_ensemble.py`
- `src/orbit_discovery/component4/uncertainty.py`

### Modified source
- `src/orbit_discovery/component4/__init__.py` — added Batch 2 modules to `__all__`

### New tests
- `tests/test_component4_models.py`
- `tests/test_component4_training.py`
- `tests/test_component4_deep_ensemble.py`
- `tests/test_component4_uncertainty.py`
- `tests/test_component4_serialization.py`
- `tests/test_component4_hardware.py`

### New dataset
- `data/c4/datasets/c4_dev_3000_seed42/` (Batch 1 output, validated valid)

### New checkpoints + evaluation
- `data/c4/models/deep_ensemble/run_42/` (member checkpoints, metadata, evaluation results)

### New documentation
- `docs/component-4-deep-ensemble.md` (this document)

## 15. No C1/C2/C3 Modifications

Components 1, 2, and 3 were not modified. Batch 2 reuses C1 trajectories,
C3 forward-model conventions (via data contracts), and Batch 1 dataset APIs
without altering any existing component source. No commits or pushes were
made.
