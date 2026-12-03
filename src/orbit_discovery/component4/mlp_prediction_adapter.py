"""Component 4 Batch 4 Step 2 — MLP prediction adapter.

Adapter around the existing five-member MLP deep ensemble (Batch 2).
Loads a trained DeepEnsemble from checkpoint and produces
UnifiedPredictionResult instances with MLP-specific uncertainty
semantics: ensemble disagreement (population variance), uncalibrated.

No existing Batch 2 source is modified.  The trained weights and
normalization statistics are treated as read-only.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from orbit_discovery.component4.deep_ensemble import DeepEnsemble
from orbit_discovery.component4.uncertainty import ensemble_variance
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

#: Uncertainty kinds the MLP adapter can produce.
_MLP_VALID_UNCERTAINTY_KINDS: frozenset[UncertaintyKind] = frozenset(
    {
        UncertaintyKind.NONE,
        UncertaintyKind.ENSEMBLE_DISAGREEMENT,
    }
)


class MLPredictionAdapter:
    """Prediction adapter around the existing five-member MLP deep ensemble.

    Parameters
    ----------
    checkpoint_dir : str or Path
        Directory containing ``ensemble_metadata.json`` and
        ``member_0.pt``…``member_4.pt`` (e.g.
        ``data/c4/models/deep_ensemble/run_42``).
    device : str, optional
        Torch device for inference.  Defaults to CUDA if available, else CPU.
    """

    def __init__(
        self,
        checkpoint_dir: str | Path,
        device: str | None = None,
    ):
        import torch

        self.checkpoint_dir = Path(checkpoint_dir)
        self.device = device if device is not None else (
            "cuda" if torch.cuda.is_available() else "cpu"
        )
        self.ensemble: DeepEnsemble | None = None

    @classmethod
    def load(
        cls,
        checkpoint_dir: str | Path,
        device: str | None = None,
    ) -> "MLPredictionAdapter":
        """Load a trained ensemble from a checkpoint directory.

        The ensemble's normalization statistics are loaded automatically
        from the dataset directory recorded in ``ensemble_metadata.json``.
        """
        adapter = cls(checkpoint_dir=checkpoint_dir, device=device)
        adapter._load()
        return adapter

    def _load(self) -> None:
        if not self.checkpoint_dir.is_dir():
            raise FileNotFoundError(
                f"MLP checkpoint directory not found: {self.checkpoint_dir}"
            )
        self.ensemble = DeepEnsemble.load(
            checkpoint_dir=self.checkpoint_dir,
            device=self.device,
        )
        if self.ensemble.normalization_stats is None:
            raise UnifiedPredictionError(
                f"Ensemble at {self.checkpoint_dir} has no normalization "
                "statistics."
            )

    def predict(
        self,
        inputs: np.ndarray,
        uncertainty_kind: UncertaintyKind = UncertaintyKind.ENSEMBLE_DISAGREEMENT,
    ) -> UnifiedPredictionResult:
        """Run inference and return a validated UnifiedPredictionResult.

        Parameters
        ----------
        inputs : np.ndarray
            Physical input array of shape (N, 7):
            [rx, ry, rz, vx, vy, vz, dt] in AU / AU/year / years.
        uncertainty_kind : UncertaintyKind
            Must be NONE or ENSEMBLE_DISAGREEMENT for MLP.

        Returns
        -------
        UnifiedPredictionResult
            Mean in physical units, optional ensemble-disagreement variance,
            uncertainty_calibrated=False.
        """
        if self.ensemble is None:
            raise UnifiedPredictionError(
                "Ensemble not loaded. Call load() first."
            )

        if uncertainty_kind not in _MLP_VALID_UNCERTAINTY_KINDS:
            raise UnifiedPredictionError(
                "MLP adapter supports uncertainty kinds NONE and "
                f"ENSEMBLE_DISAGREEMENT, got {uncertainty_kind.value}."
            )

        inputs = np.asarray(inputs, dtype=float)
        if inputs.ndim == 1:
            inputs = inputs.reshape(1, -1)
        if inputs.ndim != 2 or inputs.shape[1] != 7:
            raise UnifiedPredictionError(
                f"Expected inputs with shape (N, 7), got {inputs.shape}."
            )
        if not np.all(np.isfinite(inputs)):
            raise UnifiedPredictionError(
                "Inputs must contain only finite values."
            )
        if inputs.shape[0] == 0:
            raise UnifiedPredictionError(
                "Inputs must not be empty."
            )

        prediction = self.ensemble.predict(inputs)
        mean = prediction.ensemble_mean
        individual = prediction.individual_predictions

        if uncertainty_kind == UncertaintyKind.ENSEMBLE_DISAGREEMENT:
            # Population variance (1/M) across ensemble members, in physical
            # units^2.  This is an uncertainty proxy, not calibrated variance.
            uncertainty = ensemble_variance(individual)
            uncertainty_calibrated = False
        else:
            uncertainty = None
            uncertainty_calibrated = False

        result = UnifiedPredictionResult(
            mean=mean,
            model_kind=ModelKind.MLP,
            uncertainty_kind=uncertainty_kind,
            uncertainty=uncertainty,
            uncertainty_calibrated=uncertainty_calibrated,
            input_shape=(inputs.shape[0], 7),
            output_order=DEFAULT_OUTPUT_ORDER,
            output_units=DEFAULT_OUTPUT_UNITS,
            metadata={
                "model_kind": "mlp",
                "checkpoint_dir": str(self.checkpoint_dir),
                "device": str(self.device),
                "ensemble_size": self.ensemble.ensemble_size,
                "member_seeds": list(self.ensemble._member_seeds),
                "normalization_file": str(
                    Path(self.ensemble.dataset_dir) / "normalization.json"
                )
                if self.ensemble.dataset_dir is not None
                else None,
            },
        )
        validate_prediction_result(result)
        return result

    @property
    def is_loaded(self) -> bool:
        """True if the ensemble has been loaded."""
        return self.ensemble is not None

    @property
    def normalization_stats(self) -> dict[str, Any] | None:
        """Normalization statistics loaded from the ensemble checkpoint."""
        if self.ensemble is None:
            return None
        return self.ensemble.normalization_stats
