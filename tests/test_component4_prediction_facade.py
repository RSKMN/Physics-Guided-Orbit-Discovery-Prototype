"""Tests for Component 4 Batch 4 Step 2 — Unified prediction facade.

Covers:

- MLP routing.
- GP routing.
- GP raw uncertainty routing.
- GP calibrated uncertainty routing.
- Correct result type.
- Correct metadata and provenance.
- Invalid model selection.
- Unsupported uncertainty combinations.
- Missing model artifacts.
- Validation of returned results.
- No silent uncertainty conversion.
- No model fusion (MLP and GP never combined).
- Real-checkpoint smoke test for each available seed.

Uses mocks for unit tests where appropriate; does not require full
checkpoint loading for every unit test.  No retraining.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from orbit_discovery.component4.gp_prediction_adapter import GPpredictionAdapter
from orbit_discovery.component4.mlp_prediction_adapter import MLPredictionAdapter
from orbit_discovery.component4.prediction_facade import UnifiedPredictionFacade
from orbit_discovery.component4.uncertainty_calibration import OUTPUT_ORDER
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
MLP_CHECKPOINT_DIR = REPO_ROOT / "data" / "c4" / "models" / "deep_ensemble" / "run_42"
GP_CHECKPOINT_ROOT = REPO_ROOT / "data" / "c4" / "models" / "gp_six_output"
GP_CALIBRATION_DIR = REPO_ROOT / "data" / "c4" / "calibration"
GP_NORMALIZATION_PATH = (
    REPO_ROOT / "data" / "c4" / "datasets" / "c4_expanded_20000_seed42" / "normalization.json"
)

SUPPORTED_SEEDS = (42, 101, 202)


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------


def _make_mlp_adapter_with_fixed_result(result):
    adapter = MLPredictionAdapter.__new__(MLPredictionAdapter)
    adapter.checkpoint_dir = Path("mock/mlp")
    adapter.device = "cpu"
    adapter.ensemble = SimpleNamespace(
        normalization_stats=None,
        dataset_dir=None,
        ensemble_size=5,
        _member_seeds=[42, 43, 44, 45, 46],
        predict=lambda inputs: SimpleNamespace(
            ensemble_mean=np.tile(result.mean, (inputs.shape[0], 1)),
            individual_predictions=np.tile(
                result.mean[np.newaxis, :, :], (5, inputs.shape[0], 1)
            ),
        ),
    )
    return adapter


def _make_gp_adapter_with_fixed_result(seed, result, calibration=None):
    adapter = GPpredictionAdapter.__new__(GPpredictionAdapter)
    adapter.model_seed = seed
    adapter.checkpoint_dir = Path("mock/gp")
    adapter.calibration_dir = None
    adapter.normalization_path = Path("mock/norm.json")
    adapter.device = "cpu"
    adapter.calibration = calibration
    adapter.gp_model = SimpleNamespace(
        models={t: object() for t in range(6)},
        likelihoods={t: object() for t in range(6)},
        predict=lambda inputs, normalization=None, device="cpu": {
            "mean": np.tile(result.mean, (inputs.shape[0], 1)),
            "variance": (
                np.tile(result.uncertainty, (inputs.shape[0], 1))
                if result.uncertainty is not None
                else np.zeros((inputs.shape[0], N_OUTPUTS))
            ),
            "std": np.zeros((inputs.shape[0], N_OUTPUTS)),
            "mean_normalized": np.zeros((inputs.shape[0], N_OUTPUTS)),
            "variance_normalized": np.zeros((inputs.shape[0], N_OUTPUTS)),
            "std_normalized": np.zeros((inputs.shape[0], N_OUTPUTS)),
        },
    )
    adapter.normalization = {}
    adapter.inducing_point_count = 256
    adapter.kernel_type = "matern52"
    return adapter


def _make_result(kind, mean=None, uncertainty=None, uncertainty_kind=None, calibrated=False):
    if mean is None:
        mean = np.zeros((1, N_OUTPUTS))
    if uncertainty is None:
        uncertainty = np.ones((1, N_OUTPUTS))
    if uncertainty_kind is None:
        uncertainty_kind = (
            UncertaintyKind.ENSEMBLE_DISAGREEMENT
            if kind is ModelKind.MLP
            else UncertaintyKind.PREDICTIVE_VARIANCE
        )
    return UnifiedPredictionResult(
        mean=mean,
        model_kind=kind,
        uncertainty_kind=uncertainty_kind,
        uncertainty=uncertainty,
        uncertainty_calibrated=calibrated,
        input_shape=(1, 7),
        output_order=DEFAULT_OUTPUT_ORDER,
        output_units=DEFAULT_OUTPUT_UNITS,
        metadata={"seed": 42},
    )


# ----------------------------------------------------------------------
# 1. MLP routing
# ----------------------------------------------------------------------


def test_facade_routes_to_mlp_adapter():
    expected = _make_result(ModelKind.MLP, uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT)
    mlp_adapter = _make_mlp_adapter_with_fixed_result(expected)
    facade = UnifiedPredictionFacade()
    facade.register_mlp_adapter(mlp_adapter)

    result = facade.predict(
        np.zeros((1, 7)), model_kind=ModelKind.MLP
    )
    assert isinstance(result, UnifiedPredictionResult)
    assert result.model_kind is ModelKind.MLP
    assert result.uncertainty_kind is UncertaintyKind.ENSEMBLE_DISAGREEMENT


def test_facade_mlp_explicit_ensemble_disagreement():
    expected = _make_result(ModelKind.MLP, uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT)
    mlp_adapter = _make_mlp_adapter_with_fixed_result(expected)
    facade = UnifiedPredictionFacade()
    facade.register_mlp_adapter(mlp_adapter)

    result = facade.predict(
        np.zeros((1, 7)),
        model_kind=ModelKind.MLP,
        uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT,
    )
    assert result.uncertainty_kind is UncertaintyKind.ENSEMBLE_DISAGREEMENT


def test_facade_mlp_uncalibrated_flag():
    expected = _make_result(ModelKind.MLP, uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT)
    mlp_adapter = _make_mlp_adapter_with_fixed_result(expected)
    facade = UnifiedPredictionFacade()
    facade.register_mlp_adapter(mlp_adapter)

    result = facade.predict(
        np.zeros((1, 7)), model_kind=ModelKind.MLP
    )
    assert result.uncertainty_calibrated is False


# ----------------------------------------------------------------------
# 2. GP routing
# ----------------------------------------------------------------------


def test_facade_routes_to_gp_adapter():
    expected = _make_result(ModelKind.GP, uncertainty_kind=UncertaintyKind.PREDICTIVE_VARIANCE)
    gp_adapter = _make_gp_adapter_with_fixed_result(42, expected)
    facade = UnifiedPredictionFacade()
    facade.register_gp_adapter(42, gp_adapter)

    result = facade.predict(
        np.zeros((1, 7)),
        model_kind=ModelKind.GP,
        model_seed=42,
    )
    assert isinstance(result, UnifiedPredictionResult)
    assert result.model_kind is ModelKind.GP


def test_facade_gp_raw_variance_routing():
    expected = _make_result(ModelKind.GP, uncertainty_kind=UncertaintyKind.PREDICTIVE_VARIANCE)
    gp_adapter = _make_gp_adapter_with_fixed_result(42, expected)
    facade = UnifiedPredictionFacade()
    facade.register_gp_adapter(42, gp_adapter)

    result = facade.predict(
        np.zeros((1, 7)),
        model_kind=ModelKind.GP,
        model_seed=42,
        uncertainty_kind=UncertaintyKind.PREDICTIVE_VARIANCE,
    )
    assert result.uncertainty_kind is UncertaintyKind.PREDICTIVE_VARIANCE
    assert result.uncertainty_calibrated is False


def test_facade_gp_calibrated_variance_routing():
    expected = _make_result(
        ModelKind.GP,
        uncertainty_kind=UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE,
        calibrated=True,
    )
    vs = {
        output: SimpleNamespace(calibration_factor=1.0) for output in OUTPUT_ORDER
    }
    calibration = SimpleNamespace(seed=101, variance_scaling=vs)
    gp_adapter = _make_gp_adapter_with_fixed_result(101, expected, calibration=calibration)
    facade = UnifiedPredictionFacade()
    facade.register_gp_adapter(101, gp_adapter)

    result = facade.predict(
        np.zeros((1, 7)),
        model_kind=ModelKind.GP,
        model_seed=101,
        uncertainty_kind=UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE,
    )
    assert result.uncertainty_kind is UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE
    assert result.uncertainty_calibrated is True


def test_facade_gp_requires_model_seed():
    facade = UnifiedPredictionFacade()
    with pytest.raises(UnifiedPredictionError, match="model_seed is required"):
        facade.predict(
            np.zeros((1, 7)),
            model_kind=ModelKind.GP,
        )


def test_facade_gp_unknown_seed_raises():
    facade = UnifiedPredictionFacade()
    with pytest.raises(UnifiedPredictionError, match="No GP adapter registered"):
        facade.predict(
            np.zeros((1, 7)),
            model_kind=ModelKind.GP,
            model_seed=999,
        )


# ----------------------------------------------------------------------
# 3. Correct result type and validation
# ----------------------------------------------------------------------


def test_facade_returns_unified_prediction_result():
    expected = _make_result(ModelKind.MLP, uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT)
    mlp_adapter = _make_mlp_adapter_with_fixed_result(expected)
    facade = UnifiedPredictionFacade()
    facade.register_mlp_adapter(mlp_adapter)

    result = facade.predict(np.zeros((1, 7)), model_kind=ModelKind.MLP)
    assert isinstance(result, UnifiedPredictionResult)
    validate_prediction_result(result)  # must not raise


def test_facade_result_is_frozen():
    expected = _make_result(ModelKind.MLP, uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT)
    mlp_adapter = _make_mlp_adapter_with_fixed_result(expected)
    facade = UnifiedPredictionFacade()
    facade.register_mlp_adapter(mlp_adapter)

    result = facade.predict(np.zeros((1, 7)), model_kind=ModelKind.MLP)
    with pytest.raises(FrozenInstanceError):
        result.mean = np.zeros((1, N_OUTPUTS))


def test_facade_result_arrays_read_only():
    expected = _make_result(ModelKind.MLP, uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT)
    mlp_adapter = _make_mlp_adapter_with_fixed_result(expected)
    facade = UnifiedPredictionFacade()
    facade.register_mlp_adapter(mlp_adapter)

    result = facade.predict(np.zeros((1, 7)), model_kind=ModelKind.MLP)
    assert not result.mean.flags.writeable


# ----------------------------------------------------------------------
# 4. Correct metadata and provenance
# ----------------------------------------------------------------------


def test_facade_mlp_metadata_records_model_kind():
    expected = _make_result(ModelKind.MLP, uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT)
    mlp_adapter = _make_mlp_adapter_with_fixed_result(expected)
    facade = UnifiedPredictionFacade()
    facade.register_mlp_adapter(mlp_adapter)

    result = facade.predict(np.zeros((1, 7)), model_kind=ModelKind.MLP)
    assert result.metadata["model_kind"] == "mlp"


def test_facade_gp_metadata_records_seed():
    expected = _make_result(ModelKind.GP, uncertainty_kind=UncertaintyKind.PREDICTIVE_VARIANCE)
    gp_adapter = _make_gp_adapter_with_fixed_result(202, expected)
    facade = UnifiedPredictionFacade()
    facade.register_gp_adapter(202, gp_adapter)

    result = facade.predict(
        np.zeros((1, 7)), model_kind=ModelKind.GP, model_seed=202
    )
    assert result.metadata["model_seed"] == 202


# ----------------------------------------------------------------------
# 5. Invalid model selection
# ----------------------------------------------------------------------


def test_facade_invalid_model_kind_raises():
    facade = UnifiedPredictionFacade()
    with pytest.raises(UnifiedPredictionError, match="Unsupported model kind"):
        facade.predict(
            np.zeros((1, 7)),
            model_kind="not_a_model",  # type: ignore[arg-type]
        )


def test_facade_mlp_adapter_not_registered_raises():
    facade = UnifiedPredictionFacade()
    with pytest.raises(UnifiedPredictionError, match="MLP adapter not registered"):
        facade.predict(np.zeros((1, 7)), model_kind=ModelKind.MLP)


# ----------------------------------------------------------------------
# 6. Unsupported uncertainty combinations
# ----------------------------------------------------------------------


def test_facade_mlp_rejects_gp_uncertainty_kind():
    mlp_adapter = _make_mlp_adapter_with_fixed_result(
        _make_result(ModelKind.MLP, uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT)
    )
    facade = UnifiedPredictionFacade()
    facade.register_mlp_adapter(mlp_adapter)

    with pytest.raises(UnifiedPredictionError):
        facade.predict(
            np.zeros((1, 7)),
            model_kind=ModelKind.MLP,
            uncertainty_kind=UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE,
        )


# ----------------------------------------------------------------------
# 7. Missing model artifacts
# ----------------------------------------------------------------------


def test_facade_gp_missing_adapter_raises():
    facade = UnifiedPredictionFacade()
    with pytest.raises(UnifiedPredictionError, match="No GP adapter registered"):
        facade.predict(
            np.zeros((1, 7)),
            model_kind=ModelKind.GP,
            model_seed=42,
        )


# ----------------------------------------------------------------------
# 8. No silent uncertainty conversion
# ----------------------------------------------------------------------


def test_facade_no_silent_uncertainty_conversion():
    """Requested GP calibrated mode is preserved; no silent fallback to raw."""
    expected = _make_result(
        ModelKind.GP,
        uncertainty_kind=UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE,
        calibrated=True,
    )
    calibration = SimpleNamespace(seed=42, variance_scaling={o: SimpleNamespace(calibration_factor=1.0) for o in OUTPUT_ORDER})
    gp_adapter = _make_gp_adapter_with_fixed_result(42, expected, calibration=calibration)
    facade = UnifiedPredictionFacade()
    facade.register_gp_adapter(42, gp_adapter)

    result = facade.predict(
        np.zeros((1, 7)),
        model_kind=ModelKind.GP,
        model_seed=42,
        uncertainty_kind=UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE,
    )
    assert result.uncertainty_kind is UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE
    assert result.uncertainty_calibrated is True


# ----------------------------------------------------------------------
# 9. No model fusion (MLP and GP never combined)
# ----------------------------------------------------------------------


def test_facade_no_model_fusion():
    """Calling predict once returns a single model's result, never fused."""
    mlp_expected = _make_result(ModelKind.MLP, uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT)
    gp_expected = _make_result(ModelKind.GP, uncertainty_kind=UncertaintyKind.PREDICTIVE_VARIANCE)

    mlp_adapter = _make_mlp_adapter_with_fixed_result(mlp_expected)
    gp_adapter = _make_gp_adapter_with_fixed_result(42, gp_expected)

    facade = UnifiedPredictionFacade()
    facade.register_mlp_adapter(mlp_adapter)
    facade.register_gp_adapter(42, gp_adapter)

    mlp_result = facade.predict(
        np.zeros((1, 7)), model_kind=ModelKind.MLP
    )
    gp_result = facade.predict(
        np.zeros((1, 7)), model_kind=ModelKind.GP, model_seed=42
    )

    assert mlp_result.model_kind is ModelKind.MLP
    assert gp_result.model_kind is ModelKind.GP
    # Results are independent; not averaged or fused.
    assert mlp_result.uncertainty_kind is UncertaintyKind.ENSEMBLE_DISAGREEMENT
    assert gp_result.uncertainty_kind is UncertaintyKind.PREDICTIVE_VARIANCE


# ----------------------------------------------------------------------
# 10. Input validation at facade level
# ----------------------------------------------------------------------


def test_facade_rejects_invalid_input_shape():
    expected = _make_result(ModelKind.MLP, uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT)
    mlp_adapter = _make_mlp_adapter_with_fixed_result(expected)
    facade = UnifiedPredictionFacade()
    facade.register_mlp_adapter(mlp_adapter)

    with pytest.raises(UnifiedPredictionError):
        facade.predict(np.zeros(6), model_kind=ModelKind.MLP)
    with pytest.raises(UnifiedPredictionError):
        facade.predict(np.zeros((3, 6)), model_kind=ModelKind.MLP)
    with pytest.raises(UnifiedPredictionError):
        facade.predict(np.zeros((0, 7)), model_kind=ModelKind.MLP)


def test_facade_rejects_non_finite_input():
    expected = _make_result(ModelKind.MLP, uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT)
    mlp_adapter = _make_mlp_adapter_with_fixed_result(expected)
    facade = UnifiedPredictionFacade()
    facade.register_mlp_adapter(mlp_adapter)

    bad = np.zeros((1, 7))
    bad[0, 0] = float("nan")
    with pytest.raises(UnifiedPredictionError):
        facade.predict(bad, model_kind=ModelKind.MLP)


# ----------------------------------------------------------------------
# 11. Default uncertainty kind selection
# ----------------------------------------------------------------------


def test_facade_default_mlp_uncertainty_is_ensemble_disagreement():
    expected = _make_result(ModelKind.MLP, uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT)
    mlp_adapter = _make_mlp_adapter_with_fixed_result(expected)
    facade = UnifiedPredictionFacade()
    facade.register_mlp_adapter(mlp_adapter)

    result = facade.predict(np.zeros((1, 7)), model_kind=ModelKind.MLP)
    assert result.uncertainty_kind is UncertaintyKind.ENSEMBLE_DISAGREEMENT


def test_facade_default_gp_uncertainty_is_predictive_variance():
    expected = _make_result(ModelKind.GP, uncertainty_kind=UncertaintyKind.PREDICTIVE_VARIANCE)
    gp_adapter = _make_gp_adapter_with_fixed_result(42, expected)
    facade = UnifiedPredictionFacade()
    facade.register_gp_adapter(42, gp_adapter)

    result = facade.predict(np.zeros((1, 7)), model_kind=ModelKind.GP, model_seed=42)
    assert result.uncertainty_kind is UncertaintyKind.PREDICTIVE_VARIANCE


# ----------------------------------------------------------------------
# 12. Output contract preservation
# ----------------------------------------------------------------------


def test_facade_output_units_and_order():
    expected = _make_result(ModelKind.MLP, uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT)
    mlp_adapter = _make_mlp_adapter_with_fixed_result(expected)
    facade = UnifiedPredictionFacade()
    facade.register_mlp_adapter(mlp_adapter)

    result = facade.predict(np.zeros((1, 7)), model_kind=ModelKind.MLP)
    assert result.output_order == DEFAULT_OUTPUT_ORDER
    assert result.output_units == DEFAULT_OUTPUT_UNITS


# ----------------------------------------------------------------------
# 13. Real-checkpoint smoke tests
# ----------------------------------------------------------------------


def _real_mlp_available() -> bool:
    return MLP_CHECKPOINT_DIR.is_dir()


def _real_gp_available(seed: int) -> bool:
    return (GP_CHECKPOINT_ROOT / f"seed_{seed}").is_dir()


@pytest.mark.skipif(not _real_mlp_available(), reason="MLP checkpoint not found")
def test_facade_real_mlp_smoke_test():
    facade = UnifiedPredictionFacade()
    mlp_adapter = MLPredictionAdapter.load(
        checkpoint_dir=MLP_CHECKPOINT_DIR, device="cpu"
    )
    facade.register_mlp_adapter(mlp_adapter)

    result = facade.predict(
        np.zeros((2, 7)), model_kind=ModelKind.MLP,
        uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT,
    )
    assert result.mean.shape == (2, N_OUTPUTS)
    assert result.uncertainty is not None
    assert result.uncertainty.shape == (2, N_OUTPUTS)
    assert np.all(np.isfinite(result.mean))
    assert np.all(np.isfinite(result.uncertainty))
    assert np.all(result.uncertainty >= 0.0)
    assert result.model_kind is ModelKind.MLP


@pytest.mark.parametrize("seed", SUPPORTED_SEEDS)
@pytest.mark.skipif(
    not all(_real_gp_available(s) for s in SUPPORTED_SEEDS)
    or not GP_NORMALIZATION_PATH.exists(),
    reason="GP checkpoints or normalization not found",
)
def test_facade_real_gp_smoke_test(seed):
    facade = UnifiedPredictionFacade()
    gp_adapter = GPpredictionAdapter.load(
        model_seed=seed,
        checkpoint_dir=GP_CHECKPOINT_ROOT,
        normalization_path=GP_NORMALIZATION_PATH,
        device="cpu",
    )
    facade.register_gp_adapter(seed, gp_adapter)

    result = facade.predict(
        np.zeros((2, 7)),
        model_kind=ModelKind.GP,
        model_seed=seed,
        uncertainty_kind=UncertaintyKind.PREDICTIVE_VARIANCE,
    )
    assert result.mean.shape == (2, N_OUTPUTS)
    assert result.uncertainty is not None
    assert result.uncertainty.shape == (2, N_OUTPUTS)
    assert np.all(np.isfinite(result.mean))
    assert np.all(np.isfinite(result.uncertainty))
    assert np.all(result.uncertainty >= 0.0)
    assert result.model_kind is ModelKind.GP


@pytest.mark.parametrize("seed", SUPPORTED_SEEDS)
def test_facade_real_gp_calibrated_smoke_test(seed):
    cal_path = GP_CALIBRATION_DIR / f"seed_{seed}" / "calibration.json"
    if (
        not _real_gp_available(seed)
        or not cal_path.exists()
        or not GP_NORMALIZATION_PATH.exists()
    ):
        pytest.skip(f"GP checkpoint/calibration/normalization for seed_{seed} not found")
    facade = UnifiedPredictionFacade()
    gp_adapter = GPpredictionAdapter.load(
        model_seed=seed,
        checkpoint_dir=GP_CHECKPOINT_ROOT,
        calibration_dir=GP_CALIBRATION_DIR,
        normalization_path=GP_NORMALIZATION_PATH,
        device="cpu",
    )
    facade.register_gp_adapter(seed, gp_adapter)

    result = facade.predict(
        np.zeros((2, 7)),
        model_kind=ModelKind.GP,
        model_seed=seed,
        uncertainty_kind=UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE,
    )
    assert result.mean.shape == (2, N_OUTPUTS)
    assert result.uncertainty is not None
    assert result.uncertainty.shape == (2, N_OUTPUTS)
    assert np.all(np.isfinite(result.mean))
    assert np.all(np.isfinite(result.uncertainty))
    assert np.all(result.uncertainty >= 0.0)
    assert result.uncertainty_kind is UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE
    assert result.uncertainty_calibrated is True
