"""Component 4 Batch 2 — MLP model architecture.

Defines a configurable multi-layer perceptron (MLP) for predicting future
six-dimensional Cartesian orbital states:

    input  = [rx, ry, rz, vx, vy, vz, dt]     (7 features)
    output = [x, y, z, vx, vy, vz]            (6 targets)

The module is intentionally small and dependency-aware: PyTorch is imported
lazily inside the build path so that the rest of Component 4 remains usable
without an ML dependency installed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class MLPConfig:
    """Configuration for the MLP surrogate model.

    Attributes:
        input_dim: Number of input features (7 for [rx, ry, rz, vx, vy, vz, dt]).
        output_dim: Number of output targets (6 for [x, y, z, vx, vy, vz]).
        hidden_dims: Sizes of the hidden layers, in order.
        activation: Activation function name ("relu", "tanh", "sigmoid").
        seed: Random seed for deterministic weight initialization.
    """

    input_dim: int = 7
    output_dim: int = 6
    hidden_dims: tuple[int, ...] = (128, 128, 64)
    activation: str = "relu"
    seed: int = 42


#: Default MLP architecture per the Component 4 architecture document:
# 128 -> 128 -> 64 hidden layers with ReLU activation.
DEFAULT_MLP_CONFIG = MLPConfig(
    input_dim=7,
    output_dim=6,
    hidden_dims=(128, 128, 64),
    activation="relu",
    seed=42,
)

#: Supported activation function names.
_SUPPORTED_ACTIVATIONS = {"relu", "tanh", "sigmoid"}


def _activation_module(name: str):
    """Return a PyTorch activation module by name.

    Imported lazily so this module can be imported without PyTorch present;
    callers that construct an MLP are expected to have PyTorch installed.
    """

    import torch.nn as nn

    activations = {
        "relu": nn.ReLU(),
        "tanh": nn.Tanh(),
        "sigmoid": nn.Sigmoid(),
    }
    if name not in activations:
        raise ValueError(
            f"Unsupported activation '{name}'. Supported: {sorted(_SUPPORTED_ACTIVATIONS)}"
        )
    return activations[name]


def build_model(config: MLPConfig | None = None):
    """Build an MLP model from configuration.

    Parameters
    ----------
    config : MLPConfig, optional
        Model configuration. Defaults to ``DEFAULT_MLP_CONFIG``.

    Returns
    -------
    torch.nn.Module
        The constructed MLP, with weights initialized deterministically from
        ``config.seed``.

    Raises
    ------
    ImportError
        If PyTorch is not installed.
    ValueError
        If the configuration is invalid (bad activation, non-positive dims).
    """

    import torch
    import torch.nn as nn

    if config is None:
        config = DEFAULT_MLP_CONFIG

    if config.input_dim <= 0 or config.output_dim <= 0:
        raise ValueError(
            f"input_dim and output_dim must be positive, got "
            f"input_dim={config.input_dim}, output_dim={config.output_dim}."
        )
    if any(d <= 0 for d in config.hidden_dims):
        raise ValueError(
            f"All hidden dims must be positive, got {config.hidden_dims}."
        )
    if config.activation not in _SUPPORTED_ACTIVATIONS:
        raise ValueError(
            f"Unsupported activation '{config.activation}'. "
            f"Supported: {sorted(_SUPPORTED_ACTIVATIONS)}."
        )

    # Seed the RNG so construction is deterministic given the config seed.
    torch.manual_seed(config.seed)

    layers: list[nn.Module] = []
    prev_dim = config.input_dim
    for hidden_dim in config.hidden_dims:
        layers.append(nn.Linear(prev_dim, hidden_dim))
        layers.append(_activation_module(config.activation))
        prev_dim = hidden_dim
    layers.append(nn.Linear(prev_dim, config.output_dim))

    return nn.Sequential(*layers)


class MLP:
    """Thin wrapper around a PyTorch sequential MLP with metadata.

    Provides a stable interface for prediction, parameter counting, and
    device placement while keeping the raw ``torch.nn.Module`` accessible
    via ``.module``.
    """

    def __init__(self, config: MLPConfig | None = None, device: str | None = None):
        import torch

        self.config = config if config is not None else DEFAULT_MLP_CONFIG
        self.device = torch.device(
            device if device is not None else ("cuda" if torch.cuda.is_available() else "cpu")
        )
        self.module = build_model(self.config).to(self.device)

    def forward(self, x) -> Any:
        """Run a forward pass.

        Parameters
        ----------
        x : torch.Tensor or array-like
            Input of shape (..., input_dim).

        Returns
        -------
        torch.Tensor
            Output of shape (..., output_dim).
        """

        import torch

        if not isinstance(x, torch.Tensor):
            x = torch.tensor(x, dtype=torch.float32, device=self.device)
        else:
            x = x.to(self.device)
        return self.module(x)

    def to(self, device: str | Any) -> "MLP":
        """Move the model to a device and return self."""

        import torch

        self.device = torch.device(device)
        self.module = self.module.to(self.device)
        return self

    def eval(self) -> "MLP":
        """Set the model to evaluation mode."""

        self.module.eval()
        return self

    def train(self, mode: bool = True) -> "MLP":
        """Set the model to training mode."""

        self.module.train(mode)
        return self

    def state_dict(self) -> dict:
        """Return the model state dictionary."""

        return self.module.state_dict()

    def load_state_dict(self, state_dict: dict) -> None:
        """Load a state dictionary into the model."""

        self.module.load_state_dict(state_dict)

    def count_parameters(self) -> int:
        """Return the total number of trainable parameters."""

        return sum(p.numel() for p in self.module.parameters() if p.requires_grad)

    def to_dict(self) -> dict[str, Any]:
        """Serialize configuration to a JSON-compatible dict."""

        return {
            "input_dim": self.config.input_dim,
            "output_dim": self.config.output_dim,
            "hidden_dims": list(self.config.hidden_dims),
            "activation": self.config.activation,
            "seed": self.config.seed,
        }
