"""A reason on every anomaly (R16-K10). Synthetic data only."""

import json
import math
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from app import app
from src import explanation as ex
from src import (
    incident_queries,
    query_auth,
    query_routes,
    scale_scoring,
    shipment_delay,
)
from src import sales_anomaly as v1
from src import sales_anomaly_v2 as v2
from src import sales_incident_store as store
from src import sales_incidents as inc
from src import stock_shrinkage as shrink
from src import systemic_anomaly as sysa
from src.sales_anomaly_batch import PublishedLedger, run
from src.sales_anomaly_cause import STOCKOUT, attach_cause, load_on_hand
from src.sales_anomaly_events import build_sales_anomaly_event
from src.sales_incident_events import build_incident_event, incident_payload
from src.shipment_delay_batch import run as shipment_run
from src.threshold_tuning import apply_thresholds
from tests import test_sales_anomaly_v2 as v2data
from tests import test_shipment_delay as shipdata
from tests import test_systemic_anomaly as sysdata
from tests.test_sales_incidents import Collect, drop_sales, sqlite_engine
from tests.test_shrinkage_incidents import THREE_DAYS, stock

ROOT = Path(__file__).resolve().parents[3]
EVENTS = ROOT / "contracts" / "events"
NOW = datetime(2026, 4, 1, 3, 0, tzinfo=UTC)

EXPECTED_KEYS = {
    "expected",
    "observed",
    "deviation",
    "threshold_used",
    "context",
    "top_factors",
    "summary",
}


def check_shape(value):
    """The shape every detector fills, whatever the detector."""

    assert set(value) == EXPECTED_KEYS
    assert ex.validate(value) == value
    assert set(value["deviation"]) == {"value", "unit"}
    assert value["deviation"]["unit"] in ("z", "pct")
    assert set(value["threshold_used"]) == {"metric", "value"}
    assert value["context"]["detector"]
    assert value["top_factors"], "a detector always names at least one factor"
    assert 0 < sum(f["contribution"] for f in value["top_factors"]) <= 1.001
    assert value["summary"] and "\n" not in value["summary"]
    assert len(value["summary"]) <= ex.SUMMARY_MAX_LENGTH


def flagged_explanations(frame):
    """The parsed explanations of the anomaly rows of a results frame."""

    rows = frame[frame["is_anomaly"].astype(bool)] if "is_anomaly" in frame else frame

    assert len(rows), "the test data must have an anomaly"
    texts = rows["explanation"].tolist()

    assert all(isinstance(t, str) and t for t in texts)

    return [json.loads(t) for t in texts]


# ---------------------------------------------------------------------
# the shared shape
# ---------------------------------------------------------------------


def good(**change):
    value = {
        "expected": 50,
        "observed": 120,
        "deviation": {"value": 4.2, "unit": "z"},
        "threshold_used": {"metric": "z_score", "value": 3.5},
        "context": {"detector": "sales_v1", "festival": None, "weeks": 8},
        "top_factors": [
            {"name": "festival_lift", "contribution": 0.6},
            {"name": "residual", "contribution": 0.4},
        ],
        "summary": "Sold 120 vs about 50 expected.",
    }
    value.update(change)

    return value


def test_a_good_explanation_is_returned_cleaned():
    value = ex.validate(good())

    assert value["expected"] == 50.0
    assert value["context"]["weeks"] == 8 and isinstance(value["context"]["weeks"], int)
    check_shape(value)


@pytest.mark.parametrize(
    "change",
    [
        {"expected": float("nan")},
        {"observed": "many"},
        {"observed": True},
        {"deviation": {"value": 1, "unit": "sigma"}},
        {"deviation": {"value": 1}},
        {"threshold_used": {"metric": "z"}},
        {"context": {}},
        {"context": {"detector": ["a"]}},
        {"context": {"detector": "x" * 65}},
        {"top_factors": [{"name": "a", "contribution": 1.5}]},
        {
            "top_factors": [
                {"name": "a", "contribution": 0.4},
                {"name": "b", "contribution": 0.6},
            ]
        },
        {
            "top_factors": [
                {"name": "a", "contribution": 0.7},
                {"name": "b", "contribution": 0.7},
            ]
        },
        {"top_factors": [{"name": f"f{i}", "contribution": 0.1} for i in range(6)]},
        {"top_factors": [{"name": "a"}]},
        {"summary": ""},
        {"summary": "x" * 241},
    ],
)
def test_a_bad_explanation_is_refused(change):
    with pytest.raises(ValueError):
        ex.validate(good(**change))


def test_an_explanation_with_a_missing_or_extra_key_is_refused():
    missing = good()
    del missing["summary"]

    with pytest.raises(ValueError):
        ex.validate(missing)

    with pytest.raises(ValueError):
        ex.validate({**good(), "notes": "x"})

    with pytest.raises(ValueError):
        ex.validate("not an object")


def test_the_factors_are_ranked_and_the_same_every_time():
    weights = {"b": 2.0, "a": 2.0, "c": 1.0, "zero": 0.0}

    assert ex.ranked(weights) == ex.ranked(dict(reversed(weights.items())))
    assert ex.ranked(weights) == [
        {"name": "a", "contribution": 0.4},
        {"name": "b", "contribution": 0.4},
        {"name": "c", "contribution": 0.2},
    ]
    assert ex.ranked({}) == [] and ex.ranked({"a": 0}) == []

    with pytest.raises(ValueError):
        ex.ranked({"a": -1})


def test_json_is_stable_and_loads_what_it_wrote():
    value = ex.validate(good())
    text = ex.dumps(value)

    assert text == ex.dumps(dict(reversed(value.items())))
    assert ex.loads(text) == value
    assert ex.loads(value) == value


@pytest.mark.parametrize(
    "missing", [None, "", "  ", float("nan"), pd.NA, "<NA>", "nan"]
)
def test_a_missing_explanation_loads_as_none(missing):
    assert ex.loads(missing) is None


@pytest.mark.parametrize("bad", ["{not json", "[]", "5", '{"summary": "x"}'])
def test_something_that_is_not_an_explanation_is_an_error(bad):
    with pytest.raises(ValueError):
        ex.loads(bad)


# ---------------------------------------------------------------------
# every detector fills it
# ---------------------------------------------------------------------


def series(days=80, spike=70, drop=75, product="SKU-000001"):
    rng = np.random.default_rng(1)
    dates = pd.date_range("2026-01-01", periods=days)
    quantity = 40 + rng.integers(-3, 4, size=days)
    quantity[spike] = 200
    quantity[drop] = 2

    return pd.DataFrame(
        {
            "sale_date": dates.strftime("%Y-%m-%d"),
            "sku_id": product,
            "warehouse_id": "WH-BLR-01",
            "quantity_sold": quantity.astype(str),
        }
    )


@pytest.mark.parametrize("detect", [v1.detect, v2.detect], ids=["v1", "v2"])
def test_sales_anomalies_carry_an_explanation_and_other_days_do_not(detect):
    scores, _ = detect(series())
    anomalies = scores[scores["is_anomaly"]]

    assert set(anomalies["direction"]) == {"spike", "drop"}

    for text, row in zip(anomalies["explanation"], anomalies.itertuples(), strict=True):
        value = json.loads(text)
        check_shape(value)
        # The numbers are the detector's own, not recomputed.
        assert value["observed"] == pytest.approx(row.quantity)
        assert value["expected"] == pytest.approx(row.expected, abs=1e-3)
        assert value["context"]["detector"] == (
            "sales_v2" if detect is v2.detect else "sales_v1"
        )
        assert value["context"]["severity"] == row.severity

        if row.direction == "spike":
            assert value["deviation"] == {
                "value": pytest.approx(row.score, abs=1e-3),
                "unit": "z",
            }
            assert value["threshold_used"] == {"metric": "z_score", "value": 5.0}
        else:
            assert value["deviation"]["unit"] == "pct"
            assert value["deviation"]["value"] < 0
            assert value["threshold_used"]["metric"] == "share_of_expected"

    assert (scores.loc[~scores["is_anomaly"], "explanation"] == "").all()


@pytest.mark.parametrize("detect", [v1.detect, v2.detect], ids=["v1", "v2"])
def test_the_same_input_gives_the_same_explanations(detect):
    first, _ = detect(series())
    second, _ = detect(series())

    assert first["explanation"].tolist() == second["explanation"].tolist()


def test_an_empty_result_still_has_the_explanation_column():
    short, _ = v1.detect(series(days=30, spike=10, drop=20))

    assert short.empty and "explanation" in short.columns
    assert "explanation" in v1.OUTPUT_COLUMNS and "explanation" in v2.V2_COLUMNS


def festival_frame():
    frame = v2data.sales()
    frame.loc[frame["sale_date"] == v2data.DIWALI_2025, "quantity_sold"] *= 4

    return frame


def test_a_festival_day_spike_in_v2_names_the_festival():
    scores, _ = v2.detect(festival_frame(), calendar=v2data.TWO_YEARS)
    row = scores[scores["date"] == v2data.DIWALI_2025].iloc[0]
    value = json.loads(row["explanation"])

    check_shape(value)
    assert value["context"]["festival"] == "Diwali"
    assert value["context"]["lift_source"] == "festival"
    assert value["context"]["festival_lift"] > 1.5
    assert "Diwali window" in value["summary"]
    assert value["deviation"]["unit"] == "z"
    # The model's festival lift is named among the factors.
    assert "festival_lift" in {f["name"] for f in value["top_factors"]}


def test_a_spike_outside_every_festival_has_no_festival_in_its_context():
    scores, _ = v2.detect(series())
    value = json.loads(scores[scores["is_anomaly"]].iloc[0]["explanation"])

    assert value["context"]["festival"] is None
    assert "window" not in value["summary"]


def one_drop(direction="drop"):
    return pd.DataFrame(
        {
            "product": ["SKU-000001"],
            "warehouse": ["WH-BLR-01"],
            "date": [pd.Timestamp("2026-03-10")],
            "quantity": [0.0],
            "expected": [50.0],
            "scale": [16.0],
            "score": [-3.0],
            "is_anomaly": [True],
            "severity": ["high"],
            "direction": [direction],
            "explanation": [
                ex.dumps(
                    ex.sales_day(
                        direction="drop",
                        quantity=0,
                        expected=50,
                        scale=16,
                        z=-3.0,
                        weeks=8,
                        severity="high",
                    )
                )
            ],
        }
    )


def inventory(*rows):
    return pd.DataFrame(
        [
            {
                "snapshot_date": d,
                "product_code": "SKU-000001",
                "warehouse_code": "WH-BLR-01",
                "quantity_on_hand": q,
            }
            for d, q in rows
        ],
        dtype=str,
    )


def test_a_stockout_driven_drop_says_so_in_its_explanation():
    on_hand = load_on_hand(inventory(("2026-03-09", "30"), ("2026-03-10", "0")))
    out = attach_cause(one_drop(), on_hand)
    value = json.loads(out.iloc[0]["explanation"])

    assert out.iloc[0]["cause"] == STOCKOUT
    check_shape(value)
    assert value["context"]["cause"] == "stockout_driven"
    assert value["context"]["on_hand_min"] == 0
    assert "Stockout driven" in value["summary"]
    assert value["top_factors"] == [{"name": "stockout", "contribution": 1.0}]


def test_a_demand_driven_drop_keeps_its_factors_and_says_stock_was_there():
    on_hand = load_on_hand(inventory(("2026-03-09", "30"), ("2026-03-10", "20")))
    before = json.loads(one_drop().iloc[0]["explanation"])
    value = json.loads(attach_cause(one_drop(), on_hand).iloc[0]["explanation"])

    assert value["context"]["cause"] == "demand_driven"
    assert "Demand driven" in value["summary"]
    assert value["top_factors"] == before["top_factors"]


def test_an_unknown_cause_is_said_to_be_unknown():
    value = json.loads(
        attach_cause(one_drop(), load_on_hand(inventory(("2026-03-10", "9")))).iloc[0][
            "explanation"
        ]
    )

    assert value["context"]["cause"] == "unknown"
    assert "unknown" in value["summary"]


def test_a_spike_gets_no_cause_in_its_explanation():
    spike = one_drop("spike")
    spike["explanation"] = ex.dumps(
        ex.sales_day(
            direction="spike",
            quantity=200,
            expected=50,
            scale=16,
            z=9.0,
            weeks=8,
            severity="high",
        )
    )
    out = attach_cause(spike, load_on_hand(inventory(("2026-03-10", "0"))))

    assert "cause" not in json.loads(out.iloc[0]["explanation"])["context"]


def test_attach_cause_still_works_on_frames_without_an_explanation():
    plain = one_drop().drop(columns=["explanation"])

    assert attach_cause(plain, {}).iloc[0]["cause"] != ""


def test_a_tuned_threshold_is_named_in_the_explanation():
    scores, _ = v1.detect(series())
    scores = scores.assign(
        default_start=pd.NaT  # as apply_thresholds adds it
    ).drop(columns=["default_start"])
    classes = dict.fromkeys(scores["product"], "fast")
    tuned = apply_thresholds(
        scores, {"classes": {"fast": {"z_spike": 6.0, "drop_low": 0.01}}}, classes
    )
    kept = tuned[tuned["is_anomaly"]]

    assert len(kept) == 1 and kept.iloc[0]["direction"] == "spike"

    value = json.loads(kept.iloc[0]["explanation"])
    assert value["threshold_used"] == {"metric": "z_score", "value": 6.0}
    assert value["context"]["threshold_source"] == "tuned"
    # A day the tuned threshold removed has no explanation left.
    assert (tuned.loc[~tuned["is_anomaly"], "explanation"] == "").all()


def test_shipment_delay_flags_carry_an_explanation():
    rows = shipdata.make_rows(range(20), delay=shipdata.slow(14, length=2))
    flags, _ = shipdata.flags_of(rows)

    assert len(flags)

    for text, flag in zip(flags["explanation"], flags.itertuples(), strict=True):
        value = json.loads(text)
        check_shape(value)
        assert value["context"]["detector"] == "shipment_delay"
        assert value["context"]["scope"] == flag.scope
        assert value["observed"] == pytest.approx(flag.week_delay_days)
        assert value["expected"] == pytest.approx(flag.baseline_delay_days)
        assert value["deviation"] == {"value": pytest.approx(flag.score), "unit": "z"}

    assert "explanation" in shipment_delay.incident_anomalies(flags).columns


def test_a_shipment_summary_never_names_the_carrier_or_the_city():
    rows = shipdata.make_rows(
        range(20),
        delay=shipdata.slow(14, length=2),
        carrier="Zephyr Haulage Co",
        origin="Quxville",
    )
    flags, _ = shipdata.flags_of(rows)
    text = " ".join(flags["explanation"])

    assert len(flags)
    assert "Zephyr" not in text and "Quxville" not in text


def test_shrinkage_flags_carry_an_explanation_with_the_stock_walk():
    inventory_, sales, orders = stock(10, THREE_DAYS)
    result = shrink.check_windows(inventory_, sales, orders, 9)

    assert len(result.flags) == 3

    for text, flag in zip(
        result.flags["explanation"], result.flags.itertuples(), strict=True
    ):
        value = json.loads(text)
        check_shape(value)
        assert value["context"]["detector"] == "stock_shrinkage"
        assert value["expected"] == flag.expected and value["observed"] == flag.actual
        assert value["deviation"]["unit"] == "pct"
        assert value["deviation"]["value"] == pytest.approx(-100 * flag.gap_pct)
        assert value["context"]["start_on_hand"] == flag.start_on_hand
        assert f"{flag.gap} units" in value["summary"]

    assert "explanation" in shrink.incident_anomalies(result.flags).columns


@pytest.fixture(scope="module")
def systemic_found():
    sales, scores = sysdata.build(sysdata.PLANTS)

    return sysa.detect_systemic(sales, scores, sysdata.CATEGORIES)


def test_systemic_anomalies_carry_an_explanation(systemic_found):
    assert len(systemic_found)
    kinds = set()

    for text, row in zip(
        systemic_found["explanation"], systemic_found.itertuples(), strict=True
    ):
        value = json.loads(text)
        check_shape(value)
        assert value["context"]["detector"] == "systemic"
        assert value["context"]["classification"] == row.classification
        assert value["context"]["scope"] == row.scope
        assert value["context"]["skus_flagged"] <= value["context"]["skus_eligible"]
        kinds.add(value["threshold_used"]["metric"])

    # Both ways a systemic anomaly is found: SKUs moving together, and rows lost.
    assert kinds == {"share_of_skus", "rows_vs_expected"}


def test_a_systemic_summary_never_names_a_category(systemic_found):
    category_rows = systemic_found[systemic_found["scope"] == "category"]

    assert len(category_rows)
    assert not any("Electronics" in t for t in category_rows["explanation"])


def test_the_client_scale_path_gives_the_same_explanations_as_the_full_run():
    frame = series()
    full, _ = v1.detect(frame)
    values = np.array(frame["quantity_sold"], dtype=float)
    *_, direction, _severity, _starts, _reasons, why = scale_scoring._score(
        values, 0, "v1", None
    )

    assert (direction == full["direction"].to_numpy()).all()
    assert list(why) == full["explanation"].tolist()


def test_the_client_scale_path_gives_the_same_v2_explanations_as_the_full_run():
    frame = series(days=90)
    full, _ = v2.detect(frame)
    values = np.array(frame["quantity_sold"], dtype=float)
    start = scale_scoring.day_number(frame["sale_date"].iloc[0])
    *_, why = scale_scoring._score(values, start, "v2", v2.load_calendar())

    assert list(why) == full["explanation"].tolist()


# ---------------------------------------------------------------------
# stored with the day, kept on the incident
# ---------------------------------------------------------------------


@pytest.fixture
def engine(tmp_path):
    eng = sqlite_engine(tmp_path)

    yield eng

    eng.dispose()


def days_in(engine):
    with engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                sa.select(store.incident_days).order_by(store.incident_days.c.day)
            ).mappings()
        ]


def incidents_in(engine):
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(sa.select(store.incidents)).mappings()]


def batch_run(tmp_path, engine, sales, **kwargs):
    sales_out, incident_out = Collect(), Collect()
    ledger = PublishedLedger(tmp_path / "ledger.jsonl")
    summary = run(
        sales,
        sales_out,
        ledger,
        incident_engine=engine,
        incident_publisher=incident_out,
        **kwargs,
    )
    ledger.close()

    return summary, sales_out, incident_out


def test_the_sales_batch_stores_and_publishes_an_explanation_for_every_day(
    tmp_path, engine, validator
):
    summary, sales_out, incident_out = batch_run(tmp_path, engine, drop_sales())

    days = days_in(engine)

    assert len(days) == 5 and summary["incident_tracking"]["skipped_explanations"] == 0

    for day in days:
        check_shape(day["explanation"])
        assert day["explanation"]["context"]["direction"] == "drop"

    # The incident carries the explanation of its latest day, and so does its event.
    (incident,) = incidents_in(engine)
    assert incident["explanation"] == days[-1]["explanation"]

    (event,) = incident_out.events
    assert event["payload"]["explanation"] == days[-1]["explanation"]
    assert list(validator.iter_errors(event)) == []

    # The first-day event of the sales feed has the first day's explanation.
    (sales_event,) = sales_out.events
    assert sales_event["payload"]["explanation"] == days[0]["explanation"]
    assert (
        sales_event["payload"]["explanation"]["observed"]
        == sales_event["payload"]["actual_quantity"]
    )


def test_a_stockout_in_the_batch_reaches_the_stored_explanation(tmp_path, engine):
    sales = drop_sales()
    snapshots = pd.DataFrame(
        {
            "snapshot_date": sales["sale_date"],
            "product_code": "SKU-000001",
            "warehouse_code": "WH-BLR-01",
            "quantity_on_hand": [
                "0" if 60 <= i <= 64 else "80" for i in range(len(sales))
            ],
        }
    )
    batch_run(tmp_path, engine, sales, on_hand=load_on_hand(snapshots))

    assert {d["explanation"]["context"]["cause"] for d in days_in(engine)} == {
        "stockout_driven"
    }
    assert all(
        "Stockout driven" in d["explanation"]["summary"] for d in days_in(engine)
    )


def test_a_rerun_of_the_batch_changes_nothing(tmp_path, engine):
    batch_run(tmp_path, engine, drop_sales())
    before = (days_in(engine), incidents_in(engine))
    summary, sales_out, incident_out = batch_run(tmp_path, engine, drop_sales())

    assert (days_in(engine), incidents_in(engine)) == before
    assert incident_out.events == [] and sales_out.events == []
    assert summary["incident_tracking"]["events_created"] == 0


def test_the_shipment_batch_stores_an_explanation_for_every_day(engine, validator):
    out = Collect()
    summary = shipment_run(
        shipdata.make_rows(range(20), delay=shipdata.slow(14, length=2)),
        incident_engine=engine,
        incident_publisher=out,
    )
    days = days_in(engine)

    assert days and summary["incident_tracking"]["skipped_explanations"] == 0

    for day in days:
        check_shape(day["explanation"])
        assert day["explanation"]["context"]["detector"] == "shipment_delay"

    for event in out.events:
        assert list(validator.iter_errors(event)) == []
        assert "explanation" in event["payload"]


def test_the_shrinkage_pipeline_stores_an_explanation_for_every_day(engine, validator):
    inventory_, sales, orders = stock(10, THREE_DAYS)
    result = shrink.check_windows(inventory_, sales, orders, 9)
    out = Collect()
    summary = shrink.track_incidents(result, engine, publisher=out)

    assert summary["opened"] == 1 and summary["skipped_explanations"] == 0

    days = days_in(engine)

    assert [d["explanation"]["context"]["detector"] for d in days] == [
        "stock_shrinkage"
    ] * 3
    assert [d["explanation"]["context"]["gap_units"] for d in days] == [30, 30, 60]

    (event,) = out.events
    assert event["payload"]["explanation"]["context"]["gap_units"] == 60
    assert list(validator.iter_errors(event)) == []


def test_the_systemic_incidents_store_an_explanation_for_every_day(
    tmp_path, engine, validator
):
    sales, _ = sysdata.build(sysdata.PLANTS)
    summary, _, incident_out = batch_run(
        tmp_path, engine, sales, categories=sysdata.CATEGORIES
    )

    assert summary["systemic_tracking"]["skipped_explanations"] == 0

    with engine.connect() as conn:
        rows = conn.execute(
            sa.select(
                store.incident_days.c.explanation, store.incidents.c.type
            ).select_from(
                store.incident_days.join(
                    store.incidents,
                    store.incident_days.c.incident_id == store.incidents.c.incident_id,
                )
            )
        ).all()

    assert rows and all(explanation is not None for explanation, _ in rows)
    assert "systemic" in {kind for _, kind in rows}

    for event in incident_out.events:
        assert list(validator.iter_errors(event)) == []
        assert "explanation" in event["payload"]


# ---------------------------------------------------------------------
# nothing without a reason
# ---------------------------------------------------------------------


def one_day(**change):
    row = {
        "product": "SKU-000001",
        "warehouse": "WH-BLR-01",
        "direction": "drop",
        "date": pd.Timestamp("2026-03-10"),
        "severity": "high",
    }
    row.update(change)

    return pd.DataFrame([row])


def good_text():
    return ex.dumps(
        ex.sales_day(
            direction="drop",
            quantity=0,
            expected=50,
            scale=16,
            z=-3.0,
            weeks=8,
            severity="high",
        )
    )


def test_with_require_a_day_without_an_explanation_is_not_stored(engine):
    summary = inc.track(
        engine, one_day(), pd.Timestamp("2026-03-10"), now=NOW, require_explanation=True
    )

    assert summary["skipped_explanations"] == 1 and summary["opened"] == 0
    assert days_in(engine) == []


@pytest.mark.parametrize("bad", ["{broken", '{"summary": "x"}', "[]"])
def test_a_day_with_an_invalid_explanation_is_never_stored(engine, bad):
    summary = inc.track(
        engine, one_day(explanation=bad), pd.Timestamp("2026-03-10"), now=NOW
    )

    assert summary["skipped_explanations"] == 1 and summary["opened"] == 0
    assert incidents_in(engine) == []


def test_a_good_day_next_to_a_bad_one_is_stored(engine):
    frame = pd.concat(
        [
            one_day(explanation="{broken"),
            one_day(product="SKU-000002", explanation=good_text()),
        ],
        ignore_index=True,
    )
    summary = inc.track(
        engine, frame, pd.Timestamp("2026-03-10"), now=NOW, require_explanation=True
    )

    assert (summary["opened"], summary["skipped_explanations"]) == (1, 1)
    assert [i["sku_id"] for i in incidents_in(engine)] == ["SKU-000002"]


def test_callers_from_before_k10_still_work_without_require(engine):
    summary = inc.track(engine, one_day(), pd.Timestamp("2026-03-10"), now=NOW)

    assert summary["opened"] == 1 and summary["skipped_explanations"] == 0
    assert days_in(engine)[0]["explanation"] is None
    assert incidents_in(engine)[0]["explanation"] is None


def test_every_production_job_asks_for_the_explanation():
    for name in ("sales_anomaly_batch", "shipment_delay_batch", "stock_shrinkage"):
        text = (Path(__file__).resolve().parents[1] / "src" / f"{name}.py").read_text(
            encoding="utf-8"
        )

        assert "require_explanation=True" in text, name

    batch_text = (
        Path(__file__).resolve().parents[1] / "src" / "sales_anomaly_batch.py"
    ).read_text(encoding="utf-8")
    assert (
        batch_text.count("require_explanation=True") == 2
    )  # the SKU pass and the systemic pass


def test_the_explanation_of_an_incident_follows_its_latest_day(engine):
    def day(n, text):
        return one_day(date=pd.Timestamp(f"2026-03-{n:02d}"), explanation=text)

    first = good_text()
    second = ex.dumps(
        ex.sales_day(
            direction="drop",
            quantity=5,
            expected=50,
            scale=16,
            z=-2.8,
            weeks=8,
            severity="high",
        )
    )
    inc.track(engine, day(10, first), pd.Timestamp("2026-03-10"), now=NOW)
    inc.track(engine, day(11, second), pd.Timestamp("2026-03-11"), now=NOW)

    (incident,) = incidents_in(engine)

    assert incident["explanation"]["observed"] == 5.0
    assert [d["explanation"]["observed"] for d in days_in(engine)] == [0.0, 5.0]


# ---------------------------------------------------------------------
# events
# ---------------------------------------------------------------------


def test_the_sales_event_carries_the_explanation_only_when_there_is_one(
    contract_validator,
):
    base = {
        "sku_id": "SKU-000001",
        "warehouse_id": "WH-BLR-01",
        "date": "2026-03-10",
        "expected_quantity": 50,
        "actual_quantity": 0,
        "score": -3.0,
        "severity": "high",
    }
    plain = build_sales_anomaly_event(**base)
    with_it = build_sales_anomaly_event(**base, explanation=good_text())

    assert "explanation" not in plain["payload"]
    assert with_it["payload"]["explanation"] == json.loads(good_text())

    for event in (plain, with_it):
        assert list(contract_validator.iter_errors(event)) == []

    # A missing one (a NaN from a frame) leaves the field out.
    assert (
        "explanation"
        not in build_sales_anomaly_event(**base, explanation=float("nan"))["payload"]
    )

    with pytest.raises(ValueError):
        build_sales_anomaly_event(**base, explanation="{broken")


@pytest.fixture(scope="module")
def validator():
    """The anomaly.incident contract, with its envelope."""

    registry = Registry()

    for file in EVENTS.glob("*.json"):
        registry = registry.with_resource(
            file.name,
            Resource.from_contents(json.loads(file.read_text(encoding="utf-8"))),
        )

    schema = json.loads(
        (EVENTS / "anomaly.incident.v1.json").read_text(encoding="utf-8")
    )

    return Draft202012Validator(
        schema, registry=registry, format_checker=FormatChecker()
    )


@pytest.fixture(scope="module")
def contract_validator():
    from jsonschema import validators

    schema = json.loads(
        (EVENTS / "anomaly.sales.detected.v1.json").read_text(encoding="utf-8")
    )
    envelope = json.loads((EVENTS / "envelope.v1.json").read_text(encoding="utf-8"))
    registry = (
        Registry()
        .with_resource("envelope.v1.json", Resource.from_contents(envelope))
        .with_resource(envelope["$id"], Resource.from_contents(envelope))
    )

    return validators.validator_for(schema)(
        schema, registry=registry, format_checker=FormatChecker()
    )


def test_the_contract_refuses_a_bad_explanation(contract_validator, validator):
    sales = build_sales_anomaly_event(
        sku_id="SKU-000001",
        warehouse_id="WH-BLR-01",
        date="2026-03-10",
        expected_quantity=50,
        actual_quantity=0,
        score=-3.0,
        severity="high",
        explanation=good_text(),
    )
    incident = build_incident_event(
        incident_payload(
            incident_id="INC-6e03a95b7d18",
            sku_id="SKU-000001",
            warehouse_id="WH-BLR-01",
            incident_type="drop",
            state="open",
            severity="high",
            first_seen="2026-03-10",
            last_seen="2026-03-10",
            anomaly_count=1,
            explanation=json.loads(good_text()),
        )
    )

    for event, check in ((sales, contract_validator), (incident, validator)):
        assert list(check.iter_errors(event)) == []

        for broken in (
            {"summary": ""},
            {"deviation": {"value": 1, "unit": "sigma"}},
            {"top_factors": [{"name": "a", "contribution": 2}]},
            {"expected": "lots"},
            {"notes": "extra field"},
        ):
            copy = json.loads(json.dumps(event))
            copy["payload"]["explanation"].update(broken)

            assert list(check.iter_errors(copy)), broken

        copy = json.loads(json.dumps(event))
        del copy["payload"]["explanation"]["summary"]
        assert list(check.iter_errors(copy))


def test_the_incident_payload_has_the_explanation_only_when_given_and_checks_it():
    values = {
        "incident_id": "INC-6e03a95b7d18",
        "sku_id": "SKU-000001",
        "warehouse_id": "WH-BLR-01",
        "incident_type": "drop",
        "state": "open",
        "severity": "high",
        "first_seen": "2026-03-10",
        "last_seen": "2026-03-10",
        "anomaly_count": 1,
    }

    assert "explanation" not in incident_payload(**values)
    assert (
        incident_payload(**values, explanation=json.loads(good_text()))["explanation"][
            "observed"
        ]
        == 0.0
    )

    with pytest.raises(ValueError):
        incident_payload(**values, explanation={"summary": "x"})


def test_the_contract_examples_with_an_explanation_are_valid(
    contract_validator, validator
):
    schema = json.loads(
        (EVENTS / "anomaly.incident.v1.json").read_text(encoding="utf-8")
    )
    with_it = [e for e in schema["examples"] if "explanation" in e["payload"]]
    sales_example = json.loads(
        (EVENTS / "examples" / "anomaly.sales.detected.v1.json").read_text(
            encoding="utf-8"
        )
    )

    assert len(with_it) == 1 and "explanation" in sales_example["payload"]

    for event in schema["examples"]:
        assert list(validator.iter_errors(event)) == []

    assert list(contract_validator.iter_errors(sales_example)) == []
    # The examples are what the code would write.
    for event in (*with_it, sales_example):
        assert (
            ex.validate(event["payload"]["explanation"])
            == event["payload"]["explanation"]
        )

    # The sales example says it is a stockout, from sales_anomaly_cause.
    assert (
        sales_example["payload"]["explanation"]["context"]["cause"] == "stockout_driven"
    )
    assert with_it[0]["payload"]["explanation"]["context"]["festival"] == "Diwali"


# ---------------------------------------------------------------------
# privacy and determinism of the text
# ---------------------------------------------------------------------

SUMMARY_CHARS = set(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 .,;:()%+-/'"
)


def test_every_summary_is_one_plain_line_of_words_and_numbers(systemic_found):
    summaries = []
    scores, _ = v2.detect(festival_frame(), calendar=v2data.TWO_YEARS)
    summaries += [
        json.loads(t)["summary"]
        for t in scores.loc[scores["is_anomaly"], "explanation"]
    ]
    summaries += [json.loads(t)["summary"] for t in systemic_found["explanation"]]
    flags, _ = shipdata.flags_of(
        shipdata.make_rows(range(20), delay=shipdata.slow(14, length=2))
    )
    summaries += [json.loads(t)["summary"] for t in flags["explanation"]]
    inventory_, sales, orders = stock(10, THREE_DAYS)
    summaries += [
        json.loads(t)["summary"]
        for t in shrink.check_windows(inventory_, sales, orders, 9).flags["explanation"]
    ]

    assert len(summaries) > 10

    for text in summaries:
        assert set(text) <= SUMMARY_CHARS, text
        assert text.endswith(".") and len(text) <= ex.SUMMARY_MAX_LENGTH


def test_a_summary_has_no_ids_other_than_the_warehouse_of_a_systemic_day(
    systemic_found,
):
    for text in systemic_found["explanation"]:
        assert "SKU-" not in text

    inventory_, sales, orders = stock(10, THREE_DAYS)

    for text in shrink.check_windows(inventory_, sales, orders, 9).flags["explanation"]:
        assert "SKU-" not in text and "WH-" not in text


def test_nothing_in_an_explanation_is_not_a_number_or_infinite():
    scores, _ = v2.detect(festival_frame(), calendar=v2data.TWO_YEARS)

    for text in scores.loc[scores["is_anomaly"], "explanation"]:
        assert "NaN" not in text and "Infinity" not in text

        def walk(node):
            if isinstance(node, float):
                assert math.isfinite(node)
            elif isinstance(node, dict):
                for child in node.values():
                    walk(child)
            elif isinstance(node, list):
                for child in node:
                    walk(child)

        walk(json.loads(text))


# ---------------------------------------------------------------------
# the API: new field, old rows
# ---------------------------------------------------------------------


@pytest.fixture
def client(engine):
    app.dependency_overrides[query_routes.read_engine] = lambda: engine
    app.dependency_overrides[query_routes.write_engine] = lambda: engine
    app.dependency_overrides[query_auth.verify_service_caller] = lambda: {
        "authenticated": True,
        "service": "gateway-bff",
        "auth_type": "api_key",
    }

    yield TestClient(app)

    app.dependency_overrides.clear()


def test_the_anomalies_endpoint_returns_the_explanation(tmp_path, engine, client):
    batch_run(tmp_path, engine, drop_sales())
    body = client.get("/api/v1/anomalies").json()

    assert body["total"] == 5

    for item in body["items"]:
        check_shape(item["explanation"])


def test_the_incident_detail_returns_the_explanation_of_the_incident_and_each_day(
    tmp_path, engine, client
):
    batch_run(tmp_path, engine, drop_sales())
    (incident,) = client.get("/api/v1/incidents").json()["items"]
    detail = client.get(f"/api/v1/incidents/{incident['incident_id']}").json()

    check_shape(detail["explanation"])
    assert detail["explanation"] == detail["anomalies"][0]["explanation"]
    assert len(detail["anomalies"]) == 5

    for day in detail["anomalies"]:
        check_shape(day["explanation"])


def test_rows_stored_before_k10_still_come_back_with_a_null_explanation(engine, client):
    inc.track(engine, one_day(), pd.Timestamp("2026-03-10"), now=NOW)
    (incident,) = client.get("/api/v1/incidents").json()["items"]

    assert incident["explanation"] is None

    anomalies = client.get("/api/v1/anomalies").json()
    assert anomalies["total"] == 1 and anomalies["items"][0]["explanation"] is None

    detail = client.get(f"/api/v1/incidents/{incident['incident_id']}").json()
    assert (
        detail["explanation"] is None and detail["anomalies"][0]["explanation"] is None
    )


def test_an_old_and_a_new_row_can_be_read_together(tmp_path, engine, client):
    inc.track(
        engine, one_day(product="SKU-000009"), pd.Timestamp("2026-03-10"), now=NOW
    )
    batch_run(tmp_path, engine, drop_sales())
    items = client.get("/api/v1/anomalies").json()["items"]

    assert {i["explanation"] is None for i in items} == {True, False}


def test_a_stored_value_that_is_not_an_explanation_does_not_break_the_page(
    engine, client
):
    inc.track(engine, one_day(), pd.Timestamp("2026-03-10"), now=NOW)

    with engine.begin() as conn:
        conn.execute(
            sa.update(store.incident_days).values(explanation={"unknown": "shape"})
        )

    assert client.get("/api/v1/anomalies").json()["items"][0]["explanation"] is None
    assert incident_queries._why('{"unknown": 1}') is None


def test_the_api_example_matches_the_real_answer_shape(tmp_path, engine, client):
    import yaml

    spec = yaml.safe_load(
        (ROOT / "contracts" / "openapi" / "anomaly-detection.yaml").read_text(
            encoding="utf-8"
        )
    )
    detail = spec["paths"]["/api/v1/incidents/{incident_id}"]["get"]["responses"][
        "200"
    ]["content"]["application/json"]["example"]

    assert ex.validate(detail["explanation"]) == detail["explanation"]
    assert detail["anomalies"][0]["explanation"] == detail["explanation"]

    batch_run(tmp_path, engine, drop_sales())
    (incident,) = client.get("/api/v1/incidents").json()["items"]
    real = client.get(f"/api/v1/incidents/{incident['incident_id']}").json()

    shrinkage_only = {"gap", "gap_pct", "expected_on_hand", "actual_on_hand"}

    assert set(real) - set(detail) <= shrinkage_only
    assert set(detail) <= set(real)
    assert set(real["anomalies"][0]) - set(detail["anomalies"][0]) <= shrinkage_only


# ---------------------------------------------------------------------
# review fixes (R16-K10)
# ---------------------------------------------------------------------


def test_a_festival_drop_with_a_cause_never_overflows_the_summary():
    base = json.dumps(
        json.loads(
            ex.dumps(
                ex.sales_day(
                    direction="drop",
                    quantity=0,
                    expected=52,
                    scale=3.0,
                    z=-9.0,
                    weeks=8,
                    severity="high",
                    festival="Diwali",
                    festival_lift=1.8,
                    lift_source="pooled",
                    baseline=30,
                    yearly=1.1,
                )
            )
        )
    )

    for cause in ("stockout_driven", "demand_driven", "unknown"):
        value = json.loads(ex.with_cause(base, cause, 0, 0, 5))

        assert len(value["summary"]) <= ex.SUMMARY_MAX_LENGTH
        assert value["context"]["cause"] == cause


def test_a_long_festival_name_does_not_break_the_explanation():
    value = json.loads(
        ex.dumps(
            ex.sales_day(
                direction="spike",
                quantity=90,
                expected=50,
                scale=4.0,
                z=10.0,
                weeks=8,
                severity="high",
                festival="F" * 200,
                festival_lift=1.3,
                lift_source="festival",
                baseline=40,
                yearly=1.0,
            )
        )
    )

    assert len(value["context"]["festival"]) <= 64


def test_near_tied_factors_are_still_ranked():
    # b is a hair bigger than a, but both round to 0.5: the name decides.
    out = ex.ranked({"b": 1.00001, "a": 1.0})

    assert [f["name"] for f in out] == ["a", "b"]
    assert ex.validate({**good(), "top_factors": out})


def test_a_client_warehouse_text_never_reaches_the_systemic_summary():
    settings = sysa.SystemicSettings()
    value = json.loads(
        ex.dumps(
            ex.systemic_day(
                scope="warehouse",
                warehouse="Secret client depot " * 20,
                direction="drop",
                classification="business_event",
                severity="high",
                flagged=5,
                eligible=6,
                share=0.8,
                impact=1.0,
                rows=10,
                rows_expected=12,
                judged=True,
                settings=settings,
                missing=0.0,
            )
        )
    )

    assert "Secret" not in value["summary"]
    assert "a warehouse" in value["summary"]


def test_a_feed_problem_without_a_row_baseline_is_not_called_zero_of_zero():
    settings = sysa.SystemicSettings()
    value = json.loads(
        ex.dumps(
            ex.systemic_day(
                scope="warehouse",
                warehouse="WH-BLR-01",
                direction="drop",
                classification="data_issue",
                severity="high",
                flagged=0,
                eligible=0,
                share=0.0,
                impact=0.0,
                rows=0,
                rows_expected=None,
                judged=False,
                settings=settings,
                missing=1.0,
            )
        )
    )

    assert "0 of 0" not in value["summary"]
    assert "data problem" in value["summary"]


def test_a_sales_event_is_not_published_without_an_explanation(
    tmp_path, engine, monkeypatch
):
    monkeypatch.setattr(
        v1,
        "explanations",
        lambda *a, **k: np.full(len(a[0]), "", dtype=object),
    )
    summary, sales_out, _ = batch_run(tmp_path, engine, drop_sales())

    assert sales_out.events == []
    assert summary["skipped_explanations"] > 0
    assert days_in(engine) == []
