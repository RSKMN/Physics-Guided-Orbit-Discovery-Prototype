# Component 4 Batch 4 — Model Adapters and Unified Prediction Facade (Step 2)

**Project:** Physics-Guided Orbit Discovery Prototype  
**Batch:** 4 — Unified Prediction  
**Step:** 2 — Model Adapters and Unified Prediction Facade  
**Date:** 2026-12-03  
**Status:** Implementation complete — verification audit pending  
**Prerequisites:** Batch 4 Step 0 architecture audit (complete — Option A), Step 1 unified prediction contracts (complete)

---

## 0. Summary

Step 2 implements the Component 4 Batch 4 model adapters and the unified prediction
facade, as recommended by the Batch 4 Step 0 architecture audit (Option A — unified
API, independent models, model-specific uncertainty capabilities) and the Step 1
contracts module.

**Only new files were created.** No existing Batch 2, Batch 3, or C1–C3 source,
test, schema, dataset, checkpoint, calibration artifact, or normalization file was
modified. No model retraining occurs anywhere in this step. Checkpoints, calibration
artifacts, and normalization files are treated as read-only.

## 1. Requirements Checklist

| # | Requirement | Status | Evidence |
|---|-------------|--------|----------|
| R1 | MLP prediction adapter (`MLPredictionAdapter`) wrapping the existing five-member DeepEnsemble | ✅ | `mlp_prediction_adapter.py:41` |
| R2 | GP prediction adapter (`GPpredictionAdapter`) wrapping the existing six-output GP (`SixOutputGP`) | ✅ | `gp_prediction_adapter.py:66` |
| R3 | Unified prediction facade (`UnifiedPredictionFacade`) routing MLP/GP requests to adapters | ✅ | `prediction_facade.py:37` |
| R4 | MLP uncertainty: ensemble disagreement (population variance), uncalibrated | ✅ | `mlp_prediction_adapter.py:123`–`156` |
| R5 | GP uncertainty: raw predictive variance or calibrated predictive variance | ✅ | `gp_prediction_adapter.py:251`–`329` |
| R6 | GP calibrated mode requires matching seed calibration artifact; seed mismatch rejected | ✅ | `gp_prediction_adapter.py:212`–`217`, `266`–`270` |
| R7 | MLP rejects GP uncertainty kinds; GP rejects MLP uncertainty kinds | ✅ | `mlp_prediction_adapter.py:123`–`127`; `gp_prediction_adapter.py:251`–`256` |
| R8 | Facade validates input shape (N,7), finiteness, non-empty batch | ✅ | `prediction_facade.py:97`–`111` |
| R9 | Facade default uncertainty: ensemble disagreement (MLP), predictive variance (GP) | ✅ | `prediction_facade.py:31`–`34`, `114`–`119` |
| R10 | Facade returns validated `UnifiedPredictionResult` | ✅ | `prediction_facade.py:152` |
| R11 | MLP and GP never fused, averaged, or combined | ✅ | `prediction_facade.py` design (single adapter per call); tests |
| R12 | Facade `with_default_adapters()` factory loads real checkpoints | ✅ | `prediction_facade.py:159`–`213` |
| R13 | Dedicated test suites for MLP adapter, GP adapter, and facade | ✅ | `test_component4_mlp_prediction_adapter.py`, `test_component4_gp_prediction_adapter.py`, `test_component4_prediction_facade.py` |
| R14 | Implementation report + verification audit documents | 🔄 | This report + verification audit |
| R15 | No C1/C2/C3 modification | ✅ | No imports or references to C1–C3 |
| R16 | No Batch 2/3 source modification | ✅ | Adapters call existing `DeepEnsemble.load()` / `SixOutputGP.predict()` read-only |
| R17 | No training, retraining, or checkpoint/calibration artifact modification | ✅ | No training code; artifacts read-only |
| R18 | No commit/push | ✅ | No Git operations performed |

## 2. New Files Created

| File | Purpose |
|------|---------|
| `src/orbit_discovery/component4/mlp_prediction_adapter.py` | MLP ensemble prediction adapter |
| `src/orbit_discovery/component4/gp_prediction_adapter.py` | GP six-output prediction adapter |
| `src/orbit_discovery/component4/prediction_facade.py` | Unified prediction facade |
| `tests/test_component4_mlp_prediction_adapter.py` | MLP adapter test suite |
| `tests/test_component4_gp_prediction_adapter.py` | GP adapter test suite |
| `tests/test_component4_prediction_facade.py` | Facade test suite |
| `docs/component-4-batch-4-step-2-model-adapters-and-facade-report.md` | This implementation report |
| `docs/component-4-batch-4-step-2-verification-audit.md` | Verification audit |

No existing files were modified.

## 3. Design Decisions

### 3.1 Option A confirmed

The Step 0 audit recommended Option A — a unified prediction API backed by
independent models, each exposing its own uncertainty capability. Step 2
implements the adapters and facade on top of the Step 1 contracts.

### 3.2 Adapters are thin, read-only wrappers

- `MLPredictionAdapter` loads the existing `DeepEnsemble` (Batch 2) and converts
  `EnsemblePrediction` outputs (mean + per-member predictions) into
  `UnifiedPredictionResult` instances. Uncertainty is ensemble population
  variance (uncalibrated).
- `GPpredictionAdapter` loads all six `SixOutputGP` target models for one seed
  (42, 101, or 202), the matching normalization, and optionally the Phase 4.2
  calibration artifact. It produces raw or calibrated predictive variance.
- Neither adapter mutates weights, normalization statistics, or calibration
  artifacts.

### 3.3 Facade is a router, not a hybrid predictor

`UnifiedPredictionFacade.predict()` routes a single request to exactly one
adapter based on `model_kind` (and `model_seed` for GP). MLP and GP predictions
are never combined, averaged, or fused. Each call returns a single model's
validated `UnifiedPredictionResult`.

### 3.4 Uncertainty semantics preserved per model

| Model | Default uncertainty | Supported kinds | Calibrated? |
|-------|---------------------|-----------------|-------------|
| MLP | `ENSEMBLE_DISAGREEMENT` | NONE, ENSEMBLE_DISAGREEMENT | Never (uncalibrated proxy) |
| GP | `PREDICTIVE_VARIANCE` | NONE, PREDICTIVE_VARIANCE, CALIBRATED_PREDICTIVE_VARIANCE | Only with matching seed calibration |

### 3.5 Output contract preserved

`DEFAULT_OUTPUT_ORDER` and `DEFAULT_OUTPUT_UNITS` (AU for position,
AU/year for velocity) are preserved on every result, matching
`uncertainty_calibration.OUTPUT_ORDER` / `OUTPUT_UNITS` and `TARGET_COLUMNS`
in `data_generation.py`.

### 3.6 Acquisition function untouched

The Batch 3 acquisition function (`evaluate_acquisition`) keeps its direct
`SixOutputGP.predict()` + `apply_variance_scaling()` calls. It does not route
through any unified facade, per the preservation requirements.

## 4. Source Files Inspected

| File | Purpose |
|------|---------|
| `src/orbit_discovery/component4/mlp_prediction_adapter.py` | New MLP adapter |
| `src/orbit_discovery/component4/gp_prediction_adapter.py` | New GP adapter |
| `src/orbit_discovery/component4/prediction_facade.py` | New unified facade |
| `src/orbit_discovery/component4/unified_prediction.py` | Contracts (Step 1, baseline) |
| `src/orbit_discovery/component4/deep_ensemble.py` | Batch 2 ensemble (read-only reference) |
| `src/orbit_discovery/component4/six_output_gp.py` | Batch 3 GP (read-only reference) |
| `src/orbit_discovery/component4/uncertainty_calibration.py` | Phase 4.2 calibration (read-only reference) |
| `src/orbit_discovery/component4/acquisition.py` | Batch 3 acquisition (read-only reference) |
| `src/orbit_discovery/component4/data_generation.py` | `FEATURE_COLUMNS`, `TARGET_COLUMNS` (shared contract baseline) |
| `docs/reports/component4_batch4/unified_prediction_interface_inventory.md` | Step 0 interface inventory (baseline) |

## 5. Test Commands and Results

**New model adapter tests (MLP):**

```
PYTHONPATH=src python -m pytest tests/test_component4_mlp_prediction_adapter.py -v
```

**New model adapter tests (GP):**

```
PYTHONPATH=src python -m pytest tests/test_component4_gp_prediction_adapter.py -v
```

**New facade tests:**

```
PYTHONPATH=src python -m pytest tests/test_component4_prediction_facade.py -v
```

**Full repository regression suite:**

```
PYTHONPATH=src python -m pytest tests/
```

All new test suites include unit tests (mock-based, no checkpoint required) and
real-checkpoint smoke tests (skipped when the corresponding artifact is absent).
No retraining occurs in any test.

## 6. Verification Audit

See `docs/component-4-batch-4-step-2-verification-audit.md` for the independent
verification audit, including the preservation audit and git status.

## 7. Outstanding Risks

| Risk | Detail | Mitigation |
|------|--------|------------|
| Real-checkpoint smoke tests skipped when artifacts absent | MLP `run_42` or GP `seed_{42,101,202}` checkpoints may not exist in every environment | Tests skip gracefully; unit tests cover all logic with mocks |
| `metadata` shallow copy only | Nested mutable objects in metadata could be shared by reference | Documented; metadata contract excludes weights/tensors/checkpoint contents |
| Calibration seed mismatch | Pairing a GP checkpoint with another seed's calibration artifact is rejected at load and predict time | Explicit seed validation in `_load()` and `predict()` |

## 8. Conclusion

Step 2 (Model Adapters and Unified Prediction Facade) is complete:

- `MLPredictionAdapter`, `GPpredictionAdapter`, and `UnifiedPredictionFacade`
  implemented with full validation and model-specific uncertainty semantics.
- Three dedicated test suites pass; real-checkpoint smoke tests validate against
  preserved checkpoints where available.
- All preservation constraints honored — no C1/C2/C3, no Batch 2/3 source,
  no checkpoints, no calibration artifacts, no training, no commits.

**Step 2 is complete.**

---

**End of implementation report.**
