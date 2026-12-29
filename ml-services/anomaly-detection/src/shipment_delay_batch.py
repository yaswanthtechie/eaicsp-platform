"""
Batch job: flag carriers and lanes that are delivering later than their normal
pattern (R16-K4) and group the flags into incidents.

Reads the shipment history in the client format from the staging files (the
same way as the sales jobs) or, read-only, from the client ingest database,
runs src/shipment_delay.py, and logs the run to MLflow when MLFLOW_TRACKING_URI
is set (an MLflow problem never stops the job).

With --incidents the flagged weeks are grouped into incidents of type
shipment_delay (open, updated, resolved), kept in Postgres next to the sales
incidents, and one anomaly.incident event is published for each state change
(src/sales_incidents.py). A slow lane for five weeks is one incident, not five
alerts. The database comes from ANOMALY_DATABASE_URL; run `alembic upgrade head`
first. Re-running publishes nothing new.

Run (from the anomaly-detection folder):
    python -m src.shipment_delay_batch --input <staging shipment file or folder>
    python -m src.shipment_delay_batch --input <shipments.csv> --results-out output/shipment_delay_flags.csv
    python -m src.shipment_delay_batch --staging-db --incidents --last-days 14
    python -m src.shipment_delay_batch --input <shipments.csv> --incidents --no-kafka --incident-events-log output/incident_events.jsonl --last-days 14

--staging-db reads the rows of client_ingest_staging (entity shipment_history)
with one SELECT in a read-only transaction; the connection URL comes from
CLIENT_INGEST_DATABASE_URL. Nothing is ever written to staging.

An empty shipment incident table needs --last-days N (recommended; counted in
days of data, so a flag older than that is recorded as skipped and never sent)
or --publish-all on the first run, as for the sales incidents.
"""

import argparse
import logging
import os
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from . import sales_incident_store, sales_incidents, shipment_delay
from .sales_anomaly_batch import (
    FanOutPublisher,
    JsonlEventLog,
    KafkaSalesEventPublisher,
)
from .sales_anomaly_tracking import safe_log_run
from .sales_incident_events import EVENT_TYPE as INCIDENT_EVENT_TYPE

log = logging.getLogger("shipment_delay_batch")

SERVICE_ROOT = Path(__file__).resolve().parents[1]
EXPERIMENT = "anomaly-detection-r16-shipment-delay"


def run(
    raw,
    settings=None,
    incident_engine=None,
    incident_publisher=None,
    last_days=None,
    dry_run=False,
):
    """
    Detect slow carriers and lanes in the shipment rows (read as text).

    Returns the summary of shipment_delay.analyse() (exclusion counts, scoring
    counts, severity_counts, data range, as_of) plus flags (the flagged weeks
    with their numbers). incident_engine (a SQLAlchemy engine on the anomaly
    schema) turns on the incident tracking: summary["incident_tracking"] has
    the counts; a failure there is reported in incident_error and never stops
    the run.
    """

    flags, summary = shipment_delay.analyse(raw, settings)
    summary["flags"] = flags

    if incident_engine is not None and summary["as_of"] is not None:
        # Also when nothing is flagged today: quiet incidents must resolve.
        try:
            summary["incident_tracking"] = sales_incidents.track(
                incident_engine,
                shipment_delay.incident_anomalies(flags),
                summary["as_of"],
                publisher=incident_publisher,
                last_days=last_days,
                dry_run=dry_run,
                settings=sales_incidents.shipment_settings(),
                family=sales_incidents.SHIPMENT,
                require_explanation=True,
            )
        except Exception as error:
            log.exception("Incident tracking failed.")
            summary["incident_tracking"] = None
            summary["incident_error"] = type(error).__name__

    return summary


def _log_to_mlflow(args, summary, settings):
    """Log this run to MLflow. Never raises."""

    metrics = {
        "rows_read": summary["rows_read"],
        "rows_used": summary["rows_used"],
        "excluded_duplicates": summary["duplicates"],
        "excluded_missing_fields": summary["missing_fields"],
        "excluded_missing_actual": summary["missing_actual"],
        "excluded_bad_dates": summary["bad_dates"],
        "weeks_scored": summary["weeks_scored"],
        "skipped_low_volume": summary["skipped_low_volume"],
        "skipped_no_baseline": summary["skipped_no_baseline"],
        "flagged_carrier_weeks": summary["flagged"]["carrier"],
        "flagged_lane_weeks": summary["flagged"]["lane"],
    }
    tracking = summary.get("incident_tracking")

    if tracking is not None:
        metrics.update(
            {
                "incidents_opened": tracking["opened"],
                "incidents_updated": tracking["updated"],
                "incidents_resolved": tracking["resolved"],
                "incident_suppressed_by_cooldown": tracking["suppressed_by_cooldown"],
                "incident_skipped_ids": tracking["skipped_ids"],
                "incident_events_sent": tracking["events_sent"],
            }
        )

    flags = summary["flags"]

    safe_log_run(
        "shipment-delay-batch",
        experiment=EXPERIMENT,
        sales_params=False,
        params={
            **settings.as_params(),
            "input": "staging database" if args.staging_db else str(args.input),
            "last_days": args.last_days,
            "publish_all": args.publish_all,
            "incidents": bool(args.incidents),
        },
        data_start=summary["data_start"],
        data_end=summary["data_end"],
        severities=summary["severity_counts"],
        metrics=metrics,
        texts={"shipment_delay_flags.csv": flags.to_csv(index=False)}
        if len(flags)
        else None,
        tags={"run_kind": "batch", "detector": "shipment_delay"},
    )


def _incident_line(tracking, dry_run, error=None):
    """The part of the run line about incidents (empty without --incidents)."""

    if error is not None:
        return f"  incidents: FAILED ({error})"

    if tracking is None:
        return ""

    return (
        f"  incidents: {tracking['opened']} opened, {tracking['updated']} updated, "
        f"{tracking['resolved']} resolved, "
        f"{tracking['suppressed_by_cooldown']} held by cooldown, "
        f"{tracking['skipped_ids']} not usable as incidents, "
        f"{'would send' if dry_run else 'sent'} "
        f"{tracking['events_created'] if dry_run else tracking['events_sent']} events"
    )


def main(argv=None):

    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--input", help="Staging shipment CSV, or a folder of CSV files."
    )
    source.add_argument(
        "--staging-db",
        action="store_true",
        help="Read the staged shipment rows from the client ingest database "
        "(read-only; CLIENT_INGEST_DATABASE_URL).",
    )
    parser.add_argument(
        "--results-out",
        default=None,
        help="Write every flagged carrier-week and lane-week, with its numbers, to this CSV.",
    )
    parser.add_argument(
        "--incidents",
        action="store_true",
        help="Also group the flags into shipment_delay incidents (open, updated, "
        "resolved), kept in Postgres, and publish one anomaly.incident event per "
        "state change. Needs ANOMALY_DATABASE_URL and `alembic upgrade head`.",
    )
    parser.add_argument(
        "--last-days",
        type=int,
        default=None,
        help="Only send incident events for flags from the last N days of data; "
        "older ones are recorded as skipped. Needed on the first --incidents run.",
    )
    parser.add_argument(
        "--publish-all",
        action="store_true",
        help="First --incidents run only: send the whole history on purpose.",
    )
    parser.add_argument(
        "--incident-events-log",
        default=None,
        help="Write the anomaly.incident events to this JSON-lines file as well "
        "(or instead of Kafka with --no-kafka).",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-kafka", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO)

    if args.last_days is not None and args.last_days < 1:
        parser.error("--last-days must be at least 1")

    if args.last_days is not None and args.publish_all:
        parser.error("Use either --last-days or --publish-all, not both.")

    if (args.last_days is not None or args.publish_all) and not args.incidents:
        parser.error("--last-days and --publish-all are for --incidents runs.")

    try:
        raw = (
            shipment_delay.read_staging()
            if args.staging_db
            else shipment_delay.read_shipments(args.input)
        )
    except (OSError, ValueError, RuntimeError, SQLAlchemyError) as error:
        parser.error(f"Cannot read the shipments: {error}")

    incident_engine = None
    publishers = []

    if args.incidents:
        try:
            incident_engine = sales_incident_store.make_engine()

            with incident_engine.connect() as conn:
                empty = sales_incident_store.is_empty(
                    conn, sales_incidents.FAMILY_TYPES[sales_incidents.SHIPMENT]
                )
        except sales_incident_store.IncidentDatabaseNotConfigured as error:
            parser.error(str(error))
        except SQLAlchemyError as error:
            parser.error(
                "Cannot use the incident tables (is the database up and "
                f"`alembic upgrade head` done?): {error.__class__.__name__}"
            )

        if (
            empty
            and args.last_days is None
            and not args.publish_all
            and not args.dry_run
        ):
            parser.error(
                "There is no shipment delay incident yet, so this would send the "
                "whole history as incident events. Pass --last-days N "
                "(recommended) or --publish-all."
            )

        if not args.dry_run:
            if not args.no_kafka:
                publishers.append(
                    KafkaSalesEventPublisher(
                        os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
                        INCIDENT_EVENT_TYPE,
                    )
                )

            if args.incident_events_log:
                publishers.append(JsonlEventLog(args.incident_events_log))

            if not publishers:
                parser.error(
                    "Nothing to publish incident events to: drop --no-kafka or "
                    "set --incident-events-log."
                )

    settings = shipment_delay.ShipmentSettings()

    try:
        summary = run(
            raw,
            settings,
            incident_engine=incident_engine,
            incident_publisher=FanOutPublisher(publishers),
            last_days=args.last_days,
            dry_run=args.dry_run,
        )
    except ValueError as error:
        parser.error(str(error))
    finally:
        for publisher in publishers:
            publisher.close()

        if incident_engine is not None:
            incident_engine.dispose()

    flags = summary["flags"]

    if args.results_out:
        Path(args.results_out).parent.mkdir(parents=True, exist_ok=True)
        flags.to_csv(args.results_out, index=False)

    if not args.dry_run:
        _log_to_mlflow(args, summary, settings)

    severities = summary["severity_counts"]

    print(
        f"{datetime.now(UTC):%Y-%m-%d %H:%M:%S} UTC  "
        f"shipments used: {summary['rows_used']} of {summary['rows_read']}  "
        f"left out: {summary['missing_actual']} no actual date, "
        f"{summary['bad_dates']} bad dates, {summary['missing_fields']} missing "
        f"carrier/origin/warehouse, {summary['duplicates']} repeated ids  "
        f"weeks scored: {summary['weeks_scored']}  "
        f"skipped: {summary['skipped_low_volume']} low volume, "
        f"{summary['skipped_no_baseline']} no baseline  "
        f"flagged: {len(flags)} ({severities['high']} high, "
        f"{severities['medium']} medium, {severities['low']} low)"
        + _incident_line(
            summary.get("incident_tracking"),
            args.dry_run,
            summary.get("incident_error"),
        )
    )


if __name__ == "__main__":
    main()
