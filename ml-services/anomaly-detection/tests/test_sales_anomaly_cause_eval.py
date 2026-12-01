"""Tests for the planted-stockout evaluation (R16-K2)."""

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
    spikes = result[result["part"] == "spikes"].iloc[0]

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
