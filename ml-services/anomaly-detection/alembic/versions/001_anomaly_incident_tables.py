"""Create the anomaly schema and the sales incident tables

Revision ID: 001_anomaly_incident_tables
Revises:
Create Date: 2026-12-03 09:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "001_anomaly_incident_tables"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "anomaly"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')

    op.create_table(
        "incidents",
        sa.Column("incident_id", sa.String(16), nullable=False),
        sa.Column("sku_id", sa.String(32), nullable=False),
        sa.Column("warehouse_id", sa.String(32), nullable=False),
        sa.Column("type", sa.String(8), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("severity", sa.String(8), nullable=False),
        sa.Column("first_seen", sa.Date(), nullable=False),
        sa.Column("last_seen", sa.Date(), nullable=False),
        sa.Column("anomaly_count", sa.Integer(), nullable=False),
        sa.Column("resolved_on", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("incident_id", name="pk_incidents"),
        sa.CheckConstraint("type in ('spike', 'drop')", name="ck_incidents_type"),
        sa.CheckConstraint(
            "state in ('open', 'updated', 'resolved')", name="ck_incidents_state"
        ),
        sa.CheckConstraint(
            "severity in ('low', 'medium', 'high')", name="ck_incidents_severity"
        ),
        sa.CheckConstraint("anomaly_count >= 1", name="ck_incidents_count"),
        sa.CheckConstraint("last_seen >= first_seen", name="ck_incidents_days"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_incidents_key",
        "incidents",
        ["sku_id", "warehouse_id", "type", "first_seen"],
        schema=SCHEMA,
    )
    op.create_index("ix_incidents_state", "incidents", ["state"], schema=SCHEMA)

    op.create_table(
        "incident_days",
        sa.Column("incident_id", sa.String(16), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("severity", sa.String(8), nullable=False),
        sa.PrimaryKeyConstraint("incident_id", "day", name="pk_incident_days"),
        sa.ForeignKeyConstraint(
            ["incident_id"],
            [f"{SCHEMA}.incidents.incident_id"],
            name="fk_incident_days_incident",
            ondelete="CASCADE",
        ),
        schema=SCHEMA,
    )

    op.create_table(
        "incident_events",
        sa.Column("event_id", sa.String(36), nullable=False),
        sa.Column("incident_id", sa.String(16), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("event", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("event_id", name="pk_incident_events"),
        sa.ForeignKeyConstraint(
            ["incident_id"],
            [f"{SCHEMA}.incidents.incident_id"],
            name="fk_incident_events_incident",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("incident_id", "seq", name="uq_incident_events_seq"),
        sa.CheckConstraint(
            "status in ('pending', 'published', 'skipped')",
            name="ck_incident_events_status",
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_incident_events_status", "incident_events", ["status"], schema=SCHEMA
    )


def downgrade() -> None:
    op.drop_index(
        "ix_incident_events_status", table_name="incident_events", schema=SCHEMA
    )
    op.drop_table("incident_events", schema=SCHEMA)
    op.drop_table("incident_days", schema=SCHEMA)
    op.drop_index("ix_incidents_state", table_name="incidents", schema=SCHEMA)
    op.drop_index("ix_incidents_key", table_name="incidents", schema=SCHEMA)
    op.drop_table("incidents", schema=SCHEMA)
