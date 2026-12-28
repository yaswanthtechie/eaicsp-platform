from __future__ import annotations

import argparse
import ast
import csv
from datetime import datetime
from decimal import Decimal, InvalidOperation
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

_BASE_FIELDS = [
    "po_id",
    "sku_id",
    "warehouse_id",
    "supplier_id",
    "product_code",
    "qty",
    "unit_price",
    "order_date",
    "status",
    "is_active",
    "contact_email",
    "notes",
]


def _make_fake_pii_module() -> SimpleNamespace:
    """Lightweight deterministic stand-in matching profiling/src/pii.py interface."""
    email_re = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
    phone_re = re.compile(r"\b[6-9]\d{9}\b")

    def detect_in_value(text: str, *, check_names: bool = False) -> list[str]:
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

    def mask_cell(text: str, *, check_names: bool = False) -> str:
        salt = os.environ.get("PII_MASK_SALT", "default-salt")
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
                    "product_code": {
                        "type": "string",
                        "required": True,
                        "format": "PRD-#####",
                    },
                    "qty": {"type": "int", "required": True, "min": 1, "max": 1000},
                    "unit_price": {
                        "type": "float",
                        "required": False,
                        "format": "non-negative",
                        "max": 50000.0,
                    },
                    "order_date": {"type": "date", "required": True},
                    "status": {
                        "type": "string",
                        "required": False,
                        "format": "Active | Inactive",
                    },
                    "is_active": {"type": "bool", "required": False},
                    "contact_email": {"type": "string", "required": False},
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
    rules_path = tmp_path / "client_ingest_rules.yaml"
    rules_path.write_text(
        yaml.safe_dump({"code_patterns": {"PRD-#####": r"^PRD-\d{5}$"}}),
        encoding="utf-8",
    )
    cfg = {
        "defaults": {
            "max_quarantine_share": 0.50,
            "max_examples": 5,
            "date_formats": ["%Y-%m-%d"],
            "pii_salt_env": "PII_MASK_SALT",
            "client_ingest_rules_path": "client_ingest_rules.yaml",
        },
        "canonical_id_columns": {
            "sku_id": "SKU",
            "warehouse_id": "WH",
            "supplier_id": "SUP",
            "po_id": "PO",
        },
        "pii_allowed_columns": ["contact_email", "email", "phone", "contact_phone"],
        "free_text_columns": [
            "description",
            "notes",
            "comments",
            "incident_description",
            "remarks",
        ],
        "entities": {
            "orders": {"max_quarantine_share": 0.80},
        },
    }
    path = tmp_path / "quarantine.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


def _write_input_csv(
    path: Path,
    rows: list[dict[str, str]],
    extra_cols: list[str] | None = None,
) -> Path:
    fieldnames = [*_BASE_FIELDS, *(extra_cols or [])]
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
        "status": "Active",
        "is_active": "true",
        "contact_email": "",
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
        [_valid_row(), _valid_row(unit_price="", order_date="2026-12-22")],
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
        assert list(csv.DictReader(handle)) == []
    assert "_No quarantined rows._" in result.report_md_path.read_text(encoding="utf-8")


def test_empty_file_has_zero_share(
    tmp_path: Path, spec_file: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "unit-test-salt")
    csv_path = _write_input_csv(tmp_path / "empty_rows.csv", [])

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
        _valid_row(extra_col="ok"),                                          # Row 1: clean
        _valid_row(sku_id="BAD-SKU", extra_col=""),                          # Row 2: non_canonical_id (canonical)
        _valid_row(product_code="BAD-CODE", extra_col=""),                   # Row 3: non_canonical_id (spec format)
        _valid_row(warehouse_id="", extra_col=""),                           # Row 4: missing_required
        _valid_row(qty="not_an_int", extra_col=""),                          # Row 5: invalid_type_or_date (int)
        _valid_row(order_date="2026-12-21T10:30:00", extra_col=""),          # Row 6: invalid_type_or_date (datetime)
        _valid_row(qty="5000", extra_col=""),                                # Row 7: out_of_range (max)
        _valid_row(unit_price="-5.0", extra_col=""),                         # Row 8: out_of_range (non-negative)
        _valid_row(notes=f"contact {raw_email}", extra_col=""),              # Row 9: unmasked_pii (spec col)
        _valid_row(extra_col=f"call {raw_phone}"),                           # Row 10: unmasked_pii (extra col)
        _valid_row(po_id="PO-BAD", qty="0", notes=raw_email, extra_col=""),  # Row 11: 3 reasons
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


def test_allowed_pii_column_passes_but_is_masked_in_report(
    tmp_path: Path, spec_file: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "allowed-pii-salt")
    vendor_email = "vendor@example.com"
    csv_path = _write_input_csv(
        tmp_path / "allowed_pii.csv",
        [
            _valid_row(contact_email=vendor_email),
            _valid_row(sku_id="BAD-SKU", contact_email=vendor_email),
        ],
    )

    result = quarantine_file(
        input_csv=csv_path,
        entity="orders",
        spec_path=spec_file,
        config_path=config_file,
        output_dir=tmp_path / "out",
    )

    assert result.clean_rows == 1
    assert result.quarantined_rows == 1
    assert result.reason_counts == {REASON_NON_CANONICAL_ID: 1}
    assert vendor_email not in result.report_json_path.read_text(encoding="utf-8")
    assert vendor_email not in result.report_md_path.read_text(encoding="utf-8")


def test_bool_enum_positive_rate_md_escape_and_reserved_columns(
    tmp_path: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "rules-salt")
    custom_spec = {
        "files": {
            "custom": {
                "columns": {
                    "qty": {"type": "int", "required": True, "format": "positive"},
                    "late_rate": {"type": "float", "required": True, "format": "0 to 1"},
                    "status": {"type": "string", "required": True, "values": ["Open", "Closed"]},
                    "tier": {"type": "string", "required": True, "format": "A | B"},
                    "is_active": {"type": "bool", "required": True},
                    "tag": "string",
                    "notes": {"type": "string", "required": False},
                }
            }
        }
    }
    spec_path = tmp_path / "custom_spec.yaml"
    spec_path.write_text(yaml.safe_dump(custom_spec), encoding="utf-8")

    cfg_data = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    cfg_data["entities"]["custom"] = {"max_quarantine_share": 1.0}
    config_file.write_text(yaml.safe_dump(cfg_data), encoding="utf-8")

    csv_path = tmp_path / "custom.csv"
    csv_path.write_text(
        "row_number,reason_codes,qty,late_rate,status,tier,is_active,tag,notes\n"
        "999,fake,0,1.5,Bad,Z,maybe,ok,a|b`c\n",
        encoding="utf-8",
    )

    result = quarantine_file(
        input_csv=csv_path,
        entity="custom",
        spec_path=spec_path,
        config_path=config_file,
        output_dir=tmp_path / "out",
        pii_module_loader=_make_fake_pii_module,
    )

    assert result.quarantined_rows == 1
    with result.quarantine_path.open("r", encoding="utf-8") as handle:
        q_row = next(csv.DictReader(handle))
    assert q_row["row_number"] == "1"
    assert "fake" not in q_row["reason_codes"]
    assert q_row["reason_codes"] == "|".join(
        sorted([REASON_INVALID_TYPE_OR_DATE, REASON_OUT_OF_RANGE])
    )
    md_text = result.report_md_path.read_text(encoding="utf-8")
    assert r"a\|b'c" in md_text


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
    assert (
        json.loads(result.report_json_path.read_text(encoding="utf-8"))["status"]
        == "FAILED_THRESHOLD"
    )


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
    r1 = quarantine_file(
        csv_path, "orders", spec_file, config_file, out1, _make_fake_pii_module
    )
    r2 = quarantine_file(
        csv_path, "orders", spec_file, config_file, out2, _make_fake_pii_module
    )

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
        q_rows = {int(r["row_number"]): r for r in csv.DictReader(handle)}
    assert REASON_WRONG_COLUMN_COUNT in q_rows[2]["reason_codes"]
    assert q_rows[2]["extra_values"] == "EXTRA_COL"
    assert REASON_WRONG_COLUMN_COUNT in q_rows[3]["reason_codes"]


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
    sample_csv = (
        repo_root / "etl" / "client_ingest" / "samples" / "client_format" / "sales_history.csv"
    )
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
        quarantine_file(
            csv_path, "orders", spec_file, config_file, tmp_path / "o1", _make_fake_pii_module
        )

    # Invalid max_quarantine_share outside [0, 1]
    bad_cfg = tmp_path / "bad_quarantine.yaml"
    bad_cfg.write_text(
        yaml.safe_dump({"defaults": {"max_quarantine_share": 10}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="between 0.0 and 1.0"):
        q_mod.load_quarantine_config(bad_cfg, "orders")

    # Unknown entity in spec.yaml
    monkeypatch.setenv("PII_MASK_SALT", "salt")
    with pytest.raises(KeyError, match="unknown_entity"):
        quarantine_file(
            csv_path, "unknown_entity", spec_file, config_file, tmp_path / "o2", _make_fake_pii_module
        )

    # Missing canonical regex attribute on pii module
    broken_pii = SimpleNamespace(SKU_RE=re.compile(".*"))
    with pytest.raises(AttributeError, match="WH"):
        quarantine_file(
            csv_path, "orders", spec_file, config_file, tmp_path / "o3", lambda: broken_pii
        )

    # List-style columns layout in spec.yaml
    list_spec = {
        "files": {
            "orders": {
                "columns": [{"name": "sku_id", "type": "string", "required": True}]
            }
        }
    }
    assert q_mod._get_entity_columns(list_spec, "orders") == {
        "sku_id": {"name": "sku_id", "type": "string", "required": True}
    }

    # _load_code_patterns edge cases
    assert q_mod._load_code_patterns(config_file, None) == {}
    with pytest.raises(FileNotFoundError, match="missing_rules.yaml"):
        q_mod._load_code_patterns(config_file, "missing_rules.yaml")

    # _mask_cell empty passthrough and env salt save/restore (both None and set branches)
    fake_pii = _make_fake_pii_module()
    assert q_mod._mask_cell("", fake_pii, "salt") == ""
    monkeypatch.delenv("PII_MASK_SALT", raising=False)
    assert "[MASKED:" in q_mod._mask_cell("a@b.com", fake_pii, "temp-salt")
    assert os.environ.get("PII_MASK_SALT") is None
    monkeypatch.setenv("PII_MASK_SALT", "orig-salt")
    assert "[MASKED:" in q_mod._mask_cell("a@b.com", fake_pii, "temp-salt")
    assert os.environ["PII_MASK_SALT"] == "orig-salt"

    # _load_pii_module real load and ImportError path
    loaded_pii = q_mod._load_pii_module()
    assert hasattr(loaded_pii, "detect_in_value") and hasattr(loaded_pii, "mask_cell")
    with patch("importlib.util.spec_from_file_location", return_value=None):
        with pytest.raises(ImportError, match="Could not load pii.py"):
            q_mod._load_pii_module()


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
        args_ok = parser.parse_args(
            [
                "quarantine",
                "--input", str(clean_csv),
                "--entity", "orders",
                "--spec", str(spec_file),
                "--config", str(config_file),
                "--output-dir", str(tmp_path / "cli_out_ok"),
            ]
        )
        assert args_ok.func(args_ok) == 0

        args_bad = parser.parse_args(
            [
                "quarantine",
                "--input", str(bad_csv),
                "--entity", "orders",
                "--spec", str(spec_file),
                "--config", str(config_file),
                "--output-dir", str(tmp_path / "cli_out_bad"),
            ]
        )
        assert args_bad.func(args_bad) == 2

        args_err = parser.parse_args(
            [
                "quarantine",
                "--input", str(clean_csv),
                "--entity", "missing",
                "--spec", str(spec_file),
                "--config", str(config_file),
                "--output-dir", str(tmp_path / "cli_out_err"),
            ]
        )
        assert args_err.func(args_err) == 1


def test_nan_and_inf_rejected_as_invalid_type(
    tmp_path: Path, spec_file: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "unit-test-salt")
    csv_path = _write_input_csv(
        tmp_path / "nan_test.csv",
        [_valid_row(), _valid_row(unit_price="nan"), _valid_row(unit_price="inf")],
    )
    result = quarantine_file(
        csv_path, "orders", spec_file, config_file, tmp_path / "out"
    )
    assert result.clean_rows == 1
    assert result.reason_counts.get(REASON_INVALID_TYPE_OR_DATE) == 2


def test_planted_name_is_masked_in_reports(
    tmp_path: Path, spec_file: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "real-name-salt")
    csv_path = _write_input_csv(
        tmp_path / "names.csv",
        [_valid_row(), _valid_row(notes="Spoke to Asha Rao about shipment")],
    )
    result = quarantine_file(
        csv_path, "orders", spec_file, config_file, tmp_path / "out"
    )
    assert result.reason_counts.get(REASON_UNMASKED_PII) == 1
    assert "Asha Rao" not in result.report_json_path.read_text(encoding="utf-8")
    assert "Asha Rao" not in result.report_md_path.read_text(encoding="utf-8")


def test_utf8_bom_file_loads_cleanly(
    tmp_path: Path, spec_file: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "bom-salt")
    csv_path = tmp_path / "bom.csv"
    csv_path.write_text(
        "\ufeffpo_id,sku_id,warehouse_id,supplier_id,product_code,qty,unit_price,order_date,notes\n"
        "PO-2026-000123,SKU-000123,WH-BLR-01,SUP-00045,PRD-10482,10,99.5,2026-12-21,ok\n",
        encoding="utf-8",
    )
    result = quarantine_file(
        csv_path, "orders", spec_file, config_file, tmp_path / "out"
    )
    assert result.status == "PASSED"
    assert result.clean_rows == 1
    assert result.quarantined_rows == 0


def test_empty_file_and_wrong_header_fail_and_clear_stale_outputs(
    tmp_path: Path, spec_file: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "hdr-salt")
    out1 = tmp_path / "o1"
    out1.mkdir()
    stale = out1 / "empty.clean.csv"
    stale.write_text("old\n", encoding="utf-8")

    empty = tmp_path / "empty.csv"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="empty or missing a header"):
        quarantine_file(empty, "orders", spec_file, config_file, out1)
    assert not stale.exists()

    wrong = tmp_path / "wrong.csv"
    wrong.write_text("foo,bar\n1,2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing required header"):
        quarantine_file(wrong, "orders", spec_file, config_file, tmp_path / "o2")


def test_extra_values_preserved_and_scanned_for_pii(
    tmp_path: Path, spec_file: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "extra-salt")
    csv_path = tmp_path / "extra.csv"
    csv_path.write_text(
        "po_id,sku_id,warehouse_id,supplier_id,product_code,qty,unit_price,order_date,notes\n"
        "PO-2026-000123,SKU-000123,WH-BLR-01,SUP-00045,PRD-10482,10,99.5,2026-12-21,ok\n"
        "PO-2026-000124,SKU-000124,WH-BLR-01,SUP-00045,PRD-10482,5,10.0,2026-12-21,ok,secret@example.com\n",
        encoding="utf-8",
    )
    result = quarantine_file(
        csv_path, "orders", spec_file, config_file, tmp_path / "out"
    )
    q_text = result.quarantine_path.read_text(encoding="utf-8")
    assert "secret@example.com" in q_text  # preserved in internal quarantine CSV
    assert "secret@example.com" not in result.report_md_path.read_text(encoding="utf-8")
    assert result.reason_counts.get(REASON_WRONG_COLUMN_COUNT) == 1
    assert result.reason_counts.get(REASON_UNMASKED_PII) == 1


def test_cli_default_config_path_works_without_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_validator import validate_cli

    monkeypatch.setenv("PII_MASK_SALT", "cli-default-salt")
    repo_root = Path(__file__).resolve().parents[2]
    sample_csv = (
        repo_root / "etl" / "client_ingest" / "samples" / "client_format" / "sales_history.csv"
    )
    real_spec = repo_root / "etl" / "client_ingest" / "spec.yaml"

    exit_code = validate_cli.main([
        "quarantine",
        "--input", str(sample_csv),
        "--entity", "sales_history",
        "--spec", str(real_spec),
        "--output-dir", str(tmp_path / "cli_default"),
    ])
    assert exit_code == 0


def test_all_10_real_client_samples_against_real_spec_and_pii(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "all-10-samples-salt")
    repo_root = Path(__file__).resolve().parents[2]
    samples_dir = repo_root / "etl" / "client_ingest" / "samples" / "client_format"
    real_spec = repo_root / "etl" / "client_ingest" / "spec.yaml"
    real_cfg = Path(__file__).resolve().parents[1] / "configs" / "dev" / "quarantine.yaml"

    spec = yaml.safe_load(real_spec.read_text(encoding="utf-8"))
    entities = list(spec["files"].keys())
    assert len(entities) == 10

    expected_threshold_breaches = {"carriers"}

    for entity in entities:
        sample_csv = samples_dir / f"{entity}.csv"
        result = quarantine_file(
            input_csv=sample_csv,
            entity=entity,
            spec_path=real_spec,
            config_path=real_cfg,
            output_dir=tmp_path / entity,
        )
        if entity in expected_threshold_breaches:
            assert result.status == "FAILED_THRESHOLD", f"{entity} unexpectedly passed"
            assert result.clean_path is None
        else:
            assert result.status == "PASSED", f"{entity} failed: {result.reason_counts}"
            assert result.clean_path is not None and result.clean_path.exists()
        assert result.quarantine_path.exists()


_DATA_PLATFORM = Path(__file__).resolve().parents[2]
_CLIENT_INGEST = _DATA_PLATFORM / "etl" / "client_ingest"
_SAMPLES = _CLIENT_INGEST / "samples" / "client_format"
_REAL_SPEC = _CLIENT_INGEST / "spec.yaml"
_CONFIGS = Path(__file__).resolve().parents[1] / "configs"


def _loader_validate():
    """Get validate() from the loader without importing it (the import needs a database)."""
    source = (_CLIENT_INGEST / "load_client_data.py").read_text(encoding="utf-8")
    func = next(
        n for n in ast.parse(source).body
        if isinstance(n, ast.FunctionDef) and n.name == "validate"
    )
    namespace = {
        "re": re, "datetime": datetime, "Decimal": Decimal, "InvalidOperation": InvalidOperation,
    }
    exec(compile(ast.Module([func], []), "load_client_data.py", "exec"), namespace)
    return namespace["validate"]


def _sample_rows(entity: str) -> list[dict[str, str]]:
    with (_SAMPLES / f"{entity}.csv").open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _run_real(tmp_path: Path, entity: str, rows: list[dict[str, str]]):
    path = tmp_path / f"{entity}.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return quarantine_file(
        path, entity, _REAL_SPEC, _CONFIGS / "dev" / "quarantine.yaml", tmp_path / "out"
    )


@pytest.mark.parametrize("entity", sorted(p.stem for p in _SAMPLES.glob("*.csv")))
def test_quarantine_agrees_with_loader_on_samples(
    entity: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "parity-salt")
    rules = yaml.safe_load(_REAL_SPEC.read_text(encoding="utf-8"))["files"][entity]["columns"]
    validate = _loader_validate()
    rows = _sample_rows(entity)
    expected = {i for i, row in enumerate(rows, start=1) if validate(row, rules)}

    result = _run_real(tmp_path, entity, rows)
    with result.quarantine_path.open(encoding="utf-8", newline="") as handle:
        actual = {int(r["row_number"]) for r in csv.DictReader(handle)}
    assert actual == expected


@pytest.mark.parametrize(
    ("entity", "column", "value", "reason"),
    [
        ("supplier_incidents", "severity", "catastrophic", REASON_OUT_OF_RANGE),
        ("supplier_master", "phone", "12345", REASON_INVALID_TYPE_OR_DATE),
        ("supplier_master", "contact_email", "not-an-email", REASON_INVALID_TYPE_OR_DATE),
        ("warehouse_master", "pincode", "ABC", REASON_INVALID_TYPE_OR_DATE),
        ("product_master", "unit_price", "10.999", REASON_INVALID_TYPE_OR_DATE),
        ("sales_history", "order_number", "ORD-1\nORD-2", REASON_INVALID_TYPE_OR_DATE),
        ("shipment_history", "shipment_status", "delivered", None),
        ("purchase_order_history", "po_status", "received", None),
        ("supplier_incidents", "severity", "HIGH", None),
    ],
)
def test_real_spec_formats(
    entity: str, column: str, value: str, reason: str | None,
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "format-salt")
    row = {**_sample_rows(entity)[0], column: value}
    result = _run_real(tmp_path, entity, [row])
    assert result.reason_counts == ({reason: 1} if reason else {})


@pytest.mark.parametrize(
    ("entity", "changes", "secret"),
    [
        ("sales_history", {"agent_note": "Spoke to Asha Rao"}, "Asha Rao"),
        ("supplier_master", {"supplier_code": "BAD", "phone": "90000 00001"}, "90000 00001"),
        ("supplier_master", {"supplier_code": "BAD", "contact_email": "asha.rao@corp"}, "asha.rao@corp"),
    ],
)
def test_personal_data_never_reaches_reports(
    entity: str, changes: dict[str, str], secret: str,
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "leak-salt")
    result = _run_real(tmp_path, entity, [{**_sample_rows(entity)[0], **changes}])
    assert result.quarantined_rows == 1
    assert secret not in result.report_json_path.read_text(encoding="utf-8")
    assert secret not in result.report_md_path.read_text(encoding="utf-8")


def test_unclosed_quote_fails_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "quote-salt")
    lines = (_SAMPLES / "sales_history.csv").read_text(encoding="utf-8-sig").splitlines()[:25]
    cells = lines[4].split(",")
    cells[-1] = '"' + cells[-1]
    lines[4] = ",".join(cells)
    path = tmp_path / "sales_history.csv"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with pytest.raises(csv.Error):
        quarantine_file(
            path, "sales_history", _REAL_SPEC, _CONFIGS / "dev" / "quarantine.yaml", tmp_path / "out"
        )
    assert not (tmp_path / "out" / "sales_history.clean.csv").exists()


def test_code_format_without_pattern_fails(
    tmp_path: Path, spec_file: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "pattern-salt")
    (config_file.parent / "client_ingest_rules.yaml").write_text("code_patterns: {}\n", encoding="utf-8")
    csv_path = _write_input_csv(tmp_path / "orders.csv", [_valid_row()])
    with pytest.raises(ValueError, match="PRD-#####"):
        quarantine_file(csv_path, "orders", spec_file, config_file, tmp_path / "out")


@pytest.mark.parametrize(("env", "exit_code"), [("dev", 0), ("prod", 2)])
def test_cli_uses_config_for_validator_env(
    env: str, exit_code: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_validator import validate_cli

    monkeypatch.setenv("PII_MASK_SALT", "env-salt")
    monkeypatch.setenv("VALIDATOR_ENV", env)
    good = _sample_rows("sales_history")[0]
    path = tmp_path / "sales_history.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(good))
        writer.writeheader()
        writer.writerows([good] * 13 + [{**good, "product_code": "BAD"}])  # 7.14% bad

    assert validate_cli.main([
        "quarantine", "--input", str(path), "--entity", "sales_history",
        "--spec", str(_REAL_SPEC), "--output-dir", str(tmp_path / "out"),
    ]) == exit_code


def _write_sales_csv(path: Path, rows: list[dict[str, str]]) -> Path:
    fieldnames = list(rows[0].keys())
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return path


def _valid_sales_row(**overrides: str) -> dict[str, str]:
    base = {
        "sale_date": "2026-12-21",
        "product_code": "PRD-10482",
        "warehouse_code": "HYD-01",
        "quantity_sold": "10",
        "unit_price": "99.50",
        "sales_amount": "995.00",
        "order_number": "ORD-10001",
    }
    base.update(overrides)
    return base


def test_sales_history_extra_phone_column_quarantined_as_pii(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "extra-phone-salt")
    repo_root = Path(__file__).resolve().parents[2]
    real_spec = repo_root / "etl" / "client_ingest" / "spec.yaml"
    real_cfg = Path(__file__).resolve().parents[1] / "configs" / "dev" / "quarantine.yaml"
    raw_phone = "9876543210"

    csv_path = _write_sales_csv(
        tmp_path / "sales_extra_phone.csv",
        [_valid_sales_row(phone=raw_phone)],
    )

    result = quarantine_file(
        input_csv=csv_path,
        entity="sales_history",
        spec_path=real_spec,
        config_path=real_cfg,
        output_dir=tmp_path / "out",
    )

    assert result.quarantined_rows == 1
    assert REASON_UNMASKED_PII in result.reason_counts
    json_text = result.report_json_path.read_text(encoding="utf-8")
    md_text = result.report_md_path.read_text(encoding="utf-8")
    assert raw_phone not in json_text
    assert raw_phone not in md_text
    assert "[REDACTED]" in json_text
    assert "[REDACTED]" in md_text


def test_extra_contact_name_column_redacted_in_both_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "extra-contact-salt")
    repo_root = Path(__file__).resolve().parents[2]
    real_spec = repo_root / "etl" / "client_ingest" / "spec.yaml"
    real_cfg = Path(__file__).resolve().parents[1] / "configs" / "dev" / "quarantine.yaml"

    csv_path = _write_sales_csv(
        tmp_path / "sales_extra_contact.csv",
        [_valid_sales_row(product_code="BAD-CODE", contact_name="Asha Rao")],
    )

    result = quarantine_file(
        input_csv=csv_path,
        entity="sales_history",
        spec_path=real_spec,
        config_path=real_cfg,
        output_dir=tmp_path / "out",
    )

    assert result.quarantined_rows == 1
    assert REASON_NON_CANONICAL_ID in result.reason_counts
    json_text = result.report_json_path.read_text(encoding="utf-8")
    md_text = result.report_md_path.read_text(encoding="utf-8")
    assert "Asha Rao" not in json_text
    assert "Asha Rao" not in md_text
    assert "[REDACTED]" in json_text
    assert "[REDACTED]" in md_text


def test_extra_values_redacted_in_both_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASK_SALT", "extra-values-salt")
    repo_root = Path(__file__).resolve().parents[2]
    real_spec = repo_root / "etl" / "client_ingest" / "spec.yaml"
    real_cfg = Path(__file__).resolve().parents[1] / "configs" / "dev" / "quarantine.yaml"

    csv_path = tmp_path / "sales_overflow.csv"
    csv_path.write_text(
        "sale_date,product_code,warehouse_code,quantity_sold,unit_price,sales_amount,order_number\n"
        "2026-12-21,PRD-10482,HYD-01,10,99.50,995.00,ORD-10001,Asha Rao,90000 00001\n",
        encoding="utf-8",
    )

    result = quarantine_file(
        input_csv=csv_path,
        entity="sales_history",
        spec_path=real_spec,
        config_path=real_cfg,
        output_dir=tmp_path / "out",
    )

    assert result.quarantined_rows == 1
    assert REASON_WRONG_COLUMN_COUNT in result.reason_counts
    q_text = result.quarantine_path.read_text(encoding="utf-8")
    assert "Asha Rao | 90000 00001" in q_text

    json_text = result.report_json_path.read_text(encoding="utf-8")
    md_text = result.report_md_path.read_text(encoding="utf-8")
    for sensitive in ("Asha Rao", "90000 00001"):
        assert sensitive not in json_text
        assert sensitive not in md_text
    assert "[REDACTED] | [REDACTED]" in json_text
    assert r"[REDACTED] \| [REDACTED]" in md_text


def test_extract_allowed_values_reads_allowed_values_and_enum() -> None:
    assert q_mod._extract_allowed_values({"allowed_values": ["Open", "Closed"]}) == {
        "open",
        "closed",
    }
    assert q_mod._extract_allowed_values({"enum": ["Low", "High"]}) == {
        "low",
        "high",
    }
    assert q_mod._extract_allowed_values({"type": "string", "format": "A | B"}) == {
        "a",
        "b",
    }
    assert q_mod._extract_allowed_values({"type": "string", "format": ""}) is None
