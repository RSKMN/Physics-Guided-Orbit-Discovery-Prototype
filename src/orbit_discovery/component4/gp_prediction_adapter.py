"""Component 4 Batch 4 Step 2 — GP prediction adapter.

Adapter around the existing six-output GP (Batch 3).  Loads all six scalar
GP checkpoints for one selected seed, plus the matching normalization and
(when calibrated predictions are requested) the Phase 4.2 calibration
artifact.  Produces UnifiedPredictionResult instances with GP-specific
uncertainty semantics: raw predictive variance or calibrated predictive
variance.

No existing Batch 3 source is modified.  Checkpoints, calibration artifacts,
and normalization files are treated as read-only.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from orbit_discovery.component4.data_generation import TARGET_COLUMNS
from orbit_discovery.component4.gp_models import GPConfig
from orbit_discovery.component4.preprocessing import load_normalization
from orbit_discovery.component4.six_output_gp import SixOutputGP
from orbit_discovery.component4.uncertainty_calibration import (
    CalibrationParams,
    OUTPUT_ORDER,
    apply_variance_scaling,
    load_calibration,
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

#: Uncertainty kinds the GP adapter can produce.
_GP_VALID_UNCERTAINTY_KINDS: frozenset[UncertaintyKind] = frozenset(
    {
        UncertaintyKind.NONE,
        UncertaintyKind.PREDICTIVE_VARIANCE,
        UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE,
    }
)

#: Repository root, computed from this file's location.
_REPO_ROOT: Path = Path(__file__).resolve().parents[3]

#: Default dataset directory for GP checkpoints (all seeds share one dataset).
_DEFAULT_DATASET_DIR: Path = (
    _REPO_ROOT / "data" / "c4" / "datasets" / "c4_expanded_20000_seed42"
)

#: Default normalization file path.
_DEFAULT_NORMALIZATION_PATH: Path = (
    _DEFAULT_DATASET_DIR / "normalization.json"
)


class GPpredictionAdapter:
    """Prediction adapter around the existing six-output GP.

    Parameters
    ----------
    model_seed : int
        GP seed (42, 101, or 202).  Selects the checkpoint directory
        ``seed_{seed}`` and the matching calibration artifact.
    checkpoint_dir : str or Path
        Root directory containing ``seed_{seed}/target_{col}/model.pth``
        checkpoints (e.g. ``data/c4/models/gp_six_output``).
    calibration_dir : str or Path, optional
        Directory containing ``seed_{seed}/calibration.json``.  Required when
        ``uncertainty_kind=CALIBRATED_PREDICTIVE_VARIANCE`` is requested.
    normalization_path : str or Path, optional
        Path to ``normalization.json``.  Defaults to the expanded dataset
        normalization used to train all GP checkpoints.
    device : str, optional
        Torch device for inference.  Defaults to CUDA if available, else CPU.
    """

    def __init__(
        self,
        model_seed: int,
        checkpoint_dir: str | Path,
        calibration_dir: str | Path | None = None,
        normalization_path: str | Path | None = None,
        device: str | None = None,
    ):
        import torch

        self.model_seed = int(model_seed)
        self.checkpoint_dir = Path(checkpoint_dir)
        self.calibration_dir = (
            Path(calibration_dir) if calibration_dir is not None else None
        )
        self.normalization_path = (
            Path(normalization_path)
            if normalization_path is not None
            else _DEFAULT_NORMALIZATION_PATH
        )
        self.device = device if device is not None else (
            "cuda" if torch.cuda.is_available() else "cpu"
        )
        self.gp_model: SixOutputGP | None = None
        self.normalization: dict[str, Any] | None = None
        self.calibration: CalibrationParams | None = None
        self.inducing_point_count: int | None = None
        self.kernel_type: str | None = None

    @classmethod
    def load(
        cls,
        model_seed: int,
        checkpoint_dir: str | Path,
        calibration_dir: str | Path | None = None,
        normalization_path: str | Path | None = None,
        device: str | None = None,
    ) -> "GPpredictionAdapter":
        """Load all six GP checkpoints, normalization, and (optionally) calibration."""
        adapter = cls(
            model_seed=model_seed,
            checkpoint_dir=checkpoint_dir,
            calibration_dir=calibration_dir,
            normalization_path=normalization_path,
            device=device,
        )
        adapter._load()
        return adapter

    def _load(self) -> None:
        seed_dir = self.checkpoint_dir / f"seed_{self.model_seed}"
        if not seed_dir.is_dir():
            raise FileNotFoundError(
                f"GP checkpoint seed directory not found: {seed_dir}"
            )

        # Read checkpoint config to get inducing point count and kernel type.
        config_path = seed_dir / TARGET_COLUMNS[0] / "config.json"
        if not config_path.exists():
            raise FileNotFoundError(
                f"GP checkpoint config not found: {config_path}"
            )
        with config_path.open("r", encoding="utf-8") as f:
            ckpt_config = json.load(f)

        self.inducing_point_count = int(ckpt_config["inducing_point_count"])
        self.kernel_type = str(ckpt_config["kernel_type"])
        ard = bool(ckpt_config.get("ard", True))

        config = GPConfig(
            input_dim=7,
            inducing_point_count=self.inducing_point_count,
            kernel_type=self.kernel_type,
            ard=ard,
            seed=self.model_seed,
        )

        # Inducing points: count must match the training configuration
        # (256 per the actual checkpoints) so state dicts load correctly.
        # The values themselves do not affect state-dict loading.
        import torch

        inducing_points = torch.zeros(self.inducing_point_count, 7)

        self.gp_model = SixOutputGP(
            inducing_points=inducing_points,
            config=config,
        )

        # Load state dicts for all six targets.
        for target in TARGET_COLUMNS:
            target_dir = seed_dir / target
            ckpt_path = target_dir / "model.pth"
            if not ckpt_path.exists():
                raise FileNotFoundError(
                    f"GP checkpoint not found: {ckpt_path}"
                )
            ckpt = torch.load(ckpt_path, map_location=self.device)
            self.gp_model.models[target].load_state_dict(
                ckpt["model_state_dict"]
            )
            self.gp_model.likelihoods[target].load_state_dict(
                ckpt["likelihood_state_dict"]
            )
            self.gp_model.models[target].eval()
            self.gp_model.likelihoods[target].eval()

        # Load normalization.
        if not self.normalization_path.exists():
            raise FileNotFoundError(
                f"Normalization file not found: {self.normalization_path}"
            )
        self.normalization = load_normalization(self.normalization_path)

        # Load calibration if a calibration directory was provided.
        if self.calibration_dir is not None:
            cal_path = (
                self.calibration_dir / f"seed_{self.model_seed}" / "calibration.json"
            )
            if not cal_path.exists():
                raise FileNotFoundError(
                    f"Calibration artifact not found: {cal_path}"
                )
            self.calibration = load_calibration(cal_path)
            # Validate seed correspondence between model and calibration.
            if self.calibration.seed != self.model_seed:
                raise UnifiedPredictionError(
                    f"Calibration seed ({self.calibration.seed}) does not "
                    f"match model seed ({self.model_seed}).  Do not pair a "
                    f"GP checkpoint with another seed's calibration artifact."
                )

    def predict(
        self,
        inputs: np.ndarray,
        uncertainty_kind: UncertaintyKind = UncertaintyKind.PREDICTIVE_VARIANCE,
    ) -> UnifiedPredictionResult:
        """Run inference and return a validated UnifiedPredictionResult.

        Parameters
        ----------
        inputs : np.ndarray
            Physical input array of shape (N, 7):
            [rx, ry, rz, vx, vy, vz, dt] in AU / AU/year / years.
        uncertainty_kind : UncertaintyKind
            One of NONE, PREDICTIVE_VARIANCE, or CALIBRATED_PREDICTIVE_VARIANCE.
            CALIBRATED_PREDICTIVE_VARIANCE requires a loaded calibration
            artifact.

        Returns
        -------
        UnifiedPredictionResult
            Mean and optional variance in physical units.  Variance units are
            AU^2 for position and (AU/year)^2 for velocity.
        """
        if self.gp_model is None:
            raise UnifiedPredictionError(
                "GP model not loaded. Call load() first."
            )
        if self.normalization is None:
            raise UnifiedPredictionError(
                "Normalization not loaded. Call load() first."
            )

        if uncertainty_kind not in _GP_VALID_UNCERTAINTY_KINDS:
            raise UnifiedPredictionError(
                "GP adapter supports uncertainty kinds NONE, "
                "PREDICTIVE_VARIANCE, and CALIBRATED_PREDICTIVE_VARIANCE, "
                f"got {uncertainty_kind.value}."
            )

        if uncertainty_kind == UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE:
            if self.calibration is None:
                raise UnifiedPredictionError(
                    f"CALIBRATED_PREDICTIVE_VARIANCE requested for seed "
                    f"{self.model_seed} but no calibration artifact was "
                    f"loaded.  Provide calibration_dir containing "
                    f"seed_{self.model_seed}/calibration.json."
                )
            if self.calibration.seed != self.model_seed:
                raise UnifiedPredictionError(
                    f"Calibration seed ({self.calibration.seed}) does not "
                    f"match model seed ({self.model_seed})."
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

        # GP prediction: mean and variance already in physical units via
        # predict_gp's inverse normalization (var_phys = var_norm * std^2).
        predictions = self.gp_model.predict(
            inputs,
            normalization=self.normalization,
            device=self.device,
        )
        mean = predictions["mean"]
        variance = predictions["variance"]

        if variance.shape != (inputs.shape[0], N_OUTPUTS):
            raise UnifiedPredictionError(
                f"GP prediction variance has unexpected shape "
                f"{variance.shape}; expected ({inputs.shape[0]}, {N_OUTPUTS})."
            )

        # Validate raw variance: non-negative and finite.
        if not np.all(np.isfinite(variance)):
            raise UnifiedPredictionError(
                "GP predictive variance contains non-finite values."
            )
        if np.any(variance < 0.0):
            raise UnifiedPredictionError(
                "GP predictive variance contains negative values."
            )

        uncertainty_calibrated = False
        if uncertainty_kind == UncertaintyKind.CALIBRATED_PREDICTIVE_VARIANCE:
            assert self.calibration is not None
            # Extract float factors per output, matching OUTPUT_ORDER.
            factors = {
                output: self.calibration.variance_scaling[output].calibration_factor
                for output in OUTPUT_ORDER
            }
            # Apply per-output variance scaling: var_cal = factor * var_original.
            # Input array is not mutated by apply_variance_scaling.
            variance = apply_variance_scaling(
                variance,
                factors,
                output_names=list(OUTPUT_ORDER),
            )
            uncertainty_calibrated = True
        elif uncertainty_kind == UncertaintyKind.NONE:
            variance = None

        result = UnifiedPredictionResult(
            mean=mean,
            model_kind=ModelKind.GP,
            uncertainty_kind=uncertainty_kind,
            uncertainty=variance,
            uncertainty_calibrated=uncertainty_calibrated,
            input_shape=(inputs.shape[0], 7),
            output_order=DEFAULT_OUTPUT_ORDER,
            output_units=DEFAULT_OUTPUT_UNITS,
            metadata={
                "model_kind": "gp",
                "model_seed": self.model_seed,
                "checkpoint_dir": str(self.checkpoint_dir),
                "seed_dir": str(self.checkpoint_dir / f"seed_{self.model_seed}"),
                "device": self.device,
                "inducing_point_count": self.inducing_point_count,
                "kernel_type": self.kernel_type,
                "normalization_path": str(self.normalization_path),
                "calibration_path": str(
                    self.calibration_dir / f"seed_{self.model_seed}" / "calibration.json"
                )
                if self.calibration_dir is not None
                else None,
                "uncertainty_calibrated": uncertainty_calibrated,
            },
        )
        validate_prediction_result(result)
        return result

    @property
    def is_loaded(self) -> bool:
        """True if the GP model has been loaded."""
        return self.gp_model is not None
