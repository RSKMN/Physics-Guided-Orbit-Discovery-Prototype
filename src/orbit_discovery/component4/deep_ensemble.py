"""Component 4 Batch 2 — MLP Deep Ensemble management.

Manages a collection of independently trained MLP members. Provides ensemble
prediction (individual members and mean) and coordinates checkpointing.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from orbit_discovery.component4.dataset import load_dataset
from orbit_discovery.component4.models import DEFAULT_MLP_CONFIG, MLPConfig, build_model
from orbit_discovery.component4.preprocessing import (
    inverse_normalize_targets,
)
from orbit_discovery.component4.training import DEFAULT_TRAINING_CONFIG, TrainingConfig, train_model

logger = logging.getLogger(__name__)


@dataclass
class EnsemblePrediction:
    """Ensemble prediction results.

    Attributes:
        individual_predictions: Array of shape (M, N, 6) with predictions
            from each of M ensemble members for N input samples.
        ensemble_mean: Array of shape (N, 6) with the mean across members.
    """

    individual_predictions: np.ndarray
    ensemble_mean: np.ndarray


@dataclass
class EnsembleTrainingResult:
    """Aggregate training results across all ensemble members."""

    member_results: List[dict] = field(default_factory=list)
    total_training_duration_seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "member_results": self.member_results,
            "total_training_duration_seconds": self.total_training_duration_seconds,
        }


class DeepEnsemble:
    """Manages an ensemble of independently trained MLP members.

    All members share the same architecture, dataset, train/validation/test
    splits, and normalization statistics.  Each member is initialized from a
    distinct random seed and trained independently, so ensemble diversity
    emerges from independent training rather than injected noise.
    """

    def __init__(
        self,
        ensemble_size: int = 5,
        config: Optional[MLPConfig] = None,
        device: str | None = None,
    ):
        import torch

        self.ensemble_size = ensemble_size
        self.config = config if config is not None else DEFAULT_MLP_CONFIG
        self.device = torch.device(
            device if device is not None else ("cuda" if torch.cuda.is_available() else "cpu")
        )
        self.members: List[MLP] = []
        self.normalization_stats: Optional[Dict[str, Any]] = None
        self.dataset_dir: Optional[Path] = None
        self.training_result: Optional[EnsembleTrainingResult] = None
        self._member_seeds: List[int] = []

    # ------------------------------------------------------------------
    # Training
    # ------------------------------------------------------------------

    def fit(
        self,
        dataset_dir: Path | str,
        training_config: Optional[TrainingConfig] = None,
        master_seed: int = 42,
        checkpoint_root: Path | str | None = None,
    ) -> EnsembleTrainingResult:
        """Train all ensemble members on the same dataset.

        Parameters
        ----------
        dataset_dir : str or Path
            Directory containing train.csv, val.csv, test.csv,
            normalization.json, metadata.json (Batch 1 output layout).
        training_config : TrainingConfig, optional
            Per-member training hyperparameters.
        master_seed : int
            Master seed; member i uses master_seed + i.
        checkpoint_root : str or Path, optional
            Root directory for checkpoints. Defaults to
            ``<repo>/data/c4/models/deep_ensemble/run_<master_seed>``.

        Returns
        -------
        EnsembleTrainingResult
        """

        if training_config is None:
            training_config = DEFAULT_TRAINING_CONFIG

        dataset_dir = Path(dataset_dir)
        if not dataset_dir.is_dir():
            raise ValueError(f"Dataset directory not found: {dataset_dir}")

        dataset = load_dataset(dataset_dir)
        if dataset.normalization is None:
            raise ValueError(
                f"Dataset {dataset_dir} has no normalization.json; "
                "cannot train without normalization statistics."
            )

        self.normalization_stats = dataset.normalization
        self.dataset_dir = dataset_dir

        if checkpoint_root is None:
            repo_root = Path(__file__).resolve().parents[3]
            checkpoint_root = (
                repo_root / "data" / "c4" / "models" / "deep_ensemble" / f"run_{master_seed}"
            )
        checkpoint_root = Path(checkpoint_root)
        checkpoint_root.mkdir(parents=True, exist_ok=True)

        # Derive distinct seeds for each member.
        self._member_seeds = [master_seed + i for i in range(self.ensemble_size)]

        member_results: List[dict] = []
        total_duration = 0.0

        for i in range(self.ensemble_size):
            seed = self._member_seeds[i]
            logger.info(
                f"Training ensemble member {i} / {self.ensemble_size} (seed={seed})"
            )

            # Build a fresh model seeded from the config seed + member offset.
            member_config = MLPConfig(
                input_dim=self.config.input_dim,
                output_dim=self.config.output_dim,
                hidden_dims=self.config.hidden_dims,
                activation=self.config.activation,
                seed=seed,
            )
            from orbit_discovery.component4.models import MLP

            wrapped = MLP(config=member_config, device=str(self.device))

            member_checkpoint = checkpoint_root / f"member_{i}.pt"

            result = train_model(
                model=wrapped,
                train_df=dataset.train,
                val_df=dataset.val,
                config=training_config,
                normalization=self.normalization_stats,
                device=str(self.device),
                checkpoint_path=str(member_checkpoint),
            )
            result.member_id = i
            result.seed = seed

            self.members.append(wrapped)
            member_results.append(result.to_dict())
            total_duration += result.training_duration_seconds

        self.training_result = EnsembleTrainingResult(
            member_results=member_results,
            total_training_duration_seconds=total_duration,
        )

        # Persist ensemble metadata.
        metadata = {
            "ensemble_size": self.ensemble_size,
            "config": asdict(self.config),
            "training_config": asdict(training_config),
            "master_seed": master_seed,
            "member_seeds": self._member_seeds,
            "dataset_dir": str(dataset_dir),
            "normalization_file": str(dataset_dir / "normalization.json"),
            "checkpoint_dir": str(checkpoint_root),
            "device": str(self.device),
        }
        with (checkpoint_root / "ensemble_metadata.json").open(
            "w", encoding="utf-8"
        ) as f:
            json.dump(metadata, f, indent=4)

        return self.training_result

    # ------------------------------------------------------------------
    # Prediction
    # ------------------------------------------------------------------

    def predict(self, inputs: np.ndarray) -> EnsemblePrediction:
        """Run inference through all ensemble members.

        Parameters
        ----------
        inputs : np.ndarray
            Array of shape (N, 7) with rows
            [rx, ry, rz, vx, vy, vz, dt] in physical units.

        Returns
        -------
        EnsemblePrediction
            individual_predictions of shape (M, N, 6) and ensemble_mean of
            shape (N, 6), both in physical units (AU / AU/year).
        """
        import torch

        if not self.members:
            raise RuntimeError("Ensemble has no trained members; call fit() first.")
        if self.normalization_stats is None:
            raise RuntimeError("Ensemble has no normalization statistics.")

        inputs = np.asarray(inputs, dtype=float)
        if inputs.ndim == 1:
            inputs = inputs.reshape(1, -1)
        if inputs.shape[1] != 7:
            raise ValueError(
                f"Expected inputs with 7 features, got shape {inputs.shape}."
            )

        # Normalize features manually using training stats.
        feature_cols = [
            "state_rx_au",
            "state_ry_au",
            "state_rz_au",
            "state_vx_au_per_year",
            "state_vy_au_per_year",
            "state_vz_au_per_year",
            "dt_years",
        ]
        X = inputs.copy()
        for j, col in enumerate(feature_cols):
            stat = self.normalization_stats["features"][col]
            X[:, j] = (X[:, j] - float(stat["mean"])) / float(stat["std"])

        X_tensor = torch.tensor(X, dtype=torch.float32).to(self.device)

        all_preds: List[np.ndarray] = []
        for member in self.members:
            member.module.eval()
            with torch.no_grad():
                y_norm = member.module(X_tensor).detach().cpu().numpy()
            y_phys = inverse_normalize_targets(y_norm, self.normalization_stats)
            all_preds.append(y_phys)

        individual_predictions = np.stack(all_preds, axis=0)  # (M, N, 6)
        ensemble_mean = np.mean(individual_predictions, axis=0)  # (N, 6)

        return EnsemblePrediction(
            individual_predictions=individual_predictions,
            ensemble_mean=ensemble_mean,
        )

    # ------------------------------------------------------------------
    # Checkpoint persistence
    # ------------------------------------------------------------------

    def save_metadata(self, checkpoint_dir: Path | str) -> None:
        """Write ensemble metadata JSON (normally done during fit)."""

        checkpoint_dir = Path(checkpoint_dir)
        checkpoint_dir.mkdir(parents=True, exist_ok=True)

        metadata = {
            "ensemble_size": self.ensemble_size,
            "config": asdict(self.config),
            "member_seeds": self._member_seeds,
            "device": str(self.device),
            "dataset_dir": str(self.dataset_dir) if self.dataset_dir else None,
            "normalization_file": str(
                Path(self.dataset_dir) / "normalization.json"
            )
            if self.dataset_dir
            else None,
        }
        with (checkpoint_dir / "ensemble_metadata.json").open(
            "w", encoding="utf-8"
        ) as f:
            json.dump(metadata, f, indent=4)

    @classmethod
    def load(
        cls,
        checkpoint_dir: Path | str,
        device: str | None = None,
    ) -> "DeepEnsemble":
        """Load an ensemble from a checkpoint directory.

        Loads ensemble_metadata.json and each member_<i>.pt state dict,
        rebuilding the MLP members from the recorded config.
        """

        checkpoint_dir = Path(checkpoint_dir)
        metadata_path = checkpoint_dir / "ensemble_metadata.json"
        if not metadata_path.exists():
            raise FileNotFoundError(
                f"ensemble_metadata.json not found in {checkpoint_dir}"
            )
        import torch

        with metadata_path.open("r", encoding="utf-8") as f:
            metadata = json.load(f)

        config_dict = dict(metadata["config"])
        if "hidden_dims" in config_dict:
            config_dict["hidden_dims"] = tuple(config_dict["hidden_dims"])
        config = MLPConfig(**config_dict)
        ensemble = cls(
            ensemble_size=metadata["ensemble_size"],
            config=config,
            device=device,
        )
        ensemble._member_seeds = metadata.get("member_seeds", [])

        for i in range(ensemble.ensemble_size):
            member_path = checkpoint_dir / f"member_{i}.pt"
            if not member_path.exists():
                raise FileNotFoundError(
                    f"Member checkpoint not found: {member_path}"
                )
            from orbit_discovery.component4.models import MLP

            wrapped = MLP(config=config, device=str(ensemble.device))
            wrapped.module.load_state_dict(
                torch.load(member_path, map_location=ensemble.device)
            )
            wrapped.module.eval()
            ensemble.members.append(wrapped)

        # Load normalization stats if a dataset dir is recorded.
        if metadata.get("dataset_dir"):
            from orbit_discovery.component4.dataset import load_dataset

            dataset = load_dataset(metadata["dataset_dir"])
            ensemble.normalization_stats = dataset.normalization
            ensemble.dataset_dir = Path(metadata["dataset_dir"])

        return ensemble
