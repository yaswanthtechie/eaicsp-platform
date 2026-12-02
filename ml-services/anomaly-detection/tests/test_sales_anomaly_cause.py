"""Tests for the cause of a sales drop, stockout vs demand (R16-K2)."""

import json
from pathlib import Path

import pandas as pd
import pytest
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from src import config
from src import sales_anomaly_batch as batch
from src.sales_anomaly_batch import PublishedLedger, run
from src.sales_anomaly_cause import (
    DEMAND,
    STOCKOUT,
    UNKNOWN,
    add_incident_cause,
    attach_cause,
    cause_of_drop,
    incident_cause,
    load_on_hand,
    main,
)
from src.sales_anomaly_events import build_sales_anomaly_event

SKU = "SKU-000001"
WH = "WH-BLR-01"
DAY = pd.Timestamp("2026-03-10")
PREV = DAY - pd.Timedelta(days=1)


def inventory(*rows):
    """rows are (date, quantity_on_hand); product and warehouse are fixed."""

    return pd.DataFrame(
        [
            {
                "snapshot_date": d,
                "product_code": SKU,
                "warehouse_code": WH,
                "quantity_on_hand": q,
            }
            for d, q in rows
        ],
        columns=[
            "snapshot_date",
            "product_code",
            "warehouse_code",
            "quantity_on_hand",
        ],
        dtype=str,
    )


def cause(*rows, floor=None, window=None):
    return cause_of_drop(load_on_hand(inventory(*rows)), SKU, WH, DAY, floor, window)


# ---------------------------------------------------------------------
# the rule
# ---------------------------------------------------------------------


def test_zero_stock_gives_stockout_driven():

    result, lowest, used = cause(("2026-03-09", "40"), ("2026-03-10", "0"))

    assert result == STOCKOUT
    assert lowest == 0
    assert used == "2026-03-09=40;2026-03-10=0"


def test_stock_available_gives_demand_driven():

    result, lowest, used = cause(("2026-03-09", "400"), ("2026-03-10", "380"))

    assert result == DEMAND
    assert lowest == 380
    assert used == "2026-03-09=400;2026-03-10=380"


def test_a_missing_snapshot_gives_unknown():

    result, lowest, used = cause()

    assert (result, lowest, used) == (UNKNOWN, None, "")


def test_a_snapshot_for_another_period_does_not_count():

    assert cause(("2026-02-01", "0"))[0] == UNKNOWN


def test_stock_one_day_missing_and_not_empty_is_unknown_not_demand():

    result, lowest, _ = cause(("2026-03-10", "250"))

    assert result == UNKNOWN
    assert lowest == 250


def test_an_empty_shelf_on_one_day_is_enough_even_if_the_other_is_missing():

    assert cause(("2026-03-09", "0"))[0] == STOCKOUT


def test_a_stockout_is_seen_at_the_start_or_end_of_the_day():

    assert cause(("2026-03-09", "0"), ("2026-03-10", "90"))[0] == STOCKOUT
    assert cause(("2026-03-09", "90"), ("2026-03-10", "0"))[0] == STOCKOUT


def test_the_floor_is_configurable():

    rows = (("2026-03-09", "8"), ("2026-03-10", "6"))

    assert cause(*rows, floor=0)[0] == DEMAND
    assert cause(*rows, floor=10)[0] == STOCKOUT
    assert cause(*rows, floor=6)[0] == STOCKOUT


def test_the_default_floor_and_window_come_from_config(monkeypatch):

    monkeypatch.setattr(config, "STOCKOUT_ON_HAND_FLOOR", 10)

    assert cause(("2026-03-09", "8"), ("2026-03-10", "30"))[0] == STOCKOUT

    monkeypatch.setattr(config, "STOCKOUT_ON_HAND_FLOOR", 0)
    monkeypatch.setattr(config, "STOCKOUT_WINDOW_DAYS", 0)

    assert cause(("2026-03-10", "30"))[0] == DEMAND


def test_another_warehouse_or_product_is_not_used():

    other = inventory(("2026-03-10", "0"))
    other["warehouse_code"] = "WH-DEL-01"

    on_hand = load_on_hand(other)

    assert cause_of_drop(on_hand, SKU, WH, DAY)[0] == UNKNOWN


def test_a_duplicate_or_invalid_snapshot_is_not_guessed():

    dup = load_on_hand(
        inventory(("2026-03-09", "300"), ("2026-03-10", "0"), ("2026-03-10", "300"))
    )
    bad = load_on_hand(inventory(("2026-03-09", "300"), ("2026-03-10", "abc")))

    assert cause_of_drop(dup, SKU, WH, DAY)[0] == UNKNOWN
    assert cause_of_drop(bad, SKU, WH, DAY)[0] == UNKNOWN


def test_a_missing_column_is_an_error():

    with pytest.raises(ValueError, match="quantity_on_hand"):
        load_on_hand(inventory(("2026-03-10", "1")).drop(columns="quantity_on_hand"))


# ---------------------------------------------------------------------
# on the anomaly results
# ---------------------------------------------------------------------


def scores(direction, anomaly=True):

    return pd.DataFrame(
        {
            "product": [SKU, SKU],
            "warehouse": [WH, WH],
            "date": [DAY, DAY + pd.Timedelta(days=30)],
            "quantity": [0.0, 200.0],
            "expected": [50.0, 50.0],
            "score": [-3.0, 9.0],
            "is_anomaly": [anomaly, False],
            "severity": ["high", ""],
            "direction": [direction, ""],
        }
    )


def test_a_drop_gets_its_cause_and_the_on_hand_values_used():

    on_hand = load_on_hand(inventory(("2026-03-09", "30"), ("2026-03-10", "0")))

    out = attach_cause(scores("drop"), on_hand)
    row = out.iloc[0]

    assert row["cause"] == STOCKOUT
    assert row["on_hand_min"] == 0
    assert row["on_hand_used"] == "2026-03-09=30;2026-03-10=0"
    assert out.iloc[1]["cause"] == ""


def test_a_spike_gets_no_cause_even_when_the_shelf_was_empty():

    on_hand = load_on_hand(inventory(("2026-03-09", "0"), ("2026-03-10", "0")))

    out = attach_cause(scores("spike"), on_hand)

    assert (out["cause"] == "").all()
    assert out["on_hand_min"].isna().all()
    assert (out["on_hand_used"] == "").all()


def test_a_day_that_is_not_an_anomaly_gets_no_cause():

    on_hand = load_on_hand(inventory(("2026-03-10", "0")))

    out = attach_cause(scores("drop", anomaly=False), on_hand)

    assert (out["cause"] == "").all()


def test_attach_cause_does_not_change_the_input():

    frame = scores("drop")
    attach_cause(frame, load_on_hand(inventory(("2026-03-10", "0"))))

    assert "cause" not in frame.columns


# ---------------------------------------------------------------------
# the event
# ---------------------------------------------------------------------

REPO = Path(__file__).resolve().parents[3]
EVENTS = REPO / "contracts" / "events"


@pytest.fixture(scope="module")
def validator():
    registry = Registry()

    for file in EVENTS.glob("*.json"):
        contents = json.loads(file.read_text(encoding="utf-8"))
        registry = registry.with_resource(file.name, Resource.from_contents(contents))

    schema = json.loads(
        (EVENTS / "anomaly.sales.detected.v1.json").read_text(encoding="utf-8")
    )

    return Draft202012Validator(
        schema, registry=registry, format_checker=FormatChecker()
    )


def event(**extra):
    return build_sales_anomaly_event(
        sku_id=SKU,
        warehouse_id=WH,
        date=DAY,
        expected_quantity=52,
        actual_quantity=0,
        score=-3.1,
        severity="high",
        **extra,
    )


def test_the_event_carries_an_optional_cause(validator):

    with_cause = event(cause="stockout_driven")

    assert with_cause["payload"]["cause"] == "stockout_driven"
    assert list(validator.iter_errors(with_cause)) == []


@pytest.mark.parametrize("empty", [None, ""])
def test_the_event_without_a_cause_is_unchanged_and_still_valid(validator, empty):

    plain = event(cause=empty)

    assert "cause" not in plain["payload"]
    assert list(validator.iter_errors(plain)) == []
    assert plain["event_version"] == 1


def test_an_unknown_cause_value_is_rejected_by_the_builder_and_the_contract(validator):

    with pytest.raises(ValueError, match="cause must be one of"):
        event(cause="bad_weather")

    bad = event()
    bad["payload"]["cause"] = "bad_weather"

    assert list(validator.iter_errors(bad))


def test_the_contract_example_has_a_cause_and_is_valid(validator):

    example = json.loads(
        (EVENTS / "examples" / "anomaly.sales.detected.v1.json").read_text(
            encoding="utf-8"
        )
    )

    assert example["payload"]["cause"] in {STOCKOUT, DEMAND, UNKNOWN}
    assert example["payload"]["score"] < 0
    assert list(validator.iter_errors(example)) == []


# ---------------------------------------------------------------------
# the batch job
# ---------------------------------------------------------------------


class Collect:
    def __init__(self):
        self.events = []

    def publish(self, event):
        self.events.append(event)


def drop_sales(days=90, drop_day=60):
    """Steady sales of 100 a day, then one drop to 0."""

    dates = pd.date_range("2026-01-01", periods=days, freq="D")
    qty = [100.0] * days
    qty[drop_day] = 0.0

    return pd.DataFrame(
        {
            "sale_date": dates.strftime("%Y-%m-%d"),
            "sku_id": SKU,
            "warehouse": WH,
            "quantity_sold": [str(q) for q in qty],
        }
    ), dates[drop_day]


def batch_run(tmp_path, on_hand):
    sales, drop = drop_sales()
    out = Collect()
    ledger = PublishedLedger(tmp_path / "ledger.jsonl")
    summary = run(sales, out, ledger, on_hand=on_hand)
    ledger.close()

    return out.events, summary, drop


def test_batch_publishes_the_cause_of_a_drop(tmp_path):

    drop = pd.Timestamp("2026-01-01") + pd.Timedelta(days=60)
    prev = drop - pd.Timedelta(days=1)
    on_hand = load_on_hand(
        inventory((f"{prev:%Y-%m-%d}", "20"), (f"{drop:%Y-%m-%d}", "0"))
    )

    events, summary, _ = batch_run(tmp_path, on_hand)

    assert [e["payload"]["cause"] for e in events] == ["stockout_driven"]
    assert summary["causes"] == {STOCKOUT: 1, DEMAND: 0, UNKNOWN: 0}
    assert summary["results"].iloc[0]["on_hand_used"].endswith("=0")


def test_batch_without_inventory_sends_no_cause(tmp_path):

    events, summary, _ = batch_run(tmp_path, None)

    assert len(events) == 1
    assert "cause" not in events[0]["payload"]
    assert summary["causes"] == {}
    assert "cause" not in summary["results"].columns


def test_batch_with_a_missing_snapshot_says_unknown(tmp_path):

    events, summary, _ = batch_run(
        tmp_path, load_on_hand(inventory(("2025-01-01", "5")))
    )

    assert events[0]["payload"]["cause"] == "unknown"
    assert summary["causes"][UNKNOWN] == 1


def test_batch_spike_event_has_no_cause(tmp_path):

    sales, _ = drop_sales()
    sales.loc[60, "quantity_sold"] = "900.0"
    out = Collect()
    ledger = PublishedLedger(tmp_path / "ledger.jsonl")

    run(sales, out, ledger, on_hand=load_on_hand(inventory(("2026-03-02", "0"))))
    ledger.close()

    assert len(out.events) == 1
    assert out.events[0]["payload"]["score"] > 0
    assert "cause" not in out.events[0]["payload"]


def test_the_batch_command_writes_results_with_the_cause(tmp_path):

    sales, drop = drop_sales()
    prev = drop - pd.Timedelta(days=1)
    sales_file = tmp_path / "sales.csv"
    inv_file = tmp_path / "inventory.csv"
    sales.to_csv(sales_file, index=False)
    inventory((f"{prev:%Y-%m-%d}", "10"), (f"{drop:%Y-%m-%d}", "0")).to_csv(
        inv_file, index=False
    )

    batch.main(
        [
            "--input",
            str(sales_file),
            "--inventory",
            str(inv_file),
            "--results-out",
            str(tmp_path / "results.csv"),
            "--ledger",
            str(tmp_path / "ledger.jsonl"),
            "--events-log",
            str(tmp_path / "events.jsonl"),
            "--no-kafka",
            "--last-days",
            "90",
        ]
    )

    results = pd.read_csv(tmp_path / "results.csv")
    event = json.loads((tmp_path / "events.jsonl").read_text().splitlines()[0])

    assert results.loc[0, "cause"] == "stockout_driven"
    assert results.loc[0, "on_hand_min"] == 0
    assert event["payload"]["cause"] == "stockout_driven"


def test_a_bad_inventory_file_stops_the_batch_job(tmp_path):

    sales, _ = drop_sales()
    sales.to_csv(tmp_path / "sales.csv", index=False)

    with pytest.raises(SystemExit):
        batch.main(
            [
                "--input",
                str(tmp_path / "sales.csv"),
                "--inventory",
                str(tmp_path / "missing.csv"),
                "--dry-run",
            ]
        )


# ---------------------------------------------------------------------
# the command line
# ---------------------------------------------------------------------


def test_the_cause_command_writes_the_drops_with_causes(tmp_path, capsys):

    sales, drop = drop_sales()
    prev = drop - pd.Timedelta(days=1)
    sales.to_csv(tmp_path / "sales.csv", index=False)
    inventory((f"{prev:%Y-%m-%d}", "400"), (f"{drop:%Y-%m-%d}", "380")).to_csv(
        tmp_path / "inv.csv", index=False
    )

    code = main(
        [
            "--sales",
            str(tmp_path / "sales.csv"),
            "--inventory",
            str(tmp_path / "inv.csv"),
            "--out",
            str(tmp_path / "out.csv"),
        ]
    )

    out = pd.read_csv(tmp_path / "out.csv")

    assert code == 0
    assert list(out["cause"]) == ["demand_driven"]
    assert "demand_driven: 1" in capsys.readouterr().out


def test_the_cause_command_exits_2_on_a_bad_file(tmp_path, capsys):

    assert main(["--sales", str(tmp_path / "x.csv"), "--inventory", "y.csv"]) == 2
    assert "error:" in capsys.readouterr().err


# ---------------------------------------------------------------------
# review fixes: seed columns, every anomaly day stored, incident cause
# ---------------------------------------------------------------------


def test_a_seed_format_snapshot_with_sku_id_and_warehouse_id_loads():

    seed = inventory(("2026-03-09", "30"), ("2026-03-10", "0")).rename(
        columns={"product_code": "sku_id", "warehouse_code": "warehouse_id"}
    )

    assert cause_of_drop(load_on_hand(seed), SKU, WH, DAY)[0] == STOCKOUT


def test_duplicate_snapshots_that_agree_still_count():

    on_hand = load_on_hand(
        inventory(("2026-03-09", "30"), ("2026-03-10", "0"), ("2026-03-10", "0"))
    )

    assert cause_of_drop(on_hand, SKU, WH, DAY)[0] == STOCKOUT


def test_every_drop_day_is_stored_and_the_incident_takes_the_strongest_cause(
    tmp_path,
):

    sales, first = drop_sales()
    sales.loc[61, "quantity_sold"] = "0.0"
    sales.loc[62, "quantity_sold"] = "0.0"
    days = [first + pd.Timedelta(days=k) for k in (-1, 0, 1, 2)]
    on_hand = load_on_hand(
        inventory(*[(f"{d:%Y-%m-%d}", q) for d, q in zip(days, ["40", "40", "0", "0"])])
    )
    out = Collect()
    ledger = PublishedLedger(tmp_path / "ledger.jsonl")

    summary = run(sales, out, ledger, on_hand=on_hand)
    ledger.close()

    results = summary["results"]

    assert list(results["cause"]) == [DEMAND, STOCKOUT, STOCKOUT]
    assert list(results["incident_start"]) == [True, False, False]
    assert set(results["incident_cause"]) == {STOCKOUT}
    assert [e["payload"]["cause"] for e in out.events] == [STOCKOUT]
    assert summary["causes"] == {STOCKOUT: 1, DEMAND: 0, UNKNOWN: 0}


def test_the_batch_runs_on_the_seed_files(tmp_path):

    seed = Path(__file__).resolve().parents[3] / "data-platform" / "seed" / "samples"

    if not (seed / "current_stock.csv").exists():
        pytest.skip("seed samples not in this checkout")

    batch.main(
        [
            "--input",
            str(seed / "sales_daily.csv"),
            "--inventory",
            str(seed / "current_stock.csv"),
            "--results-out",
            str(tmp_path / "results.csv"),
            "--ledger",
            str(tmp_path / "ledger.jsonl"),
            "--events-log",
            str(tmp_path / "events.jsonl"),
            "--no-kafka",
            "--dry-run",
        ]
    )

    assert (tmp_path / "results.csv").exists()


@pytest.mark.parametrize(
    "causes, expected",
    [
        ([], ""),
        (["", ""], ""),
        ([DEMAND, DEMAND], DEMAND),
        ([DEMAND, STOCKOUT], STOCKOUT),
        ([STOCKOUT, UNKNOWN], STOCKOUT),
        ([DEMAND, UNKNOWN], UNKNOWN),
        ([UNKNOWN], UNKNOWN),
    ],
)
def test_an_incident_takes_stockout_over_unknown_over_demand(causes, expected):

    assert incident_cause(causes) == expected


def test_two_incidents_of_one_series_are_labelled_separately():

    days = pd.date_range("2026-03-01", periods=30, freq="D")
    frame = pd.DataFrame(
        {
            "product": SKU,
            "warehouse": WH,
            "date": days,
            "is_anomaly": [d.day in (2, 3, 20) for d in days],
            "direction": ["drop" if d.day in (2, 3, 20) else "" for d in days],
            "run_start": [d.day in (2, 20) for d in days],
            "cause": [
                {2: DEMAND, 3: STOCKOUT, 20: DEMAND}.get(d.day, "") for d in days
            ],
        }
    )

    out = add_incident_cause(frame).set_index(days.day)

    assert out.loc[2, "incident_cause"] == STOCKOUT
    assert out.loc[3, "incident_cause"] == STOCKOUT
    assert out.loc[20, "incident_cause"] == DEMAND
    assert out.loc[10, "incident_cause"] == ""


def test_a_spike_between_drops_has_no_incident_cause():

    days = pd.date_range("2026-03-01", periods=5, freq="D")
    frame = pd.DataFrame(
        {
            "product": SKU,
            "warehouse": WH,
            "date": days,
            "is_anomaly": [True, True, True, False, False],
            "direction": ["drop", "spike", "drop", "", ""],
            "run_start": [True, True, True, False, False],
            "cause": [STOCKOUT, "", DEMAND, "", ""],
        }
    )

    out = add_incident_cause(frame)

    assert list(out["incident_cause"]) == [STOCKOUT, "", DEMAND, "", ""]


def test_add_incident_cause_without_drops_is_empty():

    frame = scores("spike")
    frame["cause"] = ""
    frame["run_start"] = [True, False]

    assert (add_incident_cause(frame)["incident_cause"] == "").all()


def test_a_stockout_seen_at_the_start_of_the_day_counts_even_if_restocked():

    result, lowest, used = cause(("2026-03-09", "0"), ("2026-03-10", "500"))

    assert result == STOCKOUT
    assert lowest == 0
    assert used == "2026-03-09=0;2026-03-10=500"


def test_a_staged_snapshot_with_both_code_formats_uses_the_canonical_ids():

    staged = inventory(("2026-03-09", "30"), ("2026-03-10", "0"))
    staged["sku_id"] = SKU
    staged["warehouse_id"] = WH
    staged["product_code"] = "PRD-10482"
    staged["warehouse_code"] = "BLR-01"

    assert cause_of_drop(load_on_hand(staged), SKU, WH, DAY)[0] == STOCKOUT


def test_batch_cause_counts_only_the_incidents_published(tmp_path):

    drop = pd.Timestamp("2026-01-01") + pd.Timedelta(days=60)
    prev = drop - pd.Timedelta(days=1)
    on_hand = load_on_hand(
        inventory((f"{prev:%Y-%m-%d}", "20"), (f"{drop:%Y-%m-%d}", "0"))
    )
    sales, _ = drop_sales()
    out = Collect()
    ledger = PublishedLedger(tmp_path / "ledger.jsonl")
    summary = run(sales, out, ledger, on_hand=on_hand, last_days=7)
    ledger.close()

    # The drop is 29 days before the end of the data: outside the window.
    assert out.events == []
    assert summary["outside_window"] == 1
    assert summary["causes"] == {STOCKOUT: 0, DEMAND: 0, UNKNOWN: 0}
