"""
Feedback labels on anomalies (R16-K7), in the Postgres schema `anomaly`.

    feedback           the current label of each anomaly (one row per anomaly)
    feedback_history   every version of every label

An anomaly is one stored anomaly day (its id: src/anomaly_ids.py). A label also
keeps what it was about (incident, day, type, SKU, warehouse), with no foreign
key to the incident tables: rebuilding those never deletes what planners typed.

Writes use their own engine with a lock and a statement timeout, never the
read-only engine of src/incident_queries.py.
"""

import os
import threading
from datetime import UTC, datetime

import sqlalchemy as sa

from . import config
from . import sales_incident_store as store
from .anomaly_ids import parse_anomaly_id
from .incident_queries import ReadSnapshot

# The two-number advisory lock space; the batch jobs use the one-number one.
_LOCK_SPACE = 4930

SALES_TYPES = ("spike", "drop")
DETECTORS = ("sales", "shipment_delay", "systemic", "shrinkage")


def _label_check(name):
    values = ", ".join(f"'{label}'" for label in config.FEEDBACK_LABELS)

    return sa.CheckConstraint(f"label in ({values})", name=name)


feedback = sa.Table(
    "feedback",
    store.metadata,
    sa.Column("anomaly_id", sa.String(25), primary_key=True),
    sa.Column("incident_id", sa.String(16), nullable=False),
    sa.Column("day", sa.Date(), nullable=False),
    sa.Column("incident_type", sa.String(16), nullable=False),
    sa.Column("sku_id", sa.String(32), nullable=True),
    sa.Column("warehouse_id", sa.String(32), nullable=True),
    sa.Column("label", sa.String(16), nullable=False),
    sa.Column("note", sa.String(config.FEEDBACK_NOTE_MAX_LENGTH), nullable=True),
    sa.Column(
        "labelled_by",
        sa.String(config.FEEDBACK_LABELLED_BY_MAX_LENGTH),
        nullable=False,
    ),
    sa.Column("service", sa.String(64), nullable=True),
    sa.Column("revision", sa.Integer(), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    _label_check("ck_feedback_label"),
)

feedback_history = sa.Table(
    "feedback_history",
    store.metadata,
    sa.Column(
        "anomaly_id",
        sa.String(25),
        sa.ForeignKey(f"{store.SCHEMA}.feedback.anomaly_id", ondelete="CASCADE"),
        primary_key=True,
    ),
    sa.Column("revision", sa.Integer(), primary_key=True, autoincrement=False),
    sa.Column("label", sa.String(16), nullable=False),
    sa.Column("note", sa.String(config.FEEDBACK_NOTE_MAX_LENGTH), nullable=True),
    sa.Column(
        "labelled_by",
        sa.String(config.FEEDBACK_LABELLED_BY_MAX_LENGTH),
        nullable=False,
    ),
    sa.Column("service", sa.String(64), nullable=True),
    sa.Column("labelled_at", sa.DateTime(timezone=True), nullable=False),
    _label_check("ck_feedback_history_label"),
)


# ---------------------------------------------------------------------
# writing
# ---------------------------------------------------------------------

_engine = None
_lock = threading.Lock()


def database_url(environ=None):
    environ = os.environ if environ is None else environ
    url = environ.get(config.FEEDBACK_DATABASE_ENV) or environ.get(
        config.INCIDENT_DATABASE_ENV
    )

    if not url:
        raise store.IncidentDatabaseNotConfigured(
            f"{config.FEEDBACK_DATABASE_ENV} or {config.INCIDENT_DATABASE_ENV} "
            "is not set; see .env.example."
        )

    return url


def get_write_engine():
    """The shared writing engine, made on first use."""

    global _engine

    with _lock:
        if _engine is None:
            _engine = store.make_engine(database_url())

        return _engine


def _prepare(conn, anomaly_id):
    """Timeouts, and one writer at a time per anomaly (Postgres only)."""

    if conn.dialect.name != "postgresql":
        return

    for name, milliseconds in (
        ("statement_timeout", config.FEEDBACK_STATEMENT_TIMEOUT_MS),
        ("lock_timeout", config.FEEDBACK_LOCK_TIMEOUT_MS),
    ):
        conn.execute(
            sa.text("SELECT set_config(:name, :value, true)"),
            {"name": name, "value": str(milliseconds)},
        )

    conn.execute(
        sa.text("SELECT pg_advisory_xact_lock(:space, hashtext(:id))"),
        {"space": _LOCK_SPACE, "id": anomaly_id},
    )


def _utc(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def _current(row):
    return {
        "label": row["label"],
        "note": row["note"],
        "labelled_by": row["labelled_by"],
        "revision": row["revision"],
        "labelled_at": _utc(row["updated_at"]),
    }


def save_feedback(
    engine, anomaly_id, *, label, note, labelled_by, service=None, now=None
):
    """
    Set the current label of an anomaly and keep the change in the history, in
    one transaction. Returns None when there is no such anomaly, else
    {"created": bool, "changed": bool, "current": {...}}. Sending the label,
    note and labelled_by it already has changes nothing.
    """

    parsed = parse_anomaly_id(anomaly_id)

    if parsed is None:
        return None

    incident_id, day = parsed
    now = now or datetime.now(UTC)
    values = {"label": label, "note": note, "labelled_by": labelled_by}

    with engine.begin() as conn:
        _prepare(conn, anomaly_id)
        existing = (
            conn.execute(sa.select(feedback).where(feedback.c.anomaly_id == anomaly_id))
            .mappings()
            .first()
        )
        about = (
            conn.execute(
                sa.select(
                    store.incidents.c.type,
                    store.incidents.c.sku_id,
                    store.incidents.c.warehouse_id,
                )
                .select_from(
                    store.incident_days.join(
                        store.incidents,
                        store.incident_days.c.incident_id
                        == store.incidents.c.incident_id,
                    )
                )
                .where(
                    store.incident_days.c.incident_id == incident_id,
                    store.incident_days.c.day == day,
                )
            )
            .mappings()
            .first()
        )

        if about is None:
            return None

        if existing is not None and all(existing[k] == v for k, v in values.items()):
            return {"created": False, "changed": False, "current": _current(existing)}

        revision = 1 if existing is None else existing["revision"] + 1
        row = {**values, "service": service, "revision": revision, "updated_at": now}

        if existing is None:
            conn.execute(
                feedback.insert().values(
                    anomaly_id=anomaly_id,
                    incident_id=incident_id,
                    day=day,
                    incident_type=about["type"],
                    sku_id=about["sku_id"],
                    warehouse_id=about["warehouse_id"],
                    created_at=now,
                    **row,
                )
            )
        else:
            conn.execute(
                feedback.update()
                .where(feedback.c.anomaly_id == anomaly_id)
                .values(**row)
            )

        conn.execute(
            feedback_history.insert().values(
                anomaly_id=anomaly_id,
                revision=revision,
                service=service,
                labelled_at=now,
                **values,
            )
        )

    return {
        "created": existing is None,
        "changed": True,
        "current": {**values, "revision": revision, "labelled_at": _utc(now)},
    }


# ---------------------------------------------------------------------
# reading
# ---------------------------------------------------------------------


def get_feedback(engine, anomaly_id):
    """
    The current label and the history (newest first) of one anomaly, or None
    when the anomaly does not exist and was never labelled.
    """

    parsed = parse_anomaly_id(anomaly_id)

    if parsed is None:
        return None

    incident_id, day = parsed

    with ReadSnapshot(engine) as conn:
        current = (
            conn.execute(sa.select(feedback).where(feedback.c.anomaly_id == anomaly_id))
            .mappings()
            .first()
        )

        if current is None:
            exists = conn.execute(
                sa.select(sa.func.count())
                .select_from(store.incident_days)
                .where(
                    store.incident_days.c.incident_id == incident_id,
                    store.incident_days.c.day == day,
                )
            ).scalar()

            if not exists:
                return None

        history = (
            conn.execute(
                sa.select(feedback_history)
                .where(feedback_history.c.anomaly_id == anomaly_id)
                .order_by(feedback_history.c.revision.desc())
            )
            .mappings()
            .all()
        )

    return {
        "anomaly_id": anomaly_id,
        "current": None if current is None else _current(current),
        "history": [
            {
                "label": row["label"],
                "note": row["note"],
                "labelled_by": row["labelled_by"],
                "revision": row["revision"],
                "labelled_at": _utc(row["labelled_at"]),
            }
            for row in history
        ],
    }


def current_labels(engine):
    """Every current label as dicts (for the summary and the tuning job)."""

    with ReadSnapshot(engine) as conn:
        rows = conn.execute(
            sa.select(
                feedback.c.anomaly_id,
                feedback.c.day,
                feedback.c.incident_type,
                feedback.c.sku_id,
                feedback.c.warehouse_id,
                feedback.c.label,
            ).order_by(feedback.c.anomaly_id)
        ).mappings()

        return [dict(row) for row in rows]


def precision(counts, expected_counts_against=None):
    """true_issue / counted labels, or None when nothing is counted."""

    if expected_counts_against is None:
        expected_counts_against = config.FEEDBACK_EXPECTED_COUNTS_AGAINST_PRECISION

    counted = counts["true_issue"] + counts["false_alarm"]

    if expected_counts_against:
        counted += counts["expected"]

    return round(counts["true_issue"] / counted, 4) if counted else None


def summarize(labels, classes, detector=None, product_class=None):
    """
    Counts by label and precision per detector and product class. The class is
    that of the SKU now; sales labels of a SKU without one are "unknown", and
    detectors that are not about one SKU have none (null).
    """

    groups = {}

    for row in labels:
        sales = row["incident_type"] in SALES_TYPES
        name = "sales" if sales else row["incident_type"]
        group = classes.get(row["sku_id"], "unknown") if sales else None

        if detector is not None and name != detector:
            continue

        if product_class is not None and group != product_class:
            continue

        counts = groups.setdefault(
            (name, group), dict.fromkeys(config.FEEDBACK_LABELS, 0)
        )
        counts[row["label"]] += 1

    return [
        {
            "detector": name,
            "product_class": group,
            "counts": counts,
            "total": sum(counts.values()),
            "precision": precision(counts),
        }
        for (name, group), counts in sorted(
            groups.items(), key=lambda item: (item[0][0], item[0][1] or "")
        )
    ]
