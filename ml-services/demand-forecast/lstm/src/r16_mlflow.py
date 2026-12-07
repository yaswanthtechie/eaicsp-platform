"""MLflow configuration for Round 16 backtesting."""

import os

import mlflow


def configure_mlflow(experiment_name: str) -> str:
    """Configure MLflow using the caller-provided tracking URI."""
    tracking_uri = os.getenv("MLFLOW_TRACKING_URI")
    if not tracking_uri:
        raise RuntimeError(
            "Set MLFLOW_TRACKING_URI before running Round 16 backtesting."
        )

    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(experiment_name)
    return tracking_uri
