"""Evaluate the trained 5-member ensemble on the held-out test split."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from orbit_discovery.component4.deep_ensemble import DeepEnsemble
from orbit_discovery.component4.uncertainty import uncertainty_report, disagreement_vs_error
from orbit_discovery.component4.dataset import load_dataset

REPO = Path(__file__).resolve().parent
DATASET_DIR = REPO / "data" / "c4" / "datasets" / "c4_dev_3000_seed42"
CKPT_DIR = REPO / "data" / "c4" / "models" / "deep_ensemble" / "run_42"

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


def main() -> None:
    dataset = load_dataset(DATASET_DIR)
    test_df = dataset.test

    X_test = test_df[X_COLS].to_numpy(dtype=float)
    y_test = test_df[Y_COLS].to_numpy(dtype=float)

    print(f"Test set: {len(test_df)} examples")

    ensemble = DeepEnsemble.load(CKPT_DIR, device="cuda")
    print(f"Loaded ensemble: {len(ensemble.members)} members, device={ensemble.device}")

    pred = ensemble.predict(X_test)
    individual = pred.individual_predictions
    mean_pred = pred.ensemble_mean

    abs_error = np.abs(mean_pred - y_test)
    mse = np.mean((mean_pred - y_test) ** 2, axis=0)
    rmse = np.sqrt(mse)
    mae = np.mean(abs_error, axis=0)

    print("\n=== Ensemble Mean Test Errors (physical units) ===")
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

    print("\n=== Individual Member Test RMSE ===")
    for i in range(5):
        print(
            f"  Member {i}: overall RMSE={np.sqrt(np.mean((individual[i] - y_test) ** 2)):.6f}, "
            f"pos RMSE={np.sqrt(np.mean((individual[i, :, :3] - y_test[:, :3]) ** 2)):.6f}, "
            f"vel RMSE={np.sqrt(np.mean((individual[i, :, 3:] - y_test[:, 3:]) ** 2)):.6f}"
        )

    report = uncertainty_report(individual)
    diag = disagreement_vs_error(individual, y_test)
    print(f"\n=== Uncertainty vs Error Diagnostic ===")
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
    out_path = CKPT_DIR / "evaluation_results.json"
    out_path.write_text(json.dumps(eval_results, indent=2))
    print(f"\nEvaluation results saved to {out_path}")


if __name__ == "__main__":
    main()
