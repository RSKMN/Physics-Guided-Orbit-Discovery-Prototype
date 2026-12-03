# Component 4 Batch 4 — Unified Prediction Interface Inventory

**Project:** Physics-Guided Orbit Discovery Prototype  
**Batch:** 4 — Unified Prediction  
**Step:** 0 — Architecture and Readiness Audit  
**Date:** 2026-12-03  
**Status:** Inspection-only — complete

---

## 1. Purpose

This inventory catalogs every prediction-related interface in Component 4 (MLP Deep Ensemble from Batch 2 and six-output GP from Batch 3). It establishes what a unified prediction interface must standardize, what must remain model-specific, and what must NOT be changed (Batch 3 acquisition function, GP model, calibration, C1–C3).

No interfaces were modified. This is a read-only inventory.

---

## 2. Shared Prediction Contract (Common to MLP and GP)

Both models already conform to this contract. A unified interface standardizes on exactly this.

| Property | Value | Source |
|---|---|---|
| Input feature count | 7 | `FEATURE_COLUMNS` in `data_generation.py` |
| Input feature names | `state_rx_au`, `state_ry_au`, `state_rz_au`, `state_vx_au_per_year`, `state_vy_au_per_year`, `state_vz_au_per_year`, `dt_years` | `data_generation.py` |
| Input shape | (N, 7); single row (7,) accepted | `deep_ensemble.py`, `gp_training.py` |
| Input units | AU (position), AU/year (velocity), year (dt) | `data_generation.py` metadata |
| Input coordinate frame | heliocentric ecliptic inertial | `data_generation.py` |
| Output target count | 6 | `TARGET_COLUMNS` / `uncertainty_calibration.OUTPUT_ORDER` |
| Output target names | `target_x_au`, `target_y_au`, `target_z_au`, `target_vx_au_per_year`, `target_vy_au_per_year`, `target_vz_au_per_year` | `data_generation.py`, `uncertainty_calibration.py` |
| Output shape | (N, 6) | `deep_ensemble.py`, `six_output_gp.py` |
| Output units | AU (position), AU/year (velocity) | `data_generation.py`, `uncertainty_calibration.py` |
| Output ordering | [x, y, z, vx, vy, vz] | `TARGET_COLUMNS`, `OUTPUT_ORDER` |
| Normalization scheme | Standardization, train-fit statistics | `preprocessing.py` |
| Normalization file | `normalization.json` with `features` + `targets` | `preprocessing.py` |
| Inverse transform | `y_phys = y_norm * std + mean` | `preprocessing.py` |
| Variance physical-space scaling | `var_phys = var_norm * target_std^2` | `gp_training.py` `predict_gp` |

---

## 3. MLP-Specific Interface (Batch 2)

### 3.1 Model construction

**`src/orbit_discovery/component4/models.py`**

| Symbol | Type | Signature / description |
|---|---|---|
| `MLPConfig` | dataclass | `input_dim=7`, `output_dim=6`, `hidden_dims=(128,128,64)`, `activation="relu"`, `seed=42` |
| `DEFAULT_MLP_CONFIG` | constant | `MLPConfig()` instance |
| `build_model(config)` | function | Returns `torch.nn.Module` (Sequential MLP), deterministic init via `torch.manual_seed(config.seed)` |
| `MLP(config, device)` | class | Wrapper: `.module`, `.forward(x)`, `.to(device)`, `.eval()`, `.train()`, `.state_dict()`, `.load_state_dict()`, `.count_parameters()`, `.to_dict()` |

### 3.2 Training

**`src/orbit_discovery/component4/training.py`**

| Symbol | Type | Signature / description |
|---|---|---|
| `TrainingConfig` | dataclass | `learning_rate=1e-3`, `batch_size=64`, `max_epochs=200`, `weight_decay=1e-4`, `optimizer="adam"`, `loss="mse"`, `early_stopping_patience=20`, `seed=42` |
| `train_model(model, train_df, val_df, config, feature_columns, target_columns, normalization, device, checkpoint_path)` | function | Returns `TrainingResult`; Adam + MSELoss; early stopping; best checkpoint saved |
| `TrainingResult` | dataclass | `member_id`, `seed`, `best_epoch`, `best_val_loss`, `history`, `training_duration_seconds`, `device`, `checkpoint_path`, `config` |

### 3.3 Ensemble prediction

**`src/orbit_discovery/component4/deep_ensemble.py`**

| Symbol | Type | Signature / description |
|---|---|---|
| `DeepEnsemble(ensemble_size=5, config, device)` | class | Manages MLP members; `.fit()`, `.predict()`, `.load()`, `.save_metadata()` |
| `DeepEnsemble.fit(dataset_dir, training_config, master_seed, checkpoint_root)` | method | Trains `ensemble_size` members (seeds `master_seed + i`); saves `member_{i}.pt` + `ensemble_metadata.json` |
| `DeepEnsemble.predict(inputs)` | method | `inputs (N, 7)` → `EnsemblePrediction`; normalizes features, runs all members, inverse-normalizes targets |
| `EnsemblePrediction` | dataclass | `individual_predictions (M, N, 6)`, `ensemble_mean (N, 6)` — physical units |
| `DeepEnsemble.load(checkpoint_dir, device)` | classmethod | Rebuilds from `ensemble_metadata.json` + `member_{i}.pt`; loads normalization from recorded dataset dir |

### 3.4 Uncertainty

**`src/orbit_discovery/component4/uncertainty.py`**

| Symbol | Type | Signature / description |
|---|---|---|
| `ensemble_mean(individual_predictions)` | function | `(M, N, 6)` → `(N, 6)` |
| `ensemble_variance(individual_predictions)` | function | Population variance (1/M), `(N, 6)` |
| `ensemble_std(individual_predictions)` | function | `sqrt(variance)`, `(N, 6)` |
| `uncertainty_report(individual_predictions)` | function | Returns `UncertaintyReport(mean, variance, std, per_dimension, overall_std)` |
| `disagreement_vs_error(individual_predictions, targets)` | function | Returns dict with `calibrated: False` always |
| `OUTPUT_COLUMNS` | constant | `["x_au", "y_au", "z_au", "vx_au_per_year", "vy_au_per_year", "vz_au_per_year"]` |

### 3.5 Checkpoint layout

```
data/c4/models/deep_ensemble/run_{master_seed}/
  member_0.pt      # torch state dict
  member_1.pt
  member_2.pt
  member_3.pt
  member_4.pt
  ensemble_metadata.json  # ensemble_size, config, master_seed, member_seeds, dataset_dir, device
```

Present: `run_42/` (original, preserved) and `run_expanded_42/` (expanded, preserved).

### 3.6 Uncertainty semantics

- Type: ensemble disagreement across members
- Calibrated: **No** (`calibrated: False`)
- Kind tag: `ensemble_disagreement` (uncalibrated proxy)

---

## 4. GP-Specific Interface (Batch 3)

### 4.1 Model architecture

**`src/orbit_discovery/component4/gp_models.py`**

| Symbol | Type | Signature / description |
|---|---|---|
| `GPConfig` | dataclass | `input_dim=7`, `inducing_point_count=128`, `kernel_type="matern52"`, `ard=True`, `learning_rate=1e-3`, `batch_size=1024`, `max_epochs=200`, `early_stopping_patience=20`, `seed=42`, `noise_init=1e-4` |
| `SingleOutputGP(inducing_points, config)` | class | `ApproximateGP` SVGP; ConstantMean + ARD Matérn 5/2 kernel |
| `select_inducing_points(train_inputs, num_inducing, seed, method)` | function | Returns inducing points tensor `(num_inducing, input_dim)` |

### 4.2 Training

**`src/orbit_discovery/component4/gp_training.py`**

| Symbol | Type | Signature / description |
|---|---|---|
| `GPTrainingConfig` | dataclass | `learning_rate=1e-3`, `batch_size=1024`, `max_epochs=200`, `early_stopping_patience=20`, `seed=42`, `jitter=1e-6`, `grad_clip=None`, `noise_init=1e-4` |
| `train_gp(model, train_df, val_df, target_column, config, normalization, feature_columns, target_columns, device, checkpoint_path)` | function | Variational ELBO, Adam; best model+likelihood checkpoint saved |
| `predict_gp(model, likelihood, inputs, normalization, feature_columns, device, target_column)` | function | Returns dict: `mean`, `variance`, `std`, `mean_normalized`, `variance_normalized`, `std_normalized` (each `(N,)`); physical units when `target_column` given |
| `GPTrainingResult` | dataclass | Training outcome metadata |

### 4.3 Six-output wrapper

**`src/orbit_discovery/component4/six_output_gp.py`**

| Symbol | Type | Signature / description |
|---|---|---|
| `SixOutputGP(inducing_points, config)` | class | Six independent `SingleOutputGP` + six `GaussianLikelihood` |
| `SixOutputGP.predict(inputs, normalization, device)` | method | `(N, 7)` → dict with `mean`, `variance`, `std`, `mean_normalized`, `variance_normalized`, `std_normalized` (each `(N, 6)`, physical units) |
| `SixOutputGP.save(output_dir)` | method | Per target: `model.pth` (model + likelihood state dicts) + `config.json` |
| `SixOutputGP.load(model_dir, inducing_points)` | method | Loads state dicts into existing models |
| `ACQUISITION_METHOD` | constant | `"dimensionless_maxstd"` (in `acquisition.py`) |
| `DT_MIN_ABSOLUTE` / `DT_MAX_ABSOLUTE` | constants | `0.0` / `2.0` (in `acquisition.py`) |

### 4.4 Training runner

**`src/orbit_discovery/component4/six_output_training_runner.py`**

| Symbol | Type | Description |
|---|---|---|
| `run_training()` | function | Trains 18 GPs (6 outputs × seeds 42/101/202), 256 inducing points, saves to `data/c4/models/gp_six_output/seed_{seed}/target_{col}/` |

### 4.5 Uncertainty calibration

**`src/orbit_discovery/component4/uncertainty_calibration.py`**

| Symbol | Type | Signature / description |
|---|---|---|
| `OUTPUT_ORDER` | constant | `["target_x_au", "target_y_au", "target_z_au", "target_vx_au_per_year", "target_vy_au_per_year", "target_vz_au_per_year"]` |
| `OUTPUT_UNITS` | constant | Per-output unit mapping (AU / AU/year) |
| `VarianceScalingParams` | dataclass | `output`, `unit`, `calibration_factor`, `fitted_on`, `n_examples`, `method="variance_scaling"` |
| `ConformalParams` | dataclass | `output`, `unit`, `level`, `quantile_multiplier`, `fitted_on`, `n_examples`, `method="conformal"` |
| `CalibrationParams` | dataclass (frozen) | `seed`, `fitting_trajectory_ids`, `evaluation_trajectory_ids`, `dataset_name`, `dataset_split`, `variance_scaling`, `conformal`, `output_units`, `creation_metadata` |
| `apply_variance_scaling(variances, factors, output_names)` | function | `var_cal = factor × var_original` per output; input not mutated |
| `fit_variance_scaling(means, variances, targets, output_names, fitted_on)` | function | MLE factor per output: `mean((target-mean)^2/var)` |
| `load_calibration(input_path)` | function | Loads `CalibrationParams` from JSON |
| `save_calibration(params, output_path)` | function | Serializes `CalibrationParams` to JSON |
| `validate_calibration_compatibility(params, output_names, expected_seed)` | function | Validates factors present + seed match |

### 4.6 Acquisition (Batch 3 Step 3 — MUST NOT CHANGE)

**`src/orbit_discovery/component4/acquisition.py`**

| Symbol | Type | Signature / description |
|---|---|---|
| `evaluate_acquisition(orbit_state, candidate_epochs, gp_model, normalization, calibration, weights, model_seed, device)` | function | Dimensionless MaxStd scoring; calls `gp_model.predict()` + `apply_variance_scaling()` directly |
| `AcquisitionResult` | dataclass (frozen) | `candidate_dt_years`, `observation_epochs_years`, `calibrated_std`, `acquisition_scores`, `ranked_indices`, `selected_index`, `selected_dt_years`, `selected_epoch_years`, `output_weights`, `model_seed`, `acquisition_method="dimensionless_maxstd"` |
| `AcquisitionError` | exception | `ValueError` subclass |
| `load_acquisition_pipeline(model_seed, checkpoint_dir, calibration_dir, normalization_path)` | function | Assembles GP + calibration + normalization from artifacts (read-only) |

### 4.7 Checkpoint layout

```
data/c4/models/gp_six_output/
  seed_42/
    metadata.json
    target_x_au/
      model.pth        # model_state_dict + likelihood_state_dict
      config.json
    target_y_au/
      ...
    (4 more targets)
  seed_101/
    (same structure)
  seed_202/
    (same structure)
```

All 18 checkpoints verified present. Calibration artifacts:
```
data/c4/calibration/
  seed_42/calibration.json
  seed_101/calibration.json
  seed_202/calibration.json
```

### 4.8 Uncertainty semantics

- Type: GP predictive variance (likelihood output)
- Calibrated: **Yes** (post-hoc per-output variance scaling)
- Kind tag: `gp_variance_calibrated`
- Conformal quantiles available but NOT used for acquisition scoring

---

## 5. Interface Comparison Summary

| Interface element | MLP | GP | Unified treatment |
|---|---|---|---|
| Input validation | 7 features, physical units | 7 features, physical units | Common validation |
| Output structure | `(N, 6)` mean | `(N, 6)` mean + variance + std | Common result + optional uncertainty |
| Normalization | Train-fit stats, `normalization.json` | Train-fit stats, `normalization.json` | Common |
| Uncertainty | Ensemble disagreement (uncalibrated) | GP variance (calibrated) | Explicit `calibrated` + `uncertainty_kind` flags |
| Checkpoint per model | `member_{i}.pt` state dict | `model.pth` (model + likelihood) | Model-specific adapter |
| Metadata | `ensemble_metadata.json` | `metadata.json` + `config.json` | Model-specific adapter |
| Inducing points needed? | No | Yes (256, seed-specific) | GP adapter documents requirement |
| Loader | `DeepEnsemble.load()` | `SixOutputGP.load()` / `load_acquisition_pipeline()` | Model-specific adapter |
| Runtime | PyTorch | PyTorch + GPyTorch | Model-specific adapter |
| Acquisition compatible? | No (uncertainty uncalibrated) | Yes (direct `SixOutputGP` + `apply_variance_scaling`) | Acquisition unchanged; separate path |

---

## 6. What a Unified Interface Must Standardize

1. **Input contract**: `(N, 7)` physical units, feature order `FEATURE_COLUMNS`.
2. **Output structure**: `UnifiedPredictionResult` with `mean (N, 6)`, optional `std`/`variance (N, 6)`, `model_kind`, `uncertainty_kind`, `calibrated` flag.
3. **Model selection**: explicit `model_kind="mlp"` or `"gp"`.
4. **Error handling**: missing checkpoint, wrong feature count, empty input — consistent exceptions.

## 7. What Must Remain Model-Specific

1. Checkpoint loading (`DeepEnsemble.load` vs `SixOutputGP.load` / `load_acquisition_pipeline`).
2. Inducing point construction (GP only).
3. Uncertainty computation (ensemble disagreement vs GP variance + calibration).
4. Runtime dependencies (PyTorch vs PyTorch + GPyTorch).

## 8. What Must NOT Be Changed

| Item | Reason |
|---|---|
| `acquisition.py` | Batch 3 Step 3 complete; 48 tests passing; must keep direct `SixOutputGP.predict()` + `apply_variance_scaling()` calls |
| `six_output_gp.py` | GP prediction interface must remain unchanged |
| `uncertainty_calibration.py` | Calibration artifacts and application logic unchanged |
| `adaptive_candidate_generator.py` | Batch 3 Step 2 unchanged |
| `arbitrary_epoch_adapter.py` | Batch 3 Step 1 unchanged |
| C1 / C2 / C3 source | Prohibited by preservation requirements |
| Any checkpoints, calibration artifacts, datasets, normalization files | Read-only |

---

## 9. Proposed Unified Interface (for Batch 4 implementation)

```python
class ModelKind(Enum):
    MLP = "mlp"
    GP = "gp"

class UncertaintyKind(Enum):
    NONE = "none"
    ENSEMBLE_DISAGREEMENT = "ensemble_disagreement"
    GP_VARIANCE_CALIBRATED = "gp_variance_calibrated"

@dataclass(frozen=True)
class UnifiedPredictionResult:
    model_kind: ModelKind
    inputs: np.ndarray              # (N, 7) physical units
    mean: np.ndarray                # (N, 6) physical units
    std: np.ndarray | None          # (N, 6) physical units, or None
    variance: np.ndarray | None     # (N, 6) physical units^2, or None
    uncertainty_kind: UncertaintyKind
    calibrated: bool
    ensemble_size: int | None
    calibration_seed: int | None
    metadata: dict

def predict_unified(inputs, model_kind, *, mlp_checkpoint_dir=..., gp_checkpoint_dir=..., gp_calibration_dir=..., gp_normalization_path=..., gp_model_seed=..., device="cpu") -> UnifiedPredictionResult:
    ...
```

The acquisition function continues to call `SixOutputGP.predict()` and `apply_variance_scaling()` directly — it does NOT route through `predict_unified`.

---

## 10. Preservation Audit

| Item | Requirement | Status |
|---|---|---|
| C1 source unchanged | No modification | ✅ |
| C2 source unchanged | No modification | ✅ |
| C3 source unchanged | No modification | ✅ |
| C4 Batch 3 modules unchanged | `acquisition.py`, `six_output_gp.py`, `uncertainty_calibration.py`, `adaptive_candidate_generator.py`, `arbitrary_epoch_adapter.py` | ✅ (read-only) |
| C4 Batch 2 modules unchanged | `models.py`, `training.py`, `deep_ensemble.py`, `uncertainty.py` | ✅ (read-only) |
| Checkpoints unchanged | MLP + GP all present, unmodified | ✅ |
| Calibration artifacts unchanged | 3 files present, unmodified | ✅ |
| Datasets unchanged | Both dataset dirs unmodified | ✅ |
| Normalization unchanged | All `normalization.json` unmodified | ✅ |
| No retraining | No training invoked | ✅ |
| No commits/pushes | No Git operations | ✅ |

---

**End of interface inventory.**
