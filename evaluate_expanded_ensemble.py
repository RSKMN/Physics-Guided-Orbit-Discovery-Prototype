"""Evaluate expanded ensemble on expanded test set; compare vs original and persistence."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from orbit_discovery.component4.deep_ensemble import DeepEnsemble
from orbit_discovery.component4.dataset import load_dataset
from orbit_discovery.component4.uncertainty import uncertainty_report, disagreement_vs_error

# Paths
REPO = Path(__file__).resolve().parent

EXPANDED_DATASET_DIR = REPO / "data" / "c4" / "datasets" / "c4_expanded_20000_seed42"
EXPANDED_CKPT_DIR = REPO / "data" / "c4" / "models" / "deep_ensemble" / "run_expanded_42"

ORIGINAL_DATASET_DIR = REPO / "data" / "c4" / "datasets" / "c4_dev_3000_seed42"
ORIGINAL_CKPT_DIR = REPO / "data" / "c4" / "models" / "deep_ensemble" / "run_42"

X_COLS = [
    "state_rx_au", "state_ry_au", "state_rz_au",
    "state_vx_au_per_year", "state_vy_au_per_year", "state_vz_au_per_year",
    "dt_years",
]
Y_COLS = [
    "target_x_au", "target_y_au", "target_z_au",
    "target_vx_au_per_year", "target_vy_au_per_year", "target_vz_au_per_year",
]
OUTPUT_COLS = ["x_au", "y_au", "z_au", "vx_au_per_year", "vy_au_per_year", "vz_au_per_year"]


def eval_ensemble_on_dataset(dataset_dir, ckpt_dir, label):
    """Evaluate ensemble on a dataset and print results."""
    dataset = load_dataset(dataset_dir)
    test_df = dataset.test

    X_test = test_df[X_COLS].to_numpy(dtype=float)
    y_test = test_df[Y_COLS].to_numpy(dtype=float)

    print(f"\n=== {label} ===")
    print(f"Test set: {len(test_df)} examples")

    ensemble = DeepEnsemble.load(ckpt_dir, device="cuda")
    print(f"Loaded ensemble: {len(ensemble.members)} members, device={ensemble.device}")

    pred = ensemble.predict(X_test)
    individual = pred.individual_predictions
    mean_pred = pred.ensemble_mean

    abs_error = np.abs(mean_pred - y_test)
    mse = np.mean((mean_pred - y_test) ** 2, axis=0)
    rmse = np.sqrt(mse)
    mae = np.mean(abs_error, axis=0)

    print(f"\n--- Ensemble Mean Test Errors (physical units) ---")
    print(f"{'dim':<20} {'RMSE':>12} {'MAE':>12} {'MSE':>12}")
    for j, col in enumerate(OUTPUT_COLS):
        print(f"{col:<20} {rmse[j]:>12.6f} {mae[j]:>12.6f} {mse[j]:>12.6f}")
    overall_rmse = float(np.sqrt(np.mean((mean_pred - y_test) ** 2)))
    overall_mae = float(np.mean(abs_error))
    overall_mse = float(np.mean((mean_pred - y_test) ** 2))
    pos_rmse = float(np.sqrt(np.mean((mean_pred[:, :3] - y_test[:, :3]) ** 2)))
    vel_rmse = float(np.sqrt(np.mean((mean_pred[:, 3:] - y_test[:, 3:]) ** 2)))
    print(f"{'OVERALL':<20} {overall_rmse:>12.6f} {overall_mae:>12.6f} {overall_mse:>12.6f}")
    print(f"{'POSITION (x,y,z) RMSE':<20} {pos_rmse:>12.6f} AU")
    print(f"{'VELOCITY (vx,vy,vz) RMSE':<20} {vel_rmse:>12.6f} AU/yr")

    print(f"\n--- Individual Member Test RMSE ---")
    for i in range(len(individual)):
        print(
            f"  Member {i}: overall RMSE={np.sqrt(np.mean((individual[i] - y_test) ** 2)):.6f}, "
            f"pos RMSE={np.sqrt(np.mean((individual[i, :, :3] - y_test[:, :3]) ** 2)):.6f}, "
            f"vel RMSE={np.sqrt(np.mean((individual[i, :, 3:] - y_test[:, 3:]) ** 2)):.6f}"
        )

    report = uncertainty_report(individual)
    diag = disagreement_vs_error(individual, y_test)
    print(f"\n--- Uncertainty vs Error Diagnostic ---")
    print(f"Overall std vs abs error correlation: {diag['overall_std_vs_abs_error_correlation']:.4f}")
    print(f"Calibrated: {diag['calibrated']}")
    print(f"Overall ensemble std: {report.overall_std:.6f}")
    for col in OUTPUT_COLS:
        d = diag["per_dimension"][col]
        print(
            f"  {col}: corr={d['std_vs_abs_error_correlation']:.4f}, "
            f"mean_std={d['mean_std']:.6f}, mean_abs_error={d['mean_abs_error']:.6f}"
        )

    eval_results = {
        "label": label,
        "n_test_examples": int(len(test_df)),
        "ensemble_size": 5,
        "device": str(ensemble.device),
        "test_rmse": {col: float(rmse[j]) for j, col in enumerate(OUTPUT_COLS)},
        "test_mae": {col: float(mae[j]) for j, col in enumerate(OUTPUT_COLS)},
        "test_mse": {col: float(mse[j]) for j, col in enumerate(OUTPUT_COLS)},
        "overall_rmse": overall_rmse,
        "overall_mae": overall_mae,
        "overall_mse": overall_mse,
        "position_rmse": pos_rmse,
        "velocity_rmse": vel_rmse,
        "uncertainty": {
            "overall_std": float(report.overall_std),
            "per_dimension": report.per_dimension,
        },
        "disagreement_vs_error": diag,
        "calibrated": False,
    }
    return eval_results, test_df, mean_pred, y_test, individual


def persistence_rmse(X_test, y_test):
    """Persistence baseline: future state = initial state."""
    # Initial state = first 6 features
    init_state = X_test[:, :6]
    abs_error = np.abs(init_state - y_test)
    mse = np.mean((init_state - y_test) ** 2, axis=0)
    rmse = np.sqrt(mse)
    mae = np.mean(abs_error, axis=0)
    overall_rmse = float(np.sqrt(np.mean((init_state - y_test) ** 2)))
    overall_mae = float(np.mean(abs_error))
    pos_rmse = float(np.sqrt(np.mean((init_state[:, :3] - y_test[:, :3]) ** 2)))
    vel_rmse = float(np.sqrt(np.mean((init_state[:, 3:] - y_test[:, 3:]) ** 2)))
    return rmse, mae, mse, overall_rmse, overall_mae, pos_rmse, vel_rmse


def main():
    results = {}

    # 1. Evaluate expanded ensemble on expanded test set
    expanded_results, expanded_test_df, expanded_pred, expanded_y_test, expanded_individual = eval_ensemble_on_dataset(
        EXPANDED_DATASET_DIR, EXPANDED_CKPT_DIR, "EXPANDED ENSEMBLE (run_expanded_42)"
    )

    # 2. Persistence baseline on expanded test set
    X_expanded_test = expanded_test_df[X_COLS].to_numpy(dtype=float)
    y_expanded_test = expanded_test_df[Y_COLS].to_numpy(dtype=float)
    (pr_rmse, pr_mae, pr_mse, pr_overall_rmse, pr_overall_mae, pr_pos_rmse, pr_vel_rmse) = persistence_rmse(
        X_expanded_test, y_expanded_test
    )
    print(f"\n=== PERSISTENCE BASELINE on EXPANDED TEST SET ===")
    print(f"OVERALL RMSE: {pr_overall_rmse:.6f}  MAE: {pr_overall_mae:.6f}")
    print(f"POSITION RMSE: {pr_pos_rmse:.6f} AU")
    print(f"VELOCITY RMSE: {pr_vel_rmse:.6f} AU/yr")

    # 3. Evaluate original ensemble on expanded test set (cross-dataset eval)
    original_results, _, _, _, _ = eval_ensemble_on_dataset(
        EXPANDED_DATASET_DIR, ORIGINAL_CKPT_DIR, "ORIGINAL ENSEMBLE (run_42) on EXPANDED TEST SET"
    )

    # 4. Persistence baseline on original test set
    original_dataset = load_dataset(ORIGINAL_DATASET_DIR)
    original_test_df = original_dataset.test
    X_orig_test = original_test_df[X_COLS].to_numpy(dtype=float)
    y_orig_test = original_test_df[Y_COLS].to_numpy(dtype=float)
    (pr2_rmse, pr2_mae, pr2_mse, pr2_overall_rmse, pr2_overall_mae, pr2_pos_rmse, pr2_vel_rmse) = persistence_rmse(
        X_orig_test, y_orig_test
    )
    print(f"\n=== PERSISTENCE BASELINE on ORIGINAL TEST SET ===")
    print(f"OVERALL RMSE: {pr2_overall_rmse:.6f}  MAE: {pr2_overall_mae:.6f}")
    print(f"POSITION RMSE: {pr2_pos_rmse:.6f} AU")
    print(f"VELOCITY RMSE: {pr2_vel_rmse:.6f} AU/yr")

    # Summary comparison
    print(f"\n{'='*70}")
    print(f"SUMMARY COMPARISON")
    print(f"{'='*70}")
    print(f"{'Metric':<35} {'Expanded ML':>12} {'Original ML':>12} {'Persistence':>12}")
    print(f"{'Overall RMSE':<35} {expanded_results['overall_rmse']:>12.6f} {original_results['overall_rmse']:>12.6f} {pr_overall_rmse:>12.6f}")
    print(f"{'Position RMSE (AU)':<35} {expanded_results['position_rmse']:>12.6f} {original_results['position_rmse']:>12.6f} {pr_pos_rmse:>12.6f}")
    print(f"{'Velocity RMSE (AU/yr)':<35} {expanded_results['velocity_rmse']:>12.6f} {original_results['velocity_rmse']:>12.6f} {pr_vel_rmse:>12.6f}")
    print(f"{'Ensemble Std':<35} {expanded_results['uncertainty']['overall_std']:>12.6f} {original_results['uncertainty']['overall_std']:>12.6f} {'N/A':>12}")
    print(f"{'Std vs Abs Err Corr':<35} {expanded_results['disagreement_vs_error']['overall_std_vs_abs_error_correlation']:>12.4f} {original_results['disagreement_vs_error']['overall_std_vs_abs_error_correlation']:>12.4f} {'N/A':>12}")

    # Save results
    comparison = {
        "expanded_ensemble": expanded_results,
        "original_ensemble_on_expanded": original_results,
        "persistence_on_expanded": {
            "overall_rmse": pr_overall_rmse,
            "overall_mae": pr_overall_mae,
            "position_rmse": pr_pos_rmse,
            "velocity_rmse": pr_vel_rmse,
            "per_dimension_rmse": {col: float(pr_rmse[j]) for j, col in enumerate(OUTPUT_COLS)},
        },
        "persistence_on_original": {
            "overall_rmse": pr2_overall_rmse,
            "overall_mae": pr2_overall_mae,
            "position_rmse": pr2_pos_rmse,
            "velocity_rmse": pr2_vel_rmse,
            "per_dimension_rmse": {col: float(pr2_rmse[j]) for j, col in enumerate(OUTPUT_COLS)},
        },
    }

    out_path = EXPANDED_CKPT_DIR / "evaluation_comparison.json"
    out_path.write_text(json.dumps(comparison, indent=2))
    print(f"\nComparison saved to {out_path}")

    print(f"\n✓ Batch 2.2 evaluation complete.")
    print(f"  Expanded ensemble overall RMSE:  {expanded_results['overall_rmse']:.6f}")
    print(f"  Original ensemble on expanded:   {original_results['overall_rmse']:.6f}")
    print(f"  Persistence on expanded:         {pr_overall_rmse:.6f}")
    print(f"  ML / Persistence ratio:          {expanded_results['overall_rmse']/pr_overall_rmse:.3f}")


if __name__ == "__main__":
    main()
