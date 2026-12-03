# Component 4 Batch 4 — Step 0: Unified Prediction Architecture and Readiness Audit

**Project:** Physics-Guided Orbit Discovery Prototype  
**Component:** C4 — Physics-Guided Orbit Discovery  
**Batch:** 4 — Unified Prediction  
**Step:** 0 — Architecture and Readiness Audit  
**Date:** 2026-12-03  
**Status:** Inspection-only — complete, awaiting implementation approval  
**Scope:** MLP surrogate (Batch 2) and six-output Gaussian Process (Batch 3) — prediction interface comparison, no implementation

---

## 1. Executive Summary

This audit inspects the existing C4 prediction approaches — the MLP Deep Ensemble (Batch 2) and the six-output calibrated Gaussian Process (Batch 3) — and establishes the design for **C4 Batch 4: Unified Prediction**.

**Key finding:** Both models already share a compatible prediction contract:

| Property | MLP Deep Ensemble | Six-Output GP |
|---|---|---|
| Input features | 7: `[rx, ry, rz, vx, vy, vz, dt]` | 7: `[rx, ry, rz, vx, vy, vz, dt]` |
| Input shape | (N, 7), physical units | (N, 7), physical units |
| Output targets | 6: `[x, y, z, vx, vy, vz]` | 6: `[x, y, z, vx, vy, vz]` |
| Output shape | (N, 6), physical units | (N, 6), physical units |
| Position units | AU | AU |
| Velocity units | AU/year | AU/year |
| Normalization | Standardization (train-fit) | Standardization (train-fit) |
| Prediction mean | ✅ Ensemble mean | ✅ Predictive mean |
| Predictive uncertainty | ⚠️ Ensemble disagreement (uncalibrated proxy) | ✅ Predictive variance (calibratable) |
| Checkpoint format | `member_{i}.pt` state dicts + `ensemble_metadata.json` | `model.pth` per target (model + likelihood state dicts) |
| Runtime | PyTorch, CPU/CUDA | PyTorch + GPyTorch, CPU/CUDA |

**Recommended architecture: Option A — Unified API, independent models.** A single common prediction interface accepts the same input contract and returns a standardized prediction result. MLP and GP remain independently selectable. Uncertainty is explicitly tagged as calibrated (GP with variance scaling) or uncalibrated proxy (MLP ensemble disagreement).

**Critical rule:** Batch 4 must NOT modify the Batch 3 acquisition function, GP model, calibration, or any C1–C3 source. The acquisition function must continue to call `gp_model.predict()` and `apply_variance_scaling()` directly — it must not route through a unified wrapper that could silently change its behavior.

Option C (combined MLP/GP ensemble) is explicitly deferred — it is scientifically premature (MLP disagreement is uncalibrated; GP variance is calibrated via a different mechanism) and adds no demonstrated value for active learning.

---

## 2. Existing MLP Architecture (Batch 2)

### 2.1 Source modules

| File | Purpose |
|---|---|
| `src/orbit_discovery/component4/models.py` | `MLPConfig`, `build_model`, `MLP` wrapper |
| `src/orbit_discovery/component4/training.py` | `TrainingConfig`, `train_model`, `TrainingResult` |
| `src/orbit_discovery/component4/deep_ensemble.py` | `DeepEnsemble`, `EnsemblePrediction`, `EnsembleTrainingResult` |
| `src/orbit_discovery/component4/uncertainty.py` | `ensemble_mean/variance/std`, `uncertainty_report`, `disagreement_vs_error` |

### 2.2 Model architecture

```
input  (7):  [rx, ry, rz, vx, vy, vz, dt]   (physical units, standardized)
hidden 1: 128 units, ReLU
hidden 2: 128 units, ReLU
hidden 3:  64 units, ReLU
output (6):  [x, y, z, vx, vy, vz]         (standardized, inverse-normalized to physical units at inference)
```

- Default `MLPConfig`: `input_dim=7`, `output_dim=6`, `hidden_dims=(128,128,64)`, `activation="relu"`, `seed=42`.
- Weights initialized deterministically via `torch.manual_seed(config.seed)` at construction.
- Parameter count: ~23,000 trainable parameters per member (default architecture).

### 2.3 Prediction interface

`DeepEnsemble.predict(inputs) -> EnsemblePrediction`

- `inputs`: `(N, 7)` in physical units (single row `(7,)` accepted).
- Returns `EnsemblePrediction`:
  - `individual_predictions`: `(M, N, 6)`, physical units.
  - `ensemble_mean`: `(N, 6)`, physical units.
- Features normalized using recorded training statistics; predictions run under `torch.no_grad()` in eval mode; outputs inverse-normalized to physical units.

### 2.4 Checkpoint loading

`DeepEnsemble.load(checkpoint_dir, device)` — loads `ensemble_metadata.json` + each `member_{i}.pt` state dict; rebuilds members from recorded config; loads normalization stats from the recorded dataset dir.

### 2.5 Uncertainty

Ensemble disagreement (population variance/std across members, physical units). Documented as an **uncalibrated proxy**, not a calibrated confidence interval (`calibrated: False` in `disagreement_vs_error`). Correlation between ensemble std and abs error ≈ 0.584 on expanded dataset — not calibrated.

### 2.6 Checkpoints present

- `data/c4/models/deep_ensemble/run_42/` — original (preserved).
- `data/c4/models/deep_ensemble/run_expanded_42/` — expanded (preserved).
- Each: `member_0.pt`…`member_4.pt`, `ensemble_metadata.json`, plus validation/evaluation artifacts.

### 2.7 Datasets

- `data/c4/datasets/c4_dev_3000_seed42/` — 3,030 examples, 4 trajectories.
- `data/c4/datasets/c4_expanded_20000_seed42/` — 20,349 examples, 100 trajectories, 70/15/15 split. Used for GP training too.

### 2.8 Test results (all passing)

```
tests/test_component4_models.py      — I/O dims, forward, config validation, deterministic init
tests/test_component4_training.py    — training execution, early stopping, best checkpoint
tests/test_component4_deep_ensemble.py — five members, distinct seeds, shapes, metadata roundtrip
tests/test_component4_uncertainty.py — mean/population-variance/std, disagreement-vs-error
tests/test_component4_serialization.py — checkpoint save/load, weight fidelity
tests/test_component4_hardware.py    — CPU/CUDA forward
```
38 passed (9.10s).

---

## 3. Existing GP Architecture (Batch 3)

### 3.1 Source modules

| File | Purpose |
|---|---|
| `src/orbit_discovery/component4/gp_models.py` | `GPConfig`, `SingleOutputGP`, `select_inducing_points` |
| `src/orbit_discovery/component4/gp_training.py` | `GPTrainingConfig`, `train_gp`, `predict_gp` |
| `src/orbit_discovery/component4/six_output_gp.py` | `SixOutputGP` wrapper — six independent SingleOutputGP models |
| `src/orbit_discovery/component4/six_output_training_runner.py` | Trains 18 GPs (6 outputs × 3 seeds) |
| `src/orbit_discovery/component4/uncertainty_calibration.py` | `CalibrationParams`, `apply_variance_scaling`, conformal quantiles |
| `src/orbit_discovery/component4/acquisition.py` | Dimensionless MaxStd acquisition (Batch 3 Phase 4.3.3 Step 3) |

### 3.2 Model architecture

Six independent `SingleOutputGP` SVGP models (one per target), each with:
- `ApproximateGP` with `VariationalStrategy`, `CholeskyVariationalDistribution`
- Constant mean function
- ARD Matérn 5/2 kernel (`ard_num_dims=7`)
- `GaussianLikelihood` (separate per target)
- Inducing points: 256 per model (shared across the 6 targets within a seed)
- `GPConfig`: `input_dim=7`, `inducing_point_count=256`, `kernel_type="matern52"`, `ard=True`

### 3.3 Prediction interface

`SixOutputGP.predict(inputs, normalization, device) -> dict`

- `inputs`: `(N, 7)` in physical units.
- Returns dict with `mean`, `variance`, `std`, `mean_normalized`, `variance_normalized`, `std_normalized` — each `(N, 6)` in physical units (or normalized space for `_normalized` keys).
- Output order matches `TARGET_COLUMNS`/`OUTPUT_ORDER`: `[x, y, z, vx, vy, vz]`.
- Variance inverse-transform: `var_phys = var_norm * target_std^2`.

### 3.4 Checkpoint loading

Per target: `seed_{seed}/target_{col}/model.pth` containing `model_state_dict` + `likelihood_state_dict`, plus `config.json` and `metadata.json` per seed.

`load_acquisition_pipeline()` (in `acquisition.py`) assembles GP + calibration + normalization from existing artifacts (read-only).

### 3.5 Uncertainty

Predictive variance from the GP likelihood, calibrated post-hoc via per-output multiplicative variance scaling:
- `var_calibrated = calibration_factor × var_original` (physical space, applied once).
- Conformal quantiles available but NOT used for acquisition scoring.
- Calibration artifacts: `data/c4/calibration/seed_{42,101,202}/calibration.json`.
- 95% empirical coverage improved from ~75–88% to ~92–97%.

### 3.6 Checkpoints present

18 checkpoints: `data/c4/models/gp_six_output/seed_{42,101,202}/target_{x,y,z,vx,vy,vz}/model.pth`. All verified present.

### 3.7 Test results (all passing)

```
tests/test_six_output_gp.py          — architecture, shapes, normalization, persistence
tests/test_component4_gp.py          — SingleOutputGP training, prediction, checkpointing
tests/test_uncertainty_calibration.py — calibration fitting/apply/validation
tests/test_component4_acquisition.py  — MaxStd scoring (Batch 3 Step 3)
```
169 passed (11.53s).

---

## 4. MLP / GP Interface Comparison

| Property | MLP Deep Ensemble | Six-Output GP | Compatible? |
|---|---|---|---|
| Input features | 7: `[rx, ry, rz, vx, vy, vz, dt]` | 7: `[rx, ry, rz, vx, vy, vz, dt]` | ✅ Yes |
| Feature ordering | `FEATURE_COLUMNS` (data_generation.py) | `FEATURE_COLUMNS` (data_generation.py) | ✅ Yes |
| Input shape | (N, 7) physical units | (N, 7) physical units | ✅ Yes |
| Output targets | 6: `[x, y, z, vx, vy, vz]` | 6: `[x, y, z, vx, vy, vz]` | ✅ Yes |
| Output ordering | `TARGET_COLUMNS` / `OUTPUT_ORDER` | `TARGET_COLUMNS` / `OUTPUT_ORDER` | ✅ Yes |
| Output shape | (N, 6) physical units | (N, 6) physical units | ✅ Yes |
| Position units | AU | AU | ✅ Yes |
| Velocity units | AU/year | AU/year | ✅ Yes |
| Time unit | years | years | ✅ Yes |
| Coordinate frame | heliocentric ecliptic inertial | heliocentric ecliptic inertial | ✅ Yes |
| Normalization scheme | Standardization (train-fit) | Standardization (train-fit) | ✅ Yes |
| Normalization file | `normalization.json` (features + targets) | `normalization.json` (features + targets) | ✅ Yes |
| Prediction mean | ensemble_mean | predictive mean | ✅ Yes |
| Predictive uncertainty | ensemble disagreement (uncalibrated proxy) | predictive variance (calibratable) | ⚠️ Different semantics |
| Uncertainty calibrated? | No (`calibrated: False`) | Yes (variance scaling post-hoc) | ⚠️ Different |
| Checkpoint per member | `member_{i}.pt` state dict | `model.pth` per target (model+likelihood) | ⚠️ Different format |
| Checkpoint root | `run_{seed}/` | `seed_{seed}/target_{col}/` | ⚠️ Different layout |
| Metadata file | `ensemble_metadata.json` | `metadata.json` + `config.json` | ⚠️ Different |
| Model loading | `DeepEnsemble.load()` | `SixOutputGP.load()` / `load_acquisition_pipeline()` | ⚠️ Different API |
| Runtime deps | PyTorch | PyTorch + GPyTorch | ⚠️ GP heavier |
| Device | CPU / CUDA | CPU / CUDA | ✅ Yes |
| Batch inference | ✅ (N, 7) → (N, 6) | ✅ (N, 7) → (N, 6) | ✅ Yes |
| Single sample | ✅ (7,) accepted | ✅ reshaped to (1, 7) | ✅ Yes |

**Conclusion:** MLP and GP are **interface-compatible** for the core prediction contract (7 features → 6 outputs, same units, same normalization scheme). The differences are confined to:
1. Uncertainty semantics (uncalibrated proxy vs calibrated variance).
2. Checkpoint format and loading API.
3. Runtime dependencies.

None of these prevent a unified prediction interface — they only require the interface to explicitly represent uncertainty capability and to keep model-specific loading behind adapter functions.

---

## 5. Input/Output Schema Comparison

### 5.1 Input schema (both models)

| Index | Column | Unit | Description |
|---|---|---|---|
| 0 | `state_rx_au` | AU | Initial x position |
| 1 | `state_ry_au` | AU | Initial y position |
| 2 | `state_rz_au` | AU | Initial z position |
| 3 | `state_vx_au_per_year` | AU/year | Initial x velocity |
| 4 | `state_vy_au_per_year` | AU/year | Initial y velocity |
| 5 | `state_vz_au_per_year` | AU/year | Initial z velocity |
| 6 | `dt_years` | year | Future time offset |

Input array shape: `(N, 7)`. Single row `(7,)` accepted by both.

### 5.2 Output schema (both models)

| Index | Column | Unit | Description |
|---|---|---|---|
| 0 | `target_x_au` | AU | Future x position |
| 1 | `target_y_au` | AU | Future y position |
| 2 | `target_z_au` | AU | Future z position |
| 3 | `target_vx_au_per_year` | AU/year | Future x velocity |
| 4 | `target_vy_au_per_year` | AU/year | Future y velocity |
| 5 | `target_vz_au_per_year` | AU/year | Future z velocity |

Output array shape: `(N, 6)`. Order matches `TARGET_COLUMNS` and `uncertainty_calibration.OUTPUT_ORDER`.

### 5.3 Normalization (both models)

Standardization fitted on train split only:
- `x_norm = (x - mean_train) / std_train`
- Inverse: `x_phys = x_norm * std_train + mean_train`
- Variance scaling: `var_phys = var_norm * target_std^2`
- Zero-variance guard: `std = 1.0` if below `1e-12`

---

## 6. Normalization and Physical-Unit Verification

| Item | MLP | GP | Verified? |
|---|---|---|---|
| Seven input features | ✅ `FEATURE_COLUMNS` | ✅ `FEATURE_COLUMNS` | ✅ |
| Six output features | ✅ `TARGET_COLUMNS` | ✅ `TARGET_COLUMNS` | ✅ |
| Feature ordering | `rx,ry,rz,vx,vy,vz,dt` | `rx,ry,rz,vx,vy,vz,dt` | ✅ |
| Target ordering | `x,y,z,vx,vy,vz` | `x,y,z,vx,vy,vz` | ✅ |
| Position units: AU | ✅ | ✅ | ✅ |
| Velocity units: AU/year | ✅ | ✅ | ✅ |
| Time unit: years | ✅ | ✅ | ✅ |
| Coordinate frame | heliocentric ecliptic inertial | heliocentric ecliptic inertial | ✅ |
| Inverse normalization correct | ✅ roundtrip 8.88e-16 | ✅ `var_norm * target_std^2` | ✅ |
| Train-fit-only statistics | ✅ | ✅ | ✅ |

No normalization files were modified or need modification.

---

## 7. Uncertainty Semantics Comparison

### 7.1 MLP — ensemble disagreement (uncalibrated)

- `mean = (1/M) Σ f_m(x)`
- `var = (1/M) Σ (f_m(x) − mean)²` (population, 1/M)
- `std = sqrt(var)`
- Computed in physical units after inverse normalization.
- Documented: "Ensemble disagreement is an uncertainty proxy, NOT a calibrated predictive confidence interval."
- `disagreement_vs_error()` always returns `"calibrated": False`.
- Overall std vs abs-error correlation: 0.584 (expanded dataset) — alignment exists but no calibration claim.

### 7.2 GP — predictive variance (calibratable)

- Predictive variance from GP likelihood (variational SVGP).
- Post-hoc per-output variance scaling: `var_calibrated = factor × var_original`.
- Factors fitted on calibration-fitting subset (8 trajectories), evaluated on separate evaluation subset (7 trajectories).
- 95% coverage improved ~75–88% → ~92–97%.
- Conformal quantiles available but NOT used for acquisition scoring (Correction D).

### 7.3 Critical distinction

| Aspect | MLP | GP |
|---|---|---|
| Uncertainty type | Ensemble disagreement (epistemic proxy) | Predictive variance (aleatoric + epistemic via likelihood) |
| Calibrated? | No | Yes (post-hoc variance scaling) |
| Comparable? | No — different semantics | — |
| Safe for acquisition scoring? | No (not calibrated) | Yes (dimensionless MaxStd uses calibrated variance) |

**Rule:** Do NOT label deterministic MLP outputs as calibrated uncertainty. Do NOT treat GP variance and MLP prediction error as interchangeable. A unified interface must expose an explicit `uncertainty_kind` / `calibrated` flag so consumers (especially acquisition) never confuse the two.

---

## 8. Checkpoint and Loading Comparison

| Aspect | MLP Deep Ensemble | Six-Output GP |
|---|---|---|
| Checkpoint dir | `data/c4/models/deep_ensemble/run_{seed}/` | `data/c4/models/gp_six_output/seed_{seed}/target_{col}/` |
| Files per member | `member_{i}.pt` (state dict only) | `model.pth` (model + likelihood state dicts) |
| Metadata | `ensemble_metadata.json` | `metadata.json` + `config.json` per seed |
| Serialization | `torch.save(state_dict)` | `torch.save({model_state_dict, likelihood_state_dict})` |
| Loader | `DeepEnsemble.load(checkpoint_dir, device)` | `SixOutputGP.load(model_dir, inducing_points)` or `load_acquisition_pipeline()` |
| Needs inducing points? | No | Yes (must match training config: 256, seed-specific) |
| Needs normalization? | Loaded from recorded dataset dir | Passed separately at predict time |

A unified loader must therefore support two distinct loading paths behind a common facade.

---

## 9. Batch 3 Acquisition Compatibility

The Batch 3 acquisition function (`evaluate_acquisition` in `acquisition.py`) is **complete and verified** (48 tests passing). It:

1. Calls `gp_model.predict(X, normalization=normalization, device=device)` → `(N, 6)` variance.
2. Applies `apply_variance_scaling(variance, calibration.variance_scaling, OUTPUT_ORDER)`.
3. Computes calibrated std = `sqrt(v_calibrated)`.
4. Scores: `S(dt) = sum_i w_i * sigma_i_calibrated / s_i` (dimensionless MaxStd).
5. Ranks candidates; returns `AcquisitionResult`.

**Preservation requirement:** The acquisition function must continue to obtain GP-specific calibrated variance **directly** from `SixOutputGP.predict()` + `apply_variance_scaling()`. A unified prediction interface:
- Must NOT change `SixOutputGP.predict()` signature or behavior.
- Must NOT route acquisition through a unified wrapper that could swap in MLP predictions or uncalibrated uncertainty.
- May optionally provide a unified `predict()` that delegates to the GP for acquisition use, but the acquisition function's direct call path must remain unchanged.

---

## 10. Architecture Alternatives

### Option A — Unified API, independent models (RECOMMENDED)

A common interface `UnifiedPredictor.predict(inputs, model_kind="mlp"|"gp") -> UnifiedPredictionResult` returns a standardized result. MLP and GP remain independently selectable, each with its own loader. Uncertainty fields explicitly tagged (`calibrated: bool`, `uncertainty_kind: "ensemble_disagreement" | "gp_variance_calibrated" | "none"`).

| Criterion | Assessment |
|---|---|
| Scientific validity | ✅ Each model's uncertainty semantics preserved |
| Checkpoint compatibility | ✅ No changes to existing checkpoints |
| Calibrated GP uncertainty preserved | ✅ GP path unchanged |
| Complexity | Low — thin facade over existing loaders |
| Computational cost | Minimal overhead |
| Active-learning integration | ✅ GP path feeds acquisition unchanged |
| Testability | High — each model tested independently |

### Option B — Unified API with model-specific uncertainty capabilities

Same as Option A but with richer uncertainty metadata (e.g., `calibration_factor`, `conformal_quantile`, `ensemble_size`). Adds flexibility but more surface area. Recommended as a possible evolution of Option A if Batch 5 needs richer uncertainty contracts.

### Option C — Combined MLP and GP prediction (NOT RECOMMENDED)

A combined/ensemble prediction using both models.

| Criterion | Assessment |
|---|---|
| Scientific validity | ⚠️ Uncertain — MLP disagreement uncalibrated, GP variance calibrated via different mechanism; combining has no demonstrated basis |
| Checkpoint compatibility | ✅ Read-only, but fusion logic unproven |
| Calibrated GP uncertainty preserved | ⚠️ Risk of dilution/contamination |
| Complexity | High — fusion weights, calibration alignment |
| Computational cost | High — run both models |
| Active-learning integration | ❌ Would alter acquisition behavior (prohibited) |
| Testability | Low — no ground truth for "combined" uncertainty |

**Recommendation:** Option A. Defer Option C indefinitely; it is not required for unified prediction and conflicts with the requirement to preserve Batch 3 acquisition behavior.

---

## 11. Recommended Unified Prediction Design

### 11.1 Design principles

1. **One input contract, one output contract** — shared across MLP and GP.
2. **Model-agnostic result structure** — uncertainty explicitly tagged, never mislabeled.
3. **Independent model selection** — caller chooses MLP or GP; no implicit fusion.
4. **Batch 3 acquisition untouched** — GP path continues via direct `SixOutputGP.predict()` + `apply_variance_scaling()`.
5. **No retraining, no checkpoint modification** — read-only use of existing artifacts.

### 11.2 Proposed public interface

```python
from dataclasses import dataclass
from enum import Enum
import numpy as np

class ModelKind(Enum):
    MLP = "mlp"
    GP = "gp"

class UncertaintyKind(Enum):
    NONE = "none"
    ENSEMBLE_DISAGREEMENT = "ensemble_disagreement"   # MLP, uncalibrated
    GP_VARIANCE_CALIBRATED = "gp_variance_calibrated"  # GP, calibrated

@dataclass(frozen=True)
class UnifiedPredictionResult:
    model_kind: ModelKind
    inputs: np.ndarray              # (N, 7) physical units, as passed
    mean: np.ndarray                # (N, 6) physical units
    std: np.ndarray | None          # (N, 6) physical units, or None if unsupported
    variance: np.ndarray | None     # (N, 6) physical units^2, or None if unsupported
    uncertainty_kind: UncertaintyKind
    calibrated: bool                # True only for GP with variance scaling
    ensemble_size: int | None       # MLP only: number of members
    calibration_seed: int | None    # GP only: seed whose calibration was applied
    acquisition_method: str | None  # GP only: "dimensionless_maxstd" if applicable
    metadata: dict                  # model-specific provenance

def predict_unified(
    inputs: np.ndarray,
    model_kind: ModelKind,
    *,
    # MLP args
    mlp_checkpoint_dir: str | Path | None = None,
    mlp_device: str = "cpu",
    # GP args
    gp_checkpoint_dir: str | Path | None = None,
    gp_calibration_dir: str | Path | None = None,
    gp_normalization_path: str | Path | None = None,
    gp_model_seed: int | None = None,
    gp_device: str = "cpu",
) -> UnifiedPredictionResult:
    ...
```

### 11.3 Proposed loader interfaces

```python
def load_mlp_predictor(checkpoint_dir, device="cpu") -> MLPModelAdapter
def load_gp_predictor(checkpoint_dir, calibration_dir, normalization_path, model_seed, device="cpu") -> GPModelAdapter
```

Each adapter implements a common `predict(inputs) -> UnifiedPredictionResult` protocol.

### 11.4 Relationship to acquisition

```
Acquisition (Batch 3, unchanged):
  evaluate_acquisition(orbit_state, candidate_epochs, gp_model, normalization, calibration, ...)
    -> gp_model.predict()          # direct call, unchanged
    -> apply_variance_scaling()    # direct call, unchanged
    -> dimensionless MaxStd score

Unified Prediction (Batch 4, new):
  predict_unified(inputs, model_kind="gp", ...)  # optional facade
    -> delegates to GP or MLP adapter
```

The acquisition function does **not** call `predict_unified`. It keeps its direct GP dependency. Batch 4's unified interface is a separate convenience layer for callers that want model-agnostic prediction.

---

## 12. Required Implementation Phases and Steps

| Phase | Step | Description |
|---|---|---|
| Batch 4 Step 0 | Architecture & Readiness Audit | **This document** — complete, no implementation |
| Batch 4 Step 1 | Unified prediction result dataclass + `ModelKind`/`UncertaintyKind` enums | New module `src/orbit_discovery/component4/unified_prediction.py` |
| Batch 4 Step 2 | MLP adapter implementing the unified predict protocol | Wrap `DeepEnsemble.load()` + `predict()` |
| Batch 4 Step 3 | GP adapter implementing the unified predict protocol | Wrap `load_acquisition_pipeline()`-style loading + `SixOutputGP.predict()` |
| Batch 4 Step 4 | `predict_unified()` facade + CLI exposure (optional) | Model-agnostic entry point |
| Batch 4 Step 5 | Dedicated tests for unified prediction | Shape, units, uncertainty tagging, model selection, error handling |
| Batch 4 Step 6 | Verification audit + preservation check | Confirm Batch 3 modules unchanged, all existing tests pass |

**Stop condition after each step:** explicit approval before proceeding. Batch 4 does not implement active learning, model fusion, or C2/C3 feedback.

---

## 13. Testing Strategy

| Test area | What to verify |
|---|---|
| Result dataclass | Shapes `(N, 6)` mean, optional `(N, 6)` std/variance; frozen immutability |
| MLP adapter | `DeepEnsemble.load()` roundtrip, predict shapes, uncertainty_kind=ensemble_disagreement, calibrated=False |
| GP adapter | `SixOutputGP` load + predict shapes, uncertainty_kind=gp_variance_calibrated, calibrated=True |
| Unified facade | `predict_unified()` returns correct model_kind; invalid model_kind raises |
| Units | Mean in physical units (AU / AU/year); std/variance in physical units^2 |
| Normalization | Train-fit stats reused; inverse transform correct |
| Error handling | Missing checkpoint raises; wrong feature count raises; empty input raises |
| Acquisition isolation | `test_component4_acquisition.py` still passes unchanged (Batch 3 untouched) |
| Regression | Full C4 suite: `tests/test_component4_*.py` + `tests/test_six_output_gp.py` |

Run commands (no test modification, no retraining):
```
PYTHONPATH=src python -m pytest tests/test_component4_models.py tests/test_component4_training.py tests/test_component4_deep_ensemble.py tests/test_component4_uncertainty.py tests/test_component4_serialization.py tests/test_component4_hardware.py tests/test_six_output_gp.py tests/test_component4_gp.py tests/test_uncertainty_calibration.py tests/test_component4_acquisition.py -q
```

---

## 14. Risks and Limitations

| Risk | Detail | Mitigation |
|---|---|---|
| Uncertainty semantics confusion | MLP disagreement mislabeled as calibrated confidence | Explicit `calibrated` + `uncertainty_kind` flags; documentation |
| GP loading complexity | GP needs inducing points matching training config (256, seed-specific) | Adapter documents config requirements; `load_acquisition_pipeline` as reference |
| Acquisition behavior drift | Unified facade accidentally alters GP predict path | Acquisition keeps direct `SixOutputGP` + `apply_variance_scaling` calls; facade is separate |
| Checkpoint drift | MLP and GP checkpoints use different directory layouts | Adapter per model; no shared loader logic that assumes one layout |
| GPU/CPU mismatch | Checkpoints saved on CUDA, loaded on CPU | `map_location="cpu"` in loaders; device parameter |
| Over-scoping | Batch 4 creeping into active learning / fusion | Strict scope: prediction interface only; Option C deferred |

---

## 15. Preservation Audit

| Item | Requirement | Status |
|---|---|---|
| C1 source unchanged | No modification | ✅ (not touched) |
| C2 source unchanged | No modification | ✅ (not touched) |
| C3 source unchanged | No modification | ✅ (not touched) |
| C4 Batch 3 modules unchanged | `arbitrary_epoch_adapter.py`, `adaptive_candidate_generator.py`, `acquisition.py`, `six_output_gp.py`, `uncertainty_calibration.py` | ✅ (read-only inspection) |
| C4 Batch 2 modules unchanged | `models.py`, `training.py`, `deep_ensemble.py`, `uncertainty.py` | ✅ (read-only inspection) |
| Checkpoints unchanged | MLP `run_42/`, `run_expanded_42/`; GP 18 checkpoints | ✅ (verified present, unmodified) |
| Calibration artifacts unchanged | `seed_{42,101,202}/calibration.json` | ✅ (verified present, unmodified) |
| Datasets unchanged | `c4_dev_3000_seed42/`, `c4_expanded_20000_seed42/` | ✅ (not touched) |
| Normalization statistics unchanged | All `normalization.json` files | ✅ (not touched) |
| No retraining | No training invoked | ✅ |
| No commits/pushes | No Git operations | ✅ |
| Acquisition function unchanged | `acquisition.py` not modified | ✅ |

---

## 16. Git Status

```
 D test_summary.txt    (pre-existing deletion, not from this session)
 ?? docs/component-4-batch-4-step-0-unified-prediction-architecture-audit.md  (NEW — this audit)
 ?? docs/diagrams/component4-batch4-unified-prediction-architecture.mmd  (NEW)
 ?? docs/reports/component4_batch4/unified_prediction_interface_inventory.md  (NEW)
```

Zero modifications to tracked source files. Only new untracked deliverable files added.

---

## 17. Final Readiness Verdict

**Batch 4 Step 0 is complete.**

**Ready for implementation: Yes** — pending explicit user approval to proceed to Batch 4 Step 1.

**Recommended path:** Option A — Unified API, independent models. Implement `predict_unified()` facade with MLP and GP adapters, standardized `UnifiedPredictionResult`, explicit uncertainty tagging. Do not implement model fusion (Option C). Do not modify Batch 3 acquisition or any C1–C3 source.

**Stop condition honored:** No implementation performed in this step. Awaiting explicit approval before Batch 4 Step 1.

---

**End of audit.**
