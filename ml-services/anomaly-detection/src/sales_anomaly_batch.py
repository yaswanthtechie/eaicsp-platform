"""
Batch job: run sales anomaly detection over the staging sales files and
publish one anomaly.sales.detected event per new anomaly incident.

Only run_start days are published (the first day of an incident), so a
product that stops selling gives one event, not one a day for five weeks.

Re-running is safe. Every anomaly is recorded in a ledger file
(sku_id|warehouse_id|date); a run skips anything already in it.

The ledger line "pending" (with the event_id) is written BEFORE the event is
published and the confirmed line AFTER delivery. If the job dies in between,
the next run publishes the same anomaly again with the SAME event_id, so
consumers de-duplicate on event_id like on every other topic (at-least-once
delivery, never a second alert).

Every run is also logged to MLflow (parameters, thresholds, data range, anomaly
count by severity, precision and recall of the registered setup) when
MLFLOW_TRACKING_URI is set, and with --reference (the setup window: the clean
data the thresholds were calibrated on) an Evidently drift report compares it
with the latest 28 days of the input. Drift above the configured threshold is
logged as a warning; it never stops the job, and neither does MLflow being
down.

The first run needs a choice: --last-days N publishes only the last N days
and records older incidents as skipped (they are never published later), or
--publish-all sends the whole history on purpose.

Run (from anywhere; the ledger path does not depend on the working directory):
    python -m src.sales_anomaly_batch --input <staging sales file or folder> --last-days 7
    python -m src.sales_anomaly_batch --input <sales.csv> --last-days 7 --reference <clean setup sales.csv>
    python -m src.sales_anomaly_batch --input <sales.csv> --dry-run
    python -m src.sales_anomaly_batch --input <sales.csv> --no-kafka --events-log output/sales_events.jsonl --last-days 7

Incidents (R16-K3): with --incidents the anomaly days are also grouped into
incidents (open, updated, resolved) kept in Postgres, and one anomaly.incident
event is published for each state change (see src/sales_incidents.py). The
database comes from ANOMALY_DATABASE_URL; run `alembic upgrade head` first.
anomaly.sales.detected is published exactly as before. Re-running publishes
nothing new. Like the ledger, an empty incident table needs --last-days N or
--publish-all on the first run.
    python -m src.sales_anomaly_batch --input <sales.csv> --last-days 7 --incidents

Systemic vs local (R16-K6): after the SKU-level detection a second pass looks at
every warehouse (and, with --categories, every category) day by day. When
enough SKUs of one group move the same way on the same day, one systemic
anomaly is raised for the group (data_issue or business_event, rule in
src/systemic_anomaly.py and the README). With --incidents it becomes an
anomaly.incident of type systemic, and the SKU anomalies it covers are linked to
it, stay queryable, and are not sent as separate alerts (no anomaly.sales.detected
event, no event of their own SKU incident). Without --incidents nothing replaces
those alerts, so none is suppressed: the pass only reports. --no-systemic turns
the pass off.
    python -m src.sales_anomaly_batch --input <sales.csv> --last-days 7 --incidents --categories <product file>

Detector: v1 (default) or v2 (festival-aware, R16-K1), chosen by the environment
variable SALES_ANOMALY_DETECTOR_VERSION (see src/config.py). Each version logs
its own MLflow run (sales-anomaly-batch, sales-anomaly-batch-v2).

Kafka comes from KAFKA_BOOTSTRAP_SERVERS (default localhost:9092). The topic
is the event type, anomaly.sales.detected, as for every other event.
"""

import argparse
import json
import logging
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
from sqlalchemy.exc import SQLAlchemyError

from . import (
    config,
    product_classes,
    sales_incident_store,
    sales_incidents,
    systemic_anomaly,
    threshold_registry,
)
from . import explanation as explain_shape
from .sales_anomaly_cause import (
    CAUSE_COLUMNS,
    CAUSES,
    add_incident_cause,
    attach_cause,
    load_on_hand,
)
from .sales_anomaly_drift import check_drift, latest_window
from .sales_anomaly_events import (
    EVENT_TYPE,
    SKU_PATTERN,
    WAREHOUSE_PATTERN,
    anomaly_key,
    build_sales_anomaly_event,
    event_key,
)
from .sales_anomaly_tracking import (
    date_range,
    registered_setup,
    safe_log_run,
    severity_counts,
    tracking_uri,
)
from .sales_anomaly_versions import detect, detector_version, tracking_params
from .sales_incident_events import EVENT_TYPE as INCIDENT_EVENT_TYPE
from .threshold_tuning import apply_thresholds

log = logging.getLogger("sales_anomaly_batch")

# Resolved from this file, not the working directory, so every run finds the
# same ledger wherever the job is started from.
SERVICE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LEDGER = SERVICE_ROOT / "output" / "sales_anomaly_published.jsonl"


class PublishedLedger:
    """
    Append-only record of every anomaly the job has dealt with.

    published: delivered and confirmed.
    skipped:   older than --last-days on a run, never to be published.
    suppressed: covered by a systemic incident (R16-K6), never published as an
               alert of its own.
    replaced:  the default first day of an incident that was announced on a
               later first day because tuned thresholds filtered it out
               (R16-K7); counted as already published.
    pending:   event_id reserved, delivery not confirmed (job died or the
               broker failed); the next run re-sends it with the same event_id.

    A line without a status is a confirmed one.
    """

    def __init__(self, path):

        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._seen = set()
        self._skipped = set()
        self._suppressed = set()
        self._replaced = set()
        self._pending = {}

        if self._path.exists():
            with open(self._path, encoding="utf-8") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    try:
                        entry = json.loads(line)
                        key = entry["key"]
                        status = entry.get("status")
                        if status == "pending":
                            self._pending[key] = entry["event_id"]
                        elif status == "skipped":
                            self._skipped.add(key)
                        elif status == "suppressed":
                            self._suppressed.add(key)
                        elif status == "replaced":
                            self._replaced.add(key)
                        else:
                            self._seen.add(key)
                    except (ValueError, KeyError, TypeError, AttributeError):
                        continue

        for key in self._seen | self._skipped | self._suppressed | self._replaced:
            self._pending.pop(key, None)

        self._file = open(self._path, "a", encoding="utf-8")  # noqa: SIM115 - closed in close()

    def __contains__(self, key):
        return (
            key in self._seen
            or key in self._skipped
            or key in self._suppressed
            or key in self._replaced
        )

    def __len__(self):
        """Number of confirmed (published) anomalies."""
        return len(self._seen)

    def is_empty(self):
        return not (
            self._seen
            or self._skipped
            or self._suppressed
            or self._replaced
            or self._pending
        )

    def was_skipped(self, key):
        return key in self._skipped

    def was_suppressed(self, key):
        return key in self._suppressed

    def pending_event_id(self, key):
        """event_id of an earlier run that did not confirm delivery."""
        return self._pending.get(key)

    def reserve(self, key, event_id):
        """Record the event_id before publishing, so a replay reuses it."""

        self._pending[key] = event_id
        self._write({"key": key, "event_id": event_id, "status": "pending"})

    def add(self, key, event_id):
        """Confirm delivery."""

        self._seen.add(key)
        self._pending.pop(key, None)
        self._write({"key": key, "event_id": event_id})

    def skip(self, key):
        """Record an incident that is too old to publish, now or later."""

        self._skipped.add(key)
        self._pending.pop(key, None)
        self._write({"key": key, "status": "skipped"})

    def skip_many(self, keys):
        """skip() for many keys with one sync to disk."""

        keys = list(keys)

        if not keys:
            return

        for key in keys:
            self._skipped.add(key)
            self._pending.pop(key, None)

        self._file.write(
            "".join(
                json.dumps({"key": key, "status": "skipped"}) + "\n" for key in keys
            )
        )
        self._file.flush()
        os.fsync(self._file.fileno())

    def replace(self, key):
        """Record a default first day that a later first day stands in for."""

        self._replaced.add(key)
        self._pending.pop(key, None)
        self._write({"key": key, "status": "replaced"})

    def suppress(self, key):
        """Record an anomaly a systemic incident covers: never published."""

        self._suppressed.add(key)
        self._pending.pop(key, None)
        self._write({"key": key, "status": "suppressed"})

    def _write(self, entry):

        self._file.write(json.dumps(entry) + "\n")
        self._file.flush()
        os.fsync(self._file.fileno())

    def close(self):
        self._file.close()


class JsonlEventLog:
    """Writes events to a JSON-lines file instead of Kafka."""

    def __init__(self, path):

        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = open(path, "a", encoding="utf-8")  # noqa: SIM115 - closed in close()

    def publish(self, event):
        self._file.write(json.dumps(event) + "\n")
        self._file.flush()

    def close(self):
        self._file.close()


class KafkaSalesEventPublisher:
    def __init__(self, bootstrap_servers, topic=EVENT_TYPE, flush_timeout=10.0):

        from confluent_kafka import Producer

        self._producer = Producer(
            {
                "bootstrap.servers": bootstrap_servers,
                "enable.idempotence": True,
            }
        )
        self._topic = topic
        self._timeout = flush_timeout

    def publish(self, event, attempts=3, backoff_seconds=2.0):
        """
        Send one event and wait for the broker to acknowledge it.

        A message that is only slow stays in the producer queue, so we flush
        again instead of queueing a second copy. We produce again only after
        the delivery callback reported an error.
        """

        errors = []

        def on_delivery(err, msg):
            if err is not None:
                errors.append(str(err))

        def send():
            self._producer.produce(
                self._topic,
                key=event_key(event),
                value=json.dumps(event).encode("utf-8"),
                on_delivery=on_delivery,
            )

        send()
        last_error = None

        for attempt in range(1, attempts + 1):
            remaining = self._producer.flush(self._timeout)

            if remaining == 0 and not errors:
                return

            if errors:
                last_error = errors[-1]
                errors.clear()

                if attempt < attempts:
                    time.sleep(backoff_seconds * attempt)
                    send()
            else:
                last_error = f"{remaining} message(s) still unacknowledged"

        raise RuntimeError(
            f"Event delivery failed after {attempts} attempts: {last_error}"
        )

    def close(self):
        self._producer.flush(self._timeout)


class FanOutPublisher:
    """Sends each event to every publisher, in order."""

    def __init__(self, publishers):
        self._publishers = list(publishers)

    def publish(self, event):
        for publisher in self._publishers:
            publisher.publish(event)


def read_sales(path):
    """Read one sales CSV, or every CSV in a folder, as text."""

    path = Path(path)

    if path.is_dir():
        files = sorted(path.glob("*.csv"))

        if not files:
            raise FileNotFoundError(f"No .csv files in {path}")

        return pd.concat([pd.read_csv(f, dtype=str) for f in files], ignore_index=True)

    return pd.read_csv(path, dtype=str)


def _check_drift(reference, scores):
    """Compare the setup window with the latest load. Never raises."""

    try:
        reference_scores, _ = detect(reference)
        result = check_drift(reference_scores, latest_window(scores))
    except Exception as error:  # noqa: BLE001 - the drift check must never stop the job
        log.warning("Drift check skipped: %s", error)
        return None

    if result.alert:
        log.warning("DATA DRIFT: %s", result.message())
    else:
        log.info("No data drift: %s", result.message())

    return result


def _log_to_mlflow(args, summary):
    """Log this run to MLflow. Never raises."""

    drift = summary["drift"]

    metrics = {
        "incidents_found": summary["incidents"],
        "published": summary["new"],
        "already_published": summary["already_published"],
        "outside_window": summary["outside_window"],
        "skipped_ids": summary["skipped_ids"],
        **{f"cause_{name}": count for name, count in summary["causes"].items()},
    }
    version = detector_version()
    tags = {
        "run_kind": "batch",
        "detector_version": version,
        "drift_alert": "not checked" if drift is None else str(drift.alert).lower(),
    }

    if summary.get("tuned_version") is not None:
        tags["tuned_thresholds_version"] = str(summary["tuned_version"])
        metrics["tuned_out_days"] = summary["tuned_out"]

    if drift is not None:
        metrics.update(drift.metrics())

    if version != "v1":
        # The model registry holds the v1 thresholds and code only.
        tags["setup_model_version"] = f"not registered for {version}"
    elif tracking_uri() is not None:
        lookup_failed = False

        try:
            setup = registered_setup()
        except Exception as error:  # noqa: BLE001 - a failed lookup is a warning
            log.warning("Could not look up the registered setup: %s", error)
            setup = None
            lookup_failed = True

        if lookup_failed:
            # An outage says nothing about whether the setup is registered.
            tags["setup_model_version"] = "lookup failed"
        elif setup is None:
            tags["setup_model_version"] = "not registered"
            log.warning(
                "The thresholds in force are not registered in MLflow; run "
                "python -m src.sales_anomaly_eval --register."
            )
        else:
            tags["setup_model_version"] = str(setup["version"])
            metrics["setup_precision"] = setup["precision"]
            metrics["setup_recall"] = setup["recall"]

    systemic = summary.get("systemic")

    if systemic is not None and systemic["enabled"]:
        metrics.update(
            {
                "systemic_found": systemic["found"],
                "systemic_data_issue": systemic["data_issue"],
                "systemic_business_event": systemic["business_event"],
                "systemic_covered_sku_days": systemic["covered"],
                "systemic_suppressed_alerts": summary["suppressed"],
            }
        )

    tracking = summary.get("incident_tracking")

    if tracking is not None:
        metrics.update(
            {
                "incidents_opened": tracking["opened"],
                "incidents_updated": tracking["updated"],
                "incidents_resolved": tracking["resolved"],
                "incident_suppressed_by_cooldown": tracking["suppressed_by_cooldown"],
                "incident_events_sent": tracking["events_sent"],
            }
        )

    # v1 keeps its run name; v2 logs as its own run, so the two never mix.
    safe_log_run(
        "sales-anomaly-batch" if version == "v1" else f"sales-anomaly-batch-{version}",
        params={
            **tracking_params(version),
            "input": str(args.input),
            "reference": args.reference or "none",
            "last_days": args.last_days,
            "publish_all": args.publish_all,
            "inventory": str(args.inventory) if args.inventory else "none",
            "incidents": bool(getattr(args, "incidents", False)),
            "systemic": not getattr(args, "no_systemic", False),
            "categories": str(getattr(args, "categories", None) or "none"),
        },
        data_start=summary["data_start"],
        data_end=summary["data_end"],
        severities=summary["severity_counts"],
        metrics=metrics,
        texts={"drift_report.html": drift.html} if drift is not None else None,
        tags=tags,
    )


def run(
    sales,
    publisher,
    ledger,
    last_days=None,
    dry_run=False,
    reference=None,
    on_hand=None,
    incident_engine=None,
    incident_publisher=None,
    categories=None,
    systemic=True,
    systemic_settings=None,
    tuned=None,
    scores=None,
    as_of=None,
    data_range=None,
):
    """
    Detect anomalies in sales and publish the new ones.

    Returns a summary dict: incidents (run starts found), new (published, or
    that would be in a dry run), already_published, outside_window (older
    than last_days, now or on an earlier run) and skipped_ids (not canonical
    ids, never published), plus data_start, data_end, severity_counts (flagged
    days by severity) and drift (a DriftResult, or None when there is no
    reference or the check could not run).

    on_hand is the inventory lookup from load_on_hand(). When given, every DROP
    gets a cause (stockout_driven, demand_driven or unknown, R16-K2), sent as
    the optional cause field of the event (the incident's cause, see
    src/sales_anomaly_cause.py); causes counts the incidents published (or that would be, in a dry run) by
    cause, and
    results has every anomaly day with its own cause, the incident's cause and
    the on-hand values used. Without it nothing changes.

    incident_engine (a SQLAlchemy engine on the anomaly schema) turns on the
    incident tracking of R16-K3: the anomaly days are grouped into incidents,
    their state is stored, and one anomaly.incident event per state change is
    sent to incident_publisher (src/sales_incidents.py). summary["incident_tracking"]
    has the counts. The anomaly.sales.detected events below are not affected.

    reference is a sales frame of the setup window. The drift check only warns;
    nothing in it can stop events from being published.

    systemic (R16-K6, on by default) runs the second pass of
    src/systemic_anomaly.py after the SKU-level detection: one systemic anomaly
    per warehouse (and per category, with categories = {product: category} from
    load_categories) and day on which enough SKUs moved the same way.
    systemic_settings overrides the numbers of src/config.py. With
    incident_engine the systemic anomalies become incidents of type systemic
    and the SKU anomaly days they cover are linked to them: such a SKU anomaly
    is not published (the ledger records it as suppressed, summary["suppressed"]
    counts it) and its SKU incident sends no event for it, but it stays stored
    and queryable. Without incident_engine nothing replaces those alerts, so
    none is suppressed (summary["systemic"]["covered"] still counts them). The
    pass can fail without stopping anything: the SKU alerts then go out as
    before. summary["systemic_results"] has every systemic anomaly found.

    tuned (R16-K7) is (thresholds, {product: class}): the SKU alerts of each
    class are judged with its tuned thresholds, which only ever remove flags.
    The systemic pass still sees the default flags.

    scores (R16-K8) are scores that are already computed, so detect() is not
    called: the client-scale runner (src/scale_runner.py) scores the series in
    parallel and passes only the flagged days. as_of is the last day scored
    and data_range the (first, last) day of the data, as YYYY-MM-DD strings,
    because the frame no longer holds every day. That path has no sales frame,
    so the systemic pass, tuned thresholds, causes and the drift check are
    not available with it.
    """

    if scores is None:
        scores, _ = detect(sales)
    else:
        if as_of is None:
            raise ValueError("as_of (the last day scored) is needed with scores.")

        if (
            systemic
            or tuned is not None
            or on_hand is not None
            or reference is not None
        ):
            raise ValueError(
                "With scores given there is no sales frame: use systemic=False and "
                "no tuned, on_hand or reference."
            )

    default_scores = scores
    as_of = pd.Timestamp(as_of) if as_of is not None else scores["date"].max()

    if tuned is not None:
        scores = apply_thresholds(scores, *tuned)

    if on_hand is not None:
        scores = add_incident_cause(attach_cause(scores, on_hand))

    anomalies = scores[scores["is_anomaly"].astype(bool)]

    systemic_found = pd.DataFrame(columns=systemic_anomaly.COLUMNS)
    systemic_summary = {
        "enabled": bool(systemic),
        "found": 0,
        "data_issue": 0,
        "business_event": 0,
        "warehouse": 0,
        "category": 0,
        "covered": 0,
        "error": None,
    }

    if systemic:
        try:
            systemic_found = systemic_anomaly.detect_systemic(
                sales, default_scores, categories, systemic_settings
            )
        except Exception as error:
            log.exception("Systemic pass failed; the SKU alerts go on as before.")
            systemic_summary["error"] = type(error).__name__

    systemic_summary["found"] = len(systemic_found)

    for column in ("classification", "scope"):
        for name, count in systemic_found[column].value_counts().items():
            systemic_summary[name] = int(count)

    # Which SKU anomaly days a systemic anomaly would cover.
    covered = systemic_anomaly.cover(anomalies, systemic_found, categories)
    systemic_summary["covered"] = sum(1 for item in covered if item is not None)
    links = {}
    systemic_tracking = None

    if incident_engine is not None and systemic and systemic_summary["error"] is None:
        # Also when there is nothing systemic today: quiet incidents must
        # resolve. If this fails nothing is covered, so every SKU alert goes out.
        try:
            systemic_tracking = sales_incidents.track(
                incident_engine,
                systemic_found,
                as_of,
                publisher=incident_publisher,
                last_days=last_days,
                dry_run=dry_run,
                family=sales_incidents.SYSTEMIC,
                require_explanation=True,
            )
            links = systemic_tracking.pop("links")
        except Exception as error:
            log.exception("Systemic incident tracking failed; no alert is suppressed.")
            systemic_tracking = None
            systemic_summary["error"] = type(error).__name__

    # The ids of the systemic incidents that cover each SKU anomaly day; only
    # known (and only used to suppress alerts) when the incidents are stored.
    anomalies = anomalies.assign(
        systemic_incident_id=systemic_anomaly.cover(
            anomalies, systemic_found, categories, links
        )
        if links
        else [None] * len(anomalies)
    )
    incidents = anomalies[anomalies["run_start"].astype(bool)]

    data_start, data_end = data_range or date_range(scores["date"])

    summary = {
        "incidents": len(incidents),
        "new": 0,
        "already_published": 0,
        "outside_window": 0,
        "skipped_ids": 0,
        "suppressed": 0,
        "already_suppressed": 0,
        "tuned_out": int(
            default_scores["is_anomaly"].astype(bool).sum() - len(anomalies)
        ),
        "systemic": systemic_summary,
        "systemic_tracking": systemic_tracking,
        "systemic_results": systemic_found,
        "data_start": data_start,
        "data_end": data_end,
        "severity_counts": severity_counts(anomalies),
        "drift": None,
        # Counted below over the incidents actually sent, not the whole input.
        "causes": {c: 0 for c in CAUSES} if on_hand is not None else {},
        # Every anomaly day, not only the first day of each incident.
        "results": anomalies[
            [
                "product",
                "warehouse",
                "date",
                "quantity",
                "expected",
                "score",
                "severity",
                "direction",
                *([*CAUSE_COLUMNS, "incident_cause"] if on_hand is not None else []),
                "systemic_incident_id",
            ]
        ].assign(incident_start=anomalies["run_start"].astype(bool)),
    }

    if reference is not None:
        summary["drift"] = _check_drift(reference, scores)

    if incident_engine is not None:
        # Also when there is no anomaly today: quiet incidents must resolve.
        # A failure here (database, Kafka) must not stop anomaly.sales.detected.
        # Events already written stay pending and are sent, with the same
        # event_id, by the next run.
        try:
            summary["incident_tracking"] = sales_incidents.track(
                incident_engine,
                anomalies,
                as_of,
                publisher=incident_publisher,
                last_days=last_days,
                dry_run=dry_run,
                require_explanation=True,
            )
        except Exception as error:
            log.exception("Incident tracking failed; the sales events go on.")
            summary["incident_tracking"] = None
            summary["incident_error"] = type(error).__name__

    if incidents.empty:
        return summary

    cutoff = None

    if last_days is not None:
        cutoff = as_of - timedelta(days=last_days - 1)

    to_skip = []

    for row in incidents.sort_values(["date", "product", "warehouse"]).itertuples():
        if not (
            SKU_PATTERN.fullmatch(str(row.product))
            and WAREHOUSE_PATTERN.fullmatch(str(row.warehouse))
        ):
            log.warning(
                "Not published: %s / %s is not a canonical sku_id / warehouse_id.",
                row.product,
                row.warehouse,
            )
            summary["skipped_ids"] += 1
            continue

        key = anomaly_key(row.product, row.warehouse, row.date)
        # With tuned thresholds the first flagged day can move; the incident
        # keeps the key of its default first day too, so it is announced once,
        # also after the thresholds are restored.
        default_key = key
        default_start = getattr(row, "default_start", None)

        if default_start is not None and not pd.isna(default_start):
            default_key = anomaly_key(row.product, row.warehouse, default_start)

        if key not in ledger and default_key != key and default_key in ledger:
            key = default_key

        if key in ledger:
            if ledger.was_skipped(key):
                summary["outside_window"] += 1
            elif ledger.was_suppressed(key):
                summary["already_suppressed"] += 1
            else:
                summary["already_published"] += 1
            continue

        if cutoff is not None and row.date < cutoff:
            summary["outside_window"] += 1

            if not dry_run:
                to_skip.append(key)

            continue

        # NaN / <NA> (some pandas builds) is a missing link, not a link.
        if sales_incidents._clean(row.systemic_incident_id) is not None:
            # A systemic incident is the alert for this one (R16-K6).
            summary["suppressed"] += 1

            if not dry_run:
                ledger.suppress(key)

            continue

        try:
            why = explain_shape.loads(getattr(row, "explanation", None))
        except ValueError:
            why = None

        if why is None:
            # R16-K10: nothing is published without a reason.
            # Explanations are deterministic, so this row fails on every run
            # until the builder is fixed. It stays out of the ledger, so it is
            # sent once the fix is deployed; the warning below is the trace.
            summary["skipped_explanations"] = summary.get("skipped_explanations", 0) + 1

            continue

        event = build_sales_anomaly_event(
            sku_id=row.product,
            warehouse_id=row.warehouse,
            date=row.date,
            expected_quantity=row.expected,
            actual_quantity=row.quantity,
            score=row.score,
            severity=row.severity,
            # A replay after a crash re-sends the same event_id, so consumers
            # de-duplicate on event_id as the blueprint says.
            event_id=ledger.pending_event_id(key),
            cause=getattr(row, "incident_cause", None),
            explanation=why,
        )

        if not dry_run:
            ledger.reserve(key, event["event_id"])
            publisher.publish(event)
            ledger.add(key, event["event_id"])

            if default_key != key:
                ledger.replace(default_key)

        summary["new"] += 1

        cause = event["payload"].get("cause")

        if cause in summary["causes"]:
            summary["causes"][cause] += 1

    if summary.get("skipped_explanations"):
        log.warning(
            "%d sales anomalies have no valid explanation and were not published.",
            summary["skipped_explanations"],
        )

    # One write for all the old ones: a first run over two years of history
    # skips hundreds of thousands, and each ledger line is synced to disk.
    ledger.skip_many(to_skip)

    return summary


def tuned_enabled(environ=None):
    value = (os.environ if environ is None else environ).get(
        config.TUNED_THRESHOLDS_ENABLED_ENV, ""
    )

    return value.strip().lower() == "true"


def load_tuned(product_file=None):
    """
    The active tuned thresholds for this run, as (version, (thresholds,
    classes)), or (None, None) for the defaults: when not enabled, nothing is
    active, the set was made for another detector version, or the product
    classes cannot be read. Never raises.
    """

    if not tuned_enabled():
        return None, None

    version, thresholds = threshold_registry.load_for_run()

    if thresholds is None:
        return None, None

    try:
        made_for = thresholds["detector_version"]
        column = thresholds["class_column"]
        path = product_file or product_classes.class_file()

        if made_for != detector_version():
            log.warning(
                "Tuned thresholds version %s is for detector %s: not used.",
                version,
                made_for,
            )
            return None, None

        if path is None:
            log.warning(
                "Tuned thresholds are enabled but no product class file is set: "
                "the defaults are used."
            )
            return None, None

        classes = product_classes.load_classes(path, column)
    except (OSError, ValueError, KeyError, TypeError) as error:
        log.warning("Tuned thresholds not used, defaults apply: %s", error)
        return None, None

    log.info("Using tuned thresholds version %s.", version)

    return version, (thresholds, classes)


def _incident_line(tracking, dry_run, error=None):
    """The part of the run line about incidents (empty without --incidents)."""

    if error is not None:
        return f"  incidents: FAILED ({error}); sales events not affected"

    if tracking is None:
        return ""

    return (
        f"  incidents: {tracking['opened']} opened, {tracking['updated']} updated, "
        f"{tracking['resolved']} resolved, "
        f"{tracking['suppressed_by_cooldown']} held by cooldown, "
        f"{'would send' if dry_run else 'sent'} "
        f"{tracking['events_created'] if dry_run else tracking['events_sent']} events"
    )


def _systemic_line(summary):
    """The part of the run line about systemic anomalies (empty when none)."""

    systemic = summary["systemic"]

    if systemic["error"] is not None:
        return f"  systemic: FAILED ({systemic['error']}); SKU alerts not affected"

    if not (
        systemic["found"] or summary["suppressed"] or summary["already_suppressed"]
    ):
        return ""

    return (
        f"  systemic: {systemic['found']} found "
        f"({systemic['data_issue']} data_issue, "
        f"{systemic['business_event']} business_event), "
        f"{systemic['covered']} SKU anomaly days covered, "
        f"{summary['suppressed']} SKU alerts suppressed"
    )


def main(argv=None):

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        required=True,
        help="Staging sales CSV, or a folder of CSV files.",
    )
    parser.add_argument("--ledger", default=str(DEFAULT_LEDGER))
    parser.add_argument(
        "--last-days",
        type=int,
        default=None,
        help="Only publish incidents from the last N days of data; older ones "
        "are recorded as skipped and never published later. Needed on the "
        "first run, so history is not published as live alerts.",
    )
    parser.add_argument(
        "--publish-all",
        action="store_true",
        help="First run only: publish the whole history on purpose.",
    )
    parser.add_argument(
        "--reference",
        default=None,
        help="Sales file or folder of the setup window (the clean data the "
        "thresholds were calibrated on). Enables the drift check against the "
        "latest 28 days of --input.",
    )
    parser.add_argument(
        "--inventory",
        default=None,
        help="inventory_snapshot.csv (client format). Gives every sales DROP a "
        "cause (stockout_driven, demand_driven, unknown) from the on-hand of "
        "the same product and warehouse; without it no cause is set.",
    )
    parser.add_argument(
        "--results-out",
        default=None,
        help="Write every anomaly day found, with cause and on-hand values used, to this CSV.",
    )
    parser.add_argument(
        "--incidents",
        action="store_true",
        help="Also group the anomaly days into incidents (open, updated, "
        "resolved), kept in Postgres, and publish one anomaly.incident event "
        "per state change. Needs ANOMALY_DATABASE_URL and `alembic upgrade head`.",
    )
    parser.add_argument(
        "--incident-events-log",
        default=None,
        help="Write the anomaly.incident events to this JSON-lines file as well "
        "(or instead of Kafka with --no-kafka).",
    )
    parser.add_argument(
        "--categories",
        default=None,
        help="Product file (client product master or SKU list) with a product "
        "column (sku_id, product_code or sku, the one the sales file uses) and "
        "a category column. Needed for the category pass of the systemic "
        "detection (R16-K6); without it only warehouses are looked at.",
    )
    parser.add_argument(
        "--no-systemic",
        action="store_true",
        help="Turn off the systemic pass (R16-K6): every SKU anomaly is "
        "alerted on its own, as before.",
    )
    parser.add_argument(
        "--systemic-out",
        default=None,
        help="Write every systemic anomaly found to this CSV.",
    )
    parser.add_argument(
        "--product-classes",
        default=None,
        help="Product file with the class column the tuned thresholds use "
        "(default: ANOMALY_PRODUCT_CLASS_FILE). Only read when "
        "ANOMALY_TUNED_THRESHOLDS_ENABLED=true.",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-kafka", action="store_true")
    parser.add_argument("--events-log", default=None)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO)

    if args.last_days is not None and args.last_days < 1:
        parser.error("--last-days must be at least 1")

    if args.last_days is not None and args.publish_all:
        parser.error("Use either --last-days or --publish-all, not both.")

    publishers = []

    if not args.dry_run:
        if not args.no_kafka:
            publishers.append(
                KafkaSalesEventPublisher(
                    os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
                    EVENT_TYPE,
                )
            )

        if args.events_log:
            publishers.append(JsonlEventLog(args.events_log))

        if not publishers:
            parser.error("Nothing to publish to: drop --no-kafka or set --events-log.")

    on_hand = None

    if args.inventory:
        try:
            on_hand = load_on_hand(pd.read_csv(args.inventory, dtype=str))
        except (OSError, ValueError) as error:
            parser.error(f"Cannot read --inventory: {error}")

    categories = None

    if args.categories:
        if args.no_systemic:
            parser.error("--categories needs the systemic pass: drop --no-systemic.")

        try:
            categories, _ = systemic_anomaly.load_categories(
                pd.read_csv(args.categories, dtype=str)
            )
        except (OSError, ValueError) as error:
            parser.error(f"Cannot read --categories: {error}")

    incident_engine = None
    incident_publishers = []

    if args.incidents:
        try:
            incident_engine = sales_incident_store.make_engine()

            with incident_engine.connect() as conn:
                incidents_empty = sales_incident_store.is_empty(conn)
        except sales_incident_store.IncidentDatabaseNotConfigured as error:
            parser.error(str(error))
        except SQLAlchemyError as error:
            parser.error(
                "Cannot use the incident tables (is the database up and "
                f"`alembic upgrade head` done?): {error.__class__.__name__}"
            )

        if (
            incidents_empty
            and args.last_days is None
            and not args.publish_all
            and not args.dry_run
        ):
            parser.error(
                "The incident table is empty, so this would publish the "
                "whole history as incident events. Pass --last-days N "
                "(recommended) or --publish-all."
            )

        if not args.dry_run:
            if not args.no_kafka:
                incident_publishers.append(
                    KafkaSalesEventPublisher(
                        os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
                        INCIDENT_EVENT_TYPE,
                    )
                )

            if args.incident_events_log:
                incident_publishers.append(JsonlEventLog(args.incident_events_log))

            if not incident_publishers:
                parser.error(
                    "Nothing to publish incident events to: drop --no-kafka or "
                    "set --incident-events-log."
                )

    ledger = PublishedLedger(args.ledger)

    if (
        ledger.is_empty()
        and args.last_days is None
        and not args.publish_all
        and not args.dry_run
    ):
        ledger.close()
        for publisher in [*publishers, *incident_publishers]:
            publisher.close()
        parser.error(
            "The ledger is empty, so this would publish the whole history as "
            "live alerts. Pass --last-days N (recommended) or --publish-all."
        )

    reference = None

    if args.reference:
        try:
            reference = read_sales(args.reference)
        except Exception as error:  # noqa: BLE001 - a bad reference only skips the drift check
            log.warning("Drift check skipped: cannot read --reference: %s", error)

    tuned_version, tuned = load_tuned(args.product_classes)

    try:
        summary = run(
            read_sales(args.input),
            FanOutPublisher(publishers),
            ledger,
            last_days=args.last_days,
            dry_run=args.dry_run,
            reference=reference,
            on_hand=on_hand,
            incident_engine=incident_engine,
            incident_publisher=FanOutPublisher(incident_publishers),
            categories=categories,
            systemic=not args.no_systemic,
            tuned=tuned,
        )
    finally:
        ledger.close()
        for publisher in [*publishers, *incident_publishers]:
            publisher.close()

        if incident_engine is not None:
            incident_engine.dispose()

    if args.results_out:
        Path(args.results_out).parent.mkdir(parents=True, exist_ok=True)
        summary["results"].to_csv(args.results_out, index=False)

    if args.systemic_out:
        Path(args.systemic_out).parent.mkdir(parents=True, exist_ok=True)
        summary["systemic_results"].to_csv(args.systemic_out, index=False)

    summary["tuned_version"] = tuned_version

    if not args.dry_run:
        _log_to_mlflow(args, summary)

    drift = summary["drift"]
    drift_label = "not checked" if drift is None else ("ALERT" if drift.alert else "ok")

    label = "would publish" if args.dry_run else "published"

    print(
        f"{datetime.now(UTC):%Y-%m-%d %H:%M:%S} UTC  "
        f"incidents found: {summary['incidents']}  "
        f"{label}: {summary['new']}  "
        f"already published: {summary['already_published']}  "
        f"older than --last-days: {summary['outside_window']}  "
        f"not canonical ids: {summary['skipped_ids']}  "
        f"drift: {drift_label}"
        + _incident_line(
            summary.get("incident_tracking"),
            args.dry_run,
            summary.get("incident_error"),
        )
        + _systemic_line(summary)
        + (
            f"  tuned thresholds v{tuned_version}: {summary['tuned_out']} days "
            "not flagged"
            if tuned is not None
            else ""
        )
        + (
            "  causes: " + ", ".join(f"{n} {c}" for n, c in summary["causes"].items())
            if summary["causes"]
            else ""
        )
    )


if __name__ == "__main__":
    main()
