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
* Stock shrinkage (R16-K9, type shrinkage) uses the sales lifecycle for the
  flagged days of src/stock_shrinkage.py: an incident is the flagged days of
  one SKU at one warehouse. A flag is dated the end snapshot of its window; the
  numbers are the SHRINKAGE_INCIDENT_* ones in src/config.py (days between
  snapshots). The incident and each of its days carry gap, gap_pct,
  expected_on_hand and actual_on_hand (the incident: those of its latest day).
* Shipment delays (R16-K4) use the same lifecycle with type shipment_delay:
  an incident is the flagged weeks of one carrier, or of one lane (origin
  city and destination warehouse); the flag is dated the Monday of its week,
  and the gap, resolve and cooldown numbers are the SHIPMENT_INCIDENT_* ones in
  src/config.py (days, in whole weeks). Sales and shipment incidents never
  resolve each other: a run only resolves incidents of its own family.
* Systemic incidents (R16-K6, type systemic) group the days on which a whole
  warehouse or category moved together (src/systemic_anomaly.py): an incident is
  the systemic days of one warehouse, or one category, in one direction (spike
  or drop). The SKU anomaly days such a day covers are still stored, as days of
  their own SKU incidents, with a link to the systemic incident
  (incident_days.systemic_incident_id); an event is only made for a SKU
  incident when it has a day that no systemic incident covers (an incident
  that was announced is always told when it resolves). The numbers are the
  sales ones, with no cooldown (SYSTEMIC_INCIDENT_COOLDOWN_DAYS). A covered
  SKU day is never held back by the SKU cooldown either: it sends no alert, so
  it is stored.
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
from typing import Any, NamedTuple

from . import config
from . import explanation as explain_shape
from . import sales_incident_store as store
from .sales_anomaly_events import SKU_PATTERN, WAREHOUSE_PATTERN
from .sales_incident_events import (
    CATEGORY_MAX_LENGTH,
    CLASSIFICATIONS,
    DIRECTIONS,
    SALES_TYPES,
    SHIPMENT_TYPE,
    SHRINKAGE_TYPE,
    SYSTEMIC_SCOPES,
    SYSTEMIC_TYPE,
    build_incident_event,
    incident_payload,
    make_incident_id,
)

log = logging.getLogger("sales_incidents")

SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2}

SALES = "sales"
SHIPMENT = "shipment"
SYSTEMIC = "systemic"
SHRINKAGE = "shrinkage"

# The incident types of each family. A run only touches its own family.
FAMILY_TYPES = {
    SALES: SALES_TYPES,
    SHIPMENT: (SHIPMENT_TYPE,),
    SYSTEMIC: (SYSTEMIC_TYPE,),
    SHRINKAGE: (SHRINKAGE_TYPE,),
}

# The numbers a shrinkage day carries (incident_days and, for the latest day,
# incidents).
SHRINKAGE_FIELDS = ("gap", "gap_pct", "expected_on_hand", "actual_on_hand")

REASON_MAX_LENGTH = 255


class Row(NamedTuple):
    """One anomaly day ready to be stored."""

    # (sku, warehouse, type, carrier, origin_city, scope, category, direction)
    key: tuple
    day: date
    severity: str
    # The systemic incident that covers a SKU anomaly day, or None.
    link: str | None = None
    # member_count, classification and reason of a systemic day.
    detail: dict[str, Any] | None = None
    # Why the day fired (src/explanation.py), or None (a caller from before R16-K10).
    explanation: dict[str, Any] | None = None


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


def shrinkage_settings():
    """Grouping, resolve and cooldown numbers for shrinkage (days between snapshots)."""

    return IncidentSettings(
        max_gap_days=config.SHRINKAGE_INCIDENT_MAX_GAP_DAYS,
        resolve_after_days=config.SHRINKAGE_INCIDENT_RESOLVE_AFTER_DAYS,
        cooldown_days=config.SHRINKAGE_INCIDENT_COOLDOWN_DAYS,
    )


def systemic_settings():
    """Grouping, resolve and cooldown numbers for systemic incidents (days)."""

    return IncidentSettings(
        cooldown_days=config.SYSTEMIC_INCIDENT_COOLDOWN_DAYS,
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
        scope=incident.get("scope"),
        category=incident.get("category"),
        direction=incident.get("direction"),
        classification=incident.get("classification"),
        member_count=incident.get("member_count"),
        gap=incident.get("gap"),
        gap_pct=incident.get("gap_pct"),
        expected_on_hand=incident.get("expected_on_hand"),
        actual_on_hand=incident.get("actual_on_hand"),
        explanation=incident.get("explanation"),
    )


def _clean(value):
    """A text value, or None for an empty / missing one."""

    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None

    text = str(value).strip()

    if text in ("<NA>", "nan", "NaN", "None"):
        return None

    return text or None


def _why(row, require, bad):
    """
    (True, explanation or None) for a usable explanation, (False, None) for a
    row that must be skipped: the explanation is not valid, or it is missing
    while require is set (R16-K10: nothing is stored without one). The row is
    added to bad.
    """

    try:
        value = explain_shape.loads(getattr(row, "explanation", None))
    except ValueError:
        bad.append(row)

        return False, None

    if value is None and require:
        bad.append(row)

        return False, None

    return True, value


def _shipment_rows(anomalies, require=False, bad=None):
    """
    Flagged weeks as Rows with key = (None, warehouse, type, carrier,
    origin_city, ...), in key and day order, and the number of rows skipped
    because they cannot be an incident: a carrier incident needs a carrier, a
    lane incident an origin city and a canonical warehouse (WH-...).
    """

    rows, skipped = [], 0
    bad = [] if bad is None else bad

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

        ok, why = _why(row, require, bad)

        if not ok:
            continue

        rows.append(
            Row(
                (None, warehouse, SHIPMENT_TYPE, carrier, origin, None, None, None),
                _as_date(row.date),
                str(row.severity),
                explanation=why,
            )
        )

    rows.sort(key=lambda r: (tuple("" if x is None else x for x in r.key), r.day))

    return rows, skipped


def _rows(anomalies, require=False, bad=None):
    """
    Anomaly days as Rows with key = (sku, warehouse, type, ...), in key and day
    order, and the number of rows skipped because their ids are not canonical
    (SKU-... and WH-..., the same rule as the anomaly.sales.detected events).
    A day the systemic pass covers has the id of its systemic incident in the
    column systemic_incident_id.
    """

    rows, skipped = [], 0
    bad = [] if bad is None else bad

    for row in anomalies.itertuples():
        if not (
            SKU_PATTERN.fullmatch(str(row.product))
            and WAREHOUSE_PATTERN.fullmatch(str(row.warehouse))
        ):
            skipped += 1
            continue

        ok, why = _why(row, require, bad)

        if not ok:
            continue

        rows.append(
            Row(
                (
                    str(row.product),
                    str(row.warehouse),
                    str(row.direction),
                    None,
                    None,
                    None,
                    None,
                    None,
                ),
                _as_date(row.date),
                str(row.severity),
                link=_clean(getattr(row, "systemic_incident_id", None)),
                explanation=why,
            )
        )

    return sorted(rows, key=lambda r: (*r.key[:3], r.day)), skipped


def _whole_units(value):
    """An int for a whole number (int, float or numpy), None for anything else."""

    if value is None or isinstance(value, bool):
        return None

    try:
        number = float(value)
    except (TypeError, ValueError):
        return None

    if not math.isfinite(number) or number != int(number) or number < 0:
        return None

    return int(number)


def _shrinkage_rows(anomalies, require=False, bad=None):
    """
    Flagged shrinkage days as Rows with key = (sku, warehouse, shrinkage, ...),
    in key and day order, and the number of rows skipped: ids that are not
    canonical (SKU-..., WH-..., as for sales incidents), or numbers that are not
    usable (gap, expected and actual on hand are whole units, gap_pct is from 0
    to 1).
    """

    rows, skipped = [], 0
    bad = [] if bad is None else bad

    for row in anomalies.itertuples():
        numbers = {
            "gap": _whole_units(getattr(row, "gap", None)),
            "expected_on_hand": _whole_units(getattr(row, "expected", None)),
            "actual_on_hand": _whole_units(getattr(row, "actual", None)),
        }

        try:
            pct = float(getattr(row, "gap_pct", None))
        except (TypeError, ValueError):
            pct = math.nan

        valid = (
            SKU_PATTERN.fullmatch(str(row.product)) is not None
            and WAREHOUSE_PATTERN.fullmatch(str(row.warehouse)) is not None
            and all(v is not None for v in numbers.values())
            and 0 <= pct <= 1
            and str(row.severity) in SEVERITY_RANK
        )

        if not valid:
            skipped += 1
            continue

        ok, why = _why(row, require, bad)

        if not ok:
            continue

        rows.append(
            Row(
                (
                    str(row.product),
                    str(row.warehouse),
                    SHRINKAGE_TYPE,
                    None,
                    None,
                    None,
                    None,
                    None,
                ),
                _as_date(row.date),
                str(row.severity),
                detail={**numbers, "gap_pct": round(pct, 4)},
                explanation=why,
            )
        )

    return sorted(rows, key=lambda r: (*r.key[:3], r.day)), skipped


def _systemic_rows(anomalies, require=False, bad=None):
    """
    Systemic days as Rows with key = (None, warehouse, systemic, None, None,
    scope, category, direction), in key and day order, and the number skipped
    because they cannot be an incident (unknown scope, direction or
    classification, a warehouse that is not canonical, or a category that is
    empty or longer than CATEGORY_MAX_LENGTH).
    """

    rows, skipped = [], 0
    bad = [] if bad is None else bad

    for row in anomalies.itertuples():
        scope = _clean(getattr(row, "scope", None))
        warehouse = _clean(getattr(row, "warehouse", None))
        category = _clean(getattr(row, "category", None))
        direction = _clean(getattr(row, "direction", None))
        classification = _clean(getattr(row, "classification", None))
        count = getattr(row, "member_count", None)

        if scope == "warehouse":
            valid = (
                warehouse is not None
                and WAREHOUSE_PATTERN.fullmatch(warehouse) is not None
            )
            category = None
        elif scope == "category":
            valid = category is not None and len(category) <= CATEGORY_MAX_LENGTH
            warehouse = None
        else:
            valid = False

        valid = (
            valid
            and scope in SYSTEMIC_SCOPES
            and direction in DIRECTIONS
            and classification in CLASSIFICATIONS
            and count is not None
            and not (isinstance(count, float) and math.isnan(count))
        )

        if not valid:
            skipped += 1
            continue

        ok, why = _why(row, require, bad)

        if not ok:
            continue

        reason = _clean(getattr(row, "reason", None))
        rows.append(
            Row(
                (
                    None,
                    warehouse,
                    SYSTEMIC_TYPE,
                    None,
                    None,
                    scope,
                    category,
                    direction,
                ),
                _as_date(row.date),
                str(row.severity),
                detail={
                    "member_count": int(count),
                    "classification": classification,
                    "reason": reason[:REASON_MAX_LENGTH] if reason else None,
                },
                explanation=why,
            )
        )

    rows.sort(key=lambda r: (tuple("" if x is None else x for x in r.key), r.day))

    return rows, skipped


def apply_anomalies(
    conn,
    anomalies,
    as_of,
    settings=None,
    now=None,
    family=SALES,
    require_explanation=False,
):
    """
    Update the incident tables from the anomaly days of one run.

    anomalies: rows with product, warehouse, direction, date and severity (the
    flagged days of detect()); for family="shipment" rows with carrier,
    origin_city, warehouse, date and severity (the flagged weeks of
    src/shipment_delay.py); for family="systemic" rows with scope, warehouse,
    category, direction, date, severity, classification, member_count and
    reason (the systemic days of src/systemic_anomaly.py); for family="shrinkage"
    rows with product, warehouse, date, severity, gap, gap_pct, expected and
    actual (the flagged days of src/stock_shrinkage.py). For family="sales"
    a column systemic_incident_id links the days a systemic incident covers.
    as_of: the last day of the data; incidents quiet
    for INCIDENT_RESOLVE_AFTER_DAYS days up to it are resolved. Only
    incidents of the same family are resolved.

    Each row may carry an explanation (a JSON text from src/explanation.py,
    R16-K10). It is stored with the day, and the incident keeps the one of its
    latest day. A row with an explanation that is not valid is never stored; it
    is counted in skipped_explanations. With require_explanation, which every
    detector job sets, a row without one is skipped the same way, so no anomaly
    is stored or published without a reason.

    Returns (summary, touched): counts for the run summary, and the ids of the
    incidents that changed (their events are made by make_events()).
    """

    if family not in FAMILY_TYPES:
        raise ValueError(f"family must be one of {sorted(FAMILY_TYPES)}.")

    settings = (
        settings
        or {
            SHIPMENT: shipment_settings,
            SYSTEMIC: systemic_settings,
            SHRINKAGE: shrinkage_settings,
        }.get(family, IncidentSettings)()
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
        "skipped_explanations": 0,
    }
    bad = []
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
        rows, summary["skipped_ids"] = _shipment_rows(
            anomalies, require_explanation, bad
        )
    elif family == SYSTEMIC:
        rows, summary["skipped_ids"] = _systemic_rows(
            anomalies, require_explanation, bad
        )
    elif family == SHRINKAGE:
        rows, summary["skipped_ids"] = _shrinkage_rows(
            anomalies, require_explanation, bad
        )
    else:
        rows, summary["skipped_ids"] = _rows(anomalies, require_explanation, bad)

    summary["skipped_explanations"] = len(bad)

    if bad:
        log.warning(
            "%d %s anomalies have no valid explanation and were not stored.",
            len(bad),
            family,
        )

    for row in rows:
        key, day, severity = row.key, row.day, row.severity
        sku, warehouse, kind, carrier, origin, scope, category, direction = key
        detail = row.detail or {}
        day_extra = (
            {"systemic_incident_id": row.link} if row.link is not None else dict(detail)
        )
        # The reason of the day (R16-K10); also for a day a systemic incident covers.
        day_extra["explanation"] = row.explanation

        if key not in keys:
            keys[key] = store.latest_incident(
                conn,
                sku,
                warehouse,
                kind,
                carrier=carrier,
                origin_city=origin,
                scope=scope,
                category=category,
                direction=direction,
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
                # What the incident says now: why its latest day fired.
                "explanation": row.explanation,
            }

            if SEVERITY_RANK[severity] > SEVERITY_RANK[current["severity"]]:
                values["severity"] = severity

            if kind == SYSTEMIC_TYPE:
                # What the incident says now: its latest day.
                values["classification"] = detail["classification"]
                values["member_count"] = detail["member_count"]

            if kind == SHRINKAGE_TYPE:
                # What the incident says now: the numbers of its latest day.
                values.update({name: detail[name] for name in SHRINKAGE_FIELDS})

            current.update(values)
            store.update_incident(conn, current["incident_id"], values)
            store.add_day(conn, current["incident_id"], day, severity, **day_extra)
            touched.add(current["incident_id"])
            updated_ids.add(current["incident_id"])
            continue

        # A new incident, unless the key is cooling down. A day a systemic
        # incident covers sends no alert, so the cooldown (which only keeps
        # alerts down) does not apply and the day stays stored and queryable.
        if (
            row.link is None
            and current is not None
            and current["state"] == "resolved"
            and severity != "high"
            and (day - current["resolved_on"]).days < settings.cooldown_days
        ):
            summary["suppressed_by_cooldown"] += 1
            continue

        incident = {
            "incident_id": make_incident_id(
                sku,
                warehouse,
                kind,
                day,
                carrier=carrier,
                origin_city=origin,
                scope=scope,
                category=category,
                direction=direction,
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
            "explanation": row.explanation,
            "created_at": now,
            "updated_at": now,
        }

        if kind == SYSTEMIC_TYPE:
            incident.update(
                {
                    "scope": scope,
                    "category": category,
                    "direction": direction,
                    "classification": detail["classification"],
                    "member_count": detail["member_count"],
                }
            )

        if kind == SHRINKAGE_TYPE:
            incident.update({name: detail[name] for name in SHRINKAGE_FIELDS})

        store.insert_incident(conn, incident)
        store.add_day(conn, incident["incident_id"], day, severity, **day_extra)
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
    its last one. Returns {"created": n, "skipped": n, "covered": n} (covered:
    no event, because every new day of the SKU incident is covered by a
    systemic incident).

    With last_days, an incident that was never announced and whose last day is
    older than the last last_days days of the data gets its event recorded as
    skipped (never sent).
    """

    now = now or datetime.now(UTC)
    cutoff = None

    if last_days is not None and as_of is not None:
        cutoff = _as_date(as_of) - timedelta(days=last_days - 1)

    counts = {"created": 0, "skipped": 0, "covered": 0}

    for incident_id in sorted(touched):
        incident = store.get_incident(conn, incident_id)
        previous = store.last_event(conn, incident_id)
        payload = _snapshot(incident, announced=previous is not None)

        if previous is not None and previous["event"]["payload"] == payload:
            continue

        # A SKU incident whose new days are all covered by a systemic incident
        # gets no event: the systemic incident is the alert. An incident that
        # was announced is still told when it resolves.
        if incident["type"] in SALES_TYPES and (
            previous is None or payload["state"] != "resolved"
        ):
            after = (
                date.fromisoformat(previous["event"]["payload"]["last_seen"])
                if previous is not None
                else None
            )

            if store.uncovered_days_after(conn, incident_id, after) == 0:
                counts["covered"] += 1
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


def systemic_links(conn, systemic):
    """
    The systemic incident of every systemic day: {(scope, group, direction,
    day): incident_id}, where group is the warehouse of a warehouse day and the
    category of a category day. A day that is not stored (it is older than
    its incident's last day and was not one of its days) has no entry.
    """

    links = {}

    for row in systemic.itertuples():
        warehouse = row.warehouse if row.scope == "warehouse" else None
        category = row.category if row.scope == "category" else None
        day = _as_date(row.date)
        found = store.systemic_incident_on(
            conn, row.scope, warehouse, category, row.direction, day
        )

        if found is not None:
            links[(row.scope, warehouse or category, row.direction, day)] = found

    return links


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
    require_explanation=False,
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
                conn,
                anomalies,
                as_of,
                settings,
                now,
                family=family,
                require_explanation=require_explanation,
            )
            counts = make_events(conn, touched, last_days, as_of, now)
            waiting = len(store.pending_events(conn))

            if family == SYSTEMIC:
                # Read inside the transaction, so a dry run knows the ids too.
                summary["links"] = systemic_links(conn, anomalies)
        except Exception:
            transaction.rollback()
            raise

        if dry_run:
            transaction.rollback()
        else:
            transaction.commit()

    summary["events_created"] = counts["created"]
    summary["events_skipped_old"] = counts["skipped"]
    summary["events_withheld_covered"] = counts["covered"]
    summary["events_carried_over"] = waiting - counts["created"]
    summary["events_sent"] = 0

    if not dry_run and publisher is not None:
        summary["events_sent"] = publish_pending(engine, publisher)

    return summary
