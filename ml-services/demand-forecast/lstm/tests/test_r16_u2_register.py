import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import src.r16_u2_register as register
from src.r16_u2_register import SIGNATURE


def test_r16_u2_signature():
    def type_names(columns):
        names = []
        for column in columns:
            column_type = column.type
            names.append(
                getattr(column_type, "name", str(column_type).removeprefix("DataType."))
            )
        return names

    assert [column.name for column in SIGNATURE.inputs] == [
        "sku_id",
        "warehouse_id",
        "horizon",
    ]
    assert type_names(SIGNATURE.inputs) == ["string", "string", "long"]
    assert [column.name for column in SIGNATURE.outputs] == [
        "date",
        "predicted",
        "lower_bound",
        "upper_bound",
    ]
    assert type_names(SIGNATURE.outputs) == ["string", "double", "double", "double"]


def test_register_calls_register_model_without_alias_or_stage(monkeypatch, tmp_path):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://mlflow.example")
    monkeypatch.setattr(register, "OUTPUT_DIR", tmp_path)

    for name in (
        "r16_u2_backtest_summary.csv",
        "r16_u2_class_weights.json",
        "r16_u2_intervals.json",
        "r16_u2_per_sku_backtest.csv",
    ):
        (tmp_path / name).write_text("{}\n", encoding="utf-8")

    calls = []

    class _Run:
        def __enter__(self):
            return SimpleNamespace(info=SimpleNamespace(run_id="run-1"))

        def __exit__(self, exc_type, exc, traceback):
            return False

    monkeypatch.setattr(
        register.mlflow,
        "set_tracking_uri",
        lambda uri: calls.append(("tracking_uri", uri)),
    )
    monkeypatch.setattr(
        register.mlflow,
        "set_experiment",
        lambda name: calls.append(("experiment", name)),
    )
    monkeypatch.setattr(register.mlflow, "start_run", lambda **kwargs: _Run())
    monkeypatch.setattr(
        register.mlflow, "log_params", lambda value: calls.append(("params", value))
    )
    monkeypatch.setattr(
        register.mlflow, "log_metrics", lambda value: calls.append(("metrics", value))
    )
    monkeypatch.setattr(
        register.mlflow, "log_artifact", lambda path: calls.append(("artifact", path))
    )
    monkeypatch.setattr(
        register.mlflow,
        "pyfunc",
        SimpleNamespace(
            log_model=lambda **kwargs: SimpleNamespace(model_uri="runs:/run-1/model")
        ),
    )
    monkeypatch.setattr(
        register.mlflow,
        "register_model",
        lambda uri, name: (
            calls.append(("register_model", uri, name)) or SimpleNamespace(version="1")
        ),
    )

    for method_name in ("set_registered_model_alias", "transition_model_version_stage"):
        monkeypatch.setattr(
            register.mlflow,
            method_name,
            lambda *args, _method_name=method_name, **kwargs: pytest.fail(
                f"{_method_name} must not be called"
            ),
            raising=False,
        )

    register.register_r16_u2(
        python_model=object(),
        input_example=pytest.importorskip("pandas").DataFrame(
            [{"sku_id": "SKU-000001", "warehouse_id": "WH-BLR-01", "horizon": 28}]
        ),
    )

    assert sum(call[0] == "register_model" for call in calls) == 1
    assert ("register_model", "runs:/run-1/model", "demand_forecast") in calls


def test_signature_matches_what_serving_loads():
    prophet_dir = Path(__file__).resolve().parents[2] / "prophet"
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import json; from src.register_production_model import SIGNATURE; "
                "print(json.dumps(SIGNATURE.to_dict()))"
            ),
        ],
        cwd=prophet_dir,
        capture_output=True,
        text=True,
        check=True,
    )
    serving = json.loads(result.stdout.strip().splitlines()[-1])
    assert SIGNATURE.to_dict() == serving
