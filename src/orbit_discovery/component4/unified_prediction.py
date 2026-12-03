"""Component 4 Batch 4 — Unified Prediction Contracts.

Shared prediction data structures, enums, and validation for Component 4
prediction models.  This module contains only contracts — no model-specific
inference, loading, or training code.

The contracts implement Option A (unified API, independent models) from the
Batch 4 Step 0 architecture audit:

- ``ModelKind`` identifies the model family (MLP or GP).
- ``UncertaintyKind`` identifies the uncertainty semantic: ensemble
  disagreement, raw predictive variance, calibrated predictive variance, or
  none.  These values are semantically distinct and not interchangeable.
- ``UnifiedPredictionResult`` is the standardized prediction output with
  validation and array-immutability guarantees.

No existing Batch 3 module is modified.  The acquisition function continues
to call ``SixOutputGP.predict()`` and ``apply_variance_scaling()`` directly.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Final

import numpy as np


#: Canonical output target ordering, matching ``TARGET_COLUMNS`` and
#: ``uncertainty_calibration.OUTPUT_ORDER``.
DEFAULT_OUTPUT_ORDER: Final[tuple[str, ...]] = (
    "target_x_au",
    "target_y_au",
    "target_z_au",
    "target_vx_au_per_year",
    "target_vy_au_per_year",
    "target_vz_au_per_year",
)

#: Physical unit per output, matching ``OUTPUT_UNITS`` in
#: ``uncertainty_calibration.py``.
DEFAULT_OUTPUT_UNITS: Final[tuple[str, ...]] = (
    "AU",
    "AU",
    "AU",
    "AU/year",
    "AU/year",
    "AU/year",
)

#: Expected number of output dimensions.
N_OUTPUTS: Final[int] = 6


class UnifiedPredictionError(ValueError):
    """Raised when a unified prediction contract is violated."""


class ModelKind(str, Enum):
    """Model family identifier.

    Stable serialized values (``str`` enum) allow future models to be added
    without changing the meaning of existing values.
    """

    MLP = "mlp"
    GP = "gp"


class UncertaintyKind(str, Enum):
    """Uncertainty semantic identifier.

    These values are NOT interchangeable:

    - ``NONE``: no uncertainty available.
    - ``ENSEMBLE_DISAGREEMENT``: MLP ensemble population variance — an
      uncalibrated uncertainty proxy, not a confidence interval.
    - ``PREDICTIVE_VARIANCE``: GP predictive variance — raw, uncalibrated.
    - ``CALIBRATED_PREDICTIVE_VARIANCE``: GP predictive variance after the
      Phase 4.2 per-output variance scaling calibration has been applied.
    """

    NONE = "none"
    ENSEMBLE_DISAGREEMENT = "ensemble_disagreement"
    PREDICTIVE_VARIANCE = "predictive_variance"
    CALIBRATED_PREDICTIVE_VARIANCE = "calibrated_predictive_variance"


#: Uncertainty kinds that carry a numeric variance array.
_VARIANCE_KINDS: Final[frozenset[UncertaintyKind]] = frozenset(
    {
        UncertaintyKind.ENSEMBLE_DISAGREEMENT,
        UncertaintyKind.PREDICTIVE_VARIANCE,
        UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE,
    }
)

#: Valid ``(model_kind, uncertainty_kind)`` pairs.  MLP may only produce
#: ensemble disagreement (uncalibrated) or none.  GP may produce raw or
#: calibrated predictive variance, or none.
_VALID_MODEL_UNCERTAINTY_PAIRS: Final[dict[ModelKind, frozenset[UncertaintyKind]]] = {
    ModelKind.MLP: frozenset(
        {
            UncertaintyKind.NONE,
            UncertaintyKind.ENSEMBLE_DISAGREEMENT,
        }
    ),
    ModelKind.GP: frozenset(
        {
            UncertaintyKind.NONE,
            UncertaintyKind.PREDICTIVE_VARIANCE,
            UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE,
        }
    ),
}


def _as_readonly_array(values, name: str) -> np.ndarray:
    """Return an independent, read-only copy of ``values``.

    The copy preserves the input dtype.  Finiteness is validated and the
    returned array is marked read-only so that callers cannot accidentally
    mutate a stored result after construction.
    """
    arr = np.array(values, copy=True)
    if not np.all(np.isfinite(arr)):
        raise UnifiedPredictionError(f"{name} must contain only finite values.")
    arr.setflags(write=False)
    return arr


def _validate_mean(mean) -> np.ndarray:
    """Validate and return a read-only copy of the prediction mean."""
    arr = np.asarray(mean)
    if arr.ndim != 2 or arr.shape[1] != N_OUTPUTS:
        raise UnifiedPredictionError(
            f"mean must have shape (N, {N_OUTPUTS}), got {arr.shape}."
        )
    return _as_readonly_array(arr, "mean")


def _validate_uncertainty(
    uncertainty, uncertainty_kind: UncertaintyKind, mean_shape: tuple[int, ...]
):
    """Validate and return a read-only copy of the uncertainty array."""
    if uncertainty_kind == UncertaintyKind.NONE:
        if uncertainty is not None:
            raise UnifiedPredictionError(
                "Uncertainty kind NONE requires uncertainty to be None."
            )
        return None

    if uncertainty is None:
        raise UnifiedPredictionError(
            f"Uncertainty kind {uncertainty_kind.value} requires an "
            "uncertainty array."
        )

    arr = np.asarray(uncertainty)
    if arr.shape != mean_shape:
        raise UnifiedPredictionError(
            f"uncertainty shape {arr.shape} must match mean shape "
            f"{mean_shape}."
        )

    result = _as_readonly_array(arr, "uncertainty")

    # Variance cannot be negative for all numeric uncertainty kinds.
    if np.any(result < 0.0):
        raise UnifiedPredictionError(
            "Uncertainty variance values cannot be negative."
        )

    return result


def _validate_model_uncertainty_compatibility(
    model_kind: ModelKind,
    uncertainty_kind: UncertaintyKind,
    uncertainty_calibrated: bool,
    uncertainty,
) -> None:
    """Reject invalid model/uncertainty/calibration combinations."""
    valid_kinds = _VALID_MODEL_UNCERTAINTY_PAIRS[model_kind]
    if uncertainty_kind not in valid_kinds:
        raise UnifiedPredictionError(
            f"Model {model_kind.value} cannot produce uncertainty kind "
            f"{uncertainty_kind.value}. Valid kinds for {model_kind.value}: "
            f"{sorted(k.value for k in valid_kinds)}."
        )

    # Calibration status must match uncertainty kind.
    if uncertainty_kind == UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE:
        if not uncertainty_calibrated:
            raise UnifiedPredictionError(
                "CALIBRATED_PREDICTIVE_VARIANCE requires "
                "uncertainty_calibrated=True."
            )
    else:
        if uncertainty_calibrated:
            raise UnifiedPredictionError(
                "uncertainty_calibrated=True is only valid with "
                f"CALIBRATED_PREDICTIVE_VARIANCE, got {uncertainty_kind.value}."
            )


def _validate_metadata(metadata: dict) -> dict:
    """Validate and shallow-copy metadata."""
    if not isinstance(metadata, dict):
        raise UnifiedPredictionError(
            f"metadata must be a dict, got {type(metadata).__name__}."
        )
    return dict(metadata)


def _validate_input_shape(input_shape: tuple[int, ...]) -> tuple[int, ...]:
    """Validate input-shape metadata."""
    if not isinstance(input_shape, tuple):
        raise UnifiedPredictionError(
            f"input_shape must be a tuple of ints, got "
            f"{type(input_shape).__name__}."
        )
    if len(input_shape) != 2:
        raise UnifiedPredictionError(
            f"input_shape must have length 2 (N, features), got {input_shape}."
        )
    if not all(isinstance(d, int) and d > 0 for d in input_shape):
        raise UnifiedPredictionError(
            f"input_shape must contain positive ints, got {input_shape}."
        )
    return input_shape


def _validate_output_order(output_order: tuple[str, ...]) -> tuple[str, ...]:
    """Validate output-order metadata."""
    if not isinstance(output_order, tuple) or len(output_order) != N_OUTPUTS:
        raise UnifiedPredictionError(
            f"output_order must be a tuple of {N_OUTPUTS} strings, "
            f"got {output_order!r}."
        )
    if not all(isinstance(name, str) and name for name in output_order):
        raise UnifiedPredictionError(
            f"output_order must contain non-empty strings, got {output_order!r}."
        )
    return output_order


def _validate_output_units(output_units: tuple[str, ...]) -> tuple[str, ...]:
    """Validate output-units metadata."""
    if not isinstance(output_units, tuple) or len(output_units) != N_OUTPUTS:
        raise UnifiedPredictionError(
            f"output_units must be a tuple of {N_OUTPUTS} strings, "
            f"got {output_units!r}."
        )
    if not all(isinstance(u, str) and u for u in output_units):
        raise UnifiedPredictionError(
            f"output_units must contain non-empty strings, got {output_units!r}."
        )
    return output_units


@dataclass(frozen=True)
class UnifiedPredictionResult:
    """Standardized prediction result for Component 4 models.

    Attributes:
        mean: Prediction mean in physical units, shape ``(N, 6)``.  Output
            order matches :data:`DEFAULT_OUTPUT_ORDER`.
        model_kind: Model family that produced the prediction.
        uncertainty_kind: Semantic meaning of the uncertainty array.
        uncertainty: Uncertainty values in physical units squared (variance),
            shape ``(N, 6)``, or ``None`` when unavailable.
        uncertainty_calibrated: Whether the uncertainty has been calibrated
            (``True`` only for ``CALIBRATED_PREDICTIVE_VARIANCE``).
        input_shape: Shape of the model input, e.g. ``(N, 7)``.
        output_order: Ordered output target names.
        output_units: Physical unit per output dimension.
        metadata: Provenance information (seed, checkpoint, device, etc.).
            Must be JSON-serializable where practical.  No model weights,
            tensors, or checkpoint contents.
    """

    mean: np.ndarray
    model_kind: ModelKind
    uncertainty_kind: UncertaintyKind
    uncertainty: np.ndarray | None
    uncertainty_calibrated: bool
    input_shape: tuple[int, ...]
    output_order: tuple[str, ...]
    output_units: tuple[str, ...]
    metadata: dict

    def __post_init__(self) -> None:
        """Validate all fields and establish array immutability."""
        # Mean: validate, copy, make read-only.
        object.__setattr__(self, "mean", _validate_mean(self.mean))

        # Input-shape metadata.
        object.__setattr__(self, "input_shape", _validate_input_shape(self.input_shape))

        # Output order and units metadata.
        object.__setattr__(self, "output_order", _validate_output_order(self.output_order))
        object.__setattr__(self, "output_units", _validate_output_units(self.output_units))

        # Metadata: shallow copy to isolate from caller mutations.
        object.__setattr__(self, "metadata", _validate_metadata(self.metadata))

        # Uncertainty: validate, copy, make read-only.
        object.__setattr__(
            self,
            "uncertainty",
            _validate_uncertainty(
                self.uncertainty,
                self.uncertainty_kind,
                self.mean.shape,
            ),
        )

        # Model/uncertainty/calibration compatibility.
        _validate_model_uncertainty_compatibility(
            self.model_kind,
            self.uncertainty_kind,
            self.uncertainty_calibrated,
            self.uncertainty,
        )


def validate_prediction_result(result: UnifiedPredictionResult) -> None:
    """Validate a :class:`UnifiedPredictionResult` instance.

    Instances constructed through the dataclass are validated at
    construction time.  This function is primarily useful for results
    received from external sources (e.g. deserialized from JSON).

    Raises:
        UnifiedPredictionError: If the result violates any contract
            invariant.
    """
    if not isinstance(result, UnifiedPredictionResult):
        raise UnifiedPredictionError(
            f"Expected UnifiedPredictionResult, got {type(result).__name__}."
        )
    _validate_mean(result.mean)
    _validate_uncertainty(
        result.uncertainty,
        result.uncertainty_kind,
        result.mean.shape,
    )
    _validate_model_uncertainty_compatibility(
        result.model_kind,
        result.uncertainty_kind,
        result.uncertainty_calibrated,
        result.uncertainty,
    )
