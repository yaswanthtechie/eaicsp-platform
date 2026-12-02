"""Tests for the planted-stockout evaluation (R16-K2)."""

from unittest.mock import MagicMock

import pandas as pd
import pytest

from src import sales_anomaly_cause_eval as ev


@pytest.fixture(scope="module")
def outcome():
    return ev.report()


def test_the_synthetic_set_has_every_kind_of_planted_event():

    sales, inventory, planted = ev.make_data()

    counts = planted["kind"].value_counts()

    assert counts["stockout"] == 2 * ev.N_SERIES
    assert counts["demand"] == 2 * ev.N_SERIES
    assert counts["no_snapshot"] == ev.N_SERIES
    assert counts["spike"] == ev.N_SERIES
    assert counts["near_empty"] == ev.N_SERIES
    assert counts["overnight_restock"] == ev.N_SERIES
    assert counts["late_stockout"] == ev.N_SERIES
    assert set(sales.columns) >= {"sale_date", "sku_id", "warehouse"}

    # a planted stockout really has zero on-hand in the snapshot
    row = planted[planted["kind"] == "stockout"].iloc[0]
    day = f"{row['date']:%Y-%m-%d}"
    stock = inventory[
        (inventory["product_code"] == row["product"])
        & (inventory["snapshot_date"] == day)
    ]

    assert stock.empty or int(stock["quantity_on_hand"].iloc[0]) == 0


def test_the_synthetic_set_is_reproducible():

    a = ev.make_data()
    b = ev.make_data()

    for x, y in zip(a, b, strict=True):
        pd.testing.assert_frame_equal(x, y)


def test_nearly_all_planted_stockout_drops_are_labelled_correctly(outcome):

    result, _ = outcome
    row = result[result["part"] == "stockout_drops"].iloc[0]

    assert row["detected"] == row["planted"]
    assert row["labelled_correctly"] >= 0.95 * row["detected"]


def test_demand_drops_and_missing_snapshots_are_labelled_correctly(outcome):

    result, _ = outcome

    demand = result[result["part"] == "demand_drops"].iloc[0]
    missing = result[result["part"] == "no_snapshot_drops"].iloc[0]

    assert demand["labelled_correctly"] >= 0.95 * demand["detected"]
    assert missing["labelled_unknown"] == missing["detected"]


def test_spikes_never_get_a_cause(outcome):

    result, _ = outcome
    spikes = result[result["part"] == "spikes_no_cause_check"].iloc[0]

    assert spikes["detected"] > 0
    assert spikes["labelled_correctly"] == spikes["detected"]


def test_the_report_columns(outcome):

    result, _ = outcome

    assert {
        "part",
        "planted",
        "detected",
        "labelled_correctly",
        "correct_share_of_detected",
    } <= set(result.columns)


def part(result, name):
    return result[result["part"] == name].iloc[0]


def test_a_near_empty_shelf_is_not_a_stockout_at_floor_zero_but_is_at_floor_five(
    outcome,
):

    result, _ = outcome

    assert part(result, "near_empty_drops")["labelled_correctly"] == 0
    assert part(result, "near_empty_drops")["labelled_demand_driven"] > 0

    high = part(result, f"near_empty_drops_floor_{ev.NEAR_EMPTY_FLOOR}")

    assert high["labelled_correctly"] == high["detected"] > 0


def test_a_shelf_empty_at_the_start_of_the_day_is_a_stockout(outcome):

    result, _ = outcome
    row = part(result, "overnight_restock_drops")

    assert row["labelled_correctly"] >= 0.95 * row["detected"]


def test_a_stockout_that_starts_the_day_after_makes_the_incident_a_stockout(outcome):

    result, _ = outcome
    row = part(result, "late_stockout_drops_results_file")

    assert row["detected"] > 0
    assert row["labelled_correctly"] == row["detected"]


def test_the_evaluation_is_logged_to_mlflow_with_its_settings_and_the_csv(
    monkeypatch,
):

    mock = MagicMock()
    monkeypatch.setattr(ev, "safe_log_run", mock)

    ev.report(log_mlflow=True)

    args, kwargs = mock.call_args

    assert args == ("sales-anomaly-cause-eval",)
    assert kwargs["params"]["eval_seed"] == ev.EVAL_SEED
    assert (
        kwargs["params"]["stockout_on_hand_floor"] == ev.config.STOCKOUT_ON_HAND_FLOOR
    )
    assert kwargs["params"]["stockout_window_days"] == ev.config.STOCKOUT_WINDOW_DAYS
    assert kwargs["metrics"]["stockout_drops_labelled_correctly"] > 0
    assert "sales_anomaly_cause_eval.csv" in kwargs["texts"]
    assert kwargs["tags"]["run_kind"] == "cause_evaluation"


def test_report_without_logging_does_not_call_mlflow(monkeypatch):

    mock = MagicMock()
    monkeypatch.setattr(ev, "safe_log_run", mock)

    ev.report(log_mlflow=False)

    mock.assert_not_called()
