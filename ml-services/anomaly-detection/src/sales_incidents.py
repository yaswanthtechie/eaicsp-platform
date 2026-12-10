"""
Sales anomaly incidents: grouping, cooldown and lifecycle (R16-K3).

One problem that lasts five days gives one incident, not five alerts. An
incident is the anomaly days of one SKU, warehouse and type (spike or drop):

    open      the first anomaly day
    updated   a new day was added (the severity is the highest of its days, so
              a rise in severity always comes with a new day)
    resolved  INCIDENT_RESOLVE_AFTER_DAYS days passed with no new anomaly day

Rules (all numbers are in src/config.py):

* A day joins the open incident of its key when it comes at most
  INCIDENT_MAX_GAP_DAYS after the incident's last day. Otherwise a new
  incident starts. If the earlier one is not resolved yet (it is quiet, but
  fewer than INCIDENT_RESOLVE_AFTER_DAYS days have passed) both are open for a
  few days; the old one resolves on schedule.
* Cooldown: after an incident resolves, a new one for the same key is not
  opened for INCIDENT_COOLDOWN_DAYS days (counted from the day it resolved)
  unless the new anomaly has severity high. Anomaly days that fall in the
  cooldown are not stored; the run summary counts them.
* History is not rewritten: an anomaly day that is not newer than the last day
  of the key's latest incident is ignored. This is what makes a re-run (same
  data, or a longer file that includes the old days) change nothing.
* One event per incident per run, only when what the event would say differs
  from the last event of that incident (state, severity, last day or count).
  The first event of an incident says "open" (or "resolved" when it is already
  over). A run that covers several days sends the net change once.
* Shipment delays (R16-K4) use the same lifecycle with type shipment_delay:
  an incident is the flagged weeks of one carrier, or of one lane (origin
  city and destination warehouse); the flag is dated the Monday of its week,
  and the gap, resolve and cooldown numbers are the SHIPMENT_INCIDENT_* ones in
  src/config.py (days, in whole weeks). Sales and shipment incidents never
  resolve each other: a run only resolves incidents of its own family.
* Rows whose SKU or warehouse is not canonical (SKU-..., WH-...) are skipped
  and counted in skipped_ids, as for anomaly.sales.detected; they never stop
  the run.
* Incidents that were never announced and whose last day is older than
  --last-days are stored but their event is recorded as skipped and never sent,
  as for anomaly.sales.detected. An incident that was announced always gets
  its later events, so a dashboard never keeps one open for ever.

The state lives in Postgres (src/sales_incident_store.py). Events are written
to the same transaction as the state (status "pending") and marked
"published" after delivery, so a crash between the two re-sends the SAME
event_id on the next run (at-least-once, consumers de-duplicate on event_id).
anomaly.sales.detected is not touched.
"""

import logging
import math
from datetime import UTC, date, datetime, timedelta

from . import config
from . import sales_incident_store as store
from .sales_anomaly_events import SKU_PATTERN, WAREHOUSE_PATTERN
from .sales_incident_events import (
    SALES_TYPES,
    SHIPMENT_TYPE,
    build_incident_event,
    incident_payload,
    make_incident_id,
)

log = logging.getLogger("sales_incidents")

SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2}

SALES = "sales"
SHIPMENT = "shipment"

# The incident types of each family. A run only touches its own family.
FAMILY_TYPES = {SALES: SALES_TYPES, SHIPMENT: (SHIPMENT_TYPE,)}


class IncidentSettings:
    """Grouping, resolve and cooldown numbers (default: src/config.py)."""

    def __init__(self, max_gap_days=None, resolve_after_days=None, cooldown_days=None):

        self.max_gap_days = (
            config.INCIDENT_MAX_GAP_DAYS if max_gap_days is None else max_gap_days
        )
        self.resolve_after_days = (
            config.INCIDENT_RESOLVE_AFTER_DAYS
            if resolve_after_days is None
            else resolve_after_days
        )
        self.cooldown_days = (
            config.INCIDENT_COOLDOWN_DAYS if cooldown_days is None else cooldown_days
        )

        if self.max_gap_days < 1:
            raise ValueError("INCIDENT_MAX_GAP_DAYS must be at least 1.")

        if self.resolve_after_days <= self.max_gap_days:
            raise ValueError(
                "INCIDENT_RESOLVE_AFTER_DAYS must be larger than "
                "INCIDENT_MAX_GAP_DAYS, or an incident could resolve while a "
                "day could still join it."
            )

        if self.cooldown_days < 0:
            raise ValueError("INCIDENT_COOLDOWN_DAYS cannot be negative.")


def shipment_settings():
    """Grouping, resolve and cooldown numbers for shipment delays (weekly flags)."""

    return IncidentSettings(
        max_gap_days=config.SHIPMENT_INCIDENT_MAX_GAP_DAYS,
        resolve_after_days=config.SHIPMENT_INCIDENT_RESOLVE_AFTER_DAYS,
        cooldown_days=config.SHIPMENT_INCIDENT_COOLDOWN_DAYS,
    )


def _as_date(value):
    """A date from a date, datetime or pandas Timestamp."""

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    return value.to_pydatetime().date()


def _resolved_on(incident, settings):
    """The day an incident counts as resolved: M days after its last day."""

    return incident["last_seen"] + timedelta(days=settings.resolve_after_days)


def _snapshot(incident, announced):
    """The payload an event would carry now."""

    state = incident["state"]

    # The first event of an incident that is still going says "open".
    if not announced and state == "updated":
        state = "open"

    return incident_payload(
        incident_id=incident["incident_id"],
        sku_id=incident["sku_id"],
        warehouse_id=incident["warehouse_id"],
        incident_type=incident["type"],
        state=state,
        severity=incident["severity"],
        first_seen=incident["first_seen"],
        last_seen=incident["last_seen"],
        anomaly_count=incident["anomaly_count"],
        carrier=incident.get("carrier"),
        origin_city=incident.get("origin_city"),
    )


def _clean(value):
    """A text value, or None for an empty / missing one."""

    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None

    text = str(value).strip()

    return text or None


def _shipment_rows(anomalies):
    """
    Flagged weeks as (key, day, severity) with key = (sku, warehouse, type,
    carrier, origin_city), in key and day order, and the number of rows
    skipped because they cannot be an incident: a carrier incident needs a
    carrier, a lane incident an origin city and a canonical warehouse (WH-...).
    """

    rows, skipped = [], 0

    for row in anomalies.itertuples():
        carrier = _clean(getattr(row, "carrier", None))
        origin = _clean(getattr(row, "origin_city", None))
        warehouse = _clean(getattr(row, "warehouse", None))

        if origin is not None:
            valid = (
                carrier is None
                and warehouse is not None
                and WAREHOUSE_PATTERN.fullmatch(warehouse) is not None
            )
        else:
            valid = carrier is not None and warehouse is None

        if valid and (carrier or origin) and len(carrier or origin) > 64:
            valid = False

        if not valid:
            skipped += 1
            continue

        rows.append(
            (
                (None, warehouse, SHIPMENT_TYPE, carrier, origin),
                _as_date(row.date),
                str(row.severity),
            )
        )

    rows.sort(key=lambda r: (tuple("" if x is None else x for x in r[0]), r[1]))

    return rows, skipped


def _rows(anomalies):
    """
    Anomaly days as (key, day, severity) with key = (sku, warehouse, type,
    carrier, origin_city), in key and day order, and the number of rows
    skipped because their ids are not canonical (SKU-... and WH-..., the same
    rule as the anomaly.sales.detected events).
    """

    rows, skipped = [], 0

    for row in anomalies.itertuples():
        if not (
            SKU_PATTERN.fullmatch(str(row.product))
            and WAREHOUSE_PATTERN.fullmatch(str(row.warehouse))
        ):
            skipped += 1
            continue

        rows.append(
            (
                (str(row.product), str(row.warehouse), str(row.direction), None, None),
                _as_date(row.date),
                str(row.severity),
            )
        )

    return sorted(rows, key=lambda r: (r[0][0], r[0][1], r[0][2], r[1])), skipped


def apply_anomalies(conn, anomalies, as_of, settings=None, now=None, family=SALES):
    """
    Update the incident tables from the anomaly days of one run.

    anomalies: rows with product, warehouse, direction, date and severity (the
    flagged days of detect()); for family="shipment" rows with carrier,
    origin_city, warehouse, date and severity (the flagged weeks of
    src/shipment_delay.py). as_of: the last day of the data; incidents quiet
    for INCIDENT_RESOLVE_AFTER_DAYS days up to it are resolved. Only
    incidents of the same family are resolved.

    Returns (summary, touched): counts for the run summary, and the ids of the
    incidents that changed (their events are made by make_events()).
    """

    if family not in FAMILY_TYPES:
        raise ValueError(f"family must be one of {sorted(FAMILY_TYPES)}.")

    settings = settings or (
        shipment_settings() if family == SHIPMENT else IncidentSettings()
    )
    now = now or datetime.now(UTC)
    as_of = _as_date(as_of)
    store.lock_for_run(conn)

    summary = {
        "opened": 0,
        "updated": 0,
        "resolved": 0,
        "suppressed_by_cooldown": 0,
        "ignored_days": 0,
        "skipped_ids": 0,
    }
    touched = set()
    new_ids = set()
    updated_ids = set()

    def resolve(incident, when):
        incident["state"] = "resolved"
        incident["resolved_on"] = when
        incident["updated_at"] = now
        store.update_incident(
            conn,
            incident["incident_id"],
            {"state": "resolved", "resolved_on": when, "updated_at": now},
        )
        summary["resolved"] += 1
        touched.add(incident["incident_id"])

    keys = {}

    if family == SHIPMENT:
        rows, summary["skipped_ids"] = _shipment_rows(anomalies)
    else:
        rows, summary["skipped_ids"] = _rows(anomalies)

    for key, day, severity in rows:
        sku, warehouse, kind, carrier, origin = key

        if key not in keys:
            keys[key] = store.latest_incident(
                conn, sku, warehouse, kind, carrier=carrier, origin_city=origin
            )

        current = keys[key]

        # History is not rewritten.
        if current is not None and day <= current["last_seen"]:
            summary["ignored_days"] += 1
            continue

        # Too long since the last day: that incident is over before this day.
        if (
            current is not None
            and current["state"] != "resolved"
            and (day - current["last_seen"]).days >= settings.resolve_after_days
        ):
            resolve(current, _resolved_on(current, settings))

        if (
            current is not None
            and current["state"] != "resolved"
            and (day - current["last_seen"]).days <= settings.max_gap_days
        ):
            values = {
                "state": "updated",
                "last_seen": day,
                "anomaly_count": current["anomaly_count"] + 1,
                "updated_at": now,
            }

            if SEVERITY_RANK[severity] > SEVERITY_RANK[current["severity"]]:
                values["severity"] = severity

            current.update(values)
            store.update_incident(conn, current["incident_id"], values)
            store.add_day(conn, current["incident_id"], day, severity)
            touched.add(current["incident_id"])
            updated_ids.add(current["incident_id"])
            continue

        # A new incident, unless the key is cooling down.
        if (
            current is not None
            and current["state"] == "resolved"
            and severity != "high"
            and (day - current["resolved_on"]).days < settings.cooldown_days
        ):
            summary["suppressed_by_cooldown"] += 1
            continue

        incident = {
            "incident_id": make_incident_id(
                sku, warehouse, kind, day, carrier=carrier, origin_city=origin
            ),
            "sku_id": sku,
            "warehouse_id": warehouse,
            "carrier": carrier,
            "origin_city": origin,
            "type": kind,
            "state": "open",
            "severity": severity,
            "first_seen": day,
            "last_seen": day,
            "anomaly_count": 1,
            "resolved_on": None,
            "created_at": now,
            "updated_at": now,
        }
        store.insert_incident(conn, incident)
        store.add_day(conn, incident["incident_id"], day, severity)
        keys[key] = incident
        touched.add(incident["incident_id"])
        new_ids.add(incident["incident_id"])
        summary["opened"] += 1

    # Incidents that stayed quiet up to the end of the data are resolved,
    # including keys that had no anomaly day in this run.
    for incident in store.unresolved_incidents(conn, FAMILY_TYPES[family]):
        if (as_of - incident["last_seen"]).days >= settings.resolve_after_days:
            resolve(incident, _resolved_on(incident, settings))

    summary["updated"] = len(updated_ids - new_ids)

    return summary, touched


def make_events(conn, touched, last_days=None, as_of=None, now=None):
    """
    Write one event row for each changed incident whose event would differ from
    its last one. Returns {"created": n, "skipped": n}.

    With last_days, an incident that was never announced and whose last day is
    older than the last last_days days of the data gets its event recorded as
    skipped (never sent).
    """

    now = now or datetime.now(UTC)
    cutoff = None

    if last_days is not None and as_of is not None:
        cutoff = _as_date(as_of) - timedelta(days=last_days - 1)

    counts = {"created": 0, "skipped": 0}

    for incident_id in sorted(touched):
        incident = store.get_incident(conn, incident_id)
        previous = store.last_event(conn, incident_id)
        payload = _snapshot(incident, announced=previous is not None)

        if previous is not None and previous["event"]["payload"] == payload:
            continue

        # Only an incident that was never announced can be too old to announce;
        # one that was announced always gets its later changes (its resolve).
        never_sent = previous is None or previous["status"] == "skipped"
        old = cutoff is not None and incident["last_seen"] < cutoff and never_sent
        event = build_incident_event(payload, occurred_at=now)
        store.insert_event(
            conn,
            {
                "event_id": event["event_id"],
                "incident_id": incident_id,
                "seq": 1 if previous is None else previous["seq"] + 1,
                "event": event,
                "status": "skipped" if old else "pending",
                "created_at": now,
                "published_at": None,
            },
        )
        counts["skipped" if old else "created"] += 1

    return counts


def publish_pending(engine, publisher):
    """
    Send every pending event (this run's and any left by a run that died), then
    mark it published. A failed delivery stops here and leaves the event
    pending: the next run sends it again with the same event_id.
    Returns the number sent.
    """

    with engine.connect() as conn:
        pending = store.pending_events(conn)

    sent = 0

    for row in pending:
        publisher.publish(row["event"])

        with engine.begin() as conn:
            store.mark_event(conn, row["event_id"], "published", datetime.now(UTC))

        sent += 1

    return sent


def track(
    engine,
    anomalies,
    as_of,
    publisher=None,
    last_days=None,
    dry_run=False,
    settings=None,
    now=None,
    family=SALES,
):
    """
    One run: update the incidents, write their events, then send them.

    dry_run changes nothing (the transaction is rolled back, nothing is sent)
    and reports what would happen. Without a publisher the events stay
    pending (and are sent by the next run that has one).
    Returns the summary dict.
    """

    now = now or datetime.now(UTC)

    with engine.connect() as conn:
        transaction = conn.begin()

        try:
            summary, touched = apply_anomalies(
                conn, anomalies, as_of, settings, now, family=family
            )
            counts = make_events(conn, touched, last_days, as_of, now)
            waiting = len(store.pending_events(conn))
        except Exception:
            transaction.rollback()
            raise

        if dry_run:
            transaction.rollback()
        else:
            transaction.commit()

    summary["events_created"] = counts["created"]
    summary["events_skipped_old"] = counts["skipped"]
    summary["events_carried_over"] = waiting - counts["created"]
    summary["events_sent"] = 0

    if not dry_run and publisher is not None:
        summary["events_sent"] = publish_pending(engine, publisher)

    return summary
