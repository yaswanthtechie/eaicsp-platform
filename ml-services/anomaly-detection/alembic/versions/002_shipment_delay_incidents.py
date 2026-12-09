"""Let the incident tables hold shipment delay incidents (R16-K4)

A shipment delay incident belongs to a carrier, or to a lane (origin city and
destination warehouse), not to a SKU: sku_id and warehouse_id become nullable,
carrier and origin_city are added, the type column takes shipment_delay, and a
check keeps every row complete for its type. Existing sales incidents are not
changed.

The downgrade deletes the shipment delay incidents (and their days and
events): the old tables cannot hold them.

Revision ID: 002_shipment_delay_incidents
Revises: 001_anomaly_incident_tables
Create Date: 2026-12-08 09:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002_shipment_delay_incidents"
down_revision: str | None = "001_anomaly_incident_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "anomaly"

SUBJECT_CHECK = (
    "(type in ('spike', 'drop') AND sku_id IS NOT NULL "
    "AND warehouse_id IS NOT NULL) "
    "OR (type = 'shipment_delay' AND (carrier IS NOT NULL "
    "OR (origin_city IS NOT NULL AND warehouse_id IS NOT NULL)))"
)


def upgrade() -> None:
    op.add_column(
        "incidents", sa.Column("carrier", sa.String(64), nullable=True), schema=SCHEMA
    )
    op.add_column(
        "incidents",
        sa.Column("origin_city", sa.String(64), nullable=True),
        schema=SCHEMA,
    )
    op.alter_column(
        "incidents", "sku_id", existing_type=sa.String(32), nullable=True, schema=SCHEMA
    )
    op.alter_column(
        "incidents",
        "warehouse_id",
        existing_type=sa.String(32),
        nullable=True,
        schema=SCHEMA,
    )
    op.alter_column(
        "incidents",
        "type",
        existing_type=sa.String(8),
        type_=sa.String(16),
        existing_nullable=False,
        schema=SCHEMA,
    )
    op.drop_constraint("ck_incidents_type", "incidents", schema=SCHEMA, type_="check")
    op.create_check_constraint(
        "ck_incidents_type",
        "incidents",
        "type in ('spike', 'drop', 'shipment_delay')",
        schema=SCHEMA,
    )
    op.create_check_constraint(
        "ck_incidents_subject", "incidents", SUBJECT_CHECK, schema=SCHEMA
    )
    op.create_index(
        "ix_incidents_shipment_key",
        "incidents",
        ["carrier", "origin_city", "warehouse_id", "type", "first_seen"],
        schema=SCHEMA,
    )


def downgrade() -> None:
    # The days and events go with the incidents (ON DELETE CASCADE).
    op.execute(f"DELETE FROM {SCHEMA}.incidents WHERE type = 'shipment_delay'")
    op.drop_index("ix_incidents_shipment_key", table_name="incidents", schema=SCHEMA)
    op.drop_constraint(
        "ck_incidents_subject", "incidents", schema=SCHEMA, type_="check"
    )
    op.drop_constraint("ck_incidents_type", "incidents", schema=SCHEMA, type_="check")
    op.create_check_constraint(
        "ck_incidents_type", "incidents", "type in ('spike', 'drop')", schema=SCHEMA
    )
    op.alter_column(
        "incidents",
        "type",
        existing_type=sa.String(16),
        type_=sa.String(8),
        existing_nullable=False,
        schema=SCHEMA,
    )
    op.alter_column(
        "incidents",
        "warehouse_id",
        existing_type=sa.String(32),
        nullable=False,
        schema=SCHEMA,
    )
    op.alter_column(
        "incidents",
        "sku_id",
        existing_type=sa.String(32),
        nullable=False,
        schema=SCHEMA,
    )
    op.drop_column("incidents", "origin_city", schema=SCHEMA)
    op.drop_column("incidents", "carrier", schema=SCHEMA)
