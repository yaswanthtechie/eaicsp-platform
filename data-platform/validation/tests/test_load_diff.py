from pathlib import Path

import pandas as pd
import pytest

from data_validator.load_diff import (
    LoadDiffConfig,
    LoadDiffer,
    _extract_column_types,
    _pct_change,
)
from tests.fixtures.generate_shifted import generate_shifted_sample


@pytest.fixture
def sample_csv(tmp_path: Path) -> Path:
    df = pd.DataFrame(
        {
            "order_id": [f"ORD-{i:04d}" for i in range(1, 21)],
            "warehouse_code": ["WH-01", "WH-02"] * 10,
            "unit_price": [10.0 + (i % 5) for i in range(20)],
        }
    )
    path = tmp_path / "previous_load.csv"
    df.to_csv(path, index=False)
    return path


@pytest.fixture
def differ() -> LoadDiffer:
    return LoadDiffer(config=LoadDiffConfig())


# --- Core Acceptance Tests ---

def test_unchanged_file_gives_no_fails(differ: LoadDiffer, sample_csv: Path) -> None:
    report = differ.compare_files(current_path=sample_csv, previous_path=sample_csv)
    assert report.status == "PASS"
    assert report.counts == {"fail": 0, "warn": 0, "info": 0}
    assert "No anomalies or changes detected." in report.to_markdown()
    assert '"status": "PASS"' in report.to_json()


def test_dropped_rows_caught(differ: LoadDiffer, sample_csv: Path, tmp_path: Path) -> None:
    shifted = generate_shifted_sample(sample_csv, tmp_path / "shifted.csv")
    report = differ.compare_files(current_path=shifted, previous_path=sample_csv)
    row_checks = [c for c in report.checks if c.check_name == "row_count_change_pct"]
    assert len(row_checks) == 1
    assert row_checks[0].severity == "fail"
    assert report.status == "FAIL"
    md = report.to_markdown()
    assert "| Severity | Check | Column | Previous | Current | Details |" in md
    assert "row_count_change_pct" in md


def test_price_shift_caught(differ: LoadDiffer, sample_csv: Path, tmp_path: Path) -> None:
    shifted = generate_shifted_sample(sample_csv, tmp_path / "shifted.csv")
    report = differ.compare_files(current_path=shifted, previous_path=sample_csv)
    check_names = {c.check_name for c in report.checks if c.column == "unit_price"}
    assert "numeric_mean_shift_pct" in check_names
    assert "numeric_p95_shift_pct" in check_names
    assert "numeric_out_of_range" in check_names


def test_new_code_caught(differ: LoadDiffer, sample_csv: Path, tmp_path: Path) -> None:
    shifted = generate_shifted_sample(sample_csv, tmp_path / "shifted.csv")
    report = differ.compare_files(current_path=shifted, previous_path=sample_csv)
    code_checks = [c for c in report.checks if c.check_name == "text_code_new_values"]
    assert len(code_checks) == 1
    assert "WH-UNEXPECTED-99" in code_checks[0].current_value


def test_missing_previous_load_handled(differ: LoadDiffer, sample_csv: Path, tmp_path: Path) -> None:
    # previous_path=None
    report_none = differ.compare_files(current_path=sample_csv, previous_path=None)
    assert report_none.is_first_load is True
    assert report_none.status == "PASS"
    assert report_none.counts == {"fail": 0, "warn": 0, "info": 1}
    assert "- **Previous:** `None`" in report_none.to_markdown()

    # previous_path points to a non-existent file
    missing = tmp_path / "does_not_exist.csv"
    report_missing = differ.compare_files(current_path=sample_csv, previous_path=missing)
    assert report_missing.is_first_load is True
    assert report_missing.previous_path == str(missing)
    assert report_missing.status == "PASS"


# --- Config & Helper Branch Coverage ---

def test_load_diff_config_from_yaml(tmp_path: Path) -> None:
    # With top-level `load_diff:` wrapper
    wrapped = tmp_path / "wrapped.yaml"
    wrapped.write_text(
        "load_diff:\n  row_count_change_pct:\n    warn: 5.0\n    fail: 20.0\n",
        encoding="utf-8",
    )
    cfg = LoadDiffConfig.from_yaml(wrapped)
    assert cfg.row_count_change_pct.warn == 5.0
    assert cfg.row_count_change_pct.fail == 20.0

    # Empty YAML falls back to defaults
    empty = tmp_path / "empty.yaml"
    empty.write_text("", encoding="utf-8")
    cfg_default = LoadDiffConfig.from_yaml(empty)
    assert cfg_default.row_count_change_pct.warn == 10.0


def test_pct_change_zero_baselines() -> None:
    assert _pct_change(0.0, 0.0) == 0.0
    assert _pct_change(0.0, 5.0) == 100.0
    assert _pct_change(10.0, 15.0) == 50.0


def test_extract_column_types_dict_spec(tmp_path: Path) -> None:
    df = pd.DataFrame({"price": [1.0], "code": ["A"], "flag": [True]})
    spec = tmp_path / "spec_dict.yaml"
    spec.write_text(
        "columns:\n"
        "  price:\n"
        "    type: float\n"
        "  code: string\n"
        "  flag:\n"
        "    type: boolean\n"
        "  not_in_df:\n"
        "    type: int\n",
        encoding="utf-8",
    )
    num_cols, text_cols = _extract_column_types(spec, df)
    assert num_cols == ["price"]
    assert text_cols == ["code"]


def test_extract_column_types_list_spec(tmp_path: Path) -> None:
    df = pd.DataFrame({"qty": [10], "sku": ["SKU-1"], "flag": [True]})
    spec = tmp_path / "spec_list.yaml"
    spec.write_text(
        "columns:\n"
        "  - not_a_dict_entry\n"
        "  - name: missing_col\n"
        "    type: int\n"
        "  - name: qty\n"
        "    type: integer\n"
        "  - name: sku\n"
        "    type: code\n"
        "  - name: flag\n"
        "    type: boolean\n",
        encoding="utf-8",
    )
    num_cols, text_cols = _extract_column_types(spec, df)
    assert num_cols == ["qty"]
    assert text_cols == ["sku"]


def test_extract_column_types_fallback_when_spec_has_no_matches(tmp_path: Path) -> None:
    df = pd.DataFrame({"amount": [1.5], "region": ["US"]})
    spec = tmp_path / "spec_empty.yaml"
    spec.write_text("columns: {}\n", encoding="utf-8")
    num_cols, text_cols = _extract_column_types(spec, df)
    assert num_cols == ["amount"]
    assert text_cols == ["region"]


# --- Warning Thresholds, Null Rate, Disappeared Codes, and Edge Cases ---

def test_warn_thresholds_null_rate_and_disappeared_codes(tmp_path: Path) -> None:
    prev = tmp_path / "prev.csv"
    curr = tmp_path / "curr.csv"

    # 10 rows -> 8 rows (20% drop -> warn: >=10, <25)
    # null rate on `note`: 0% -> 12.5% (warn: >=5, <15)
    # mean on `val`: 10.0 -> 11.5 (15% shift -> warn: >=10, <25)
    # p95 on `val`: 10.0 -> 12.0 (20% shift -> warn: >=15, <30)
    # span == 0 on `val` (all 10.0 in prev) and values stay within 10% margin or breach
    # `code` loses "C2" -> disappeared_value_severity ("info")
    pd.DataFrame(
        {
            "val": [10.0] * 10,
            "note": ["ok"] * 10,
            "code": ["C1"] * 5 + ["C2"] * 5,
        }
    ).to_csv(prev, index=False)

    pd.DataFrame(
        {
            "val": [11.0, 11.0, 11.0, 11.0, 11.5, 11.5, 12.0, 13.0],
            "note": ["ok"] * 7 + [None],
            "code": ["C1"] * 8,
        }
    ).to_csv(curr, index=False)

    differ = LoadDiffer(config=LoadDiffConfig())
    report = differ.compare_files(current_path=curr, previous_path=prev)

    by_name = {c.check_name: c for c in report.checks}
    assert by_name["row_count_change_pct"].severity == "warn"
    assert by_name["null_rate_change_pct"].severity == "warn"
    assert by_name["numeric_mean_shift_pct"].severity == "warn"
    assert by_name["numeric_p95_shift_pct"].severity == "warn"
    assert by_name["numeric_out_of_range"].severity == "fail"
    assert by_name["text_code_disappeared_values"].severity == "info"
    assert "C2" in by_name["text_code_disappeared_values"].previous_value


def test_missing_columns_and_all_null_numeric_series_skipped(tmp_path: Path) -> None:
    prev = tmp_path / "prev.csv"
    curr = tmp_path / "curr.csv"

    # `extra_num` and `extra_txt` only exist in curr (triggers `col not in prev_df.columns` skips)
    # `empty_num` is all-null in curr (triggers `prev_s.empty or curr_s.empty` skip)
    pd.DataFrame({"empty_num": [1.0, 2.0]}).to_csv(prev, index=False)
    pd.DataFrame(
        {
            "empty_num": [None, None],
            "extra_num": [5.0, 6.0],
            "extra_txt": ["X", "Y"],
        }
    ).to_csv(curr, index=False)

    spec = tmp_path / "spec.yaml"
    spec.write_text(
        "columns:\n"
        "  empty_num: float\n"
        "  extra_num: float\n"
        "  extra_txt: string\n",
        encoding="utf-8",
    )

    differ = LoadDiffer(config=LoadDiffConfig(), spec_path=spec)
    report = differ.compare_files(current_path=curr, previous_path=prev)

    # Only null_rate_change_pct on empty_num (0% -> 100%) should fire
    check_names = [c.check_name for c in report.checks]
    assert check_names == ["null_rate_change_pct"]
    assert report.checks[0].severity == "fail"