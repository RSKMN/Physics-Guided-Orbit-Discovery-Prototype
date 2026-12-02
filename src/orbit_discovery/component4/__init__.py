"""Component 4 — ML-based active learning for intelligent future observation selection.

Batch 1 provides dataset infrastructure:

- Dataset generation from Component 1 trajectories
- Preprocessing and normalization
- Dataset serialization and loading
- Reproducible train/validation/test splitting by trajectory ID
- Validation of dataset integrity

Batch 2 adds the first ML prediction engine:

- MLP surrogate model (configurable architecture)
- Training pipeline with early stopping and checkpointing
- Five-member MLP Deep Ensemble for future Cartesian state prediction
- Ensemble disagreement-based uncertainty quantification

Batch 1 modules remain free of PyTorch so that dataset infrastructure can be
used independently of ML dependencies. Batch 2 modules (models, training,
deep_ensemble, uncertainty) require PyTorch and import it lazily at use time.
"""

from __future__ import annotations

__all__ = [
    "data_generation",
    "preprocessing",
    "dataset",
    "validation",
    "models",
    "training",
    "deep_ensemble",
    "uncertainty",
]
