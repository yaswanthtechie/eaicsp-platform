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

from . import explanation as explain_shape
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
SALES_TYPES = ("spike", "drop")
SHIPMENT_TYPE = "shipment_delay"
SYSTEMIC_TYPE = "systemic"
SHRINKAGE_TYPE = "shrinkage"
TYPES = (*SALES_TYPES, SHIPMENT_TYPE, SYSTEMIC_TYPE, SHRINKAGE_TYPE)
SHIPMENT_SCOPES = ("carrier", "lane")
SYSTEMIC_SCOPES = ("warehouse", "category")
SCOPES = (*SHIPMENT_SCOPES, *SYSTEMIC_SCOPES)
DIRECTIONS = ("spike", "drop")
CLASSIFICATIONS = ("data_issue", "business_event")
CATEGORY_MAX_LENGTH = 64

INCIDENT_ID_PATTERN = re.compile(r"INC-[0-9a-f]{12}")


def shipment_scope(carrier, origin_city):
    """carrier (a carrier's incident) or lane (an origin city to a warehouse)."""

    return "lane" if origin_city else "carrier"


def make_incident_id(
    sku_id,
    warehouse_id,
    incident_type,
    first_seen,
    carrier=None,
    origin_city=None,
    scope=None,
    category=None,
    direction=None,
):
    """
    Stable id of an incident: the same key and first day always give the same
    id, so rebuilding the tables from the same data keeps every id. A sales
    incident's id does not depend on the carrier, origin and systemic parts.
    """

    if incident_type == SYSTEMIC_TYPE:
        text = (
            f"{SYSTEMIC_TYPE}|{scope or ''}|{warehouse_id or ''}|{category or ''}|"
            f"{direction or ''}|{to_date_string(first_seen)}"
        )

        return "INC-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]

    if incident_type == SHIPMENT_TYPE:
        text = (
            f"{carrier or ''}|{origin_city or ''}|{warehouse_id or ''}|"
            f"{incident_type}|{to_date_string(first_seen)}"
        )

        return "INC-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]

    text = f"{sku_id}|{warehouse_id}|{incident_type}|{to_date_string(first_seen)}"

    return "INC-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _incident_payload(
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
    carrier=None,
    origin_city=None,
    scope=None,
    category=None,
    direction=None,
    classification=None,
    member_count=None,
    gap=None,
    gap_pct=None,
    expected_on_hand=None,
    actual_on_hand=None,
):
    """
    Return the validated payload of one anomaly.incident event.

    A sales incident (spike, drop) has sku_id and warehouse_id. A shipment
    delay incident has a scope: carrier (carrier) or lane (origin_city and
    warehouse_id); it has no sku_id. A systemic incident (R16-K6) has scope
    warehouse (warehouse_id) or category (category), a direction, a
    classification and a member count; it has no sku_id. A shrinkage incident
    (R16-K9) has sku_id and warehouse_id like a sales one, and the numbers of its
    latest day: gap (units that disappeared), gap_pct, expected_on_hand and
    actual_on_hand.
    """

    if not INCIDENT_ID_PATTERN.fullmatch(str(incident_id)):
        raise ValueError(f"Bad incident_id: {incident_id!r}")

    if incident_type not in TYPES:
        raise ValueError(f"type must be one of {TYPES}.")

    if incident_type == SYSTEMIC_TYPE:
        return _systemic_payload(
            incident_id=incident_id,
            sku_id=sku_id,
            warehouse_id=warehouse_id,
            carrier=carrier,
            origin_city=origin_city,
            scope=scope,
            category=category,
            direction=direction,
            classification=classification,
            member_count=member_count,
            state=state,
            severity=severity,
            first_seen=first_seen,
            last_seen=last_seen,
            anomaly_count=anomaly_count,
        )

    if any(
        value is not None
        for value in (category, direction, classification, member_count)
    ):
        raise ValueError("Only a systemic incident has category, direction, ...")

    shrinkage = incident_type == SHRINKAGE_TYPE
    numbers = {
        "gap": gap,
        "gap_pct": gap_pct,
        "expected_on_hand": expected_on_hand,
        "actual_on_hand": actual_on_hand,
    }

    if shrinkage:
        _check_shrinkage_numbers(numbers)
    elif any(value is not None for value in numbers.values()):
        raise ValueError("Only a shrinkage incident has gap, gap_pct, ...")

    shipment = incident_type == SHIPMENT_TYPE

    if not shipment and not SKU_PATTERN.fullmatch(str(sku_id)):
        raise ValueError(f"Bad sku_id: {sku_id!r}")

    if shipment and sku_id is not None:
        raise ValueError("A shipment_delay incident has no sku_id.")

    if shipment:
        scope = shipment_scope(carrier, origin_city)

        if scope == "carrier" and (not carrier or warehouse_id):
            raise ValueError("A carrier incident needs a carrier and no warehouse.")

        if scope == "lane" and (
            carrier or not WAREHOUSE_PATTERN.fullmatch(str(warehouse_id))
        ):
            raise ValueError(
                "A lane incident needs an origin city and a canonical warehouse."
            )
    else:
        if carrier or origin_city:
            raise ValueError("A sales incident has no carrier or origin city.")

        if not WAREHOUSE_PATTERN.fullmatch(str(warehouse_id)):
            raise ValueError(f"Bad warehouse_id: {warehouse_id!r}")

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

    common = {
        "type": incident_type,
        "state": state,
        "severity": severity,
        "first_seen": first,
        "last_seen": last,
        "anomaly_count": anomaly_count,
    }

    if shipment:
        subject = {"scope": scope}

        if scope == "carrier":
            subject["carrier"] = str(carrier)
        else:
            subject["origin_city"] = str(origin_city)
            subject["warehouse_id"] = str(warehouse_id)

        return {"incident_id": str(incident_id), **subject, **common}

    return {
        "incident_id": str(incident_id),
        "sku_id": str(sku_id),
        "warehouse_id": str(warehouse_id),
        **common,
        **(numbers if shrinkage else {}),
    }


def incident_payload(*, explanation=None, **fields):
    """
    The validated payload of one anomaly.incident event (see _incident_payload
    for the fields). explanation (R16-K10) is optional: why the incident's
    latest day fired, the object from src/explanation.py. It is left out when it
    is None, so events from before R16-K10 and callers without one look as they
    did.
    """

    payload = _incident_payload(**fields)

    if explanation is not None:
        payload["explanation"] = explain_shape.validate(explanation)

    return payload


def _check_shrinkage_numbers(numbers):
    """gap and the two on-hand numbers are whole units, gap_pct a share of expected."""

    for name in ("gap", "expected_on_hand", "actual_on_hand"):
        value = numbers[name]

        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must be an integer, 0 or more.")

    pct = numbers["gap_pct"]

    if isinstance(pct, bool) or not isinstance(pct, int | float) or not 0 <= pct <= 1:
        raise ValueError("gap_pct must be a number from 0 to 1.")


def _systemic_payload(
    *,
    incident_id,
    sku_id,
    warehouse_id,
    carrier,
    origin_city,
    scope,
    category,
    direction,
    classification,
    member_count,
    state,
    severity,
    first_seen,
    last_seen,
    anomaly_count,
):
    """The payload of a systemic incident (scope warehouse or category)."""

    if sku_id is not None or carrier or origin_city:
        raise ValueError("A systemic incident has no sku_id, carrier or origin city.")

    if scope not in SYSTEMIC_SCOPES:
        raise ValueError(
            f"A systemic incident's scope must be one of {SYSTEMIC_SCOPES}."
        )

    if scope == "warehouse":
        if category is not None or not WAREHOUSE_PATTERN.fullmatch(str(warehouse_id)):
            raise ValueError(
                "A warehouse incident needs a canonical warehouse_id and no category."
            )
    elif (
        warehouse_id is not None
        or not category
        or len(str(category)) > CATEGORY_MAX_LENGTH
    ):
        raise ValueError(
            f"A category incident needs a category (up to {CATEGORY_MAX_LENGTH} "
            "characters) and no warehouse_id."
        )

    if direction not in DIRECTIONS:
        raise ValueError(f"direction must be one of {DIRECTIONS}.")

    if classification not in CLASSIFICATIONS:
        raise ValueError(f"classification must be one of {CLASSIFICATIONS}.")

    if (
        isinstance(member_count, bool)
        or not isinstance(member_count, int)
        or member_count < 0
    ):
        raise ValueError("member_count must be an integer, 0 or more.")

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

    subject = (
        {"scope": scope, "warehouse_id": str(warehouse_id)}
        if scope == "warehouse"
        else {"scope": scope, "category": str(category)}
    )

    return {
        "incident_id": str(incident_id),
        **subject,
        "type": SYSTEMIC_TYPE,
        "direction": direction,
        "classification": classification,
        "member_count": member_count,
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
