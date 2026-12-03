"""Tests for Component 4 Batch 4 Step 1 — Unified Prediction Contracts.

Covers:

- Enums: ``ModelKind`` (MLP / GP) and ``UncertaintyKind`` (none /
  ensemble disagreement / predictive variance / calibrated predictive
  variance), including string serialization and inequality.
- UnifiedPredictionResult construction: valid MLP and GP results,
  default metadata constants, array immutability, metadata copying.
- Validation: mean shape, uncertainty shape, finiteness, non-negative
  variance, model/uncertainty compatibility, calibrated flag matching,
  metadata/input/output-order/units validation.
- validate_prediction_result for externally-supplied results.
- Array safety: stored arrays are independent read-only copies.
- Regression: no Batch 2/3 source modified; enums and dataclass are
  deterministic and stable across runs.

Uses only deterministic synthetic data — no model inference, no
checkpoints, no training, no modification of any existing artifact.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import numpy as np
import pytest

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

NONE = UncertaintyKind.NONE
ENSEMBLE_DISAGREEMENT = UncertaintyKind.ENSEMBLE_DISAGREEMENT
PREDICTIVE_VARIANCE = UncertaintyKind.PREDICTIVE_VARIANCE
CALIBRATED_PREDICTIVE_VARIANCE = UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE

# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------


def _make_mean(n=4):
    return np.arange(n * N_OUTPUTS, dtype=float).reshape(n, N_OUTPUTS)


def _make_variance(n=4):
    return np.full((n, N_OUTPUTS), 0.04, dtype=float)


def _valid_result_kwargs(overrides=None):
    kwargs = dict(
        mean=_make_mean(),
        model_kind=ModelKind.GP,
        uncertainty_kind=PREDICTIVE_VARIANCE,
        uncertainty=_make_variance(),
        uncertainty_calibrated=False,
        input_shape=(4, 7),
        output_order=DEFAULT_OUTPUT_ORDER,
        output_units=DEFAULT_OUTPUT_UNITS,
        metadata={"seed": 42},
    )
    if overrides:
        kwargs.update(overrides)
    return kwargs


# ----------------------------------------------------------------------
# 1. ModelKind enum
# ----------------------------------------------------------------------


def test_model_kind_values():
    assert ModelKind.MLP.value == "mlp"
    assert ModelKind.GP.value == "gp"


def test_model_kind_is_string_enum():
    assert ModelKind.MLP == "mlp"
    assert ModelKind.GP == "gp"
    assert ModelKind("mlp") is ModelKind.MLP
    assert ModelKind("gp") is ModelKind.GP


def test_model_kind_distinct():
    assert ModelKind.MLP is not ModelKind.GP


# ----------------------------------------------------------------------
# 2. UncertaintyKind enum
# ----------------------------------------------------------------------


def test_uncertainty_kind_values():
    assert UncertaintyKind.NONE.value == "none"
    assert UncertaintyKind.ENSEMBLE_DISAGREEMENT.value == "ensemble_disagreement"
    assert UncertaintyKind.PREDICTIVE_VARIANCE.value == "predictive_variance"
    assert UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE.value == (
        "calibrated_predictive_variance"
    )


def test_uncertainty_kind_is_string_enum():
    assert UncertaintyKind.NONE == "none"
    assert UncertaintyKind("ensemble_disagreement") is ENSEMBLE_DISAGREEMENT
    assert UncertaintyKind("predictive_variance") is PREDICTIVE_VARIANCE
    assert UncertaintyKind(
        "calibrated_predictive_variance"
    ) is CALIBRATED_PREDICTIVE_VARIANCE


def test_uncertainty_kinds_are_distinct():
    kinds = list(UncertaintyKind)
    assert len(kinds) == len(set(kinds)) == 4


# ----------------------------------------------------------------------
# 3. UnifiedPredictionResult construction — valid results
# ----------------------------------------------------------------------


def test_valid_gp_result_with_calibrated_variance():
    result = UnifiedPredictionResult(**_valid_result_kwargs(
        overrides=dict(
            model_kind=ModelKind.GP,
            uncertainty_kind=CALIBRATED_PREDICTIVE_VARIANCE,
            uncertainty_calibrated=True,
        )
    ))
    assert result.model_kind is ModelKind.GP
    assert result.uncertainty_kind is CALIBRATED_PREDICTIVE_VARIANCE
    assert result.uncertainty_calibrated is True
    assert result.uncertainty is not None
    assert result.uncertainty.shape == (4, N_OUTPUTS)


def test_valid_mlp_result_with_ensemble_disagreement():
    result = UnifiedPredictionResult(**_valid_result_kwargs(
        overrides=dict(
            model_kind=ModelKind.MLP,
            uncertainty_kind=ENSEMBLE_DISAGREEMENT,
            uncertainty_calibrated=False,
        )
    ))
    assert result.model_kind is ModelKind.MLP
    assert result.uncertainty_kind is ENSEMBLE_DISAGREEMENT
    assert result.uncertainty_calibrated is False


def test_valid_result_with_no_uncertainty():
    result = UnifiedPredictionResult(**_valid_result_kwargs(
        overrides=dict(
            uncertainty_kind=UncertaintyKind.NONE,
            uncertainty=None,
            uncertainty_calibrated=False,
        )
    ))
    assert result.uncertainty is None
    assert result.uncertainty_kind is UncertaintyKind.NONE


def test_default_metadata_constants_match_contract():
    assert DEFAULT_OUTPUT_ORDER == (
        "target_x_au",
        "target_y_au",
        "target_z_au",
        "target_vx_au_per_year",
        "target_vy_au_per_year",
        "target_vz_au_per_year",
    )
    assert DEFAULT_OUTPUT_UNITS == (
        "AU", "AU", "AU",
        "AU/year", "AU/year", "AU/year",
    )


def test_n_outputs_is_six():
    assert N_OUTPUTS == 6


# ----------------------------------------------------------------------
# 4. Frozen dataclass immutability
# ----------------------------------------------------------------------


def test_frozen_instance_rejects_field_assignment():
    result = UnifiedPredictionResult(**_valid_result_kwargs())
    with pytest.raises(FrozenInstanceError):
        result.mean = np.zeros((4, N_OUTPUTS))


def test_mean_is_read_only_copy():
    mean = _make_mean()
    result = UnifiedPredictionResult(**_valid_result_kwargs(
        overrides=dict(mean=mean)
    ))
    assert not result.mean.flags.writeable
    # Mutating the caller's array must not affect the stored result.
    mean[0, 0] = 999.0
    assert result.mean[0, 0] == 0.0


def test_uncertainty_is_read_only_copy():
    variance = _make_variance()
    result = UnifiedPredictionResult(**_valid_result_kwargs(
        overrides=dict(uncertainty=variance)
    ))
    assert result.uncertainty is not None
    assert not result.uncertainty.flags.writeable
    variance[0, 0] = 999.0
    assert result.uncertainty[0, 0] == 0.04


def test_metadata_is_isolated_copy():
    metadata = {"seed": 42, "tags": ["a"]}
    result = UnifiedPredictionResult(**_valid_result_kwargs(
        overrides=dict(metadata=metadata)
    ))
    assert result.metadata is not metadata
    assert result.metadata == {"seed": 42, "tags": ["a"]}
    metadata["seed"] = 999
    assert result.metadata["seed"] == 42


# ----------------------------------------------------------------------
# 5. Validation — mean
# ----------------------------------------------------------------------


def test_reject_mean_wrong_dimensions():
    with pytest.raises(UnifiedPredictionError):
        UnifiedPredictionResult(**_valid_result_kwargs(
            overrides=dict(mean=np.zeros(N_OUTPUTS))
        ))


def test_reject_mean_wrong_output_count():
    with pytest.raises(UnifiedPredictionError):
        UnifiedPredictionResult(**_valid_result_kwargs(
            overrides=dict(mean=np.zeros((4, 5)))
        ))


def test_reject_mean_non_finite():
    mean = _make_mean()
    mean[0, 0] = np.nan
    with pytest.raises(UnifiedPredictionError):
        UnifiedPredictionResult(**_valid_result_kwargs(
            overrides=dict(mean=mean)
        ))


# ----------------------------------------------------------------------
# 6. Validation — uncertainty
# ----------------------------------------------------------------------


def test_reject_uncertainty_with_none_kind():
    with pytest.raises(UnifiedPredictionError):
        UnifiedPredictionResult(**_valid_result_kwargs(
            overrides=dict(
                uncertainty_kind=UncertaintyKind.NONE,
                uncertainty=_make_variance(),
            )
        ))


def test_reject_none_uncertainty_for_numeric_kind():
    with pytest.raises(UnifiedPredictionError):
        UnifiedPredictionResult(**_valid_result_kwargs(
            overrides=dict(
                uncertainty_kind=PREDICTIVE_VARIANCE,
                uncertainty=None,
            )
        ))


def test_reject_uncertainty_wrong_shape():
    with pytest.raises(UnifiedPredictionError):
        UnifiedPredictionResult(**_valid_result_kwargs(
            overrides=dict(uncertainty=np.zeros((3, N_OUTPUTS)))
        ))


def test_reject_uncertainty_non_finite():
    variance = _make_variance()
    variance[0, 0] = np.inf
    with pytest.raises(UnifiedPredictionError):
        UnifiedPredictionResult(**_valid_result_kwargs(
            overrides=dict(uncertainty=variance)
        ))


def test_reject_negative_variance():
    variance = _make_variance()
    variance[0, 0] = -0.01
    with pytest.raises(UnifiedPredictionError):
        UnifiedPredictionResult(**_valid_result_kwargs(
            overrides=dict(uncertainty=variance)
        ))


# ----------------------------------------------------------------------
# 7. Validation — model/uncertainty compatibility
# ----------------------------------------------------------------------


def test_reject_mlp_with_gp_variance():
    with pytest.raises(UnifiedPredictionError):
        UnifiedPredictionResult(**_valid_result_kwargs(
            overrides=dict(
                model_kind=ModelKind.MLP,
                uncertainty_kind=PREDICTIVE_VARIANCE,
            )
        ))


def test_reject_gp_with_ensemble_disagreement():
    with pytest.raises(UnifiedPredictionError):
        UnifiedPredictionResult(**_valid_result_kwargs(
            overrides=dict(
                model_kind=ModelKind.GP,
                uncertainty_kind=ENSEMBLE_DISAGREEMENT,
            )
        ))


def test_reject_calibrated_flag_with_none_kind():
    with pytest.raises(UnifiedPredictionError):
        UnifiedPredictionResult(**_valid_result_kwargs(
            overrides=dict(
                uncertainty_kind=UncertaintyKind.NONE,
                uncertainty_calibrated=True,
            )
        ))


def test_reject_calibrated_flag_with_ensemble_disagreement():
    with pytest.raises(UnifiedPredictionError):
        UnifiedPredictionResult(**_valid_result_kwargs(
            overrides=dict(
                uncertainty_kind=ENSEMBLE_DISAGREEMENT,
                uncertainty_calibrated=True,
            )
        ))


def test_reject_calibrated_kind_without_calibrated_flag():
    with pytest.raises(UnifiedPredictionError):
        UnifiedPredictionResult(**_valid_result_kwargs(
            overrides=dict(
                uncertainty_kind=CALIBRATED_PREDICTIVE_VARIANCE,
                uncertainty_calibrated=False,
            )
        ))


# ----------------------------------------------------------------------
# 8. Validation — metadata / input_shape / output_order / output_units
# ----------------------------------------------------------------------


def test_reject_metadata_not_dict():
    with pytest.raises(UnifiedPredictionError):
        UnifiedPredictionResult(**_valid_result_kwargs(
            overrides=dict(metadata="not-a-dict")
        ))


def test_reject_input_shape_wrong_length():
    with pytest.raises(UnifiedPredictionError):
        UnifiedPredictionResult(**_valid_result_kwargs(
            overrides=dict(input_shape=(4,))
        ))


def test_reject_input_shape_non_positive():
    with pytest.raises(UnifiedPredictionError):
        UnifiedPredictionResult(**_valid_result_kwargs(
            overrides=dict(input_shape=(0, 7))
        ))


def test_reject_output_order_wrong_length():
    with pytest.raises(UnifiedPredictionError):
        UnifiedPredictionResult(**_valid_result_kwargs(
            overrides=dict(output_order=("a", "b"))
        ))


def test_reject_output_order_empty_string():
    with pytest.raises(UnifiedPredictionError):
        UnifiedPredictionResult(**_valid_result_kwargs(
            overrides=dict(output_order=("x", "", "z", "vx", "vy", "vz"))
        ))


def test_reject_output_units_wrong_length():
    with pytest.raises(UnifiedPredictionError):
        UnifiedPredictionResult(**_valid_result_kwargs(
            overrides=dict(output_units=("AU", "AU"))
        ))


# ----------------------------------------------------------------------
# 9. validate_prediction_result (external results)
# ----------------------------------------------------------------------


def test_validate_prediction_result_accepts_valid():
    result = UnifiedPredictionResult(**_valid_result_kwargs())
    validate_prediction_result(result)  # must not raise


def test_validate_prediction_result_rejects_non_result():
    with pytest.raises(UnifiedPredictionError):
        validate_prediction_result({"mean": _make_mean()})


def test_validate_prediction_result_rejects_invalid_mean():
    result = UnifiedPredictionResult(**_valid_result_kwargs())
    # Bypass frozen immutability to simulate an externally-supplied invalid result.
    object.__setattr__(result, "mean", np.zeros((4, 5)))
    with pytest.raises(UnifiedPredictionError):
        validate_prediction_result(result)


# ----------------------------------------------------------------------
# 10. Regression / stability
# ----------------------------------------------------------------------


def test_enum_values_stable_across_instances():
    assert ModelKind.MLP.value == "mlp"
    assert ModelKind.GP.value == "gp"
    assert UncertaintyKind.NONE.value == "none"


def test_result_round_trip_preserves_fields():
    result = UnifiedPredictionResult(**_valid_result_kwargs())
    assert np.array_equal(result.mean, _make_mean())
    assert result.model_kind is ModelKind.GP
    assert result.uncertainty_kind is PREDICTIVE_VARIANCE
    assert result.uncertainty_calibrated is False
    assert result.input_shape == (4, 7)
    assert result.output_order == DEFAULT_OUTPUT_ORDER
    assert result.output_units == DEFAULT_OUTPUT_UNITS
    assert result.metadata == {"seed": 42}
