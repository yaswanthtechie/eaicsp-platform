"""Tests for per-class threshold tuning (R16-K7). Synthetic data only."""

from datetime import timedelta

import numpy as np
import pandas as pd
import pytest

from src import (
    config,
    sales_anomaly_batch,
    threshold_registry,
    threshold_tuning_job,
)
from src.sales_anomaly import detect
from src.threshold_tuning import apply_thresholds, candidates, tune

START = pd.Timestamp("2026-01-05")
DAYS = 120
SPIKE_DAY = 100


def sales_file(quantities, start_sku=1):
    """One series per value: 100 units a day, with that quantity on SPIKE_DAY."""

    rows = []

    for n, quantity in enumerate(quantities):
        for day in range(DAYS):
            rows.append(
                {
                    "sale_date": (START + timedelta(days=day)).date().isoformat(),
                    "sku_id": f"SKU-{start_sku + n:06d}",
                    "warehouse_id": "WH-BLR-01",
                    "quantity_sold": str(quantity if day == SPIKE_DAY else 100),
                }
            )

    return pd.DataFrame(rows)


def quantity_for(z):
    """The quantity that scores z against a flat 100 a day."""

    return round(100 + z * np.sqrt(100 + 100**2 / config.DISPERSION_K))


def label_rows(sales, names):
    scores, _ = detect(sales)
    flagged = scores[scores["is_anomaly"].astype(bool)]
    rows = {r.product: r for r in flagged.itertuples()}

    return scores, [
        {
            "anomaly_id": product,
            "day": rows[product].date.date(),
            "incident_type": rows[product].direction,
            "sku_id": product,
            "warehouse_id": "WH-BLR-01",
            "label": name,
        }
        for product, name in names.items()
    ]


def spikes(false=15, true=15):
    """False alarms just above the default threshold, true issues well above."""

    values = [quantity_for(5.2)] * false + [quantity_for(6.3)] * true
    sales = sales_file(values)
    names = {
        f"SKU-{n + 1:06d}": "false_alarm" if n < false else "true_issue"
        for n in range(false + true)
    }
    scores, labels = label_rows(sales, names)

    return sales, scores, labels, {name: "Cleaning" for name in names}


def run_tune(labels, scores, classes, **kwargs):
    return tune(
        labels,
        scores,
        classes,
        detector_version="v1",
        class_column="category",
        **kwargs,
    )


def test_the_candidates_only_get_stricter_and_stay_inside_the_severities():
    spike, drop = candidates("spike"), candidates("drop")

    assert spike[0] == config.Z_SPIKE and drop[0] == config.DROP_LOW
    assert spike == sorted(spike) and drop == sorted(drop, reverse=True)
    assert max(spike) < config.SPIKE_MEDIUM
    assert min(drop) > config.DROP_MEDIUM


def test_tuning_on_labels_improves_precision_and_keeps_the_true_issues():
    _, scores, labels, classes = spikes()

    result = run_tune(labels, scores, classes)
    row = result["report"][0]

    assert row["status"] == "tuned"
    assert row["precision_before"] == 0.5
    assert row["precision_after"] == 1.0
    assert row["recall_after"] == 1.0
    tuned = result["classes"]["Cleaning"]["z_spike"]
    assert config.Z_SPIKE < tuned <= 6.3

    after = apply_thresholds(scores, result, classes)
    assert int(after["is_anomaly"].sum()) == 15


def test_the_recall_floor_holds():
    # Half of the true issues score like the false alarms: removing the false
    # alarms would lose them.
    values = [quantity_for(5.2)] * 20 + [quantity_for(6.3)] * 10
    sales = sales_file(values)
    names = {f"SKU-{n + 1:06d}": "true_issue" for n in range(30)}

    for n in range(10):
        names[f"SKU-{n + 1:06d}"] = "false_alarm"

    scores, labels = label_rows(sales, names)
    classes = dict.fromkeys(names, "Cleaning")

    kept = run_tune(labels, scores, classes, recall_floor=0.9)
    assert kept["classes"] == {}
    assert kept["report"][0]["status"] == "no_improvement"

    loose = run_tune(labels, scores, classes, recall_floor=0.5)
    assert loose["report"][0]["status"] == "tuned"
    assert loose["report"][0]["recall_after"] == 0.5


def test_a_class_with_too_few_labels_keeps_the_default():
    _, scores, labels, classes = spikes(false=5, true=5)

    result = run_tune(labels, scores, classes)

    assert result["classes"] == {}
    assert result["report"][0]["status"] == "too_few_labels"
    assert result["report"][0]["chosen"] == config.Z_SPIKE


def test_classes_are_tuned_on_their_own_labels():
    _, scores, labels, classes = spikes()
    other = {sku: name for sku, name in classes.items()}

    for sku in ("SKU-000001", "SKU-000016"):
        other[sku] = "Stationery"

    result = run_tune(labels, scores, other)

    assert set(result["classes"]) == {"Cleaning"}
    status = {r["product_class"]: r["status"] for r in result["report"]}
    assert status["Stationery"] == "too_few_labels"
    after = apply_thresholds(scores, result, other)
    # The Stationery false alarm is still flagged, at the default.
    flagged = set(after.loc[after["is_anomaly"].astype(bool), "product"])
    assert "SKU-000001" in flagged and "SKU-000002" not in flagged


def test_skus_without_a_class_are_never_tuned():
    _, scores, labels, _ = spikes()

    result = run_tune(labels, scores, {})

    assert result["classes"] == {}
    assert result["report"][0]["status"] == "unknown_class"


def test_drop_thresholds_are_tuned_too():
    values = [18] * 15 + [2] * 15
    sales = sales_file(values)
    names = {
        f"SKU-{n + 1:06d}": "expected" if n < 15 else "true_issue" for n in range(30)
    }
    scores, labels = label_rows(sales, names)
    classes = dict.fromkeys(names, "Cleaning")

    result = run_tune(labels, scores, classes)

    assert 0.10 < result["classes"]["Cleaning"]["drop_low"] < 0.18
    after = apply_thresholds(scores, result, classes)
    assert int(after["is_anomaly"].sum()) == 15


def test_labels_that_match_no_flagged_day_are_counted():
    _, scores, labels, classes = spikes()
    labels[0]["day"] = labels[0]["day"] - timedelta(days=3)
    labels[1]["incident_type"] = "drop"
    labels.append({**labels[2], "incident_type": "shipment_delay"})

    result = run_tune(labels, scores, classes)

    assert result["labels_unmatched"] == 2


def test_applying_never_loosens_a_threshold():
    _, scores, _, classes = spikes()
    loose = {"classes": {"Cleaning": {"z_spike": 1.0, "drop_low": 0.9}}}

    after = apply_thresholds(scores, loose, classes)

    pd.testing.assert_series_equal(after["is_anomaly"], scores["is_anomaly"])
    pd.testing.assert_series_equal(
        after["run_start"], scores["run_start"], check_dtype=False
    )


def test_missing_values_in_the_scores_do_not_fail():
    _, scores, labels, classes = spikes()
    scores.loc[scores.index[:5], ["score", "expected", "quantity"]] = np.nan

    result = run_tune(labels, scores, classes)

    apply_thresholds(scores, result, classes)


class Collect:
    def __init__(self):
        self.events = []

    def publish(self, event):
        self.events.append(event)


def two_day_spike():
    """One incident: a borderline day, then a strong one."""

    sales = sales_file([quantity_for(5.2)])
    day = (START + timedelta(days=SPIKE_DAY + 1)).date().isoformat()
    sales.loc[sales["sale_date"] == day, "quantity_sold"] = str(quantity_for(8))
    thresholds = {"classes": {"Cleaning": {"z_spike": 5.5}}}

    return sales, (thresholds, {"SKU-000001": "Cleaning"})


def publish(sales, ledger_path, tuned=None):
    ledger = sales_anomaly_batch.PublishedLedger(ledger_path)
    publisher = Collect()

    try:
        summary = sales_anomaly_batch.run(
            sales, publisher, ledger, systemic=False, tuned=tuned
        )
    finally:
        ledger.close()

    return summary, publisher.events


def test_the_batch_uses_tuned_thresholds(tmp_path):
    sales, tuned = two_day_spike()

    summary, events = publish(sales, tmp_path / "l.jsonl", tuned)

    assert summary["tuned_out"] == 1
    assert [e["payload"]["date"] for e in events] == [
        (START + timedelta(days=SPIKE_DAY + 1)).date().isoformat()
    ]


@pytest.mark.parametrize("first_tuned", [False, True])
def test_switching_thresholds_does_not_announce_an_incident_twice(
    tmp_path, first_tuned
):
    sales, tuned = two_day_spike()
    ledger = tmp_path / "l.jsonl"
    order = [tuned, None] if first_tuned else [None, tuned]

    _, first = publish(sales, ledger, order[0])
    summary_second, second = publish(sales, ledger, order[1])

    assert len(first) == 1
    assert second == []
    assert summary_second["already_published"] == 1
    assert summary_second["outside_window"] == 0


def test_a_threshold_set_is_only_used_when_enabled(monkeypatch, tmp_path):
    called = []
    monkeypatch.setattr(
        threshold_registry, "load_for_run", lambda: called.append(1) or (None, None)
    )
    monkeypatch.delenv(config.TUNED_THRESHOLDS_ENABLED_ENV, raising=False)

    assert sales_anomaly_batch.load_tuned() == (None, None)
    assert called == []


@pytest.mark.parametrize(
    ("made_for", "with_file", "used"),
    [("v1", True, True), ("v2", True, False), ("v1", False, False)],
)
def test_loading_the_active_set_for_a_run(
    monkeypatch, tmp_path, made_for, with_file, used
):
    products = tmp_path / "p.csv"
    products.write_text("sku_id,category\nSKU-000001,Cleaning\n", encoding="utf-8")
    stored = {"detector_version": made_for, "class_column": "category", "classes": {}}
    monkeypatch.setattr(threshold_registry, "load_for_run", lambda: (3, stored))
    monkeypatch.setattr(config, "DETECTOR_VERSION", "v1")
    monkeypatch.setenv(config.TUNED_THRESHOLDS_ENABLED_ENV, "true")
    monkeypatch.delenv(config.PRODUCT_CLASS_FILE_ENV, raising=False)

    version, tuned = sales_anomaly_batch.load_tuned(
        str(products) if with_file else None
    )

    assert (version == 3 and tuned is not None) is used


@pytest.fixture
def mlflow_store(monkeypatch, tmp_path):
    import mlflow

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    monkeypatch.setenv("MLFLOW_DISABLE_TELEMETRY", "true")
    before = mlflow.get_tracking_uri()

    yield tmp_path

    mlflow.set_tracking_uri(before)


def threshold_set(z):
    return {
        "detector_version": "v1",
        "class_column": "category",
        "min_labels": 20,
        "recall_floor": 0.9,
        "labels_unmatched": 0,
        "classes": {"Cleaning": {"z_spike": z}},
        "report": [],
    }


def z_in_use():
    version, stored = threshold_registry.active()

    return (
        version,
        None if stored is None else stored["classes"]["Cleaning"]["z_spike"],
    )


def test_versions_are_saved_activated_and_restored(mlflow_store):
    first = threshold_registry.save(threshold_set(5.4))
    # Saving alone changes nothing.
    assert z_in_use() == (None, None)

    threshold_registry.activate(first)
    second = threshold_registry.save(threshold_set(6.0))
    threshold_registry.activate(second)
    threshold_registry.activate(second)
    assert z_in_use() == (second, 6.0)
    assert threshold_registry.versions() == [(second, True), (first, False)]

    assert threshold_registry.restore() == first
    assert z_in_use() == (first, 5.4)
    assert threshold_registry.restore() is None
    assert z_in_use() == (None, None)

    with pytest.raises(RuntimeError):
        threshold_registry.restore()


def test_restore_reaches_the_defaults_after_switching_back_and_forth(mlflow_store):
    one = threshold_registry.save(threshold_set(5.4))
    two = threshold_registry.save(threshold_set(6.0))

    for version in (one, two, one):
        threshold_registry.activate(version)

    assert z_in_use()[0] == one
    assert threshold_registry.restore() == two
    assert threshold_registry.restore() == one
    assert threshold_registry.restore() is None
    assert z_in_use() == (None, None)

    # Starting again after the defaults are back works the same way.
    threshold_registry.activate(two)
    assert threshold_registry.restore() is None


def test_an_alias_moved_by_hand_does_not_break_restore(mlflow_store):
    from mlflow.tracking import MlflowClient

    one = threshold_registry.save(threshold_set(5.4))
    two = threshold_registry.save(threshold_set(6.0))
    threshold_registry.activate(one)
    MlflowClient().set_registered_model_alias(
        config.TUNING_MODEL_NAME, config.TUNING_ACTIVE_ALIAS, str(two)
    )

    assert threshold_registry.restore() is None


def test_an_mlflow_outage_uses_the_last_known_set(mlflow_store, monkeypatch):
    cache = mlflow_store / "cache.json"
    version = threshold_registry.save(threshold_set(5.4))
    threshold_registry.activate(version)
    assert threshold_registry.load_for_run(cache)[0] == version

    def down():
        raise ConnectionError("MLflow is down")

    monkeypatch.setattr(threshold_registry, "active", down)

    assert threshold_registry.load_for_run(cache)[0] == version
    assert threshold_registry.load_for_run(mlflow_store / "none.json") == (None, None)


def test_the_tuning_command_end_to_end(mlflow_store, monkeypatch, capsys):
    sales, _, labels, classes = spikes()
    sales.to_csv(mlflow_store / "sales.csv", index=False)
    pd.DataFrame({"sku_id": list(classes), "category": list(classes.values())}).to_csv(
        mlflow_store / "products.csv", index=False
    )

    class Engine:
        def dispose(self):
            pass

    monkeypatch.setattr(
        threshold_tuning_job.sales_incident_store, "make_engine", Engine
    )
    monkeypatch.setattr(
        threshold_tuning_job.feedback_store, "current_labels", lambda engine: labels
    )
    monkeypatch.setattr(config, "DETECTOR_VERSION", "v1")

    threshold_tuning_job.main(
        [
            "tune",
            "--input",
            str(mlflow_store / "sales.csv"),
            "--product-classes",
            str(mlflow_store / "products.csv"),
            "--activate",
        ]
    )
    threshold_tuning_job.main(["list"])
    threshold_tuning_job.main(["restore"])

    out = capsys.readouterr().out
    assert "precision 0.50 -> 1.00" in out
    assert "version 1 is active" in out
    assert "1  (active)" in out
    assert "the defaults are in use" in out


def test_the_evaluation_improves_precision_on_days_it_never_saw():
    from src import threshold_tuning_eval

    out = threshold_tuning_eval.run(seed=7, skus=120)

    before, after = out["holdout_precision"]
    kept, total = out["holdout_true_issues_kept"]

    assert after > before
    assert kept >= 0.9 * total
