"""Tests for Component 4 model serialization and checkpoint save/load."""

from __future__ import annotations

import json

import numpy as np
import pytest
import torch
from pathlib import Path

from orbit_discovery.component4.models import MLPConfig, build_model
from orbit_discovery.component4.deep_ensemble import DeepEnsemble


def test_deep_ensemble_checkpoint_save_load(tmp_path):
    """Save member state dicts + metadata, then reload via DeepEnsemble.load."""

    checkpoint_dir = tmp_path / "ensemble"
    checkpoint_dir.mkdir()

    config = MLPConfig(input_dim=7, output_dim=6, hidden_dims=(32,), seed=42)

    # Build and save two member state dicts.
    member_states = []
    for i in range(2):
        member_config = MLPConfig(
            input_dim=7,
            output_dim=6,
            hidden_dims=(32,),
            seed=42 + i,
        )
        member = build_model(member_config)
        member_states.append(member.state_dict())
        torch.save(member.state_dict(), checkpoint_dir / f"member_{i}.pt")

    # Write ensemble metadata.
    metadata = {
        "ensemble_size": 2,
        "config": {
            "input_dim": 7,
            "output_dim": 6,
            "hidden_dims": [32],
            "activation": "relu",
            "seed": 42,
        },
        "member_seeds": [42, 43],
        "device": "cpu",
    }
    with (checkpoint_dir / "ensemble_metadata.json").open("w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=4)

    assert (checkpoint_dir / "ensemble_metadata.json").exists()

    # Reload.
    loaded_ensemble = DeepEnsemble.load(checkpoint_dir, device="cpu")

    assert loaded_ensemble.ensemble_size == 2
    assert loaded_ensemble.config == config
    assert len(loaded_ensemble.members) == 2
    assert loaded_ensemble._member_seeds == [42, 43]

    # Verify weights match the originally saved state dicts.
    for i, member in enumerate(loaded_ensemble.members):
        loaded_state = member.state_dict()
        for key in member_states[i]:
            assert torch.equal(loaded_state[key], member_states[i][key])


def test_load_nonexistent_metadata(tmp_path):
    with pytest.raises(FileNotFoundError):
        DeepEnsemble.load(tmp_path)
