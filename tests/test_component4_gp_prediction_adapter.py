"""Tests for Component 4 Batch 4 Step 2 — GP prediction adapter.

Covers:

- Loading all six targets for a given seed.
- Loading all three supported seed configurations (42, 101, 202).
- Correct checkpoint/configuration pairing.
- Correct normalization.
- Raw predictive variance.
- Calibrated predictive variance.
- Correct variance scaling.
- Correct uncertainty kind and calibrated flag.
- Missing calibration rejection.
- Seed mismatch rejection.
- Invalid input rejection.
- Negative/non-finite variance rejection.
- Output order and physical units.
- Batch-size handling.
- Real-checkpoint smoke test for each available seed.
- Checkpoint configuration findings (inducing point count, kernel).

Uses mocks for unit tests where appropriate; does not require full
checkpoint loading for every unit test.  Includes limited real-checkpoint
smoke tests against the preserved GP checkpoints and calibration artifacts.
No retraining.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from orbit_discovery.component4.data_generation import TARGET_COLUMNS
from orbit_discovery.component4.gp_models import GPConfig
from orbit_discovery.component4.gp_prediction_adapter import GPpredictionAdapter
from orbit_discovery.component4.preprocessing import load_normalization
from orbit_discovery.component4.six_output_gp import SixOutputGP
from orbit_discovery.component4.uncertainty_calibration import (
    CalibrationParams,
    OUTPUT_ORDER,
    VarianceScalingParams,
)
from orbit_discovery.component4.unified_prediction import (
    DEFAULT_OUTPUT_ORDER,
    DEFAULT_OUTPUT_UNITS,
    ModelKind,
    N_OUTPUTS,
    UnifiedPredictionError,
    UnifiedPredictionResult,
    UncertaintyKind,
    validate_prediction_result,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
GP_CHECKPOINT_ROOT = REPO_ROOT / "data" / "c4" / "models" / "gp_six_output"
GP_CALIBRATION_DIR = REPO_ROOT / "data" / "c4" / "calibration"
GP_NORMALIZATION_PATH = (
    REPO_ROOT / "data" / "c4" / "datasets" / "c4_expanded_20000_seed42" / "normalization.json"
)

SUPPORTED_SEEDS = (42, 101, 202)


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------


def _make_fake_six_output_gp(variance: np.ndarray, mean: np.ndarray | None = None):
    """Build a fake SixOutputGP with controllable mean/variance outputs."""
    variance = np.asarray(variance, dtype=float)
    if mean is None:
        mean = np.zeros(variance.shape)

    class _FakeSixOutputGP:
        def __init__(self):
            self.models = {}
            self.likelihoods = {}

        def predict(self, inputs, normalization=None, device="cpu"):
            n = inputs.shape[0]
            return {
                "mean": mean[:n] if mean.shape[0] >= n else np.tile(mean, (n, 1)),
                "variance": variance[:n]
                if variance.shape[0] >= n
                else np.tile(variance, (n, 1)),
                "std": np.sqrt(np.maximum(variance[:n], 0.0)),
                "mean_normalized": np.zeros((n, N_OUTPUTS)),
                "variance_normalized": np.zeros((n, N_OUTPUTS)),
                "std_normalized": np.zeros((n, N_OUTPUTS)),
            }

    return _FakeSixOutputGP()


def _make_normalization(scales=None):
    if scales is None:
        scales = {o: 2.0 for o in OUTPUT_ORDER}
    targets = {output: {"mean": 0.0, "std": scales[output]} for output in OUTPUT_ORDER}
    features = {col: {"mean": 0.0, "std": 1.0} for col in [
        "state_rx_au", "state_ry_au", "state_rz_au",
        "state_vx_au_per_year", "state_vy_au_per_year",
        "state_vz_au_per_year", "dt_years",
    ]}
    return {"method": "standardization", "features": features, "targets": targets}


def _make_calibration(seed=42, factors=None):
    if factors is None:
        factors = {o: 1.0 for o in OUTPUT_ORDER}
    vs = {
        output: VarianceScalingParams(
            output=output,
            unit="AU" if output.startswith("target_") and output.split("_")[1] in ("x", "y", "z") else "AU/year",
            calibration_factor=factors[output],
            fitted_on="test",
            n_examples=10,
            method="variance_scaling",
        )
        for output in OUTPUT_ORDER
    }
    return CalibrationParams(
        seed=seed,
        fitting_trajectory_ids=[],
        evaluation_trajectory_ids=[],
        dataset_name="test",
        dataset_split="val",
        variance_scaling=vs,
        conformal={},
        output_units={o: "AU" for o in OUTPUT_ORDER},
        creation_metadata={},
    )


def _make_adapter_with_mock_gp(variance, seed=42, calibration=None):
    """Build an adapter whose gp_model and normalization are mocked."""
    adapter = GPpredictionAdapter.__new__(GPpredictionAdapter)
    adapter.model_seed = seed
    adapter.checkpoint_dir = Path("mock/checkpoint")
    adapter.calibration_dir = None
    adapter.normalization_path = Path("mock/normalization.json")
    adapter.device = "cpu"
    adapter.gp_model = _make_fake_six_output_gp(variance)
    adapter.normalization = _make_normalization()
    adapter.calibration = calibration
    adapter.inducing_point_count = 256
    adapter.kernel_type = "matern52"
    return adapter


# ----------------------------------------------------------------------
# 1. Loading all six targets
# ----------------------------------------------------------------------


def test_adapter_uses_six_target_columns():
    assert len(TARGET_COLUMNS) == N_OUTPUTS == 6
    assert TARGET_COLUMNS == [
        "target_x_au", "target_y_au", "target_z_au",
        "target_vx_au_per_year", "target_vy_au_per_year", "target_vz_au_per_year",
    ]


# ----------------------------------------------------------------------
# 2. Raw predictive variance
# ----------------------------------------------------------------------


def test_adapter_raw_variance_mode():
    adapter = _make_adapter_with_mock_gp(variance=np.ones((3, 6)) * 4.0)
    result = adapter.predict(
        np.zeros((3, 7)), uncertainty_kind=UncertaintyKind.PREDICTIVE_VARIANCE
    )
    assert result.model_kind is ModelKind.GP
    assert result.uncertainty_kind is UncertaintyKind.PREDICTIVE_VARIANCE
    assert result.uncertainty_calibrated is False
    assert result.uncertainty is not None
    np.testing.assert_allclose(result.uncertainty, np.ones((3, 6)) * 4.0)


def test_adapter_calibrated_variance_mode_applies_scaling():
    adapter = _make_adapter_with_mock_gp(
        variance=np.ones((2, 6)) * 4.0, calibration=_make_calibration(
            seed=42, factors={o: 2.0 for o in OUTPUT_ORDER}
        )
    )
    result = adapter.predict(
        np.zeros((2, 7)),
        uncertainty_kind=UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE,
    )
    assert result.uncertainty_kind is UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE
    assert result.uncertainty_calibrated is True
    # var_cal = factor * var_original = 2.0 * 4.0 = 8.0
    assert result.uncertainty is not None
    np.testing.assert_allclose(result.uncertainty, np.ones((2, 6)) * 8.0)


def test_adapter_calibrated_variance_units_physical():
    # Position variance units AU^2, velocity (AU/year)^2 — verified through
    # the variance scaling not mutating units and output_units metadata.
    adapter = _make_adapter_with_mock_gp(
        variance=np.ones((1, 6)), calibration=_make_calibration(seed=42)
    )
    result = adapter.predict(
        np.zeros((1, 7)),
        uncertainty_kind=UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE,
    )
    assert result.output_units == DEFAULT_OUTPUT_UNITS


# ----------------------------------------------------------------------
# 3. Correct uncertainty kind and calibrated flag
# ----------------------------------------------------------------------


def test_adapter_none_kind_returns_none_uncertainty():
    adapter = _make_adapter_with_mock_gp(variance=np.ones((1, 6)))
    result = adapter.predict(
        np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.NONE
    )
    assert result.uncertainty is None
    assert result.uncertainty_kind is UncertaintyKind.NONE
    assert result.uncertainty_calibrated is False


def test_adapter_model_kind_is_gp():
    adapter = _make_adapter_with_mock_gp(variance=np.ones((1, 6)))
    result = adapter.predict(
        np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.PREDICTIVE_VARIANCE
    )
    assert result.model_kind is ModelKind.GP


# ----------------------------------------------------------------------
# 4. Missing calibration rejection
# ----------------------------------------------------------------------


def test_adapter_calibrated_mode_without_calibration_raises():
    adapter = _make_adapter_with_mock_gp(
        variance=np.ones((1, 6)), calibration=None
    )
    with pytest.raises(UnifiedPredictionError, match="no calibration artifact"):
        adapter.predict(
            np.zeros((1, 7)),
            uncertainty_kind=UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE,
        )


def test_adapter_missing_calibration_file_raises():
    if not GP_CHECKPOINT_ROOT.is_dir():
        pytest.skip("GP checkpoint root not found")
    # Loading with an existing calibration dir succeeds (no error).
    adapter = GPpredictionAdapter(
        model_seed=42,
        checkpoint_dir=GP_CHECKPOINT_ROOT,
        calibration_dir=GP_CALIBRATION_DIR,
        normalization_path=GP_NORMALIZATION_PATH,
    )
    adapter._load()
    assert adapter.calibration is not None
    # A missing calibration dir path raises when calibrated requested.
    adapter2 = GPpredictionAdapter(
        model_seed=42,
        checkpoint_dir=GP_CHECKPOINT_ROOT,
        calibration_dir=Path("nonexistent_cal_dir"),
        normalization_path=GP_NORMALIZATION_PATH,
    )
    with pytest.raises(FileNotFoundError, match="Calibration artifact not found"):
        adapter2._load()


# ----------------------------------------------------------------------
# 5. Seed mismatch rejection
# ----------------------------------------------------------------------


def test_adapter_seed_mismatch_rejected():
    calibration = _make_calibration(seed=101)  # different seed
    adapter = _make_adapter_with_mock_gp(
        variance=np.ones((1, 6)), seed=42, calibration=calibration
    )
    with pytest.raises(UnifiedPredictionError, match="does not match"):
        adapter.predict(
            np.zeros((1, 7)),
            uncertainty_kind=UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE,
        )


# ----------------------------------------------------------------------
# 6. Invalid input rejection
# ----------------------------------------------------------------------


def test_adapter_rejects_wrong_input_shape():
    adapter = _make_adapter_with_mock_gp(variance=np.ones((1, 6)))
    with pytest.raises(UnifiedPredictionError):
        adapter.predict(np.zeros(6), uncertainty_kind=UncertaintyKind.NONE)
    with pytest.raises(UnifiedPredictionError):
        adapter.predict(np.zeros((3, 6)), uncertainty_kind=UncertaintyKind.NONE)
    with pytest.raises(UnifiedPredictionError):
        adapter.predict(np.zeros((2, 3, 7)), uncertainty_kind=UncertaintyKind.NONE)


def test_adapter_rejects_non_finite_input():
    adapter = _make_adapter_with_mock_gp(variance=np.ones((1, 6)))
    bad = np.zeros((1, 7))
    bad[0, 0] = float("nan")
    with pytest.raises(UnifiedPredictionError):
        adapter.predict(bad, uncertainty_kind=UncertaintyKind.NONE)


def test_adapter_rejects_empty_batch():
    adapter = _make_adapter_with_mock_gp(variance=np.ones((1, 6)))
    with pytest.raises(UnifiedPredictionError):
        adapter.predict(np.zeros((0, 7)), uncertainty_kind=UncertaintyKind.NONE)


# ----------------------------------------------------------------------
# 7. Negative/non-finite variance rejection
# ----------------------------------------------------------------------


def test_adapter_rejects_negative_variance():
    adapter = _make_adapter_with_mock_gp(
        variance=-np.ones((1, 6)) * 0.5
    )
    with pytest.raises(UnifiedPredictionError, match="negative"):
        adapter.predict(np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.NONE)


def test_adapter_rejects_non_finite_variance():
    adapter = _make_adapter_with_mock_gp(
        variance=np.full((1, 6), float("nan"))
    )
    with pytest.raises(UnifiedPredictionError, match="non-finite"):
        adapter.predict(np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.NONE)


# ----------------------------------------------------------------------
# 8. Output order and physical units
# ----------------------------------------------------------------------


def test_adapter_output_order_and_units():
    adapter = _make_adapter_with_mock_gp(variance=np.ones((1, 6)))
    result = adapter.predict(
        np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.PREDICTIVE_VARIANCE
    )
    assert result.output_order == DEFAULT_OUTPUT_ORDER
    assert result.output_units == DEFAULT_OUTPUT_UNITS


# ----------------------------------------------------------------------
# 9. Batch-size handling
# ----------------------------------------------------------------------


@pytest.mark.parametrize("batch_size", [1, 4, 16, 64])
def test_adapter_handles_various_batch_sizes(batch_size):
    adapter = _make_adapter_with_mock_gp(variance=np.ones((batch_size, 6)))
    result = adapter.predict(
        np.zeros((batch_size, 7)), uncertainty_kind=UncertaintyKind.NONE
    )
    assert result.mean.shape == (batch_size, N_OUTPUTS)


# ----------------------------------------------------------------------
# 10. validate_prediction_result integration
# ----------------------------------------------------------------------


def test_adapter_result_passes_validation():
    adapter = _make_adapter_with_mock_gp(variance=np.ones((1, 6)))
    result = adapter.predict(
        np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.PREDICTIVE_VARIANCE
    )
    validate_prediction_result(result)


def test_adapter_result_is_frozen():
    adapter = _make_adapter_with_mock_gp(variance=np.ones((1, 6)))
    result = adapter.predict(
        np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.PREDICTIVE_VARIANCE
    )
    with pytest.raises(FrozenInstanceError):
        result.mean = np.zeros((1, N_OUTPUTS))


def test_adapter_result_arrays_read_only():
    adapter = _make_adapter_with_mock_gp(variance=np.ones((1, 6)))
    result = adapter.predict(
        np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.PREDICTIVE_VARIANCE
    )
    assert not result.mean.flags.writeable
    assert not result.uncertainty.flags.writeable


# ----------------------------------------------------------------------
# 11. Unsupported uncertainty kinds rejected
# ----------------------------------------------------------------------


def test_adapter_rejects_mlp_uncertainty_kind():
    adapter = _make_adapter_with_mock_gp(variance=np.ones((1, 6)))
    with pytest.raises(UnifiedPredictionError):
        adapter.predict(
            np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT
        )


# ----------------------------------------------------------------------
# 12. Checkpoint configuration findings (unit-level)
# ----------------------------------------------------------------------


def test_adapter_records_inducing_point_count_and_kernel():
    adapter = _make_adapter_with_mock_gp(variance=np.ones((1, 6)))
    assert adapter.inducing_point_count == 256
    assert adapter.kernel_type == "matern52"


# ----------------------------------------------------------------------
# 13. Real-checkpoint smoke tests
# ----------------------------------------------------------------------


def _real_gp_checkpoint_available(seed: int) -> bool:
    return (GP_CHECKPOINT_ROOT / f"seed_{seed}").is_dir()


@pytest.mark.parametrize("seed", SUPPORTED_SEEDS)
def test_real_gp_checkpoint_loads_all_six_targets(seed):
    """Smoke test: load all six GP targets for a real checkpoint seed.

    Skips if the checkpoint directory for that seed is absent.
    """
    if not _real_gp_checkpoint_available(seed):
        pytest.skip(f"GP checkpoint seed_{seed} not found")
    adapter = GPpredictionAdapter.load(
        model_seed=seed,
        checkpoint_dir=GP_CHECKPOINT_ROOT,
        normalization_path=GP_NORMALIZATION_PATH,
        device="cpu",
    )
    assert adapter.is_loaded
    assert adapter.gp_model is not None
    assert adapter.inducing_point_count == 256
    assert adapter.kernel_type == "matern52"
    # All six targets loaded.
    for target in TARGET_COLUMNS:
        assert target in adapter.gp_model.models
        assert target in adapter.gp_model.likelihoods


@pytest.mark.parametrize("seed", SUPPORTED_SEEDS)
def test_real_gp_prediction_raw_variance(seed):
    """Real-checkpoint prediction with raw variance, finite and shaped."""
    if not _real_gp_checkpoint_available(seed):
        pytest.skip(f"GP checkpoint seed_{seed} not found")
    adapter = GPpredictionAdapter.load(
        model_seed=seed,
        checkpoint_dir=GP_CHECKPOINT_ROOT,
        normalization_path=GP_NORMALIZATION_PATH,
        device="cpu",
    )
    inputs = np.zeros((2, 7))
    result = adapter.predict(
        inputs, uncertainty_kind=UncertaintyKind.PREDICTIVE_VARIANCE
    )
    assert result.mean.shape == (2, N_OUTPUTS)
    assert result.uncertainty is not None
    assert result.uncertainty.shape == (2, N_OUTPUTS)
    assert np.all(np.isfinite(result.mean))
    assert np.all(np.isfinite(result.uncertainty))
    assert np.all(result.uncertainty >= 0.0)
    assert result.model_kind is ModelKind.GP
    assert result.uncertainty_kind is UncertaintyKind.PREDICTIVE_VARIANCE
    assert result.uncertainty_calibrated is False
    assert result.metadata["model_seed"] == seed


@pytest.mark.parametrize("seed", SUPPORTED_SEEDS)
def test_real_gp_prediction_calibrated_variance(seed):
    """Real-checkpoint prediction with calibrated variance.

    Skips if checkpoint or calibration artifact for that seed is absent.
    """
    cal_path = GP_CALIBRATION_DIR / f"seed_{seed}" / "calibration.json"
    if not _real_gp_checkpoint_available(seed) or not cal_path.exists():
        pytest.skip(f"GP checkpoint or calibration for seed_{seed} not found")
    adapter = GPpredictionAdapter.load(
        model_seed=seed,
        checkpoint_dir=GP_CHECKPOINT_ROOT,
        calibration_dir=GP_CALIBRATION_DIR,
        normalization_path=GP_NORMALIZATION_PATH,
        device="cpu",
    )
    assert adapter.calibration is not None
    assert adapter.calibration.seed == seed
    inputs = np.zeros((2, 7))
    result = adapter.predict(
        inputs, uncertainty_kind=UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE
    )
    assert result.mean.shape == (2, N_OUTPUTS)
    assert result.uncertainty is not None
    assert result.uncertainty.shape == (2, N_OUTPUTS)
    assert np.all(np.isfinite(result.mean))
    assert np.all(np.isfinite(result.uncertainty))
    assert np.all(result.uncertainty >= 0.0)
    assert result.uncertainty_kind is UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE
    assert result.uncertainty_calibrated is True


def test_real_gp_metadata_records_checkpoint_config():
    """Metadata records inducing point count and kernel from checkpoint."""
    if not _real_gp_checkpoint_available(42):
        pytest.skip("GP checkpoint seed_42 not found")
    adapter = GPpredictionAdapter.load(
        model_seed=42,
        checkpoint_dir=GP_CHECKPOINT_ROOT,
        normalization_path=GP_NORMALIZATION_PATH,
        device="cpu",
    )
    result = adapter.predict(
        np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.NONE
    )
    assert result.metadata["inducing_point_count"] == 256
    assert result.metadata["kernel_type"] == "matern52"
    assert result.metadata["model_seed"] == 42


# ----------------------------------------------------------------------
# 14. Regression: construct real GPConfig from checkpoint
# ----------------------------------------------------------------------


def test_gp_config_matches_checkpoint_configuration():
    """GPConfig built from checkpoint config matches actual checkpoint."""
    if not _real_gp_checkpoint_available(42):
        pytest.skip("GP checkpoint seed_42 not found")
    config_path = GP_CHECKPOINT_ROOT / "seed_42" / TARGET_COLUMNS[0] / "config.json"
    import json
    with config_path.open("r", encoding="utf-8") as f:
        ckpt = json.load(f)
    config = GPConfig(
        input_dim=7,
        inducing_point_count=int(ckpt["inducing_point_count"]),
        kernel_type=str(ckpt["kernel_type"]),
        ard=bool(ckpt.get("ard", True)),
        seed=42,
    )
    assert config.input_dim == 7
    assert config.inducing_point_count == 256
    assert config.kernel_type == "matern52"
    assert config.ard is True
    assert config.seed == 42


def test_normalization_file_loads():
    """Real normalization file loads and has expected structure."""
    if not GP_NORMALIZATION_PATH.exists():
        pytest.skip("Normalization file not found")
    norm = load_normalization(GP_NORMALIZATION_PATH)
    assert "features" in norm and "targets" in norm
    for output in OUTPUT_ORDER:
        assert output in norm["targets"]
        assert "mean" in norm["targets"][output]
        assert "std" in norm["targets"][output]
