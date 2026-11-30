"""Tests for the festival-aware sales anomaly detector v2 (R16-K1)."""

from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest

from src import config
from src.festival_calendar import FestivalCalendar, Occurrence, load_calendar
from src.sales_anomaly import detect as detect_v1
from src.sales_anomaly_batch import main as batch_main
from src.sales_anomaly_v2 import detect as detect_v2
from src.sales_anomaly_versions import detect, detector_version, tracking_params

START = "2024-01-01"
DAYS = 730  # two years: 2024 is the history, 2025 is scored
WEEKDAY = np.array([1.0, 0.95, 0.95, 1.0, 1.1, 1.3, 0.8])

# One test festival, 2 days before and 2 after, with a ramp, a two-day peak and a
# fade. (A one-day peak is not learned: it looks like a one-day anomaly.)
LIFT_BY_OFFSET = {-2: 2.0, -1: 3.0, 0: 4.0, 1: 4.0, 2: 2.5}
DIWALI_2024 = pd.Timestamp("2024-11-01")
DIWALI_2025 = pd.Timestamp("2025-10-20")


def calendar(*days):
    return FestivalCalendar(
        [Occurrence("Diwali", "national", pd.Timestamp(d), 2, 2) for d in days]
    )


TWO_YEARS = calendar(DIWALI_2024, DIWALI_2025)
ONE_YEAR = calendar(DIWALI_2025)


def sales(
    days=DAYS, festival_days=(DIWALI_2024, DIWALI_2025), seed=7, product="SKU-000001"
):
    """Weekday pattern with mild noise; every festival window is lifted."""

    rng = np.random.default_rng(seed)
    dates = pd.date_range(START, periods=days, freq="D")
    level = 50 * WEEKDAY[dates.day_of_week.to_numpy()]
    lift = np.ones(days)

    for festival in festival_days:
        for offset, factor in LIFT_BY_OFFSET.items():
            day = festival + pd.Timedelta(days=offset)
            if day in dates:
                lift[dates.get_loc(day)] = factor

    quantity = np.round(level * lift * rng.normal(1.0, 0.04, size=days))

    return pd.DataFrame(
        {
            "sale_date": dates,
            "sku_id": product,
            "warehouse": "WH-BLR-01",
            "quantity_sold": quantity,
        }
    )


def second_year(scores):
    """2025: every festival in it has an earlier occurrence to learn from."""

    return scores[scores["date"] >= pd.Timestamp("2025-01-01")]


def window_rows(scores, festival=DIWALI_2025):
    days = pd.date_range(
        festival - pd.Timedelta(days=2), festival + pd.Timedelta(days=2)
    )

    return scores[scores["date"].isin(days)]


# ---------------------------------------------------------------------
# the three behaviours the issue asks for
# ---------------------------------------------------------------------


def test_a_festival_spike_is_flagged_by_v1_but_not_by_v2():

    frame = sales()

    v1, _ = detect_v1(frame)
    v2, _ = detect_v2(frame, calendar=TWO_YEARS)

    assert window_rows(v1)["is_anomaly"].any()
    assert not window_rows(v2)["is_anomaly"].any()
    assert not second_year(v2)["is_anomaly"].any()
    assert (window_rows(v2)["festival"] == "Diwali").all()
    assert (window_rows(v2)["lift_source"] == "festival").all()


def test_an_injected_spike_on_a_festival_day_is_still_flagged():

    frame = sales()
    peak = frame["sale_date"] == DIWALI_2025
    frame.loc[peak, "quantity_sold"] *= 4

    scores, _ = detect_v2(frame, calendar=TWO_YEARS)
    row = scores[scores["date"] == DIWALI_2025].iloc[0]

    assert row["is_anomaly"]
    assert row["direction"] == "spike"
    assert row["severity"] in {"medium", "high"}
    assert "Diwali window" in row["reason"]
    assert second_year(scores)["is_anomaly"].sum() == 1


def test_an_injected_drop_on_a_festival_day_is_still_flagged():

    frame = sales()
    frame.loc[frame["sale_date"] == DIWALI_2025, "quantity_sold"] = 0

    scores, _ = detect_v2(frame, calendar=TWO_YEARS)
    row = scores[scores["date"] == DIWALI_2025].iloc[0]

    assert row["is_anomaly"]
    assert row["direction"] == "drop"


def test_a_short_series_is_skipped():

    short = sales(days=config.MIN_SERIES_DAYS - 1)

    scores, skipped = detect_v2(short, calendar=TWO_YEARS)

    assert scores.empty
    assert skipped == [("SKU-000001", "WH-BLR-01", config.MIN_SERIES_DAYS - 1)]
    assert "festival_lift" in scores.columns

    enough, skipped = detect_v2(sales(days=config.MIN_SERIES_DAYS), calendar=TWO_YEARS)

    assert skipped == []
    assert enough["score"].notna().sum() > 0


def test_a_short_series_next_to_a_long_one_only_skips_the_short_one():

    both = pd.concat([sales(), sales(days=30, product="SKU-000009")])

    scores, skipped = detect_v2(both, calendar=TWO_YEARS)

    assert [item[0] for item in skipped] == ["SKU-000009"]
    assert set(scores["product"]) == {"SKU-000001"}


# ---------------------------------------------------------------------
# no future data
# ---------------------------------------------------------------------


def test_each_day_is_scored_with_data_up_to_that_day():

    frame = sales()
    frame.loc[frame["sale_date"] == DIWALI_2025, "quantity_sold"] *= 4
    cut = DIWALI_2025 + pd.Timedelta(days=30)

    full, _ = detect_v2(frame, calendar=TWO_YEARS)
    truncated, _ = detect_v2(frame[frame["sale_date"] <= cut], calendar=TWO_YEARS)

    same = full[full["date"] <= cut].reset_index(drop=True)

    pd.testing.assert_frame_equal(same, truncated.reset_index(drop=True))


def test_changing_later_days_does_not_change_earlier_scores():

    frame = sales()
    changed = frame.copy()
    after = changed["sale_date"] > DIWALI_2025
    changed.loc[after, "quantity_sold"] = 9999

    a, _ = detect_v2(frame, calendar=TWO_YEARS)
    b, _ = detect_v2(changed, calendar=TWO_YEARS)

    early = a["date"] <= DIWALI_2025

    pd.testing.assert_frame_equal(
        a[early].reset_index(drop=True), b[early].reset_index(drop=True)
    )


# ---------------------------------------------------------------------
# lift sources
# ---------------------------------------------------------------------


def test_the_first_festival_has_no_history_and_behaves_like_v1():

    frame = sales()
    scores, _ = detect_v2(frame, calendar=ONE_YEAR)
    rows = window_rows(scores)

    assert (rows["lift_source"] == "none").all()
    assert (rows["festival_lift"] == 1.0).all()
    assert rows["is_anomaly"].any()


def test_a_new_festival_borrows_the_pooled_lift():

    new = FestivalCalendar(
        [
            Occurrence("Diwali", "national", DIWALI_2024, 2, 2),
            Occurrence("Other", "national", DIWALI_2025, 2, 2),
        ]
    )

    scores, _ = detect_v2(sales(), calendar=new)
    rows = window_rows(scores)

    assert (rows["lift_source"] == "pooled").all()
    assert (rows["festival"] == "Other").all()
    assert (rows["festival_lift"] > 1.5).all()


def test_the_learned_lift_follows_the_festival_shape():

    scores, _ = detect_v2(sales(), calendar=TWO_YEARS)
    rows = window_rows(scores).set_index("date")

    peak = rows.loc[DIWALI_2025, "festival_lift"]
    edge = rows.loc[DIWALI_2025 + pd.Timedelta(days=2), "festival_lift"]

    assert peak > edge > 1.5
    assert rows.loc[DIWALI_2025, "expected"] == pytest.approx(
        rows.loc[DIWALI_2025, "quantity"], rel=0.2
    )


def test_a_festival_week_does_not_lift_the_baseline_after_it():

    frame = sales()
    after = DIWALI_2025 + pd.Timedelta(days=7)

    v1, _ = detect_v1(frame)
    v2, _ = detect_v2(frame, calendar=TWO_YEARS)

    v1_row = v1[v1["date"] == after].iloc[0]
    v2_row = v2[v2["date"] == after].iloc[0]

    # same weekday as the festival peak, one week later: v1 still sees the lift
    assert v1_row["expected"] > v2_row["expected"]
    assert v2_row["expected"] == pytest.approx(v2_row["quantity"], rel=0.15)


# ---------------------------------------------------------------------
# yearly seasonality
# ---------------------------------------------------------------------


def yearly_sales(swing, base=60.0, days=DAYS):

    dates = pd.date_range(START, periods=days, freq="D")
    year = 1 + swing * np.sin(2 * np.pi * dates.day_of_year.to_numpy() / 365.25)
    quantity = np.round(base * WEEKDAY[dates.day_of_week.to_numpy()] * year)

    return pd.DataFrame(
        {
            "sale_date": dates,
            "sku_id": "SKU-000001",
            "warehouse": "WH-BLR-01",
            "quantity_sold": quantity,
        }
    )


def test_the_yearly_factor_tracks_last_years_movement():

    frame = yearly_sales(0.3)
    empty = FestivalCalendar([])

    v1, _ = detect_v1(frame)
    v2, _ = detect_v2(frame, calendar=empty)

    late = pd.Timestamp("2025-06-01")
    a = v1[v1["date"] >= late]
    b = v2[v2["date"] >= late]

    err1 = (a["expected"] - a["quantity"]).abs().mean()
    err2 = (b["expected"].to_numpy() - b["quantity"].to_numpy()).__abs__().mean()

    assert err2 < err1
    assert not v2["is_anomaly"].any()


def test_there_is_no_yearly_factor_without_a_year_of_history():

    frame = yearly_sales(0.3, days=300)
    empty = FestivalCalendar([])

    v1, _ = detect_v1(frame)
    v2, _ = detect_v2(frame, calendar=empty)

    np.testing.assert_allclose(
        v1["expected"].to_numpy(), v2["expected"].to_numpy(), equal_nan=True
    )


def test_a_slow_seller_gets_no_yearly_factor():

    frame = yearly_sales(0.3, base=config.YEARLY_MIN_LEVEL / 4)
    empty = FestivalCalendar([])

    v1, _ = detect_v1(frame)
    v2, _ = detect_v2(frame, calendar=empty)

    np.testing.assert_allclose(
        v1["expected"].to_numpy(), v2["expected"].to_numpy(), equal_nan=True
    )


# ---------------------------------------------------------------------
# the festival calendar
# ---------------------------------------------------------------------


def test_the_default_calendar_covers_2024_to_2027():

    cal = load_calendar()

    assert cal.years == [2024, 2025, 2026, 2027]

    for year in cal.years:
        names = {o.name for o in cal.occurrences if o.day.year == year}
        assert {"Diwali", "Holi", "Dussehra", "Christmas"} <= names


def test_every_festival_has_all_four_years():

    cal = load_calendar()
    years = {}

    for item in cal.occurrences:
        years.setdefault(item.name, set()).add(item.day.year)

    assert all(found == {2024, 2025, 2026, 2027} for found in years.values())


def test_the_calendar_gives_the_window_and_the_offset():

    cal = calendar("2025-10-20")
    days = pd.date_range("2025-10-16", "2025-10-24")
    occurrence, offset = cal.annotate(days)

    assert list(occurrence) == [-1, -1, 0, 0, 0, 0, 0, -1, -1]
    assert list(offset[2:7]) == [-2, -1, 0, 1, 2]


def test_overlapping_windows_go_to_the_nearer_festival():

    cal = FestivalCalendar(
        [
            Occurrence("A", "national", pd.Timestamp("2025-03-10"), 3, 3),
            Occurrence("B", "national", pd.Timestamp("2025-03-14"), 3, 3),
        ]
    )
    occurrence, _ = cal.annotate(pd.date_range("2025-03-11", "2025-03-13"))
    names = [cal.occurrences[i].name for i in occurrence]

    assert names == ["A", "A", "B"] or names == ["A", "B", "B"]
    assert names[0] == "A" and names[-1] == "B"


def test_a_regional_calendar_is_added_from_a_second_file(tmp_path):

    extra = tmp_path / "regional.yaml"
    extra.write_text(
        "festivals:\n"
        "  - {name: Onam, region: Kerala, before: 3, after: 2, date: 2025-09-05}\n",
        encoding="utf-8",
    )

    base = load_calendar()
    both = load_calendar(extra=(extra,))

    assert len(both) == len(base) + 1
    assert any(o.name == "Onam" and o.region == "Kerala" for o in both.occurrences)


def test_the_example_regional_calendar_loads():

    example = config.FESTIVAL_CALENDAR_PATH.with_name(
        "festival_calendar_regional_example.yaml"
    )

    cal = load_calendar(path=example, extra=())

    assert {"Pongal", "Onam"} == {o.name for o in cal.occurrences}


def test_the_same_festival_listed_twice_keeps_the_wider_window(tmp_path):

    extra = tmp_path / "wider.yaml"
    extra.write_text(
        "festivals:\n"
        "  - {name: Diwali, region: Delhi, before: 10, after: 4, date: 2025-10-20}\n",
        encoding="utf-8",
    )

    cal = load_calendar(extra=(extra,))
    found = [o for o in cal.occurrences if o.name == "Diwali" and o.day.year == 2025]

    assert len(found) == 1
    assert (found[0].before, found[0].after) == (10, 4)


@pytest.mark.parametrize(
    "text, message",
    [
        ("festivals:\n  - {name: X, before: 1, after: 1}\n", "missing date"),
        (
            "festivals:\n  - {name: X, date: 2025-01-01, before: -1, after: 1}\n",
            "whole days",
        ),
        (
            "festivals:\n  - {name: X, date: not-a-date, before: 1, after: 1}\n",
            "not a date",
        ),
        ("other: []\n", "festivals"),
    ],
)
def test_a_bad_calendar_file_is_rejected(tmp_path, text, message):

    bad = tmp_path / "bad.yaml"
    bad.write_text(text, encoding="utf-8")

    with pytest.raises(ValueError, match=message):
        load_calendar(path=bad, extra=())


def test_a_missing_calendar_file_is_an_error(tmp_path):

    with pytest.raises(FileNotFoundError):
        load_calendar(path=tmp_path / "nope.yaml", extra=())


# ---------------------------------------------------------------------
# v1 / v2 switch
# ---------------------------------------------------------------------


def test_v1_is_the_default_and_matches_the_old_detector():

    frame = sales()

    chosen, _ = detect(frame)
    old, _ = detect_v1(frame)

    assert detector_version() == "v1"
    pd.testing.assert_frame_equal(chosen, old)


def test_the_config_switches_to_v2(monkeypatch):

    monkeypatch.setattr(config, "DETECTOR_VERSION", "V2 ")

    scores, _ = detect(sales())

    assert detector_version() == "v2"
    assert "festival_lift" in scores.columns


def test_both_versions_stay_available_by_argument():

    frame = sales(days=120)

    assert "festival" not in detect(frame, version="v1")[0].columns
    assert "festival" in detect(frame, version="v2")[0].columns


def test_an_unknown_version_is_an_error(monkeypatch):

    monkeypatch.setattr(config, "DETECTOR_VERSION", "v3")

    with pytest.raises(ValueError, match="Unknown detector version"):
        detect(sales(days=60))


def test_tracking_params_name_the_version_and_the_calendar():

    v1 = tracking_params("v1")
    v2 = tracking_params("v2")

    assert v1 == {"detector_version": "v1"}
    assert v2["detector_version"] == "v2"
    assert v2["festival_calendar"].endswith("2024-2027")
    assert v2["lift_uncertainty"] == config.LIFT_UNCERTAINTY


# ---------------------------------------------------------------------
# MLflow: one run per version
# ---------------------------------------------------------------------


def batch_args(tmp_path):

    csv = tmp_path / "sales.csv"
    frame = sales(days=140)
    frame = frame.rename(columns={"sale_date": "date", "warehouse": "warehouse_id"})
    frame.to_csv(csv, index=False)

    return [
        "--input",
        str(csv),
        "--ledger",
        str(tmp_path / "ledger.jsonl"),
        "--no-kafka",
        "--events-log",
        str(tmp_path / "events.jsonl"),
        "--last-days",
        "30",
    ]


@pytest.fixture
def logged(monkeypatch):

    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    mock = MagicMock()
    monkeypatch.setattr("src.sales_anomaly_batch.safe_log_run", mock)

    return mock


def test_the_batch_job_logs_v1_under_its_old_run_name(tmp_path, logged):

    batch_main(batch_args(tmp_path))

    args, kwargs = logged.call_args

    assert args == ("sales-anomaly-batch",)
    assert kwargs["tags"]["detector_version"] == "v1"
    assert kwargs["params"]["detector_version"] == "v1"


def test_the_batch_job_logs_v2_as_a_separate_run(tmp_path, logged, monkeypatch):

    monkeypatch.setattr(config, "DETECTOR_VERSION", "v2")

    batch_main(batch_args(tmp_path))

    args, kwargs = logged.call_args

    assert args == ("sales-anomaly-batch-v2",)
    assert kwargs["tags"]["detector_version"] == "v2"
    assert kwargs["params"]["detector_version"] == "v2"
    assert kwargs["params"]["festival_calendar"].endswith("2024-2027")
    assert kwargs["tags"]["setup_model_version"] == "not registered for v2"
