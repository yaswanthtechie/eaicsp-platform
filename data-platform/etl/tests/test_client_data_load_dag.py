import csv
import shutil
from pathlib import Path

import pytest
import yaml

ETL_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_DIR = ETL_ROOT / "client_ingest" / "samples" / "client_format"


def test_bad_reference_fails_quality_check(tmp_path):
    from client_ingest.quality_checks import evaluate_quality

    folder = tmp_path / "client"
    shutil.copytree(SAMPLE_DIR, folder)

    thresholds = yaml.safe_load(
        (ETL_ROOT / "client_ingest" / "quality_thresholds.yaml").read_text()
    )
    thresholds["freshness"]["max_age_days"] = 9999
    thresholds["freshness"]["per_file_max_age_days"] = {
        "supplier_lead_times": 9999,
        "supplier_incidents": 9999,
    }

    baseline = evaluate_quality(folder, thresholds)
    baseline_invalid = baseline["checks"]["referential_integrity"][
        "sales_history"
    ]["invalid_rows"]

    sales_file = folder / "sales_history.csv"
    with sales_file.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fieldnames = reader.fieldnames
        rows = list(reader)

    rows[0]["product_code"] = "UNKNOWN-PRODUCT-999"

    with sales_file.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    report = evaluate_quality(
        folder,
        thresholds,
        rejected_rows={("sales_history.csv", 2)},
    )
    invalid_after = report["checks"]["referential_integrity"][
        "sales_history"
    ]["invalid_rows"]

    assert invalid_after == baseline_invalid + 1
    assert report["trusted"] is False
    assert any("unknown master references" in reason for reason in report["reasons"])

def test_client_data_load_dag_imports_and_orders_tasks():
    import os
    import sys

    if os.name == "nt":
        pytest.skip("Airflow DAG imports require Linux; run this test in Airflow Docker")

    pytest.importorskip("airflow")
    import importlib.util

    dag_file = ETL_ROOT / "dags" / "client_data_load_dag.py"
    spec = importlib.util.spec_from_file_location("client_data_load_dag_test", dag_file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)

    dag = module.dag
    assert dag.schedule is None
    assert set(dag.task_ids) == {
        "load_client_files", "build_client_kpis", "check_client_quality"
    }
    assert dag.get_task("load_client_files").downstream_task_ids == {
        "check_client_quality"
    }
    assert dag.get_task("check_client_quality").downstream_task_ids == {
        "build_client_kpis"
    }


def _thresholds():
    thresholds = yaml.safe_load(
        (ETL_ROOT / "client_ingest" / "quality_thresholds.yaml").read_text()
    )
    thresholds["freshness"]["max_age_days"] = 9999
    thresholds["freshness"]["per_file_max_age_days"] = {
        "supplier_lead_times": 9999,
        "supplier_incidents": 9999,
    }
    return thresholds


def test_missing_master_file_marks_run_untrusted(tmp_path):
    from client_ingest.quality_checks import evaluate_quality

    folder = tmp_path / "client"
    shutil.copytree(SAMPLE_DIR, folder)
    (folder / "product_master.csv").unlink()

    report = evaluate_quality(folder, _thresholds())

    assert report["trusted"] is False
    assert any("master file missing" in reason for reason in report["reasons"])


def test_quality_error_still_writes_untrusted(tmp_path):
    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import OperationalError

    from client_ingest.quality_checks import run_quality_checks

    engine = create_engine(f"sqlite:///{tmp_path / 'reports.db'}")
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE client_ingest_reports ("
                "run_id TEXT, trusted BOOLEAN, untrusted_reason TEXT, "
                "quality_results TEXT)"
            )
        )
        connection.execute(
            text("INSERT INTO client_ingest_reports (run_id) VALUES ('run-1')")
        )

    # client_ingest_rejects does not exist, so reading the rejects fails.
    with pytest.raises(OperationalError):
        run_quality_checks(SAMPLE_DIR, "run-1", engine)

    with engine.connect() as connection:
        trusted, reason = connection.execute(
            text(
                "SELECT trusted, untrusted_reason FROM client_ingest_reports "
                "WHERE run_id = 'run-1'"
            )
        ).one()
    assert trusted == 0
    assert reason.startswith("quality check error:")
