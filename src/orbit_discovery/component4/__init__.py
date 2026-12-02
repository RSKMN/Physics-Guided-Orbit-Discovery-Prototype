"""Component 4 — ML-based active learning for intelligent future observation selection.

Batch 1 provides dataset infrastructure only:

- Dataset generation from Component 1 trajectories
- Preprocessing and normalization
- Dataset serialization and loading
- Reproducible train/validation/test splitting by trajectory ID
- Validation of dataset integrity

No ML models, uncertainty estimation, acquisition scoring, or observation
selection are implemented in Batch 1. Those belong to later batches.

The package deliberately avoids importing PyTorch so that the dataset
infrastructure does not require ML dependencies.
"""

from __future__ import annotations

__all__ = [
    "data_generation",
    "preprocessing",
    "dataset",
    "validation",
]
