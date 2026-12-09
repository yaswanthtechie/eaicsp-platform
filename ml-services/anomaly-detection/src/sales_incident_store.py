"""
Postgres tables of the sales anomaly incidents (schema `anomaly`).

Three tables, created by the Alembic migrations in alembic/versions/ (the
tables here are the same definitions, used for queries and by Alembic):

    incidents        one row per incident: key, state, severity, first and
                     last day, anomaly count, resolved_on
    incident_days    the anomaly days of each incident (a day is counted once)
    incident_events  one row per event: the full envelope, and its status
                     (pending = not delivered yet, published, skipped = too
                     old to publish)

The connection comes from the environment (ANOMALY_DATABASE_URL, see
.env.example). Nothing here reads files or opens a second state store; the
JSONL ledger is only for the anomaly.sales.detected events.
"""

import os

import sqlalchemy as sa
from sqlalchemy import MetaData

from . import config

metadata = MetaData(schema=config.INCIDENT_DB_SCHEMA)

SCHEMA = config.INCIDENT_DB_SCHEMA

incidents = sa.Table(
    "incidents",
    metadata,
    sa.Column("incident_id", sa.String(16), primary_key=True),
    # Sales incidents have a SKU and a warehouse. Shipment delay incidents
    # (R16-K4) have a carrier, or a lane (origin city + destination warehouse).
    sa.Column("sku_id", sa.String(32), nullable=True),
    sa.Column("warehouse_id", sa.String(32), nullable=True),
    sa.Column("carrier", sa.String(64), nullable=True),
    sa.Column("origin_city", sa.String(64), nullable=True),
    sa.Column("type", sa.String(16), nullable=False),
    sa.Column("state", sa.String(16), nullable=False),
    sa.Column("severity", sa.String(8), nullable=False),
    sa.Column("first_seen", sa.Date(), nullable=False),
    sa.Column("last_seen", sa.Date(), nullable=False),
    sa.Column("anomaly_count", sa.Integer(), nullable=False),
    sa.Column("resolved_on", sa.Date(), nullable=True),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint(
        "type in ('spike', 'drop', 'shipment_delay')", name="ck_incidents_type"
    ),
    sa.CheckConstraint(
        "state in ('open', 'updated', 'resolved')", name="ck_incidents_state"
    ),
    sa.CheckConstraint(
        "severity in ('low', 'medium', 'high')", name="ck_incidents_severity"
    ),
    sa.CheckConstraint("anomaly_count >= 1", name="ck_incidents_count"),
    sa.CheckConstraint("last_seen >= first_seen", name="ck_incidents_days"),
    sa.CheckConstraint(
        "(type in ('spike', 'drop') AND sku_id IS NOT NULL "
        "AND warehouse_id IS NOT NULL) "
        "OR (type = 'shipment_delay' AND (carrier IS NOT NULL "
        "OR (origin_city IS NOT NULL AND warehouse_id IS NOT NULL)))",
        name="ck_incidents_subject",
    ),
)
sa.Index(
    "ix_incidents_key",
    incidents.c.sku_id,
    incidents.c.warehouse_id,
    incidents.c.type,
    incidents.c.first_seen,
)
sa.Index(
    "ix_incidents_shipment_key",
    incidents.c.carrier,
    incidents.c.origin_city,
    incidents.c.warehouse_id,
    incidents.c.type,
    incidents.c.first_seen,
)
sa.Index("ix_incidents_state", incidents.c.state)

incident_days = sa.Table(
    "incident_days",
    metadata,
    sa.Column(
        "incident_id",
        sa.String(16),
        sa.ForeignKey(f"{SCHEMA}.incidents.incident_id", ondelete="CASCADE"),
        primary_key=True,
    ),
    sa.Column("day", sa.Date(), primary_key=True),
    sa.Column("severity", sa.String(8), nullable=False),
)

incident_events = sa.Table(
    "incident_events",
    metadata,
    sa.Column("event_id", sa.String(36), primary_key=True),
    sa.Column(
        "incident_id",
        sa.String(16),
        sa.ForeignKey(f"{SCHEMA}.incidents.incident_id", ondelete="CASCADE"),
        nullable=False,
    ),
    sa.Column("seq", sa.Integer(), nullable=False),
    sa.Column("event", sa.JSON(), nullable=False),
    sa.Column("status", sa.String(10), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
    sa.UniqueConstraint("incident_id", "seq", name="uq_incident_events_seq"),
    sa.CheckConstraint(
        "status in ('pending', 'published', 'skipped')",
        name="ck_incident_events_status",
    ),
)
sa.Index("ix_incident_events_status", incident_events.c.status)


class IncidentDatabaseNotConfigured(RuntimeError):
    """ANOMALY_DATABASE_URL is not set."""


def database_url(environ=None):
    """The connection URL from the environment; never from code."""

    url = (os.environ if environ is None else environ).get(config.INCIDENT_DATABASE_ENV)

    if not url:
        raise IncidentDatabaseNotConfigured(
            f"{config.INCIDENT_DATABASE_ENV} is not set; see .env.example."
        )

    return url


def make_engine(url=None):
    """An engine for the incident tables (url defaults to the environment)."""

    return sa.create_engine(url or database_url(), pool_pre_ping=True)


# ---------------------------------------------------------------------
# queries (every function takes an open connection: one transaction per run)
# ---------------------------------------------------------------------


def lock_for_run(conn):
    """One job at a time changes incident state (Postgres advisory lock)."""

    if conn.dialect.name == "postgresql":
        conn.execute(sa.text("SELECT pg_advisory_xact_lock(:key)"), {"key": 4010001})


def is_empty(conn, types=None):
    """No incident yet (of these types, when given)."""

    query = sa.select(sa.func.count()).select_from(incidents)

    if types is not None:
        query = query.where(incidents.c.type.in_(types))

    return conn.execute(query).scalar() == 0


def latest_incident(
    conn, sku_id, warehouse_id, incident_type, carrier=None, origin_city=None
):
    """
    The most recent incident of one key, or None. A key is the SKU and
    warehouse of a sales incident, or the carrier / origin city / warehouse of
    a shipment delay incident; the parts a key does not have are None.
    """

    row = (
        conn.execute(
            sa.select(incidents)
            .where(
                incidents.c.sku_id == sku_id,
                incidents.c.warehouse_id == warehouse_id,
                incidents.c.carrier == carrier,
                incidents.c.origin_city == origin_city,
                incidents.c.type == incident_type,
            )
            .order_by(incidents.c.first_seen.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )

    return dict(row) if row else None


def unresolved_incidents(conn, types=None):
    """Incidents not resolved yet (of these types, when given)."""

    query = sa.select(incidents).where(incidents.c.state != "resolved")

    if types is not None:
        query = query.where(incidents.c.type.in_(types))

    rows = conn.execute(query.order_by(incidents.c.incident_id)).mappings()

    return [dict(row) for row in rows]


def get_incident(conn, incident_id):
    row = (
        conn.execute(sa.select(incidents).where(incidents.c.incident_id == incident_id))
        .mappings()
        .first()
    )

    return dict(row) if row else None


def insert_incident(conn, values):
    conn.execute(sa.insert(incidents).values(**values))


def update_incident(conn, incident_id, values):
    conn.execute(
        sa.update(incidents)
        .where(incidents.c.incident_id == incident_id)
        .values(**values)
    )


def add_day(conn, incident_id, day, severity):
    conn.execute(
        sa.insert(incident_days).values(
            incident_id=incident_id, day=day, severity=severity
        )
    )


def last_event(conn, incident_id):
    row = (
        conn.execute(
            sa.select(incident_events)
            .where(incident_events.c.incident_id == incident_id)
            .order_by(incident_events.c.seq.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )

    return dict(row) if row else None


def insert_event(conn, values):
    conn.execute(sa.insert(incident_events).values(**values))


def pending_events(conn):
    """Events created but not delivered yet, oldest first."""

    rows = conn.execute(
        sa.select(incident_events)
        .where(incident_events.c.status == "pending")
        .order_by(
            incident_events.c.created_at,
            incident_events.c.incident_id,
            incident_events.c.seq,
        )
    ).mappings()

    return [dict(row) for row in rows]


def mark_event(conn, event_id, status, published_at=None):
    conn.execute(
        sa.update(incident_events)
        .where(incident_events.c.event_id == event_id)
        .values(status=status, published_at=published_at)
    )
