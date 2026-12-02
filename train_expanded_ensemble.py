from pathlib import Path
from orbit_discovery.component4.deep_ensemble import DeepEnsemble
from orbit_discovery.component4.training import TrainingConfig

# Configuration
DATASET_DIR = Path("data/c4/datasets/c4_expanded_20000_seed42")
CKPT_ROOT = Path("data/c4/models/deep_ensemble/run_expanded_42")
MASTER_SEED = 42

def main():
    print(f"Training ensemble on {DATASET_DIR}...")

    # Initialize Ensemble
    ensemble = DeepEnsemble(ensemble_size=5)

    # Fit Ensemble (trains members independently)
    training_result = ensemble.fit(
        dataset_dir=DATASET_DIR,
        training_config=TrainingConfig(max_epochs=200, early_stopping_patience=20),
        master_seed=MASTER_SEED,
        checkpoint_root=CKPT_ROOT,
    )

    print("Training complete.")
    print(f"Checkpoints saved to: {CKPT_ROOT}")

if __name__ == "__main__":
    main()
