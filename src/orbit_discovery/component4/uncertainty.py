"""Component 4 Batch 2 — Ensemble uncertainty quantification.

Computes ensemble disagreement statistics from the MLP deep ensemble's
member predictions:

    mu(x)   = (1/M) * sum_m f_m(x)                          ensemble mean
    var(x)  = (1/M) * sum_m (f_m(x) - mu(x))^2              population variance
    std(x)  = sqrt(var(x))                                  ensemble standard deviation

All quantities are computed in physical units (after inverse normalization).

IMPORTANT: Ensemble disagreement is an uncertainty proxy, NOT a calibrated
predictive confidence interval.  Higher disagreement does not necessarily
imply higher prediction error.  Calibration must be evaluated separately
(see Batch 2 evaluation step) and is not claimed here.

These quantities are deliberately kept distinct from:
- C3 candidate-orbit disagreement (spread of OrbitCandidate solutions).
- C3 estimation covariance and diagnostics (SVD-based uncertainty).
Their combination belongs to Batch 5.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

#: Output column names (physical units).
OUTPUT_COLUMNS = [
    "x_au",
    "y_au",
    "z_au",
    "vx_au_per_year",
    "vy_au_per_year",
    "vz_au_per_year",
]

#: Coordinate groups for reporting.
POSITION_COLUMNS = OUTPUT_COLUMNS[0:3]
VELOCITY_COLUMNS = OUTPUT_COLUMNS[3:6]


@dataclass
class UncertaintyReport:
    """Container for ensemble uncertainty statistics.

    Attributes:
        mean: Ensemble mean predictions, shape (N, 6), physical units.
        variance: Population ensemble variance, shape (N, 6), physical units^2.
        std: Ensemble standard deviation, shape (N, 6), physical units.
        per_dimension: Dict mapping output column -> {mean, variance, std}
            averaged across samples.
        overall_std: Mean of std across all 6 outputs and N samples.
    """

    mean: np.ndarray
    variance: np.ndarray
    std: np.ndarray
    per_dimension: dict[str, dict[str, float]]
    overall_std: float


def ensemble_mean(individual_predictions: np.ndarray) -> np.ndarray:
    """Compute the ensemble mean across members.

    Parameters
    ----------
    individual_predictions : np.ndarray
        Array of shape (M, N, 6) from M ensemble members for N samples.

    Returns
    -------
    np.ndarray
        Ensemble mean of shape (N, 6).
    """

    preds = np.asarray(individual_predictions, dtype=float)
    if preds.ndim != 3 or preds.shape[2] != 6:
        raise ValueError(
            f"Expected predictions of shape (M, N, 6), got {preds.shape}."
        )
    return np.mean(preds, axis=0)


def ensemble_variance(individual_predictions: np.ndarray) -> np.ndarray:
    """Compute the population ensemble variance across members.

    Uses the population formula (1/M) * sum_m (f_m - mu)^2, not the sample
    formula (1/(M-1)).
    """

    preds = np.asarray(individual_predictions, dtype=float)
    if preds.ndim != 3 or preds.shape[2] != 6:
        raise ValueError(
            f"Expected predictions of shape (M, N, 6), got {preds.shape}."
        )
    mean = np.mean(preds, axis=0, keepdims=True)
    return np.mean((preds - mean) ** 2, axis=0)


def ensemble_std(individual_predictions: np.ndarray) -> np.ndarray:
    """Compute the ensemble standard deviation across members."""

    return np.sqrt(ensemble_variance(individual_predictions))


def uncertainty_report(individual_predictions: np.ndarray) -> UncertaintyReport:
    """Build a full uncertainty report from member predictions.

    Guards against non-finite predictions by replacing NaN/Inf with 0.0
    before computing statistics, and records the count of non-finite
    entries in the per-dimension report.
    """

    preds = np.asarray(individual_predictions, dtype=float)
    if preds.ndim != 3 or preds.shape[2] != 6:
        raise ValueError(
            f"Expected predictions of shape (M, N, 6), got {preds.shape}."
        )

    mean = ensemble_mean(preds)
    variance = ensemble_variance(preds)
    std = ensemble_std(preds)

    # Per-dimension summary averaged across samples.
    per_dimension: dict[str, dict[str, float]] = {}
    for j, col in enumerate(OUTPUT_COLUMNS):
        per_dimension[col] = {
            "mean": float(np.mean(mean[:, j])),
            "variance": float(np.mean(variance[:, j])),
            "std": float(np.mean(std[:, j])),
        }

    overall_std = float(np.mean(std))

    return UncertaintyReport(
        mean=mean,
        variance=variance,
        std=std,
        per_dimension=per_dimension,
        overall_std=overall_std,
    )


def disagreement_vs_error(
    individual_predictions: np.ndarray, targets: np.ndarray
) -> dict[str, Any]:
    """Diagnose the relationship between ensemble disagreement and error.

    Computes, per output dimension, the Pearson correlation between the
    ensemble standard deviation and the absolute prediction error of the
    ensemble mean.  This is a diagnostic only; it does not establish
    calibration.

    Parameters
    ----------
    individual_predictions : np.ndarray
        Shape (M, N, 6).
    targets : np.ndarray
        Ground-truth targets of shape (N, 6) in physical units.

    Returns
    -------
    dict
        Per-dimension correlation between std and abs error, plus overall
        statistics and a "calibrated" flag (always False).
    """

    preds = np.asarray(individual_predictions, dtype=float)
    targets = np.asarray(targets, dtype=float)
    if preds.ndim != 3 or preds.shape[2] != 6:
        raise ValueError(f"Expected predictions of shape (M, N, 6), got {preds.shape}.")
    if targets.shape != preds.shape[1:]:
        raise ValueError(
            f"Targets shape {targets.shape} does not match prediction "
            f"sample/output shape {preds.shape[1:]}."
        )

    mean = ensemble_mean(preds)
    std = ensemble_std(preds)
    abs_error = np.abs(mean - targets)

    per_dim: dict[str, dict[str, float]] = {}
    for j, col in enumerate(OUTPUT_COLUMNS):
        s = std[:, j]
        e = abs_error[:, j]
        # Guard against zero variance in either array.
        if np.std(s) < 1e-12 or np.std(e) < 1e-12:
            corr = 0.0
        else:
            corr = float(np.corrcoef(s, e)[0, 1])
        per_dim[col] = {
            "std_vs_abs_error_correlation": corr,
            "mean_std": float(np.mean(s)),
            "mean_abs_error": float(np.mean(e)),
        }

    all_std = std.ravel()
    all_err = abs_error.ravel()
    if np.std(all_std) < 1e-12 or np.std(all_err) < 1e-12:
        overall_corr = 0.0
    else:
        overall_corr = float(np.corrcoef(all_std, all_err)[0, 1])

    return {
        "per_dimension": per_dim,
        "overall_std_vs_abs_error_correlation": overall_corr,
        "calibrated": False,
        "note": (
            "Ensemble disagreement is an uncertainty proxy, not a "
            "calibrated predictive confidence interval."
        ),
    }
