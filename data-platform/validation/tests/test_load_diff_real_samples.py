from pathlib import Path

import pytest

from data_validator.load_diff import LoadDiffConfig, LoadDiffer
from tests.fixtures.generate_shifted import generate_shifted_sample

CLIENT_INGEST = Path(__file__).resolve().parents[2] / "etl" / "client_ingest"
SPEC = CLIENT_INGEST / "spec.yaml"
SAMPLES = sorted((CLIENT_INGEST / "samples" / "client_format").glob("*.csv"))


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda p: p.stem)
def test_every_real_sample_against_itself_has_no_fails(sample: Path) -> None:
    report = LoadDiffer(LoadDiffConfig(), spec_path=SPEC).compare_files(sample, sample)
    assert report.status == "PASS"
    assert report.counts["fail"] == 0


def test_shifted_sales_history_is_caught(tmp_path: Path) -> None:
    previous = CLIENT_INGEST / "samples" / "client_format" / "sales_history.csv"
    current = generate_shifted_sample(previous, tmp_path / "sales_history.csv")
    report = LoadDiffer(LoadDiffConfig(), spec_path=SPEC).compare_files(current, previous)
    found = {(c.check_name, c.column) for c in report.checks}
    assert report.status == "FAIL"
    assert ("row_count_change_pct", None) in found
    assert ("numeric_mean_shift_pct", "unit_price") in found
    assert ("text_code_new_values", "warehouse_code") in found


def test_previous_path_given_but_missing_is_an_error(tmp_path: Path) -> None:
    sample = SAMPLES[0]
    with pytest.raises(FileNotFoundError):
        LoadDiffer(LoadDiffConfig()).compare_files(sample, tmp_path / "missing.csv")