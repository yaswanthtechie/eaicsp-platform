"""MLflow registration for the R16-U2 class-weighted demand ensemble."""

import os
from pathlib import Path
from typing import Any

import mlflow
import pandas as pd
from mlflow.models import ModelSignature
from mlflow.types import ColSpec, Schema

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = PROJECT_ROOT / "output"

MLFLOW_EXPERIMENT = "demand_forecast_r16_u2"
REGISTERED_MODEL_NAME = "demand_forecast_r16_u2"

SIGNATURE = ModelSignature(
    inputs=Schema([
        ColSpec("string", "sku_id"),
        ColSpec("string", "warehouse_id"),
        ColSpec("long", "horizon"),
    ]),
    outputs=Schema([
        ColSpec("string", "date"),
        ColSpec("double", "predicted"),
        ColSpec("double", "lower_bound"),
        ColSpec("double", "upper_bound"),
    ]),
)


def r16_u2_artifacts() -> dict[str, Path]:
    artifacts = sorted(path for path in OUTPUT_DIR.glob("r16_u2_*") if path.is_file())
    if not artifacts:
        raise FileNotFoundError("No R16-U2 output artifacts found in " + str(OUTPUT_DIR))
    return {path.name: path for path in artifacts}


def register_r16_u2(
    python_model: Any,
    input_example: pd.DataFrame,
    params: dict[str, Any] | None = None,
    metrics: dict[str, float] | None = None,
) -> Any:
    tracking_uri = os.getenv("MLFLOW_TRACKING_URI")
    if not tracking_uri:
        raise RuntimeError("Set MLFLOW_TRACKING_URI before registering R16-U2.")

    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(MLFLOW_EXPERIMENT)
    artifacts = r16_u2_artifacts()

    with mlflow.start_run(run_name="r16_u2_class_weighted_ensemble"):
        if params:
            mlflow.log_params(params)
        if metrics:
            mlflow.log_metrics(metrics)
        for artifact in artifacts.values():
            mlflow.log_artifact(str(artifact))
        info = mlflow.pyfunc.log_model(
            name="model",
            python_model=python_model,
            signature=SIGNATURE,
            input_example=input_example,
            code_paths=[str(PROJECT_ROOT / "src")],
        )

    return mlflow.register_model(info.model_uri, REGISTERED_MODEL_NAME)
