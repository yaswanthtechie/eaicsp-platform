"""
Event envelope for anomaly.incident (contract: contracts/events/
anomaly.incident.v1.json).

Pure logic: no Kafka, no database. One event per state change of a sales
anomaly incident (open, updated, resolved); the payload is the incident as it
is after the change.

occurred_at is the wall-clock time the event was created.
"""

import hashlib
import re
import uuid
from datetime import UTC, datetime

from .sales_anomaly_events import (
    SEVERITY_VALUES,
    SKU_PATTERN,
    WAREHOUSE_PATTERN,
    to_date_string,
)

EVENT_TYPE = "anomaly.incident"
PRODUCER = "anomaly-detection-service"
EVENT_VERSION = 1

STATES = ("open", "updated", "resolved")
TYPES = ("spike", "drop")

INCIDENT_ID_PATTERN = re.compile(r"INC-[0-9a-f]{12}")


def make_incident_id(sku_id, warehouse_id, incident_type, first_seen):
    """
    Stable id of an incident: the same key and first day always give the same
    id, so rebuilding the tables from the same data keeps every id.
    """

    text = f"{sku_id}|{warehouse_id}|{incident_type}|{to_date_string(first_seen)}"

    return "INC-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def incident_payload(
    *,
    incident_id,
    sku_id,
    warehouse_id,
    incident_type,
    state,
    severity,
    first_seen,
    last_seen,
    anomaly_count,
):
    """Return the validated payload of one anomaly.incident event."""

    if not INCIDENT_ID_PATTERN.fullmatch(str(incident_id)):
        raise ValueError(f"Bad incident_id: {incident_id!r}")

    if not SKU_PATTERN.fullmatch(str(sku_id)):
        raise ValueError(f"Bad sku_id: {sku_id!r}")

    if not WAREHOUSE_PATTERN.fullmatch(str(warehouse_id)):
        raise ValueError(f"Bad warehouse_id: {warehouse_id!r}")

    if incident_type not in TYPES:
        raise ValueError(f"type must be one of {TYPES}.")

    if state not in STATES:
        raise ValueError(f"state must be one of {STATES}.")

    if severity not in SEVERITY_VALUES:
        raise ValueError(f"severity must be one of {SEVERITY_VALUES}.")

    first, last = to_date_string(first_seen), to_date_string(last_seen)

    if last < first:
        raise ValueError("last_seen cannot be before first_seen.")

    if isinstance(anomaly_count, bool) or not isinstance(anomaly_count, int):
        raise ValueError("anomaly_count must be an integer.")  # noqa: TRY004 - the contract raises ValueError

    if anomaly_count < 1:
        raise ValueError("anomaly_count must be at least 1.")

    return {
        "incident_id": str(incident_id),
        "sku_id": str(sku_id),
        "warehouse_id": str(warehouse_id),
        "type": incident_type,
        "state": state,
        "severity": severity,
        "first_seen": first,
        "last_seen": last,
        "anomaly_count": anomaly_count,
    }


def build_incident_event(payload, event_id=None, occurred_at=None):
    """
    Wrap a payload from incident_payload() in the standard envelope.

    event_id and occurred_at can be passed in so tests are deterministic.
    """

    return {
        "event_id": event_id or str(uuid.uuid4()),
        "event_type": EVENT_TYPE,
        "event_version": EVENT_VERSION,
        "occurred_at": (
            occurred_at.astimezone(UTC).isoformat()
            if isinstance(occurred_at, datetime)
            else (occurred_at or datetime.now(UTC).isoformat())
        ),
        "producer": PRODUCER,
        "payload": payload,
    }
