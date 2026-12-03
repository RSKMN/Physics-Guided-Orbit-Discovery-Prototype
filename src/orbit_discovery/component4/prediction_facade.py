"""Component 4 Batch 4 Step 2 — Unified prediction facade.

Common prediction entry point over the MLP and GP adapters.  Routes requests
to the correct adapter, preserves model-specific uncertainty semantics, and
returns UnifiedPredictionResult instances.

This is a common interface, not a hybrid predictor: MLP and GP predictions
are never combined, averaged, or fused.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from orbit_discovery.component4.gp_prediction_adapter import GPpredictionAdapter
from orbit_discovery.component4.mlp_prediction_adapter import MLPredictionAdapter
from orbit_discovery.component4.unified_prediction import (
    ModelKind,
    N_OUTPUTS,
    UnifiedPredictionError,
    UnifiedPredictionResult,
    UncertaintyKind,
    validate_prediction_result,
)

#: Default uncertainty kind per model kind when not explicitly specified.
#: MLP defaults to ensemble disagreement (its only numeric uncertainty).
#: GP defaults to raw predictive variance (the safe, non-claiming option).
_DEFAULT_UNCERTAINTY_KIND: dict[ModelKind, UncertaintyKind] = {
    ModelKind.MLP: UncertaintyKind.ENSEMBLE_DISAGREEMENT,
    ModelKind.GP: UncertaintyKind.PREDICTIVE_VARIANCE,
}


class UnifiedPredictionFacade:
    """Common prediction entry point over MLP and GP adapters.

    Register adapters with ``register_mlp_adapter`` and
    ``register_gp_adapter``, then call ``predict`` to route requests.
    """

    def __init__(self) -> None:
        self._mlp_adapter: MLPredictionAdapter | None = None
        self._gp_adapters: dict[int, GPpredictionAdapter] = {}

    # ------------------------------------------------------------------
    # Adapter registration
    # ------------------------------------------------------------------

    def register_mlp_adapter(self, adapter: MLPredictionAdapter) -> None:
        """Register the MLP adapter."""
        self._mlp_adapter = adapter

    def register_gp_adapter(
        self,
        model_seed: int,
        adapter: GPpredictionAdapter,
    ) -> None:
        """Register a GP adapter for the given model seed."""
        self._gp_adapters[int(model_seed)] = adapter

    # ------------------------------------------------------------------
    # Prediction
    # ------------------------------------------------------------------

    def predict(
        self,
        inputs: np.ndarray,
        model_kind: ModelKind,
        uncertainty_kind: UncertaintyKind | None = None,
        model_seed: int | None = None,
    ) -> UnifiedPredictionResult:
        """Run prediction through the selected model adapter.

        Parameters
        ----------
        inputs : np.ndarray
            Physical input array of shape (N, 7):
            [rx, ry, rz, vx, vy, vz, dt] in AU / AU/year / years.
        model_kind : ModelKind
            Model family: MLP or GP.
        uncertainty_kind : UncertaintyKind, optional
            Uncertainty semantic.  Defaults to ENSEMBLE_DISAGREEMENT for MLP
            and PREDICTIVE_VARIANCE for GP.  For GP,
            CALIBRATED_PREDICTIVE_VARIANCE requires a calibrated adapter.
        model_seed : int, optional
            GP seed (42, 101, or 202).  Required for GP predictions.

        Returns
        -------
        UnifiedPredictionResult
            Validated prediction result with model-specific uncertainty
            semantics preserved.
        """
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

        # Resolve uncertainty-kind default.
        if uncertainty_kind is None:
            if model_kind not in _DEFAULT_UNCERTAINTY_KIND:
                raise UnifiedPredictionError(
                    f"Unsupported model kind: {model_kind}."
                )
            uncertainty_kind = _DEFAULT_UNCERTAINTY_KIND[model_kind]

        # Route to the correct adapter.
        if model_kind == ModelKind.MLP:
            adapter = self._mlp_adapter
            if adapter is None:
                raise UnifiedPredictionError(
                    "MLP adapter not registered. Call register_mlp_adapter()."
                )
            result = adapter.predict(
                inputs,
                uncertainty_kind=uncertainty_kind,
            )
        elif model_kind == ModelKind.GP:
            if model_seed is None:
                raise UnifiedPredictionError(
                    "model_seed is required for GP predictions."
                )
            adapter = self._gp_adapters.get(int(model_seed))
            if adapter is None:
                raise UnifiedPredictionError(
                    f"No GP adapter registered for seed {model_seed}."
                )
            result = adapter.predict(
                inputs,
                uncertainty_kind=uncertainty_kind,
            )
        else:
            raise UnifiedPredictionError(
                f"Unsupported model kind: {model_kind}."
            )

        # Validate before returning.
        validate_prediction_result(result)
        return result

    # ------------------------------------------------------------------
    # Convenience factory
    # ------------------------------------------------------------------

    @classmethod
    def with_default_adapters(
        cls,
        mlp_checkpoint_dir: str | Path | None = None,
        gp_checkpoint_dir: str | Path | None = None,
        gp_normalization_path: str | Path | None = None,
        gp_calibration_dir: str | Path | None = None,
        device: str | None = None,
    ) -> "UnifiedPredictionFacade":
        """Build a facade with adapters loaded from default checkpoint paths.

        Parameters
        ----------
        mlp_checkpoint_dir : str or Path, optional
            MLP ensemble checkpoint directory.  Defaults to
            ``data/c4/models/deep_ensemble/run_42``.
        gp_checkpoint_dir : str or Path, optional
            GP checkpoint root containing ``seed_{seed}/`` directories.
            Defaults to ``data/c4/models/gp_six_output``.
        gp_normalization_path : str or Path, optional
            GP normalization file.  Defaults to the expanded dataset
            normalization.
        gp_calibration_dir : str or Path, optional
            GP calibration directory containing ``seed_{seed}/calibration.json``.
            Defaults to ``data/c4/calibration``.
        device : str, optional
            Torch device for inference.
        """
        facade = cls()

        repo_root = Path(__file__).resolve().parents[3]

        if mlp_checkpoint_dir is None:
            mlp_checkpoint_dir = (
                repo_root / "data" / "c4" / "models" / "deep_ensemble" / "run_42"
            )
        if mlp_checkpoint_dir is not None:
            mlp_adapter = MLPredictionAdapter.load(
                checkpoint_dir=mlp_checkpoint_dir,
                device=device,
            )
            facade.register_mlp_adapter(mlp_adapter)

        if gp_checkpoint_dir is not None:
            for seed in (42, 101, 202):
                gp_adapter = GPpredictionAdapter.load(
                    model_seed=seed,
                    checkpoint_dir=gp_checkpoint_dir,
                    calibration_dir=gp_calibration_dir,
                    normalization_path=gp_normalization_path,
                    device=device,
                )
                facade.register_gp_adapter(seed, gp_adapter)

        return facade
