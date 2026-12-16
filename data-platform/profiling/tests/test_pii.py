import json
import logging
import re
from pathlib import Path
import pandas as pd

import pytest

from src import pii

FIXTURE_CSV = Path(__file__).parent / "fixtures" / "pii" / "synthetic_pii.csv"


@pytest.fixture(autouse=True)
def _set_test_salt(monkeypatch):
    monkeypatch.setenv("PII_MASK_SALT", "test-salt-value-123")


def test_each_planted_type_found_with_right_count():
    report = pii.scan_file(FIXTURE_CSV)
    totals = {}
    for entries in report["columns"].values():
        for entry in entries:
            totals[entry["type"]] = totals.get(entry["type"], 0) + entry["count"]

    assert totals["email"] == 3
    assert totals["phone"] == 3
    assert totals["pan"] == 2
    assert totals["gstin"] == 1
    assert totals["aadhaar"] == 2
    assert totals["person_name"] == 2


def test_canonical_ids_and_po_numbers_never_flagged():
    report = pii.scan_file(FIXTURE_CSV)
    for col in ("record_id", "warehouse_id", "supplier_id", "po_number", "shipment_id"):
        assert col not in report["columns"]


def test_mask_determinism_and_salt_sensitivity(monkeypatch):
    first = pii.mask("anita.sharma@fake-logistics.example", "email")
    second = pii.mask("anita.sharma@fake-logistics.example", "email")
    assert first == second

    monkeypatch.setenv("PII_MASK_SALT", "different-salt-456")
    third = pii.mask("anita.sharma@fake-logistics.example", "email")
    assert third != first


def test_mask_preserves_format():
    assert re.fullmatch(r"[0-9a-f]+@masked-[0-9a-f]+\.example", pii.mask("a@b.com", "email"))
    assert re.fullmatch(r"[6-9]\d{9}", pii.mask("+91 9876543210", "phone"))
    assert re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", pii.mask("ABCDE1234F", "pan"))
    assert re.fullmatch(r"[2-9]\d{3}-\d{4}-\d{4}", pii.mask("placeholder", "aadhaar"))
    assert re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]{3}", pii.mask("29ABCDE1234F1Z5", "gstin"))


def test_missing_salt_raises_error(monkeypatch):
    monkeypatch.delenv("PII_MASK_SALT", raising=False)
    with pytest.raises(KeyError):
        pii.mask("a@b.com", "email")


def test_no_raw_values_leak_into_reports_logs_or_stdout(tmp_path, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    pii.scan_file(FIXTURE_CSV, out_dir=tmp_path)

    json_text = (tmp_path / "pii_scan_report.json").read_text(encoding="utf-8")
    md_text = (tmp_path / "pii_scan_report.md").read_text(encoding="utf-8")
    captured = capsys.readouterr()
    combined = "\n".join([json_text, md_text, caplog.text, captured.out, captured.err])

    raw_planted = [
        "anita.sharma@fake-logistics.example",
        "vikram.rao@fake-carrier.example",
        "9876543210",
        "9123456789",
        "ABCDE1234F",
        "29ABCDE1234F1Z5",
        "Rajesh Kumar",
        "Priya Menon",
    ]
    fixture_df = pd.read_csv(FIXTURE_CSV, dtype=str)
    raw_planted.extend(fixture_df["national_id"].dropna().tolist())
    for raw in raw_planted:
        assert raw not in combined

    # Ensure JSON is valid
    parsed = json.loads(json_text)
    assert parsed["row_count"] == 3


def test_original_file_unchanged_after_mask_and_refuses_overwrite(tmp_path):
    original_bytes = FIXTURE_CSV.read_bytes()
    out_csv = tmp_path / "masked.csv"

    pii.mask_file(FIXTURE_CSV, out_csv)
    assert FIXTURE_CSV.read_bytes() == original_bytes
    assert out_csv.exists()
    assert "anita.sharma@fake-logistics.example" not in out_csv.read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="Refusing to overwrite"):
        pii.mask_file(FIXTURE_CSV, FIXTURE_CSV)