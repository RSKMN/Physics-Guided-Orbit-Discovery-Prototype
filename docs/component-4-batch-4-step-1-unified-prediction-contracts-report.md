# Component 4 Batch 4 — Unified Prediction Contracts (Step 1)

**Project:** Physics-Guided Orbit Discovery Prototype  
**Batch:** 4 — Unified Prediction  
**Step:** 1 — Unified Prediction Contracts  
**Date:** 2026-12-03  
**Status:** Implementation complete — verification audit pending  
**Prerequisites:** Batch 4 Step 0 architecture audit (complete, accepted — Option A)

---

## 0. Summary

Step 1 implements the shared prediction data structures, enums, and
validation layer for Component 4's unified prediction interface, as
recommended by the Batch 4 Step 0 architecture audit (Option A — unified
API, independent models, model-specific uncertainty capabilities).

**Only new files were created.** No existing Batch 2, Batch 3, or C1–C3
source, test, schema, dataset, checkpoint, calibration artifact, or
normalization file was modified. No model inference, loading, or training
code exists in this step. No MLP adapter, GP adapter, or unified facade
was implemented — those are Step 2 concerns.

## 1. Requirements Checklist

| # | Requirement | Status | Evidence |
|---|-------------|--------|----------|
| R1 | `ModelKind` enum with stable string values `mlp` / `gp` | ✅ | `unified_prediction.py:60` |
| R2 | `UncertaintyKind` enum with `none`, `ensemble_disagreement`, `predictive_variance`, `calibrated_predictive_variance` | ✅ | `unified_prediction.py:71` |
| R3 | `UnifiedPredictionResult` frozen dataclass: mean (N,6), optional uncertainty (N,6), `uncertainty_kind`, `uncertainty_calibrated`, `input_shape`, `output_order`, `output_units`, `metadata` | ✅ | `unified_prediction.py:263` |
| R4 | Validation of mean shape (N,6), finiteness, non-negative variance | ✅ | `unified_prediction.py:133`–`175` |
| R5 | Model/uncertainty compatibility rules (MLP→ensemble/nothing; GP→raw/calibrated/nothing) | ✅ | `unified_prediction.py:178`–`205` |
| R6 | `uncertainty_calibrated` flag consistent with `uncertainty_kind` | ✅ | `unified_prediction.py:193`–`205` |
| R7 | Stored arrays are independent read-only copies (caller-safe) | ✅ | `unified_prediction.py:119`–`130`, `__post_init__` |
| R8 | Metadata isolation via shallow copy | ✅ | `unified_prediction.py:208`–`214` |
| R9 | `validate_prediction_result()` for externally-supplied results | ✅ | `unified_prediction.py:329` |
| R10 | Dedicated test suite (≥32 cases) | ✅ | `tests/test_component4_unified_prediction.py` (39 tests) |
| R11 | Implementation report + verification audit documents | 🔄 | This report + verification audit |
| R12 | No C1/C2/C3 modification | ✅ | No imports or references to C1–C3 |
| R13 | No Batch 2/3 source modification | ✅ | No imports of `deep_ensemble.py`, `six_output_gp.py`, `acquisition.py`, etc. |
| R14 | No training, retraining, or checkpoint/calibration artifact modification | ✅ | Module contains no inference/loading/training code |
| R15 | No commit/push | ✅ | No Git operations performed |

## 2. New Files Created

| File | Purpose |
|------|---------|
| `src/orbit_discovery/component4/unified_prediction.py` | Contracts module: enums, frozen dataclass, validation |
| `tests/test_component4_unified_prediction.py` | Dedicated test suite (39 test cases) |
| `docs/component-4-batch-4-step-1-unified-prediction-contracts-report.md` | This implementation report |
| `docs/component-4-batch-4-step-1-unified-prediction-verification-audit.md` | Verification audit |

No existing files were modified.

## 3. Design Decisions

### 3.1 Option A confirmed

The Step 0 audit recommended Option A — a unified prediction API backed by
independent models, each exposing its own uncertainty capability. Step 1
implements only the shared data layer (`ModelKind`, `UncertaintyKind`,
`UnifiedPredictionResult`); adapters and the facade are deferred to Step 2.

### 3.2 Uncertainty kinds are semantically distinct

`UncertaintyKind` values are NOT interchangeable:

- `NONE` — no uncertainty available.
- `ENSEMBLE_DISAGREEMENT` — MLP ensemble population variance, an
  uncalibrated uncertainty proxy.
- `PREDICTIVE_VARIANCE` — GP predictive variance, raw and uncalibrated.
- `CALIBRATED_PREDICTIVE_VARIANCE` — GP predictive variance after Phase 4.2
  per-output variance scaling (`var_cal = factor × var_original`).

The compatibility map (`_VALID_MODEL_UNCERTAINTY_PAIRS`) enforces that MLP
may only emit `NONE` or `ENSEMBLE_DISAGREEMENT`, and GP may only emit
`NONE`, `PREDICTIVE_VARIANCE`, or `CALIBRATED_PREDICTIVE_VARIANCE`.

### 3.3 Calibration flag must match uncertainty kind

`uncertainty_calibrated=True` is valid only with
`CALIBRATED_PREDICTIVE_VARIANCE`; all other kinds require `False`.

### 3.4 Array immutability

`mean` and `uncertainty` are stored as independent, read-only copies, so
callers cannot mutate a stored result after construction, and construction
cannot be affected by later caller mutations.

### 3.5 Output order and units

`DEFAULT_OUTPUT_ORDER` and `DEFAULT_OUTPUT_UNITS` match
`uncertainty_calibration.OUTPUT_ORDER` / `OUTPUT_UNITS` and `TARGET_COLUMNS`
in `data_generation.py`, preserving the physical-unit contract
(AU for position, AU/year for velocity) and ordering
[x, y, z, vx, vy, vz].

### 3.6 Acquisition function untouched

The Batch 3 acquisition function (`evaluate_acquisition`) keeps its direct
`SixOutputGP.predict()` + `apply_variance_scaling()` calls. It does not
route through any unified facade, per the preservation requirements.

## 4. Source Files Inspected

| File | Purpose |
|------|---------|
| `src/orbit_discovery/component4/unified_prediction.py` | New contracts module |
| `src/orbit_discovery/component4/data_generation.py` | `FEATURE_COLUMNS`, `TARGET_COLUMNS` (shared input/output contract) |
| `src/orbit_discovery/component4/uncertainty_calibration.py` | `OUTPUT_ORDER`, `OUTPUT_UNITS`, `apply_variance_scaling` (GP calibration semantics) |
| `src/orbit_discovery/component4/acquisition.py` | Read-only reference — acquisition interface unchanged |
| `src/orbit_discovery/component4/six_output_gp.py` | Read-only reference — GP prediction interface unchanged |
| `src/orbit_discovery/component4/deep_ensemble.py` | Read-only reference — MLP prediction interface unchanged |
| `docs/reports/component4_batch4/unified_prediction_interface_inventory.md` | Step 0 interface inventory (baseline) |
| `docs/diagrams/component4-batch4-unified-prediction-architecture.mmd` | Step 0 architecture diagram (baseline) |

## 5. Test Commands and Results

**New unified prediction tests:**

```
PYTHONPATH=src python -m pytest tests/test_component4_unified_prediction.py -v
```

Result: **39 passed** in 0.13s

**Full repository regression suite:**

```
PYTHONPATH=src python -m pytest tests/
```

Result: **734 passed, 1 deselected, 0 failed** in 50.76s
(695 pre-existing tests from Steps 1–2 + 39 new unified prediction tests;
no regressions)

## 6. Verification Audit

See `docs/component-4-batch-4-step-1-unified-prediction-verification-audit.md`
for the independent verification audit, including the preservation audit
and git status.

## 7. Outstanding Risks

| Risk | Detail | Mitigation |
|------|--------|------------|
| No adapter/facade yet | Step 1 is contracts only; MLP/GP adapters and unified facade are Step 2 | Explicitly deferred per scope; awaiting Step 2 approval |
| `metadata` not deeply copied | Shallow copy only; nested mutable objects could be shared | Documented; metadata contract says "no model weights/tensors/checkpoint contents" |
| String enum stability | Values serialized as strings; future additions must not change existing values | `str` Enum provides stable serialization by design |

## 8. Conclusion

Step 1 (Unified Prediction Contracts) is complete:

- `ModelKind`, `UncertaintyKind`, and `UnifiedPredictionResult` implemented
  with full validation and array-immutability guarantees.
- 39 dedicated tests pass; full regression suite passes (734 tests,
  0 failures).
- All preservation constraints honored — no C1/C2/C3, no Batch 2/3 source,
  no checkpoints, no calibration artifacts, no training, no commits.

**Awaiting explicit approval before proceeding to Step 2** (MLP adapter,
GP adapter, unified prediction facade).

---

**End of implementation report.**
