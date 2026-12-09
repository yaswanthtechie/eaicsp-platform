"""Tests for the v1 vs v2 festival evaluation (R16-K1)."""

from unittest.mock import MagicMock

import pandas as pd
import pytest

from src import sales_anomaly_festival_eval as ev
from src.festival_calendar import load_calendar


@pytest.fixture(scope="module")
def result():

    frame, _ = ev.report(log_mlflow=False)

    return frame


def test_the_synthetic_set_has_festival_spikes_and_real_anomalies_in_and_out_of_windows():

    calendar = load_calendar()
    sales, labels = ev.make_data(calendar=calendar)

    window, _ = calendar.annotate(labels["date"])
    inside = int((window >= 0).sum())

    assert len(labels) == ev.N_SERIES * (ev.ANOMALIES_INSIDE + ev.ANOMALIES_OUTSIDE)
    assert inside == ev.N_SERIES * ev.ANOMALIES_INSIDE
    assert set(labels["kind"]) == {"spike", "drop"}

    # a normal festival peak is well above a normal day for a fast seller
    day = pd.Timestamp("2025-10-20")
    fast = sales[(sales["sku_id"] == "SKU-000040")]
    typical = fast[fast["sale_date"] == day - pd.Timedelta(days=21)]["quantity_sold"]
    peak = fast[fast["sale_date"] == day]["quantity_sold"]

    assert peak.iloc[0] > 1.5 * typical.iloc[0]


def test_the_synthetic_set_is_reproducible():

    a, la = ev.make_data(calendar=load_calendar())
    b, lb = ev.make_data(calendar=load_calendar())

    pd.testing.assert_frame_equal(a, b)
    pd.testing.assert_frame_equal(la, lb)


def test_the_report_has_the_same_shape_as_the_other_eval_csv_files(result):

    for column in (
        "part",
        "precision",
        "recall",
        "f1",
        "events",
        "found",
        "scored_days",
        "flagged_days",
        "flagged_per_1000_days",
    ):
        assert column in result.columns

    assert set(result["version"]) == {"v1", "v2"}
    assert {
        "overall",
        "recall_inside_festival_window",
        "false_alarms_inside_festival_window",
    } <= set(result["part"])


def test_v2_has_fewer_festival_false_alarms_and_keeps_recall(result):

    verdict = ev.verdict(result)

    assert verdict["festival_false_alarms_v2"] < verdict["festival_false_alarms_v1"]
    assert verdict["fewer_festival_false_alarms"]
    assert verdict["recall_loss_within_limit"]
    assert verdict["recall_loss_points"] <= 100 * ev.MAX_RECALL_LOSS


def test_both_versions_are_scored_on_the_same_days(result):

    rows = result[result["part"].str.startswith("false_alarms_inside")]
    days = rows.set_index("version")["scored_days"]

    assert days["v1"] == days["v2"]


def test_each_version_is_logged_as_its_own_mlflow_run(monkeypatch):

    mock = MagicMock()
    monkeypatch.setattr(ev, "safe_log_run", mock)

    ev.report(log_mlflow=True)

    names = [call.args[0] for call in mock.call_args_list]
    versions = {
        call.args[0]: call.kwargs["params"]["detector_version"]
        for call in mock.call_args_list
    }

    assert names == ["sales-anomaly-festival-eval-v1", "sales-anomaly-festival-eval-v2"]
    assert versions == {
        "sales-anomaly-festival-eval-v1": "v1",
        "sales-anomaly-festival-eval-v2": "v2",
    }

    for call in mock.call_args_list:
        assert {
            "precision",
            "recall",
            "false_alarms_inside_window",
        } <= set(call.kwargs["metrics"])
