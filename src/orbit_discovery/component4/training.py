"""Component 4 Batch 2 — MLP training pipeline.

Trains an individual MLP surrogate on normalized training data with
validation-based early stopping, saving the best checkpoint.  All tensors
are standardized using Batch 1 normalization statistics; the module never
touches the test split.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from orbit_discovery.component4.models import DEFAULT_MLP_CONFIG, MLP, MLPConfig
from orbit_discovery.component4.preprocessing import (
    apply_normalization,
    extract_features,
    extract_targets,
)


@dataclass
class TrainingConfig:
    """Hyperparameters for training a single MLP ensemble member.

    Attributes:
        learning_rate: Adam learning rate.
        batch_size: Mini-batch size.
        max_epochs: Maximum number of training epochs.
        weight_decay: L2 regularization strength (Adam weight_decay).
        optimizer: Optimizer name ("adam" supported).
        loss: Loss function name ("mse" supported).
        early_stopping_patience: Epochs with no validation improvement
            before stopping.
        seed: Random seed for this member's initialization and shuffling.
    """

    learning_rate: float = 1e-3
    batch_size: int = 64
    max_epochs: int = 200
    weight_decay: float = 1e-4
    optimizer: str = "adam"
    loss: str = "mse"
    early_stopping_patience: int = 20
    seed: int = 42


#: Default training configuration for Batch 2.
DEFAULT_TRAINING_CONFIG = TrainingConfig()


class TrainingError(ValueError):
    """Raised when training cannot proceed."""


@dataclass
class TrainingResult:
    """Outcome of training a single MLP ensemble member.

    Attributes:
        member_id: Ensemble member index.
        seed: Random seed used for this member.
        best_epoch: Epoch at which the best validation loss was recorded.
        best_val_loss: Best validation loss (normalized MSE units).
        history: Per-epoch dict with "train_loss" and "val_loss" lists.
        training_duration_seconds: Total wall-clock training time.
        device: Device used for training ("cuda" or "cpu").
        checkpoint_path: Path to the saved best state dict, if any.
        config: The training configuration used.
    """

    member_id: int
    seed: int
    best_epoch: int
    best_val_loss: float
    history: dict[str, list[float]] = field(default_factory=dict)
    training_duration_seconds: float = 0.0
    device: str = "cpu"
    checkpoint_path: str | None = None
    config: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "member_id": self.member_id,
            "seed": self.seed,
            "best_epoch": self.best_epoch,
            "best_val_loss": float(self.best_val_loss),
            "history": self.history,
            "training_duration_seconds": self.training_duration_seconds,
            "device": self.device,
            "checkpoint_path": self.checkpoint_path,
            "config": self.config,
        }


def _make_dataloaders(
    train_df, val_df, feature_columns, target_columns, normalization, batch_size, seed
):
    """Build PyTorch DataLoaders from train/val dataframes using normalization."""

    import torch
    from torch.utils.data import DataLoader, TensorDataset

    X_train, y_train = apply_normalization(train_df, normalization, feature_columns, target_columns)
    X_val, y_val = apply_normalization(val_df, normalization, feature_columns, target_columns)

    train_tensor = TensorDataset(
        torch.tensor(X_train, dtype=torch.float32),
        torch.tensor(y_train, dtype=torch.float32),
    )
    val_tensor = TensorDataset(
        torch.tensor(X_val, dtype=torch.float32),
        torch.tensor(y_val, dtype=torch.float32),
    )

    generator = torch.Generator()
    generator.manual_seed(seed)

    train_loader = DataLoader(
        train_tensor,
        batch_size=batch_size,
        shuffle=True,
        generator=generator,
    )
    val_loader = DataLoader(
        val_tensor,
        batch_size=max(batch_size, len(val_tensor)),
        shuffle=False,
    )
    return train_loader, val_loader


def _build_optimizer(name: str, model_params, learning_rate: float, weight_decay: float):
    """Build an optimizer by name."""

    import torch

    name = name.lower()
    if name == "adam":
        return torch.optim.Adam(model_params, lr=learning_rate, weight_decay=weight_decay)
    raise TrainingError(f"Unsupported optimizer '{name}'. Supported: ['adam'].")


def _build_loss(name: str):
    """Build a loss function by name."""

    import torch

    name = name.lower()
    if name == "mse":
        return torch.nn.MSELoss()
    raise TrainingError(f"Unsupported loss '{name}'. Supported: ['mse'].")


def train_model(
    model: MLP,
    train_df,
    val_df,
    config: TrainingConfig | None = None,
    feature_columns: list[str] | None = None,
    target_columns: list[str] | None = None,
    normalization: dict | None = None,
    device: str | None = None,
    checkpoint_path: str | None = None,
) -> TrainingResult:
    """Train a single MLP ensemble member.

    Trains on the training split with validation-based early stopping.  The
    best validation checkpoint (state dict) is saved to ``checkpoint_path``
    when provided.  The test split is never used.

    Parameters
    ----------
    model : MLP
        The model to train (will be moved to ``device`` and set to train mode).
    train_df, val_df : pandas.DataFrame
        Training and validation split dataframes.
    config : TrainingConfig, optional
        Training hyperparameters. Defaults to ``DEFAULT_TRAINING_CONFIG``.
    feature_columns, target_columns : list of str, optional
        Column names. Defaults to the Batch 1 feature/target columns.
    normalization : dict, optional
        Training-fit normalization statistics. Required.
    device : str, optional
        Device to train on ("cuda" or "cpu"). Auto-detected if omitted.
    checkpoint_path : str, optional
        Path to save the best state dict.

    Returns
    -------
    TrainingResult
        Training history, best validation loss, duration, and metadata.
    """

    import torch

    if config is None:
        config = DEFAULT_TRAINING_CONFIG
    if normalization is None:
        raise TrainingError("Normalization statistics are required for training.")

    if config.optimizer not in ("adam",):
        raise TrainingError(f"Unsupported optimizer '{config.optimizer}'.")
    if config.loss not in ("mse",):
        raise TrainingError(f"Unsupported loss '{config.loss}'.")

    device_obj = torch.device(
        device if device is not None else ("cuda" if torch.cuda.is_available() else "cpu")
    )
    model.to(device_obj)
    model.train()

    train_loader, val_loader = _make_dataloaders(
        train_df,
        val_df,
        feature_columns,
        target_columns,
        normalization,
        config.batch_size,
        config.seed,
    )

    optimizer = _build_optimizer(
        config.optimizer, model.module.parameters(), config.learning_rate, config.weight_decay
    )
    criterion = _build_loss(config.loss)

    history: dict[str, list[float]] = {"train_loss": [], "val_loss": []}
    best_val_loss = math.inf
    best_epoch = 0
    best_state = None
    patience_counter = 0

    start_time = time.perf_counter()

    try:
        for epoch in range(1, config.max_epochs + 1):
            # ── Training step ──────────────────────────────────────────
            model.train()
            train_loss_sum = 0.0
            train_batches = 0
            for xb, yb in train_loader:
                xb = xb.to(device_obj)
                yb = yb.to(device_obj)

                optimizer.zero_grad()
                preds = model.module(xb)
                loss = criterion(preds, yb)
                loss.backward()
                optimizer.step()

                train_loss_sum += float(loss.item())
                train_batches += 1
            train_loss = train_loss_sum / max(train_batches, 1)

            # ── Validation step ────────────────────────────────────────
            model.eval()
            val_loss_sum = 0.0
            val_batches = 0
            with torch.no_grad():
                for xb, yb in val_loader:
                    xb = xb.to(device_obj)
                    yb = yb.to(device_obj)
                    preds = model.module(xb)
                    loss = criterion(preds, yb)
                    val_loss_sum += float(loss.item())
                    val_batches += 1
            val_loss = val_loss_sum / max(val_batches, 1)

            history["train_loss"].append(train_loss)
            history["val_loss"].append(val_loss)

            # ── Early stopping / best checkpoint ───────────────────────
            if val_loss < best_val_loss:
                best_val_loss = val_loss
                best_epoch = epoch
                best_state = {k: v.detach().clone() for k, v in model.module.state_dict().items()}
                patience_counter = 0
            else:
                patience_counter += 1
                if patience_counter >= config.early_stopping_patience:
                    break
    finally:
        model.eval()

    duration = time.perf_counter() - start_time

    # Restore the best state into the model.
    if best_state is not None:
        model.module.load_state_dict(best_state)

    # Persist checkpoint.
    saved_path = None
    if checkpoint_path is not None:
        from pathlib import Path

        ckpt_path = Path(checkpoint_path)
        ckpt_path.parent.mkdir(parents=True, exist_ok=True)
        torch.save(best_state if best_state is not None else model.module.state_dict(), ckpt_path)
        saved_path = str(ckpt_path)

    return TrainingResult(
        member_id=getattr(model, "member_id", -1),
        seed=config.seed,
        best_epoch=best_epoch,
        best_val_loss=float(best_val_loss),
        history=history,
        training_duration_seconds=duration,
        device=str(device_obj),
        checkpoint_path=saved_path,
        config={
            "learning_rate": config.learning_rate,
            "batch_size": config.batch_size,
            "max_epochs": config.max_epochs,
            "weight_decay": config.weight_decay,
            "optimizer": config.optimizer,
            "loss": config.loss,
            "early_stopping_patience": config.early_stopping_patience,
        },
    )
