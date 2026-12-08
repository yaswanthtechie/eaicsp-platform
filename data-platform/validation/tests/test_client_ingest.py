import shutil
from pathlib import Path

import pandas as pd
import pytest
import yaml

from data_validator import validate_client_folder

REPO_ROOT = Path(__file__).resolve().parents[2]
SPEC_PATH = REPO_ROOT / "etl" / "client_ingest" / "spec.yaml"
SAMPLES_DIR = REPO_ROOT / "etl" / "client_ingest" / "samples" / "client_format"
DEV_CONFIG = Path(__file__).resolve().parents[1] / "configs" / "dev" / "client_ingest_rules.yaml"


def _copy_samples(tmp_path: Path) -> Path:
    dest = tmp_path / "client_csvs"
    shutil.copytree(SAMPLES_DIR, dest)
    return dest


def test_synthetic_samples_catch_seeded_bad_rows():
    report = validate_client_folder(folder=SAMPLES_DIR, spec_path=SPEC_PATH, env="dev")
    assert not report.passed
    rules_hit = {f["rule"] for f in report.findings}
    assert {"warehouse_code_code_pattern", "unknown_reference", "base_late_rate_unit_interval"}.issubset(rules_hit)
    assert not any(f["rule"] in {"missing_file", "missing_column", "unknown_code_format"} for f in report.findings)

def test_bad_product_code_pattern(tmp_path):
    folder = _copy_samples(tmp_path)
    p = folder / "product_master.csv"
    df = pd.read_csv(p, dtype=str)
    df.loc[0, "product_code"] = "BAD-123"
    df.to_csv(p, index=False)

    report = validate_client_folder(folder=folder, spec_path=SPEC_PATH, env="dev")
    assert not report.passed
    assert any(f["file"] == "product_master" and f["rule"] == "product_code_code_pattern" for f in report.findings)


def test_unknown_supplier_in_shipments(tmp_path):
    folder = _copy_samples(tmp_path)
    p = folder / "shipment_history.csv"
    df = pd.read_csv(p, dtype=str)
    df.loc[0, "supplier_code"] = "SUP-9999"
    df.to_csv(p, index=False)

    report = validate_client_folder(folder=folder, spec_path=SPEC_PATH, env="dev")
    assert not report.passed
    assert any(
        f["file"] == "shipment_history" and f["column"] == "supplier_code" and f["rule"] == "unknown_reference"
        for f in report.findings
    )


def test_carrier_reference_unknown_fails_and_different_casing_passes(tmp_path):
    folder = _copy_samples(tmp_path)
    p = folder / "shipment_history.csv"
    df = pd.read_csv(p, dtype=str)
    # Different casing of an existing carrier must pass
    df.loc[0, "carrier_name"] = str(df.loc[0, "carrier_name"]).upper()
    df.to_csv(p, index=False)
    ok_report = validate_client_folder(folder=folder, spec_path=SPEC_PATH, env="dev")
    assert not any(
        f["file"] == "shipment_history" and f["row"] == 2 and f["column"] == "carrier_name"
        for f in ok_report.findings
    )

    # Unknown carrier must fail
    df.loc[0, "carrier_name"] = "GhostCarrier"
    df.to_csv(p, index=False)
    bad_report = validate_client_folder(folder=folder, spec_path=SPEC_PATH, env="dev")
    assert not bad_report.passed
    assert any(
        f["file"] == "shipment_history" and f["column"] == "carrier_name" and f["rule"] == "unknown_reference"
        for f in bad_report.findings
    )


def test_unknown_warehouse_city_in_iata_map(tmp_path):
    folder = _copy_samples(tmp_path)
    p = folder / "warehouse_master.csv"
    df = pd.read_csv(p, dtype=str)
    df.loc[0, "city"] = "Atlantis"
    df.to_csv(p, index=False)

    report = validate_client_folder(folder=folder, spec_path=SPEC_PATH, env="dev")
    assert not report.passed
    assert any(f["file"] == "warehouse_master" and f["rule"] == "unknown_warehouse_city" for f in report.findings)


def test_conditional_delivery_dates(tmp_path):
    folder = _copy_samples(tmp_path)
    p = folder / "shipment_history.csv"
    df = pd.read_csv(p, dtype=str)

    # Delayed with a date -> allowed
    df.loc[0, "shipment_status"] = "Delayed"
    df.loc[0, "actual_delivery_date"] = "2026-01-10"
    df.to_csv(p, index=False)
    delayed_report = validate_client_folder(folder=folder, spec_path=SPEC_PATH, env="dev")
    assert not any(
        f["file"] == "shipment_history" and f["row"] == 2 and f["column"] == "actual_delivery_date"
        for f in delayed_report.findings
    )

    # Delivered with blank date -> fails conditional_require
    df.loc[0, "shipment_status"] = "delivered"  # case-insensitive
    df.loc[0, "actual_delivery_date"] = ""
    df.to_csv(p, index=False)
    r1 = validate_client_folder(folder=folder, spec_path=SPEC_PATH, env="dev")
    assert not r1.passed
    assert any(f["rule"].startswith("conditional_require_actual_delivery_date") for f in r1.findings)

    # In Transit with a date -> fails conditional_blank
    df.loc[0, "shipment_status"] = "in transit"
    df.loc[0, "actual_delivery_date"] = "2026-01-10"
    df.to_csv(p, index=False)
    r2 = validate_client_folder(folder=folder, spec_path=SPEC_PATH, env="dev")
    assert not r2.passed
    assert any(f["rule"].startswith("conditional_blank_actual_delivery_date") for f in r2.findings)


def test_missing_column_reported_as_finding(tmp_path):
    folder = _copy_samples(tmp_path)
    p = folder / "sales_history.csv"
    df = pd.read_csv(p, dtype=str).drop(columns=["order_number"])
    df.to_csv(p, index=False)

    report = validate_client_folder(folder=folder, spec_path=SPEC_PATH, env="dev")
    assert not report.passed
    assert any(
        f["file"] == "sales_history" and f["column"] == "order_number" and f["rule"] == "missing_column"
        for f in report.findings
    )


def test_unknown_code_format_reported(tmp_path):
    folder = _copy_samples(tmp_path)
    cfg = yaml.safe_load(DEV_CONFIG.read_text(encoding="utf-8"))
    cfg["code_patterns"].pop("PRD-#####")
    cfg_dir = tmp_path / "configs" / "dev"
    cfg_dir.mkdir(parents=True)
    cfg_file = cfg_dir / "client_ingest_rules.yaml"
    cfg_file.write_text(yaml.safe_dump(cfg), encoding="utf-8")

    report = validate_client_folder(folder=folder, spec_path=SPEC_PATH, env="dev", config_path=cfg_file)
    assert not report.passed
    assert any(f["rule"] == "unknown_code_format" and f["value"] == "PRD-#####" for f in report.findings)


def test_code_patterns_are_configurable(tmp_path):
    folder = _copy_samples(tmp_path)
    p = folder / "product_master.csv"
    df = pd.read_csv(p, dtype=str)
    df.loc[0, "product_code"] = "ITEM-123"
    df.to_csv(p, index=False)

    # Fails with default config
    default_report = validate_client_folder(folder=folder, spec_path=SPEC_PATH, env="dev")
    assert any(f["rule"] == "product_code_code_pattern" for f in default_report.findings)

    # Passes when config overrides PRD-##### pattern
    cfg = yaml.safe_load(DEV_CONFIG.read_text(encoding="utf-8"))
    cfg["code_patterns"]["PRD-#####"] = "^(PRD-[0-9]{5}|ITEM-[0-9]{3})$"
    cfg_dir = tmp_path / "configs" / "dev"
    cfg_dir.mkdir(parents=True)
    cfg_file = cfg_dir / "client_ingest_rules.yaml"
    cfg_file.write_text(yaml.safe_dump(cfg), encoding="utf-8")

    custom_report = validate_client_folder(folder=folder, spec_path=SPEC_PATH, env="dev", config_path=cfg_file)
    assert not any(f["rule"] == "product_code_code_pattern" for f in custom_report.findings)


def test_warehouse_city_resolves_to_iata():
    report = validate_client_folder(folder=SAMPLES_DIR, spec_path=SPEC_PATH, env="dev")
    assert report.warehouse_iata["MUM-01"] == "BOM"
    assert report.warehouse_iata["HYD-01"] == "HYD"


@pytest.mark.parametrize("env", ["dev", "staging", "prod"])
def test_config_exists_for_every_env(env):
    report = validate_client_folder(folder=SAMPLES_DIR, spec_path=SPEC_PATH, env=env)
    assert not any(f["rule"] == "missing_file" for f in report.findings)
