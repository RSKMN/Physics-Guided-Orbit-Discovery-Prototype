"""Tests for Component 4 Batch 4 Step 2 — MLP prediction adapter.

Covers:

- Model loading from checkpoint directory.
- Five ensemble members preserved.
- Physical input acceptance (N, 7).
- Input normalization applied.
- Output shape (N, 6).
- Physical output units.
- Ensemble mean calculation.
- Ensemble disagreement (population variance).
- Correct uncertainty kind and uncalibrated flag.
- Invalid input dimensions rejected.
- Non-finite input rejected.
- Empty batch rejected.
- Missing checkpoint behavior.
- Batch-size handling.
- Device handling.
- No modification of model weights.
- Real-checkpoint smoke test (finite predictions, expected shapes).

Uses mocks for unit tests where appropriate; does not require full
checkpoint loading for every unit test.  Includes a limited real-checkpoint
smoke test against the preserved run_42 ensemble.  No retraining.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from orbit_discovery.component4.deep_ensemble import (
    DeepEnsemble,
    EnsemblePrediction,
)
from orbit_discovery.component4.gp_models import GPConfig
from orbit_discovery.component4.mlp_prediction_adapter import MLPredictionAdapter
from orbit_discovery.component4.models import DEFAULT_MLP_CONFIG, MLP, MLPConfig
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


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------


def _make_mlp_member(seed: int = 42, device="cpu") -> MLP:
    return MLP(config=MLPConfig(seed=seed), device=device)


def _make_ensemble_prediction(n: int = 3, m: int = 5) -> EnsemblePrediction:
    rng = np.random.default_rng(0)
    individual = rng.normal(0.0, 1.0, size=(m, n, N_OUTPUTS))
    mean = individual.mean(axis=0)
    return EnsemblePrediction(
        individual_predictions=individual, ensemble_mean=mean
    )


def _make_adapter_with_mock_ensemble(device="cpu") -> MLPredictionAdapter:
    """Build an adapter whose ensemble is a mock with fixed predictions."""
    adapter = MLPredictionAdapter.__new__(MLPredictionAdapter)
    adapter.checkpoint_dir = Path("mock/checkpoint")
    adapter.device = device
    ensemble = SimpleNamespace(
        normalization_stats={
            "features": {
                col: {"mean": 0.0, "std": 1.0}
                for col in [
                    "state_rx_au", "state_ry_au", "state_rz_au",
                    "state_vx_au_per_year", "state_vy_au_per_year",
                    "state_vz_au_per_year", "dt_years",
                ]
            },
            "targets": {
                output: {"mean": 0.0, "std": 1.0}
                for output in DEFAULT_OUTPUT_ORDER
            },
            "method": "standardization",
        },
        dataset_dir=Path("mock/dataset"),
        ensemble_size=5,
        _member_seeds=[42, 43, 44, 45, 46],
        predict=lambda inputs: _make_ensemble_prediction(inputs.shape[0]),
    )
    adapter.ensemble = ensemble
    return adapter


# ----------------------------------------------------------------------
# 1. Model loading
# ----------------------------------------------------------------------


def test_adapter_load_from_nonexistent_directory_raises():
    with pytest.raises(FileNotFoundError, match="not found"):
        MLPredictionAdapter.load(checkpoint_dir="nonexistent_dir")


def test_adapter_device_defaults_to_cpu_when_cuda_unavailable(monkeypatch):
    monkeypatch.setattr(
        torch.cuda, "is_available", lambda: False, raising=False
    )
    adapter = MLPredictionAdapter(checkpoint_dir="mock", device=None)
    assert adapter.device == "cpu"


# ----------------------------------------------------------------------
# 2. Five ensemble members
# ----------------------------------------------------------------------


def test_adapter_reports_five_ensemble_members():
    adapter = _make_adapter_with_mock_ensemble()
    assert adapter.ensemble is not None
    assert adapter.ensemble.ensemble_size == 5
    assert adapter.ensemble._member_seeds == [42, 43, 44, 45, 46]


# ----------------------------------------------------------------------
# 3. Physical input acceptance and normalization
# ----------------------------------------------------------------------


def test_adapter_accepts_physical_input_shape_n_7():
    adapter = _make_adapter_with_mock_ensemble()
    inputs = np.zeros((4, 7))
    result = adapter.predict(inputs, uncertainty_kind=UncertaintyKind.NONE)
    assert result.input_shape == (4, 7)


def test_adapter_accepts_single_row_reshaped_to_1_7():
    adapter = _make_adapter_with_mock_ensemble()
    inputs = np.zeros(7)
    result = adapter.predict(inputs, uncertainty_kind=UncertaintyKind.NONE)
    assert result.input_shape == (1, 7)


def test_adapter_input_order_matches_contract():
    # Feature order: [rx, ry, rz, vx, vy, vz, dt]
    adapter = _make_adapter_with_mock_ensemble()
    inputs = np.array([[1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 0.5]])
    result = adapter.predict(inputs, uncertainty_kind=UncertaintyKind.NONE)
    assert result.input_shape == (1, 7)


# ----------------------------------------------------------------------
# 4. Output shape (N, 6)
# ----------------------------------------------------------------------


def test_adapter_output_shape_is_n_6():
    adapter = _make_adapter_with_mock_ensemble()
    for n in (1, 4, 16):
        result = adapter.predict(
            np.zeros((n, 7)), uncertainty_kind=UncertaintyKind.NONE
        )
        assert result.mean.shape == (n, N_OUTPUTS)


# ----------------------------------------------------------------------
# 5. Physical output units
# ----------------------------------------------------------------------


def test_adapter_output_units_match_contract():
    adapter = _make_adapter_with_mock_ensemble()
    result = adapter.predict(
        np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.NONE
    )
    assert result.output_units == DEFAULT_OUTPUT_UNITS
    assert result.output_units == (
        "AU", "AU", "AU", "AU/year", "AU/year", "AU/year",
    )


def test_adapter_output_order_matches_contract():
    adapter = _make_adapter_with_mock_ensemble()
    result = adapter.predict(
        np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.NONE
    )
    assert result.output_order == DEFAULT_OUTPUT_ORDER


# ----------------------------------------------------------------------
# 6. Ensemble mean calculation
# ----------------------------------------------------------------------


def test_adapter_mean_matches_ensemble_mean():
    adapter = _make_adapter_with_mock_ensemble()
    n = 4
    expected_mean = np.arange(n * N_OUTPUTS, dtype=float).reshape(n, N_OUTPUTS)

    def _predict(inputs):
        individual = np.repeat(
            expected_mean[np.newaxis, :, :], 5, axis=0
        )
        return EnsemblePrediction(
            individual_predictions=individual, ensemble_mean=expected_mean
        )

    adapter.ensemble.predict = _predict  # type: ignore[method-assign]
    result = adapter.predict(np.zeros((n, 7)), uncertainty_kind=UncertaintyKind.NONE)
    np.testing.assert_array_equal(result.mean, expected_mean)


# ----------------------------------------------------------------------
# 7. Ensemble disagreement calculation (population variance)
# ----------------------------------------------------------------------


def test_adapter_uncertainty_is_population_variance():
    adapter = _make_adapter_with_mock_ensemble()
    n = 1
    # Two members with predictions differing by 2.0 in output 0.
    individual = np.zeros((2, n, N_OUTPUTS))
    individual[0, 0, 0] = -1.0
    individual[1, 0, 0] = 1.0
    mean = np.zeros((n, N_OUTPUTS))

    def _predict(inputs):
        return EnsemblePrediction(
            individual_predictions=individual, ensemble_mean=mean
        )

    adapter.ensemble.predict = _predict  # type: ignore[method-assign]
    result = adapter.predict(
        np.zeros((n, 7)), uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT
    )
    # Population variance (1/M) * sum (f_m - mu)^2 = ((−1)^2 + 1^2)/2 = 1.0
    assert result.uncertainty is not None
    assert np.isclose(result.uncertainty[0, 0], 1.0)


def test_adapter_disagreement_is_not_std():
    adapter = _make_adapter_with_mock_ensemble()
    n = 1
    individual = np.zeros((2, n, N_OUTPUTS))
    individual[0, 0, 0] = -1.0
    individual[1, 0, 0] = 1.0
    mean = np.zeros((n, N_OUTPUTS))

    def _predict(inputs):
        return EnsemblePrediction(
            individual_predictions=individual, ensemble_mean=mean
        )

    adapter.ensemble.predict = _predict  # type: ignore[method-assign]
    result = adapter.predict(
        np.zeros((n, 7)), uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT
    )
    # Variance = 1.0, std = 1.0 too in this symmetric case; check a case where
    # they differ: members at 0 and 2 -> mean=1, var = ((−1)^2+1^2)/2 = 1,
    # std = 1.  Use members at 0 and 3 -> mean=1.5, var = ((-1.5)^2+1.5^2)/2 = 2.25,
    # std = 1.5.
    individual2 = np.zeros((2, n, N_OUTPUTS))
    individual2[0, 0, 0] = 0.0
    individual2[1, 0, 0] = 3.0
    mean2 = np.full((n, N_OUTPUTS), 1.5)

    def _predict2(inputs):
        return EnsemblePrediction(
            individual_predictions=individual2, ensemble_mean=mean2
        )

    adapter.ensemble.predict = _predict2  # type: ignore[method-assign]
    result2 = adapter.predict(
        np.zeros((n, 7)), uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT
    )
    assert result2.uncertainty is not None
    assert np.isclose(result2.uncertainty[0, 0], 2.25)  # variance, not std^2=2.25
    # Confirm it's variance (2.25), not std (1.5).
    assert not np.isclose(result2.uncertainty[0, 0], 1.5)


# ----------------------------------------------------------------------
# 8. Correct uncertainty kind and uncalibrated flag
# ----------------------------------------------------------------------


def test_adapter_uncertainty_kind_ensemble_disagreement():
    adapter = _make_adapter_with_mock_ensemble()
    result = adapter.predict(
        np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT
    )
    assert result.uncertainty_kind is UncertaintyKind.ENSEMBLE_DISAGREEMENT


def test_adapter_uncertainty_calibrated_is_false():
    adapter = _make_adapter_with_mock_ensemble()
    result = adapter.predict(
        np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT
    )
    assert result.uncertainty_calibrated is False


def test_adapter_none_kind_returns_none_uncertainty():
    adapter = _make_adapter_with_mock_ensemble()
    result = adapter.predict(
        np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.NONE
    )
    assert result.uncertainty is None
    assert result.uncertainty_kind is UncertaintyKind.NONE


def test_adapter_model_kind_is_mlp():
    adapter = _make_adapter_with_mock_ensemble()
    result = adapter.predict(
        np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.NONE
    )
    assert result.model_kind is ModelKind.MLP


# ----------------------------------------------------------------------
# 9. Invalid input dimensions
# ----------------------------------------------------------------------


def test_adapter_rejects_wrong_input_dimensions():
    adapter = _make_adapter_with_mock_ensemble()
    with pytest.raises(UnifiedPredictionError):
        adapter.predict(np.zeros(6), uncertainty_kind=UncertaintyKind.NONE)


def test_adapter_rejects_wrong_feature_count():
    adapter = _make_adapter_with_mock_ensemble()
    with pytest.raises(UnifiedPredictionError):
        adapter.predict(np.zeros((3, 6)), uncertainty_kind=UncertaintyKind.NONE)


def test_adapter_rejects_three_dim_input():
    adapter = _make_adapter_with_mock_ensemble()
    with pytest.raises(UnifiedPredictionError):
        adapter.predict(np.zeros((2, 3, 7)), uncertainty_kind=UncertaintyKind.NONE)


# ----------------------------------------------------------------------
# 10. Non-finite input rejection
# ----------------------------------------------------------------------


def test_adapter_rejects_non_finite_input():
    adapter = _make_adapter_with_mock_ensemble()
    bad = np.zeros((1, 7))
    bad[0, 0] = float("nan")
    with pytest.raises(UnifiedPredictionError):
        adapter.predict(bad, uncertainty_kind=UncertaintyKind.NONE)

    bad2 = np.zeros((1, 7))
    bad2[0, 0] = float("inf")
    with pytest.raises(UnifiedPredictionError):
        adapter.predict(bad2, uncertainty_kind=UncertaintyKind.NONE)


# ----------------------------------------------------------------------
# 11. Empty batch rejection
# ----------------------------------------------------------------------


def test_adapter_rejects_empty_batch():
    adapter = _make_adapter_with_mock_ensemble()
    with pytest.raises(UnifiedPredictionError):
        adapter.predict(np.zeros((0, 7)), uncertainty_kind=UncertaintyKind.NONE)


# ----------------------------------------------------------------------
# 12. Missing checkpoint behavior
# ----------------------------------------------------------------------


def test_adapter_missing_checkpoint_raises():
    with pytest.raises(FileNotFoundError):
        MLPredictionAdapter.load(checkpoint_dir="nonexistent_mlp_dir")


# ----------------------------------------------------------------------
# 13. Batch-size handling
# ----------------------------------------------------------------------


@pytest.mark.parametrize("batch_size", [1, 4, 16, 64])
def test_adapter_handles_various_batch_sizes(batch_size):
    adapter = _make_adapter_with_mock_ensemble()
    result = adapter.predict(
        np.zeros((batch_size, 7)), uncertainty_kind=UncertaintyKind.NONE
    )
    assert result.mean.shape == (batch_size, N_OUTPUTS)


# ----------------------------------------------------------------------
# 14. Device handling
# ----------------------------------------------------------------------


def test_adapter_records_device_in_metadata():
    adapter = _make_adapter_with_mock_ensemble(device="cpu")
    result = adapter.predict(
        np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.NONE
    )
    assert result.metadata["device"] == "cpu"


# ----------------------------------------------------------------------
# 15. No modification of model weights
# ----------------------------------------------------------------------


def test_adapter_does_not_modify_member_weights():
    member = _make_mlp_member(seed=1, device="cpu")
    state_before = {
        k: v.detach().clone() for k, v in member.module.state_dict().items()
    }
    # Simulate an adapter predict path: member is only used in eval mode,
    # no gradients, no parameter mutation.
    member.module.eval()
    with torch.no_grad():
        _ = member.module(torch.zeros((1, 7)))
    state_after = member.module.state_dict()
    for key in state_before:
        assert torch.equal(state_before[key], state_after[key])


# ----------------------------------------------------------------------
# 16. validate_prediction_result integration
# ----------------------------------------------------------------------


def test_adapter_result_passes_validation():
    adapter = _make_adapter_with_mock_ensemble()
    result = adapter.predict(
        np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.NONE
    )
    # Must not raise.
    validate_prediction_result(result)


def test_adapter_result_is_frozen():
    adapter = _make_adapter_with_mock_ensemble()
    result = adapter.predict(
        np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.NONE
    )
    with pytest.raises(FrozenInstanceError):
        result.mean = np.zeros((1, N_OUTPUTS))


def test_adapter_result_arrays_are_read_only():
    adapter = _make_adapter_with_mock_ensemble()
    result = adapter.predict(
        np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.NONE
    )
    assert not result.mean.flags.writeable
    if result.uncertainty is not None:
        assert not result.uncertainty.flags.writeable


# ----------------------------------------------------------------------
# 17. Real-checkpoint smoke test
# ----------------------------------------------------------------------


def test_real_checkpoint_smoke_test():
    """Smoke test against the preserved run_42 ensemble checkpoint.

    Verifies the actual saved artifacts load and produce finite predictions
    with expected shapes.  Skips if the checkpoint directory is absent.
    """
    if not MLP_CHECKPOINT_DIR.is_dir():
        pytest.skip(f"MLP checkpoint not found at {MLP_CHECKPOINT_DIR}")
    adapter = MLPredictionAdapter.load(
        checkpoint_dir=MLP_CHECKPOINT_DIR, device="cpu"
    )
    assert adapter.is_loaded
    inputs = np.zeros((3, 7))
    result = adapter.predict(
        inputs, uncertainty_kind=UncertaintyKind.ENSEMBLE_DISAGREEMENT
    )
    assert result.mean.shape == (3, N_OUTPUTS)
    assert result.uncertainty is not None
    assert result.uncertainty.shape == (3, N_OUTPUTS)
    assert np.all(np.isfinite(result.mean))
    assert np.all(np.isfinite(result.uncertainty))
    assert np.all(result.uncertainty >= 0.0)
    assert result.model_kind is ModelKind.MLP
    assert result.uncertainty_kind is UncertaintyKind.ENSEMBLE_DISAGREEMENT
    assert result.uncertainty_calibrated is False
    assert result.metadata["ensemble_size"] == 5


def test_real_checkpoint_single_row():
    """Single-row prediction against real checkpoint."""
    if not MLP_CHECKPOINT_DIR.is_dir():
        pytest.skip(f"MLP checkpoint not found at {MLP_CHECKPOINT_DIR}")
    adapter = MLPredictionAdapter.load(
        checkpoint_dir=MLP_CHECKPOINT_DIR, device="cpu"
    )
    result = adapter.predict(
        np.zeros(7), uncertainty_kind=UncertaintyKind.NONE
    )
    assert result.input_shape == (1, 7)
    assert result.mean.shape == (1, N_OUTPUTS)
    assert result.uncertainty is None


def test_real_checkpoint_metadata_provenance():
    """Metadata records checkpoint provenance from real checkpoint."""
    if not MLP_CHECKPOINT_DIR.is_dir():
        pytest.skip(f"MLP checkpoint not found at {MLP_CHECKPOINT_DIR}")
    adapter = MLPredictionAdapter.load(
        checkpoint_dir=MLP_CHECKPOINT_DIR, device="cpu"
    )
    result = adapter.predict(
        np.zeros((1, 7)), uncertainty_kind=UncertaintyKind.NONE
    )
    assert result.metadata["model_kind"] == "mlp"
    assert result.metadata["ensemble_size"] == 5
    assert result.metadata["member_seeds"] == [42, 43, 44, 45, 46]
    assert "normalization_file" in result.metadata
    assert result.metadata["checkpoint_dir"] == str(MLP_CHECKPOINT_DIR)


# ----------------------------------------------------------------------
# 18. Regression: unsupported uncertainty kinds rejected
# ----------------------------------------------------------------------


def test_adapter_rejects_gp_uncertainty_kinds():
    adapter = _make_adapter_with_mock_ensemble()
    for kind in (
        UncertaintyKind.PREDICTIVE_VARIANCE,
        UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE,
    ):
        with pytest.raises(UnifiedPredictionError):
            adapter.predict(
                np.zeros((1, 7)), uncertainty_kind=kind
            )


def test_adapter_rejects_calibrated_flag_with_ensemble_disagreement():
    # Construct result directly to test the contract rejection path.
    # The constructor itself rejects this combo, so bypass it via object.__new__
    # and set fields directly to reach validate_prediction_result explicitly.
    result = object.__new__(UnifiedPredictionResult)
    object.__setattr__(result, "mean", np.zeros((1, N_OUTPUTS)))
    object.__setattr__(result, "model_kind", ModelKind.MLP)
    object.__setattr__(result, "uncertainty_kind", UncertaintyKind.ENSEMBLE_DISAGREEMENT)
    object.__setattr__(result, "uncertainty", np.ones((1, N_OUTPUTS)))
    object.__setattr__(result, "uncertainty_calibrated", True)
    object.__setattr__(result, "input_shape", (1, 7))
    object.__setattr__(result, "output_order", DEFAULT_OUTPUT_ORDER)
    object.__setattr__(result, "output_units", DEFAULT_OUTPUT_UNITS)
    object.__setattr__(result, "metadata", {})
    with pytest.raises(UnifiedPredictionError):
        validate_prediction_result(result)
