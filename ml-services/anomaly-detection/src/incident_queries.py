"""
Read-only queries over the anomaly and incident history (R16-K5).

Used by the query API (src/query_routes.py). The batch jobs write the tables
(src/sales_incident_store.py); this module only reads them, and is built so a
read can never get in the way of a job:

* its own engine and small connection pool (not the batch job's);
* every read is one read-only snapshot transaction (REPEATABLE READ, READ ONLY
  on Postgres), so the page and its total agree and nothing is locked: no row
  locks, no FOR UPDATE, no advisory lock (the jobs take that one);
* a statement timeout and a lock timeout, so a slow read is stopped instead of
  piling up;
* parameterized queries built with SQLAlchemy Core; filter values are never
  put into SQL text.
"""

import threading
from datetime import UTC

import sqlalchemy as sa

from . import config
from . import explanation as explain_shape
from .anomaly_ids import make_anomaly_id
from .sales_incident_store import (
    IncidentDatabaseNotConfigured,
    incident_days,
    incidents,
)

STATES = ("open", "updated", "resolved")
TYPES = ("spike", "drop", "shipment_delay", "systemic", "shrinkage")
SEVERITIES = ("low", "medium", "high")

_engine = None
_lock = threading.Lock()


def database_url(environ=None):
    """ANOMALY_API_DATABASE_URL, else ANOMALY_DATABASE_URL; never from code."""

    import os

    environ = os.environ if environ is None else environ
    url = environ.get(config.QUERY_API_DATABASE_ENV) or environ.get(
        config.INCIDENT_DATABASE_ENV
    )

    if not url:
        raise IncidentDatabaseNotConfigured(
            f"{config.QUERY_API_DATABASE_ENV} or {config.INCIDENT_DATABASE_ENV} "
            "is not set; see .env.example."
        )

    return url


def make_read_engine(url=None):
    """An engine for reading: a small pool of its own."""

    url = url or database_url()
    pool = (
        {}
        if url.startswith("sqlite")
        else {
            "pool_size": config.QUERY_API_POOL_SIZE,
            "max_overflow": config.QUERY_API_MAX_OVERFLOW,
        }
    )

    return sa.create_engine(url, pool_pre_ping=True, **pool)


def get_read_engine():
    """The shared reading engine, made on first use."""

    global _engine

    with _lock:
        if _engine is None:
            _engine = make_read_engine()

        return _engine


def close_read_engine():
    global _engine

    with _lock:
        if _engine is not None:
            _engine.dispose()
            _engine = None


class ReadSnapshot:
    """One read-only snapshot transaction: `with ReadSnapshot(engine) as conn`."""

    def __init__(self, engine):
        self.engine = engine
        self.conn = None

    def __enter__(self):
        self.conn = self.engine.connect()

        try:
            if self.conn.dialect.name == "postgresql":
                # First statement of the transaction.
                self.conn.execute(
                    sa.text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                )
                for name, milliseconds in (
                    ("statement_timeout", config.QUERY_API_STATEMENT_TIMEOUT_MS),
                    ("lock_timeout", config.QUERY_API_LOCK_TIMEOUT_MS),
                ):
                    self.conn.execute(
                        sa.text("SELECT set_config(:name, :value, true)"),
                        {"name": name, "value": str(milliseconds)},
                    )
        except Exception:
            self.conn.close()
            raise

        return self.conn

    def __exit__(self, *exc):
        # Nothing was written: roll back (also releases the snapshot).
        self.conn.rollback()
        self.conn.close()


def _scope(row):
    """carrier or lane (shipment delay), warehouse or category (systemic)."""

    if row["type"] == "systemic":
        return row["scope"]

    if row["type"] != "shipment_delay":
        return None

    return "lane" if row["origin_city"] else "carrier"


def _utc(value):
    """A timestamp as UTC (a database that drops the zone gives it back)."""

    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)

    return value


def _why(value):
    """The stored explanation as an object, or None (a row from before R16-K10)."""

    try:
        return explain_shape.loads(value)
    except ValueError:
        # Not an explanation we know: show none rather than fail the whole page.
        return None


def _incident(row):
    return {
        "incident_id": row["incident_id"],
        "type": row["type"],
        "state": row["state"],
        "severity": row["severity"],
        "scope": _scope(row),
        "sku_id": row["sku_id"],
        "warehouse_id": row["warehouse_id"],
        "carrier": row["carrier"],
        "origin_city": row["origin_city"],
        "category": row["category"],
        "direction": row["direction"],
        "classification": row["classification"],
        "member_count": row["member_count"],
        "gap": row["gap"],
        "gap_pct": row["gap_pct"],
        "expected_on_hand": row["expected_on_hand"],
        "actual_on_hand": row["actual_on_hand"],
        "explanation": _why(row["explanation"]),
        "first_seen": row["first_seen"],
        "last_seen": row["last_seen"],
        "anomaly_count": row["anomaly_count"],
        "resolved_on": row["resolved_on"],
        "created_at": _utc(row["created_at"]),
        "updated_at": _utc(row["updated_at"]),
    }


def _equal(column, value):
    return column == value


def list_anomalies(
    engine,
    *,
    type=None,
    sku_id=None,
    warehouse_id=None,
    severity=None,
    date_from=None,
    date_to=None,
    category=None,
    systemic_incident_id=None,
    limit=config.QUERY_API_DEFAULT_LIMIT,
    offset=0,
):
    """
    The stored anomaly days, newest first (then incident id), as
    {"items": [...], "total": n}. severity is the severity of the day. Filters
    that are None are not applied; type, sku_id, warehouse_id and category are
    those of the incident the day belongs to. systemic_incident_id (R16-K6)
    gives the SKU anomaly days that systemic incident covers: the alerts that
    were not sent on their own.
    """

    conditions = []

    for column, value in (
        (incidents.c.type, type),
        (incidents.c.sku_id, sku_id),
        (incidents.c.warehouse_id, warehouse_id),
        (incidents.c.category, category),
        (incident_days.c.systemic_incident_id, systemic_incident_id),
        (incident_days.c.severity, severity),
    ):
        if value is not None:
            conditions.append(_equal(column, value))

    if date_from is not None:
        conditions.append(incident_days.c.day >= date_from)

    if date_to is not None:
        conditions.append(incident_days.c.day <= date_to)

    source = incident_days.join(
        incidents, incident_days.c.incident_id == incidents.c.incident_id
    )
    query = (
        sa.select(
            incident_days.c.incident_id,
            incident_days.c.day,
            incident_days.c.severity,
            incident_days.c.systemic_incident_id,
            incident_days.c.member_count,
            incident_days.c.classification,
            incident_days.c.reason,
            incident_days.c.gap,
            incident_days.c.gap_pct,
            incident_days.c.expected_on_hand,
            incident_days.c.actual_on_hand,
            incident_days.c.explanation,
            incidents.c.type,
            incidents.c.scope,
            incidents.c.sku_id,
            incidents.c.warehouse_id,
            incidents.c.carrier,
            incidents.c.origin_city,
            incidents.c.category,
            incidents.c.direction,
        )
        .select_from(source)
        .where(*conditions)
        .order_by(incident_days.c.day.desc(), incident_days.c.incident_id)
        .limit(limit)
        .offset(offset)
    )
    count = sa.select(sa.func.count()).select_from(source).where(*conditions)

    with ReadSnapshot(engine) as conn:
        total = conn.execute(count).scalar()
        rows = conn.execute(query).mappings().all()

    return {
        "items": [
            {
                "anomaly_id": make_anomaly_id(row["incident_id"], row["day"]),
                "incident_id": row["incident_id"],
                "type": row["type"],
                "scope": _scope(row),
                "sku_id": row["sku_id"],
                "warehouse_id": row["warehouse_id"],
                "carrier": row["carrier"],
                "origin_city": row["origin_city"],
                "category": row["category"],
                "direction": row["direction"],
                "day": row["day"],
                "severity": row["severity"],
                "systemic_incident_id": row["systemic_incident_id"],
                "member_count": row["member_count"],
                "classification": row["classification"],
                "reason": row["reason"],
                "gap": row["gap"],
                "gap_pct": row["gap_pct"],
                "expected_on_hand": row["expected_on_hand"],
                "actual_on_hand": row["actual_on_hand"],
                "explanation": _why(row["explanation"]),
            }
            for row in rows
        ],
        "total": total,
    }


def list_incidents(
    engine,
    *,
    state=None,
    type=None,
    severity=None,
    sku_id=None,
    warehouse_id=None,
    category=None,
    limit=config.QUERY_API_DEFAULT_LIMIT,
    offset=0,
):
    """
    The incidents, open ones first: incidents not resolved yet (state open or
    updated) come before resolved ones, and inside each group the one seen
    last comes first (then the one that started last, then the id).
    Returns {"items": [...], "total": n}.
    """

    conditions = []

    for column, value in (
        (incidents.c.state, state),
        (incidents.c.type, type),
        (incidents.c.severity, severity),
        (incidents.c.sku_id, sku_id),
        (incidents.c.warehouse_id, warehouse_id),
        (incidents.c.category, category),
    ):
        if value is not None:
            conditions.append(_equal(column, value))

    resolved_last = sa.case((incidents.c.state == "resolved", 1), else_=0)
    query = (
        sa.select(incidents)
        .where(*conditions)
        .order_by(
            resolved_last,
            incidents.c.last_seen.desc(),
            incidents.c.first_seen.desc(),
            incidents.c.incident_id,
        )
        .limit(limit)
        .offset(offset)
    )
    count = sa.select(sa.func.count()).select_from(incidents).where(*conditions)

    with ReadSnapshot(engine) as conn:
        total = conn.execute(count).scalar()
        rows = conn.execute(query).mappings().all()

    return {"items": [_incident(row) for row in rows], "total": total}


def get_incident(engine, incident_id):
    """
    One incident with its anomaly days (newest first), or None when there is
    no such incident.
    """

    with ReadSnapshot(engine) as conn:
        row = (
            conn.execute(
                sa.select(incidents).where(incidents.c.incident_id == incident_id)
            )
            .mappings()
            .first()
        )

        if row is None:
            return None

        days = (
            conn.execute(
                sa.select(
                    incident_days.c.day,
                    incident_days.c.severity,
                    incident_days.c.systemic_incident_id,
                    incident_days.c.member_count,
                    incident_days.c.classification,
                    incident_days.c.reason,
                    incident_days.c.gap,
                    incident_days.c.gap_pct,
                    incident_days.c.expected_on_hand,
                    incident_days.c.actual_on_hand,
                    incident_days.c.explanation,
                )
                .where(incident_days.c.incident_id == incident_id)
                .order_by(incident_days.c.day.desc())
            )
            .mappings()
            .all()
        )

    detail = _incident(row)
    detail["anomalies"] = [
        {
            "anomaly_id": make_anomaly_id(incident_id, day["day"]),
            "day": day["day"],
            "severity": day["severity"],
            "systemic_incident_id": day["systemic_incident_id"],
            "member_count": day["member_count"],
            "classification": day["classification"],
            "reason": day["reason"],
            "gap": day["gap"],
            "gap_pct": day["gap_pct"],
            "expected_on_hand": day["expected_on_hand"],
            "actual_on_hand": day["actual_on_hand"],
            "explanation": _why(day["explanation"]),
        }
        for day in days
    ]

    return detail
