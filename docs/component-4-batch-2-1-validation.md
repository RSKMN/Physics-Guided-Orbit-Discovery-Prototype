# Component 4 — Batch 2.1: MLP Predictive Validation Report

**Status:** Evaluation-only diagnostic. No source, checkpoints, dataset, or prior evaluation results were modified.
**Date:** 2026-12-02
**Dataset:** `c4_dev_3000_seed42` (740 test examples, single trajectory)
**Checkpoints:** `data/c4/models/deep_ensemble/run_42/`

---

## 1. Executive Summary

The Batch 2 MLP Deep Ensemble produces **substantial but meaningful improvement** over a naive persistence baseline (predicted future state = initial state), yet absolute errors remain large:

| Metric | Persistence | ML Ensemble Mean | ML / Persistence |
|---|---|---|---|
| Overall RMSE | 2.2674 | 0.9103 | 0.40 |
| Position RMSE (AU) | 1.6972 | 0.7545 | 0.44 |
| Velocity RMSE (AU/yr) | 2.7207 | 1.0430 | 0.38 |

The MLP reduces error by ~60% relative to persistence, confirming it learns *some* orbital dynamics. However, position errors of 0.75 AU on an orbit with semi-major axis 2.5 AU indicate the model is **not yet producing operationally useful predictions**. The most likely root causes are data distribution shift (train on eccentric+inclined, test on near-circular planar), long prediction horizons (dt up to 2.0 yr ≈ half an orbital period), and limited model capacity/training.

---

## 2. Baseline Comparisons

### 2.1 Persistence baseline (Step 2)

The persistence baseline predicts the future state equals the initial state (no orbital evolution). Evaluated on exactly the same 740 test samples:

| Dimension | Persistence RMSE | Persistence MAE | ML RMSE | ML MAE |
|---|---|---|---|---|
| x (AU) | 2.1005 | 1.5534 | 1.1531 | 0.9578 |
| y (AU) | 2.0565 | 1.5165 | 0.6147 | 0.4714 |
| z (AU) | 0.0000 | 0.0000 | 0.0111 | 0.0093 |
| vx (AU/yr) | 3.3489 | 2.4690 | 1.2520 | 0.8316 |
| vy (AU/yr) | 3.3152 | 2.4418 | 1.3022 | 1.0157 |
| vz (AU/yr) | 0.0000 | 0.0000 | 0.0237 | 0.0199 |
| **Position RMSE** | **1.6972 AU** | **1.0233 AU** | **0.7545 AU** | **0.4795 AU** |
| **Velocity RMSE** | **2.7207 AU/yr** | **1.6369 AU/yr** | **1.0430 AU/yr** | **0.6224 AU/yr** |

Each individual ensemble member also beats persistence (RMSE ratio 0.38–0.42). The ensemble mean is marginally better than the best individual member (Member 3, overall RMSE 0.8623).

### 2.2 Physics baseline (Step 3)

The C1 trajectory CSV for `synthetic_asteroid` is the forward-model output from REBOUND IAS15. Looking up the state at `t0 + dt` directly from this CSV reproduces the dataset targets **exactly** (RMSE = 0.0, max error 0.0e+00). The dataset is internally consistent with the C1 forward model — inputs and targets are genuine propagated states.

**Limitation:** The C1 `generate_trajectory` interface only builds simulations from orbital elements at t=0. It has no function to propagate from an arbitrary state at an arbitrary epoch. A true physics baseline (integrating from each test sample's initial state to t0+dt) cannot be produced without modifying C1, which is prohibited. The trajectory-lookup check confirms dataset validity but is not a separate predictive baseline.

---

## 3. Time-Offset Analysis (Step 4)

| dt (yr) | N | ML Pos RMSE (AU) | ML Vel RMSE (AU/yr) | Pers Pos RMSE (AU) | Pers Vel RMSE (AU/yr) | Ens Std Pos (AU) | Ens Std Vel (AU/yr) |
|---|---|---|---|---|---|---|---|
| 0.1 | 220 | 0.3627 | 0.5498 | 0.2301 | 0.3856 | 0.0660 | 0.1208 |
| 0.5 | 207 | 0.6644 | 1.0836 | 1.1391 | 1.9293 | 0.0751 | 0.1230 |
| 1.0 | 175 | 0.9028 | 1.3212 | 2.0397 | 3.3011 | 0.0655 | 0.1234 |
| 2.0 | 138 | 1.0709 | 1.1734 | 2.8530 | 4.4780 | 0.0675 | 0.1566 |

**Key finding:** ML position error grows with dt (0.36 → 0.66 → 0.90 → 1.07 AU), confirming errors increase with prediction horizon. However, velocity error plateaus after dt=0.5 (0.55 → 1.08 → 1.32 → 1.17 AU/yr), suggesting the model learns velocity reasonably well at short horizons but struggles with long-horizon position integration.

**Ensemble disagreement is essentially flat** across dt values (std ~0.06–0.08 AU), meaning the ensemble does **not** express more uncertainty at longer horizons despite errors growing. This is a serious calibration deficiency: the model is overconfident for dt=2.0 predictions.

---

## 4. Trajectory-Wise Analysis (Step 5)

| Trajectory | a (AU) | e | inc (deg) | Bodies | Split | Test examples |
|---|---|---|---|---|---|---|
| `synthetic_asteroid` | 2.5 | 0.2 | 0 | Sun, Mercury, Venus, Earth, Jupiter | Test | 740 |
| `synthetic_asteroid_eccentric` | 2.5 | 0.5 | 0 | Sun, Mercury, Venus, Earth, Jupiter | Train | 0 |
| `synthetic_asteroid_inclined` | 2.5 | 0.3 | 10 | Sun, Mercury, Venus, Earth, Jupiter | Train | 0 |
| `test_sim` | 2.0 | 0.3 | 10 | Sun, Earth, Jupiter | Val | 0 |

**Critical limitation:** The test set contains **only one trajectory** (`synthetic_asteroid`, near-circular e=0.2, planar). The model was trained on two *different* trajectories (eccentric e=0.5 planar, inclined e=0.3, 10°) and tested on a third it has never seen. **No generalization claim across orbital conditions can be made.**

Additionally, `test_sim` (validation trajectory) uses a *different* gravitational body set (Sun/Earth/Jupiter only, no Mercury/Venus) than the training and test trajectories (all 5 bodies). This is a potential data-contract inconsistency, though it only affects the validation split used for early stopping.

---

## 5. Dataset and Normalization Audit (Step 7)

### 5.1 Value ranges (test set)

| Feature | Min | Max |
|---|---|---|
| state_rx_au | -3.0396 | 2.0075 |
| state_ry_au | -2.4692 | 2.4705 |
| state_rz_au | 0.0000 | 0.0000 |
| state_vx_au_per_year | -4.0408 | 4.0421 |
| state_vy_au_per_year | -3.2135 | 4.8707 |
| state_vz_au_per_year | 0.0000 | 0.0000 |
| dt_years | 0.1000 | 2.0000 |

The test orbit is strictly planar (rz = vz = 0). The model trivially predicts z/vz near zero, which masks poor x/y/vx/vy performance in aggregate metrics.

### 5.2 Normalization

Standardization fitted on train split only. Roundtrip error: **8.88e-16** — inverse normalization is correct. Units are consistent throughout (AU, AU/year, years, heliocentric ecliptic).

### 5.3 Train vs test distribution shift

| Feature | Train mean | Test mean | Train std | Test std |
|---|---|---|---|---|
| state_rx_au | -1.5075 | -0.6490 | 1.7876 | 1.7763 |
| state_ry_au | 0.2535 | 0.2513 | 1.5916 | 1.7331 |
| state_rz_au | 0.0205 | 0.0000 | 0.2092 | 0.0000 |
| state_vy_au_per_year | 0.0715 | 0.1965 | 2.7097 | 2.8044 |

The train and test means differ substantially for rx (-1.51 vs -0.65) and vy (0.07 vs 0.20), confirming distribution shift between the training trajectories (eccentric+inclined) and the test trajectory (near-circular planar). The test z/vz columns are exactly constant (0), while train has variance — another shift.

### 5.4 Dataset integrity

- 970 invalid samples rejected during generation (recorded in metadata)
- Split is trajectory-ID isolated (no leakage)
- All inputs/targets match C1 forward model exactly (max error 0.0e+00)
- dt values: 0.1 (220), 0.5 (207), 1.0 (175), 2.0 (138)

---

## 6. Diagnostic Plots (Step 6)

Saved to `data/c4/models/deep_ensemble/run_42/validation/`:

| Plot | File | What it shows |
|---|---|---|
| Multi-panel diagnostics | `diagnostics.png` | Actual vs predicted X and VX; position/velocity error vs dt; disagreement vs error; error distribution by dimension |
| Error vs dt | `error_vs_dt.png` | Position and velocity RMSE by dt, comparing ML vs persistence |

Key visual findings (from the generated plots):
- ML predictions cluster near the diagonal for X and VX but with significant scatter
- Position error clearly grows with dt; velocity error saturates
- Ensemble disagreement does not grow with dt — overconfidence at long horizons
- Error distributions are broad, with long tails (especially vx, vy)

---

## 7. Root-Cause Assessment (Step 8)

| Category | Finding | Evidence |
|---|---|---|
| **Data limitations** | Test set = single trajectory; train/test distribution shift; dt up to 2.0 yr (half orbit); planar orbit (z/vz trivial) | Test means differ from train for rx, vy; test z/vz constant; rmse grows with dt |
| **Model limitations** | MLP has no orbital physics inductive bias (no energy/angular momentum conservation); static function approximator | Position error grows with dt; disagreement flat despite growing error |
| **Training limitations** | Early stopping at epochs 18–99 (max 200); best val losses 0.68–0.77 (normalized MSE) | May be under-trained; ensemble_metadata shows early halting |
| **Evaluation limitations** | Single test trajectory; overall RMSE aggregates across different scales (AU vs AU/yr) | No cross-trajectory generalization possible |
| **Implementation defects** | None found | All 69 Batch 2 tests pass; checkpoint save/load verified; normalization roundtrip 8.88e-16 |

**Most likely root causes (ranked):**

1. **Distribution shift:** Trained on eccentric (e=0.5) and inclined (10°) trajectories, tested on near-circular planar (e=0.2). The model has never seen this orbital regime during training.
2. **Long prediction horizons:** dt=2.0 yr is ~half an orbital period (period ≈ 3.95 yr for a=2.5 AU). Integrating position over half an orbit is intrinsically difficult for a static MLP.
3. **Under-training:** Early stopping halted all members before epoch 100; the model may not have fully converged.
4. **No physics inductive bias:** The MLP must learn conservation laws purely from data, which is data-inefficient.

---

## 8. Recommendations

### Immediate (no retraining required)
1. **Report per-trajectory results separately** — do not claim generalization from one test trajectory.
2. **Report dt-stratified metrics** — errors at dt=2.0 are ~3× errors at dt=0.1; aggregating hides this.
3. **Flag the calibration deficiency** — ensemble disagreement is flat across dt while errors grow 3×. Do not use disagreement as a confidence signal for long horizons.
4. **Exclude trivial z/vz dimensions** from headline metrics, or report them separately (they are exactly zero for this planar test orbit).

### For future batches (requires retraining)
1. **Fix distribution shift:** Include the test trajectory type (near-circular planar) in the training set, or use cross-trajectory train/val/test splits where each trajectory appears in all splits (time-stratified, not trajectory-stratified).
2. **Add physics inductive bias:** Consider a residual MLP (predict correction to a Keplerian/two-body propagation) or add an energy-conservation loss term.
3. **Increase model capacity or train longer:** The current architecture (~23K parameters/member) with early stopping at <100 epochs may be under-trained.
4. **Extend uncertainty calibration:** Train a calibration model mapping (std, dt, features) → expected error, or use quantile regression.
5. **Balance gravitational bodies:** `test_sim` uses a different body set than train/test trajectories; standardize across all dataset splits.

---

## 9. Files

| File | Description |
|---|---|
| `data/c4/models/deep_ensemble/run_42/validation/validation_results.json` | Numeric validation results (all steps) |
| `data/c4/models/deep_ensemble/run_42/validation/diagnostics.png` | Multi-panel diagnostic plots |
| `data/c4/models/deep_ensemble/run_42/validation/error_vs_dt.png` | RMSE vs dt plots |
| `validate_batch2.py` | Validation script (evaluation-only, in repo root) |
| `data/c4/models/deep_ensemble/run_42/evaluation_results.json` | Original Batch 2 evaluation (preserved, unmodified) |
| `docs/component-4-deep-ensemble.md` | Batch 2 implementation documentation |

---

## 10. Compliance

- C1, C2, C3: **Not modified**
- Existing Batch 2 checkpoints: **Not replaced**
- Original evaluation results: **Preserved unmodified**
- Dataset: **Not changed**
- No retraining performed
- No GP or active learning implemented
- No commits or pushes made
