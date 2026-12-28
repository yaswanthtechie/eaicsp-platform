"""Tests for the held-out evaluation and its regression gate (R16-K11)."""

import types
from unittest.mock import MagicMock

import mlflow
import numpy as np
import pandas as pd
import pytest

from src import config
from src import held_out_eval as he
from src import held_out_patterns as hp
from src.shipment_delay import ShipmentSettings

# ---------------------------------------------------------------------
# the generators
# ---------------------------------------------------------------------


@pytest.mark.parametrize("pattern", hp.SALES_PATTERNS)
def test_the_sales_generator_is_reproducible_by_seed(pattern):
    one, events_one = hp.sales_dataset(pattern, 0)
    two, events_two = hp.sales_dataset(pattern, 0)

    pd.testing.assert_frame_equal(one, two)
    assert events_one == events_two
    assert hp.dataset_hash([one]) == hp.dataset_hash([two])


def test_another_dataset_number_or_seed_gives_other_data(monkeypatch):
    base, _ = hp.sales_dataset("level_shift", 0)
    other, _ = hp.sales_dataset("level_shift", 1)

    assert hp.dataset_hash([base]) != hp.dataset_hash([other])

    monkeypatch.setattr(config, "HELD_OUT_SEED", config.HELD_OUT_SEED + 1)
    reseeded, _ = hp.sales_dataset("level_shift", 0)

    assert hp.dataset_hash([base]) != hp.dataset_hash([reseeded])


@pytest.mark.parametrize("pattern", hp.SHIPMENT_PATTERNS)
def test_the_shipment_generator_is_reproducible_by_seed(pattern):
    one, events_one = hp.shipment_dataset(pattern, 1)
    two, events_two = hp.shipment_dataset(pattern, 1)

    pd.testing.assert_frame_equal(one, two)
    assert events_one == events_two


@pytest.mark.parametrize("pattern", hp.SHRINKAGE_PATTERNS)
def test_the_shrinkage_generator_is_reproducible_by_seed(pattern):
    one = hp.shrinkage_dataset(pattern, 0)
    two = hp.shrinkage_dataset(pattern, 0)

    for a, b in zip(one[:3], two[:3], strict=True):
        pd.testing.assert_frame_equal(a, b)

    assert one[3] == two[3]


def test_the_parameters_come_from_the_config(monkeypatch):
    before, _ = hp.sales_dataset("level_shift", 0)
    changed = {
        **config.HELD_OUT_SALES_PATTERNS,
        "level_shift": {
            **config.HELD_OUT_SALES_PATTERNS["level_shift"],
            "up": (3.0, 3.5),
            "down": (3.0, 3.5),
        },
    }
    monkeypatch.setattr(config, "HELD_OUT_SALES_PATTERNS", changed)
    after, _ = hp.sales_dataset("level_shift", 0)

    assert hp.dataset_hash([before]) != hp.dataset_hash([after])


def test_events_start_after_the_history_and_inside_the_scored_period():
    first = pd.Timestamp(config.HELD_OUT_FIRST_EVENT_DAY)

    for pattern in hp.SALES_PATTERNS:
        _, events = hp.sales_dataset(pattern, 0)

        assert events
        assert all(e["start"] >= first for e in events)
        assert all(e["start"] <= e["catch_end"] <= e["end"] for e in events)
        assert all(
            e["start"] >= pd.Timestamp(config.HELD_OUT_SCORED_FROM) for e in events
        )


def test_a_festival_off_calendar_spike_is_outside_every_calendar_window():
    from src.festival_calendar import load_calendar

    calendar = load_calendar()
    _, events = hp.sales_dataset("festival_off_calendar", 0, calendar)
    window, _ = calendar.annotate([e["start"] for e in events])

    assert (window < 0).all()


def test_a_planted_pattern_has_the_shape_it_is_named_for():
    sales, events = hp.sales_dataset("intermittent_zeros", 0)
    zero_day = events[0]
    row = sales[
        (sales["sku_id"] == zero_day["key"][0])
        & (sales["sale_date"] == zero_day["start"])
    ]

    assert float(row["quantity_sold"].iloc[0]) == 0.0

    # a level shift stays: the last event runs to the end of the series
    _, shifts = hp.sales_dataset("level_shift", 0)

    assert all(e["end"] == pd.Timestamp(config.HELD_OUT_SALES_END) for e in shifts)
    assert all((e["catch_end"] - e["start"]).days == 13 for e in shifts)


def test_shipment_events_carry_extra_delay_only_in_their_weeks():
    rows, events = hp.shipment_dataset("level_shift", 0)
    slowed = rows[rows["slowed"] == "1"]

    assert len(slowed) and len(slowed) < len(rows)
    assert {e["key"][0] for e in events} <= {"carrier", "lane"}


def test_shrinkage_losses_are_real_gaps_in_the_stock_flow():
    inventory, _sales, orders, events = hp.shrinkage_dataset("known_one_off", 0)

    assert len(events) == config.HELD_OUT_SHRINK_SERIES * 3
    assert set(inventory.columns) >= {"snapshot_date", "quantity_on_hand"}
    assert set(orders["po_status"]) == {"received"}


# ---------------------------------------------------------------------
# matching and metrics
# ---------------------------------------------------------------------


def day(n):
    return pd.Timestamp("2026-01-01") + pd.Timedelta(days=n)


def event(key, start, end, catch=None):
    return {
        "key": key,
        "start": day(start),
        "end": day(end),
        "catch_end": day(end if catch is None else catch),
        "pattern": "p",
    }


def test_a_flag_catches_an_event_and_gives_its_delay():
    events = [event("a", 10, 14), event("b", 30, 30)]
    flags = [("a", day(12)), ("a", day(13))]
    caught, delays, explained = he.match(events, flags, allow_after=0)

    assert caught == [True, False]
    assert delays == [2, None]
    assert explained == [True, True]


def test_a_flag_after_the_grace_days_is_a_false_alarm():
    events = [event("a", 10, 10)]
    flags = [("a", day(11)), ("a", day(12)), ("a", day(13)), ("b", day(10))]
    _, _, explained = he.match(events, flags, allow_after=2)

    assert explained == [True, True, False, False]


def test_a_flag_after_the_catch_day_does_not_catch_but_still_belongs():
    # a permanent level shift: only the first days count for catching it
    events = [event("a", 10, 100, catch=12)]
    caught, _, explained = he.match(events, [("a", day(20))], allow_after=0)

    assert caught == [False]
    assert explained == [True]


def test_a_flag_before_the_event_is_not_credited_to_it():
    caught, _, explained = he.match([event("a", 10, 12)], [("a", day(9))], 2)

    assert caught == [False]
    assert explained == [False]


def test_rows_report_precision_recall_delay_and_false_alarms_per_1000():
    row = he._row(
        "d",
        "p",
        [True, True, False, True],
        [0, 4, None, 2],
        [True, False, True],
        2000,
        "h",
    )

    assert row["events"] == 4 and row["found"] == 3
    assert row["recall"] == 0.75
    assert row["precision"] == pytest.approx(2 / 3)
    assert row["delay_days"] == 2.0
    assert row["false_alarms"] == 1
    assert row["false_alarms_per_1000"] == 0.5


def test_a_pattern_with_no_flags_has_no_precision_and_no_delay():
    row = he._row("d", "p", [False], [None], [], 1000, "h")

    assert row["recall"] == 0.0
    assert np.isnan(row["precision"]) and np.isnan(row["delay_days"])
    assert row["false_alarms_per_1000"] == 0.0


# ---------------------------------------------------------------------
# the time split
# ---------------------------------------------------------------------


@pytest.fixture(scope="module")
def split():
    return he.time_split_checks()


def test_no_detector_uses_data_after_its_scoring_day(split):
    assert set(split) == set(he.DETECTORS)
    assert all(rows > 0 for rows in split.values())


def small_sales():
    sales, _ = hp.sales_dataset("multi_day_ramp", 0)

    return sales[sales["sku_id"].isin(sorted(sales["sku_id"].unique())[:3])]


def sales_scorer(version="v1", leak=False):
    def score(frame):
        scored = he.score_sales(version, frame)

        if leak:
            # a detector that looks at the whole series, future days included
            frame = frame.assign(sku=frame["sku_id"], when=frame["sale_date"])
            high = frame["quantity_sold"].mean() * 1.5
            seen = set(
                zip(
                    frame[frame["quantity_sold"] > high]["sku_id"],
                    frame[frame["quantity_sold"] > high]["warehouse"],
                    frame[frame["quantity_sold"] > high]["sale_date"],
                    strict=True,
                )
            )
            scored["flag"] = [
                (*k, d) in seen
                for k, d in zip(scored["key"], scored["day"], strict=True)
            ]
            scored["score"] = scored["score"] + frame["quantity_sold"].mean() / 1000.0

        return scored

    return score


def truncate_sales(frame, cut):
    return frame[frame["sale_date"] <= cut]


def test_the_split_check_passes_for_a_detector_that_only_looks_back():
    rows = he.check_time_split(
        sales_scorer(), truncate_sales, small_sales(), ["2025-09-30", "2026-06-30"]
    )

    assert rows > 0


def test_the_split_check_catches_a_leaked_future_day():
    with pytest.raises(he.LeakError, match="changed when later data was removed"):
        he.check_time_split(
            sales_scorer(leak=True),
            truncate_sales,
            small_sales(),
            ["2025-09-30", "2026-06-30"],
        )


def test_the_split_check_catches_a_detector_that_scores_the_cut_day_with_the_next():
    # shifting every score one day back means each day sees the day after it
    inner = sales_scorer()

    def peeking(frame):
        scored = inner(frame)
        scored = scored.sort_values(["key", "day"])
        scored["score"] = scored.groupby("key")["score"].shift(-1)

        return scored

    with pytest.raises(he.LeakError):
        he.check_time_split(peeking, truncate_sales, small_sales(), ["2026-03-31"])


# ---------------------------------------------------------------------
# the evaluation
# ---------------------------------------------------------------------


@pytest.fixture(scope="module")
def results():
    return he.evaluate_all()


@pytest.fixture(scope="module")
def known():
    return he.known_results()


def test_every_detector_is_scored_on_every_pattern(results):
    for detector in he.DETECTORS:
        part = results[results["detector"] == detector]

        assert list(part["pattern"]) == list(he.PATTERNS[detector])
        assert (part["events"] > 0).all()
        assert part["recall"].between(0, 1).all()
        assert (part["false_alarms_per_1000"] >= 0).all()


def test_the_evaluation_gives_the_same_numbers_every_time(results):
    again = he.evaluate_detector("stock_shrinkage")
    first = results[results["detector"] == "stock_shrinkage"].reset_index(drop=True)

    pd.testing.assert_frame_equal(first, again)


def test_the_dataset_hash_is_in_every_row(results):
    assert results["dataset_hash"].str.len().eq(16).all()
    # v1 and v2 score the very same sales data; every other dataset differs
    sales = results[results["detector"].isin(["sales_v1", "sales_v2"])]
    v1 = sales[sales["detector"] == "sales_v1"]["dataset_hash"].tolist()
    v2 = sales[sales["detector"] == "sales_v2"]["dataset_hash"].tolist()

    assert v1 == v2
    assert results["dataset_hash"].nunique() == len(results) - len(v1)


def test_the_known_shapes_have_one_row_per_detector(known):
    assert list(known["detector"]) == list(he.DETECTORS)
    assert (known["pattern"] == he.KNOWN).all()


def test_the_table_is_markdown(results):
    text = he.markdown_table(results)

    assert text.startswith("| Detector |")
    assert text.count("\n") == len(results) + 1


# ---------------------------------------------------------------------
# the regression gate
# ---------------------------------------------------------------------


@pytest.mark.eval_gate
def test_the_gate_passes_on_the_current_detectors(results, known):
    assert he.gate_failures(results, known) == []


@pytest.mark.eval_gate
def test_the_gate_fails_on_a_deliberately_broken_sales_threshold(results, known):
    broken = he.evaluate_detector("sales_v1", overrides={"z_spike": float("inf")})
    rows = pd.concat([results[results["detector"] != "sales_v1"], broken])
    failures = he.gate_failures(rows, known)

    assert any(
        "sales_v1 / festival_off_calendar" in f and "below the floor" in f
        for f in failures
    )
    assert not any(f.startswith("shipment_delay") for f in failures)


@pytest.mark.eval_gate
def test_the_gate_fails_on_a_deliberately_broken_shipment_threshold(results, known):
    settings = ShipmentSettings(z_low=90.0, z_medium=95.0, z_high=99.0)
    broken = he.evaluate_detector(
        "shipment_delay", ["level_shift"], overrides={"settings": settings}
    )
    rows = pd.concat([results[results["pattern"] != "level_shift"], broken])
    failures = he.gate_failures(rows, known)

    assert any(
        "shipment_delay / level_shift" in f and "below the floor" in f for f in failures
    )


@pytest.mark.eval_gate
def test_the_gate_fails_on_a_deliberately_broken_shrinkage_threshold(
    monkeypatch, results, known
):
    monkeypatch.setattr(config, "SHRINK_MIN_UNITS", 100_000)
    broken = he.evaluate_detector("stock_shrinkage", ["multi_day_ramp"])
    rows = pd.concat([results[results["pattern"] != "multi_day_ramp"], broken])
    failures = he.gate_failures(rows, known)

    assert any("stock_shrinkage / multi_day_ramp" in f for f in failures)


@pytest.mark.eval_gate
def test_the_gate_fails_when_false_alarms_rise_above_the_ceiling(results, known):
    noisy = results.copy()
    noisy.loc[noisy["detector"] == "shipment_delay", "false_alarms"] = 10_000
    noisy.loc[noisy["detector"] == "shipment_delay", "false_alarms_per_1000"] = 500.0
    failures = he.gate_failures(noisy, known)

    assert any(
        f.startswith("shipment_delay / held_out") and "above the ceiling" in f
        for f in failures
    )


@pytest.mark.eval_gate
def test_the_gate_fails_when_known_recall_drops(results, known):
    worse = known.copy()
    worse.loc[worse["detector"] == "sales_v2", "recall"] = 0.05
    failures = he.gate_failures(results, worse)

    assert any(f.startswith("sales_v2 / known") for f in failures)


def test_a_pattern_without_a_floor_fails_the_gate(results, known):
    floors = {d: dict(p) for d, p in config.EVAL_GATE_MIN_RECALL.items()}
    del floors["stock_shrinkage"]["level_shift"]
    failures = he.gate_failures(results, known, min_recall=floors)

    assert failures == ["stock_shrinkage / level_shift: no recall floor in config."]


def test_every_floor_is_between_0_and_1_and_matches_a_pattern():
    for detector, floors in config.EVAL_GATE_MIN_RECALL.items():
        assert set(floors) == {he.KNOWN, *he.PATTERNS[detector]}
        assert all(0 <= v <= 1 for v in floors.values())

    assert set(config.EVAL_GATE_MAX_FALSE_ALARMS) == set(he.DETECTORS)


# ---------------------------------------------------------------------
# MLflow
# ---------------------------------------------------------------------


@pytest.fixture
def mlflow_calls(monkeypatch):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://mlflow.test:5000")
    run = MagicMock()
    run.info.run_id = "run-1"
    start_run = MagicMock()
    start_run.return_value.__enter__.return_value = run
    calls = types.SimpleNamespace(start_run=start_run)

    for name in (
        "set_tracking_uri",
        "set_experiment",
        "log_params",
        "log_metrics",
        "log_text",
        "set_tags",
        "set_tag",
    ):
        mock = MagicMock()
        monkeypatch.setattr(mlflow, name, mock)
        setattr(calls, name, mock)

    monkeypatch.setattr(mlflow, "start_run", start_run)

    return calls


def test_each_detector_is_logged_with_params_metrics_per_pattern_and_the_hash(
    mlflow_calls, results, known, split
):
    logged = he.log_to_mlflow(results, known, split)

    assert logged == len(he.DETECTORS)
    mlflow_calls.set_experiment.assert_called_with(config.HELD_OUT_MLFLOW_EXPERIMENT)
    assert config.HELD_OUT_MLFLOW_EXPERIMENT == "anomaly-detection-r16-held-out-eval"

    runs = [c.kwargs["run_name"] for c in mlflow_calls.start_run.call_args_list]
    assert runs == [f"held-out-eval-{d}" for d in he.DETECTORS]

    params = [c.args[0] for c in mlflow_calls.log_params.call_args_list]
    metrics = [c.args[0] for c in mlflow_calls.log_metrics.call_args_list]
    sales_v1 = dict(zip(runs, zip(params, metrics, strict=True), strict=True))[
        "held-out-eval-sales_v1"
    ]

    assert len(sales_v1[0]["dataset_hash"]) == 16
    assert sales_v1[0]["held_out_seed"] == config.HELD_OUT_SEED
    assert "recall_gradual_drift" in sales_v1[1]
    assert "false_alarms_per_1000_festival_off_calendar" in sales_v1[1]
    assert "known_recall" in sales_v1[1]
    assert "held_out_recall" in sales_v1[1]
    # no sales thresholds are mixed into the params of another kind of run
    assert "z_spike" not in sales_v1[0]


def test_without_a_tracking_uri_nothing_is_logged(monkeypatch, results, known, split):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)

    assert he.log_to_mlflow(results, known, split) == 0
