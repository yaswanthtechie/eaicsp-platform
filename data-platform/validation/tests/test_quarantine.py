"""Unit and CLI tests for data_validator.quarantine (100% coverage)."""

from __future__ import annotations

import argparse
import csv
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import yaml

from data_validator import quarantine as q_mod
from data_validator.quarantine import (
    REASON_INVALID_TYPE_OR_DATE,
    REASON_MISSING_REQUIRED,
    REASON_NON_CANONICAL_ID,
    REASON_OUT_OF_RANGE,
    REASON_UNMASKED_PII,
    REASON_WRONG_COLUMN_COUNT,
    quarantine_file,
)


def _make_fake_pii_module() -> SimpleNamespace:
    """Lightweight deterministic stand-in matching profiling/src/pii.py interface."""
    email_re = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
    phone_re = re.compile(r"\b[6-9]\d{9}\b")

    def detect_in_value(text: str) -> list[str]:
        hits: list[str] = []
        if email_re.search(text):
            hits.append("email")
        if phone_re.search(text):
            hits.append("phone")
        return hits

    def _hmac_token(match: re.Match[str], salt: str) -> str:
        digest = hmac.new(
            salt.encode("utf-8"), match.group(0).encode("utf-8"), hashlib.sha256
        ).hexdigest()[:12]
        return f"[MASKED:{digest}]"

    def mask_cell(text: str) -> str:
        salt = os.environ.get("PII_MASK_SALT", "")
        text = email_re.sub(lambda m: _hmac_token(m, salt), text)
        text = phone_re.sub(lambda m: _hmac_token(m, salt), text)
        return text

    return SimpleNamespace(
        SKU_RE=re.compile(r"^SKU-\d{6}$"),
        WH_RE=re.compile(r"^WH-[A-Z]{3}-\d{2}$"),
        SUP_RE=re.compile(r"^SUP-\d{5}$"),
        PO_RE=re.compile(r"^PO-\d{4}-\d{6}$"),
        detect_in_value=detect_in_value,
        mask_cell=mask_cell,
    )


@pytest.fixture()
def spec_file(tmp_path: Path) -> Path:
    spec = {
        "files": {
            "orders": {
                "columns": {
                    "po_id": {"type": "string", "required": True},
                    "sku_id": {"type": "string", "required": True},
                    "warehouse_id": {"type": "string", "required": True},
                    "supplier_id": {"type": "string", "required": True},
                    "product_code": {"type": "string", "required": False, "format": "PRD-#####"},
                    "qty": {"type": "int", "required": True, "min": 1, "max": 1000},
                    "unit_price": {"type": "float", "required": False, "format": "non-negative", "max": 50000.0},
                    "order_date": {"type": "date", "required": True},
                    "notes": {"type": "string", "required": False},
                }
            }
        }
    }
    path = tmp_path / "spec.yaml"
    path.write_text(yaml.safe_dump(spec), encoding="utf-8")
    return path


@pytest.fixture()
def config_file(tmp_path: Path) -> Path:
    cfg = {
        "defaults": {
            "max_quarantine_share": 0.50,
            "max_examples": 5,
            "date_formats": ["%Y-%m-%d", "%Y-%m-%dT%H:%M:%S"],
            "pii_salt_env": "PII_MASK_SALT",
        },
        "canonical_id_columns": {
            "sku_id": "SKU",
            "warehouse_id": "WH",
            "supplier_id": "SUP",
            "po_id": "PO",
        },
        "entities": {
            "orders": {"max_quarantine_share": 0.80},
        },
    }
    path = tmp_path / "quarantine.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


def _write_input_csv(
    path: Path, rows: list[dict[str, str]], extra_cols: list[str] | None = None
) -> Path:
    fieldnames = [
        "po_id",
        "sku_id",
        "warehouse_id",
        "supplier_id",
        "product_code",
        "qty",
        "unit_price",
        "order_date",
        "notes",
        *(extra_cols or []),
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return path


def _valid_row(**overrides: str) -> dict[str, str]:
    base = {
        "po_id": "PO-2026-000123",
        "sku_id": "SKU-000123",
        "warehouse_id": "WH-BLR-01",
        "supplier_id": "SUP-00045",
        "product_code": "PRD-10482",
        "qty": "10",
        "unit_price": "99.5",
        "order_date": "2026-12-21",
        "notes": "standard delivery",
    }
    base.update(overrides)
    return base


def test_clean_file_produces_empty_quarantine(
    tmp_path: Path, spec_file: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "unit-test-salt")
    csv_path = _write_input_csv(
        tmp_path / "orders.csv",
        [_valid_row(), _valid_row(unit_price="", order_date="2026-12-21T10:30:00")],
    )

    result = quarantine_file(
        input_csv=csv_path,
        entity="orders",
        spec_path=spec_file,
        config_path=config_file,
        output_dir=tmp_path / "out",
        pii_module_loader=_make_fake_pii_module,
    )

    assert result.status == "PASSED"
    assert result.total_rows == 2
    assert result.clean_rows == 2
    assert result.quarantined_rows == 0
    assert result.reason_counts == {}
    assert result.clean_path is not None and result.clean_path.exists()

    with result.quarantine_path.open("r", encoding="utf-8") as handle:
        q_rows = list(csv.DictReader(handle))
    assert q_rows == []
    assert "_No quarantined rows._" in result.report_md_path.read_text(encoding="utf-8")


def test_empty_file_has_zero_share(
    tmp_path: Path, spec_file: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "unit-test-salt")
    csv_path = _write_input_csv(tmp_path / "empty.csv", [])

    result = quarantine_file(
        input_csv=csv_path,
        entity="orders",
        spec_path=spec_file,
        config_path=config_file,
        output_dir=tmp_path / "out",
        pii_module_loader=_make_fake_pii_module,
    )

    assert result.status == "PASSED"
    assert result.total_rows == 0
    assert result.quarantine_share == 0.0


def test_each_reason_code_and_multi_reason_row_and_masked_report(
    tmp_path: Path, spec_file: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "unit-test-salt")
    raw_email = "alice.secret@example.com"
    raw_phone = "9876543210"

    rows = [
        _valid_row(extra_col="ok"),                                              # Row 1: clean
        _valid_row(sku_id="BAD-SKU", extra_col=""),                              # Row 2: non_canonical_id (canonical)
        _valid_row(product_code="BAD-CODE", extra_col=""),                       # Row 3: non_canonical_id (spec format)
        _valid_row(warehouse_id="", extra_col=""),                               # Row 4: missing_required
        _valid_row(qty="not_an_int", extra_col=""),                              # Row 5: invalid_type_or_date (int)
        _valid_row(order_date="21/12/2026", extra_col=""),                       # Row 6: invalid_type_or_date (date)
        _valid_row(qty="5000", extra_col=""),                                    # Row 7: out_of_range (max)
        _valid_row(unit_price="-5.0", extra_col=""),                             # Row 8: out_of_range (non-negative)
        _valid_row(notes=f"contact {raw_email}", extra_col=""),                  # Row 9: unmasked_pii (spec col)
        _valid_row(extra_col=f"call {raw_phone}"),                               # Row 10: unmasked_pii (extra col)
        _valid_row(po_id="PO-BAD", qty="0", notes=raw_email, extra_col=""),      # Row 11: 3 reasons
    ]
    csv_path = _write_input_csv(tmp_path / "mixed.csv", rows, extra_cols=["extra_col"])

    cfg_data = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    cfg_data["entities"]["orders"]["max_quarantine_share"] = 0.95
    cfg_data["defaults"]["max_examples"] = 15
    config_file.write_text(yaml.safe_dump(cfg_data), encoding="utf-8")

    result = quarantine_file(
        input_csv=csv_path,
        entity="orders",
        spec_path=spec_file,
        config_path=config_file,
        output_dir=tmp_path / "out",
        pii_module_loader=_make_fake_pii_module,
    )

    assert result.status == "PASSED"
    assert result.clean_rows == 1
    assert result.quarantined_rows == 10

    with result.quarantine_path.open("r", encoding="utf-8") as handle:
        q_rows = {int(r["row_number"]): r["reason_codes"] for r in csv.DictReader(handle)}

    assert q_rows[2] == REASON_NON_CANONICAL_ID
    assert q_rows[3] == REASON_NON_CANONICAL_ID
    assert q_rows[4] == REASON_MISSING_REQUIRED
    assert q_rows[5] == REASON_INVALID_TYPE_OR_DATE
    assert q_rows[6] == REASON_INVALID_TYPE_OR_DATE
    assert q_rows[7] == REASON_OUT_OF_RANGE
    assert q_rows[8] == REASON_OUT_OF_RANGE
    assert q_rows[9] == REASON_UNMASKED_PII
    assert q_rows[10] == REASON_UNMASKED_PII
    assert q_rows[11] == "|".join(
        sorted([REASON_NON_CANONICAL_ID, REASON_OUT_OF_RANGE, REASON_UNMASKED_PII])
    )

    json_text = result.report_json_path.read_text(encoding="utf-8")
    md_text = result.report_md_path.read_text(encoding="utf-8")
    assert raw_email not in json_text and raw_email not in md_text
    assert raw_phone not in json_text and raw_phone not in md_text
    assert "[MASKED:" in json_text and "[MASKED:" in md_text


def test_threshold_breach_fails_file_and_removes_stale_clean_file(
    tmp_path: Path, spec_file: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "unit-test-salt")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    stale_clean = out_dir / "breach.clean.csv"
    stale_clean.write_text("stale\n", encoding="utf-8")

    csv_path = _write_input_csv(
        tmp_path / "breach.csv",
        [_valid_row(sku_id="BAD-1"), _valid_row(sku_id="BAD-2")],
    )

    result = quarantine_file(
        input_csv=csv_path,
        entity="orders",
        spec_path=spec_file,
        config_path=config_file,
        output_dir=out_dir,
        pii_module_loader=_make_fake_pii_module,
    )

    assert result.status == "FAILED_THRESHOLD"
    assert result.clean_path is None
    assert not stale_clean.exists()
    assert result.quarantine_path.exists()
    assert json.loads(result.report_json_path.read_text(encoding="utf-8"))["status"] == "FAILED_THRESHOLD"


def test_rerun_is_byte_identical(
    tmp_path: Path, spec_file: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "unit-test-salt")
    csv_path = _write_input_csv(
        tmp_path / "det.csv",
        [_valid_row(), _valid_row(sku_id="BAD", notes="user@example.com")],
    )

    out1 = tmp_path / "run1"
    out2 = tmp_path / "run2"
    r1 = quarantine_file(csv_path, "orders", spec_file, config_file, out1, _make_fake_pii_module)
    r2 = quarantine_file(csv_path, "orders", spec_file, config_file, out2, _make_fake_pii_module)

    assert r1.clean_path and r2.clean_path
    assert r1.clean_path.read_bytes() == r2.clean_path.read_bytes()
    assert r1.quarantine_path.read_bytes() == r2.quarantine_path.read_bytes()
    assert r1.report_json_path.read_bytes() == r2.report_json_path.read_bytes()
    assert r1.report_md_path.read_bytes() == r2.report_md_path.read_bytes()


def test_extra_and_missing_column_rows_are_quarantined_without_crash(
    tmp_path: Path, spec_file: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "unit-test-salt")
    csv_path = tmp_path / "ragged.csv"
    csv_path.write_text(
        "po_id,sku_id,warehouse_id,supplier_id,product_code,qty,unit_price,order_date,notes\n"
        "PO-2026-000123,SKU-000123,WH-BLR-01,SUP-00045,PRD-10482,10,99.5,2026-12-21,ok\n"
        "PO-2026-000124,SKU-000124,WH-BLR-01,SUP-00045,PRD-10482,5,10.0,2026-12-21,ok,EXTRA_COL\n"
        "PO-2026-000125,SKU-000125\n",
        encoding="utf-8",
    )

    result = quarantine_file(
        input_csv=csv_path,
        entity="orders",
        spec_path=spec_file,
        config_path=config_file,
        output_dir=tmp_path / "out",
        pii_module_loader=_make_fake_pii_module,
    )

    assert result.clean_rows == 1
    assert result.quarantined_rows == 2
    with result.quarantine_path.open("r", encoding="utf-8") as handle:
        q_rows = {int(r["row_number"]): r["reason_codes"] for r in csv.DictReader(handle)}
    assert REASON_WRONG_COLUMN_COUNT in q_rows[2]
    assert REASON_WRONG_COLUMN_COUNT in q_rows[3]


def test_real_pii_module_masks_planted_email_and_phone(
    tmp_path: Path, spec_file: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "real-pii-test-salt")
    raw_email = "ravi.kumar@example.com"
    raw_phone = "9876543210"
    csv_path = _write_input_csv(
        tmp_path / "real_pii.csv",
        [
            _valid_row(),
            _valid_row(notes=f"Contact {raw_email} or {raw_phone}"),
        ],
    )

    # No pii_module_loader passed -> uses real profiling/src/pii.py
    result = quarantine_file(
        input_csv=csv_path,
        entity="orders",
        spec_path=spec_file,
        config_path=config_file,
        output_dir=tmp_path / "out",
    )

    assert result.quarantined_rows == 1
    assert result.reason_counts.get(REASON_UNMASKED_PII) == 1
    json_text = result.report_json_path.read_text(encoding="utf-8")
    md_text = result.report_md_path.read_text(encoding="utf-8")
    assert raw_email not in json_text and raw_email not in md_text
    assert raw_phone not in json_text and raw_phone not in md_text


def test_real_sales_history_sample_against_real_spec_and_pii(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "real-sample-test-salt")
    repo_root = Path(__file__).resolve().parents[2]
    sample_csv = repo_root / "etl" / "client_ingest" / "samples" / "client_format" / "sales_history.csv"
    real_spec = repo_root / "etl" / "client_ingest" / "spec.yaml"
    real_cfg = Path(__file__).resolve().parents[1] / "configs" / "dev" / "quarantine.yaml"

    result = quarantine_file(
        input_csv=sample_csv,
        entity="sales_history",
        spec_path=real_spec,
        config_path=real_cfg,
        output_dir=tmp_path / "real_out",
    )

    assert result.status == "PASSED"
    assert result.total_rows > 0
    assert result.quarantine_share < 0.01
    assert result.clean_path is not None and result.clean_path.exists()


def test_error_paths_and_helpers(
    tmp_path: Path, spec_file: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Missing PII_MASK_SALT
    monkeypatch.delenv("PII_MASK_SALT", raising=False)
    csv_path = _write_input_csv(tmp_path / "err.csv", [_valid_row()])
    with pytest.raises(KeyError, match="PII_MASK_SALT"):
        quarantine_file(csv_path, "orders", spec_file, config_file, tmp_path / "o1", _make_fake_pii_module)

    # Unknown entity in spec.yaml
    monkeypatch.setenv("PII_MASK_SALT", "salt")
    with pytest.raises(KeyError, match="unknown_entity"):
        quarantine_file(csv_path, "unknown_entity", spec_file, config_file, tmp_path / "o2", _make_fake_pii_module)

    # Missing canonical regex attribute on pii module
    broken_pii = SimpleNamespace(SKU_RE=re.compile(".*"))
    with pytest.raises(AttributeError, match="WH"):
        quarantine_file(csv_path, "orders", spec_file, config_file, tmp_path / "o3", lambda: broken_pii)

    # List-style columns layout in spec.yaml
    list_spec = {"files": {"orders": {"columns": [{"name": "sku_id", "type": "string", "required": True}]}}}
    assert q_mod._get_entity_columns(list_spec, "orders") == {
        "sku_id": {"name": "sku_id", "type": "string", "required": True}
    }

    # _mask_cell empty string passthrough & _load_pii_module import path
    assert q_mod._mask_cell("", _make_fake_pii_module(), "salt") == ""
    with patch("importlib.import_module", return_value="mocked_pii") as mock_imp:
        assert q_mod._load_pii_module() == "mocked_pii"
        mock_imp.assert_called_once_with("pii")


def test_cli_exit_codes(
    tmp_path: Path, spec_file: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_validator import validate_cli

    monkeypatch.setenv("PII_MASK_SALT", "unit-test-salt")
    clean_csv = _write_input_csv(tmp_path / "cli_ok.csv", [_valid_row()])
    bad_csv = _write_input_csv(tmp_path / "cli_bad.csv", [_valid_row(sku_id="BAD")])

    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command")
    validate_cli._add_quarantine_subparser(sub)

    with patch("data_validator.quarantine._load_pii_module", side_effect=_make_fake_pii_module):
        # Exit 0 on pass
        args_ok = parser.parse_args(
            ["quarantine", "--input", str(clean_csv), "--entity", "orders",
             "--spec", str(spec_file), "--config", str(config_file),
             "--output-dir", str(tmp_path / "cli_out_ok")]
        )
        assert args_ok.func(args_ok) == 0

        # Exit 2 on threshold breach
        args_bad = parser.parse_args(
            ["quarantine", "--input", str(bad_csv), "--entity", "orders",
             "--spec", str(spec_file), "--config", str(config_file),
             "--output-dir", str(tmp_path / "cli_out_bad")]
        )
        assert args_bad.func(args_bad) == 2

        # Exit 1 on runtime/config error
        args_err = parser.parse_args(
            ["quarantine", "--input", str(clean_csv), "--entity", "missing",
             "--spec", str(spec_file), "--config", str(config_file),
             "--output-dir", str(tmp_path / "cli_out_err")]
        )
        assert args_err.func(args_err) == 1
