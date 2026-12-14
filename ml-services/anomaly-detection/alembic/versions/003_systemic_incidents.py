"""Let the incident tables hold systemic incidents (R16-K6)

A systemic incident is one incident for a whole warehouse or category whose SKUs
moved together on the same days (type systemic), instead of one alert per SKU.
It has a scope (warehouse or category), a direction (spike or drop), a
classification (data_issue or business_event) and a member count (how many SKUs
moved on its latest day). The type column takes systemic, and the subject check
keeps every systemic row complete.

incident_days gets a nullable link from a SKU anomaly day to the systemic
incident that covers it (that day's alert is not sent separately, the day stays
queryable), and, on the days of a systemic incident itself, the member count,
classification and the reason in words.

Existing sales and shipment delay incidents are not changed. The downgrade
deletes the systemic incidents (and their days and events): the old tables
cannot hold them.

Revision ID: 003_systemic_incidents
Revises: 002_shipment_delay_incidents
Create Date: 2026-12-10 09:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003_systemic_incidents"
down_revision: str | None = "002_shipment_delay_incidents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "anomaly"

OLD_SUBJECT_CHECK = (
    "(type in ('spike', 'drop') AND sku_id IS NOT NULL "
    "AND warehouse_id IS NOT NULL) "
    "OR (type = 'shipment_delay' AND (carrier IS NOT NULL "
    "OR (origin_city IS NOT NULL AND warehouse_id IS NOT NULL)))"
)

NEW_SUBJECT_CHECK = (
    OLD_SUBJECT_CHECK + " "
    "OR (type = 'systemic' AND sku_id IS NULL "
    "AND direction IN ('spike', 'drop') "
    "AND classification IN ('data_issue', 'business_event') "
    "AND member_count IS NOT NULL AND member_count >= 0 "
    "AND ((scope = 'warehouse' AND warehouse_id IS NOT NULL "
    "AND category IS NULL) "
    "OR (scope = 'category' AND category IS NOT NULL "
    "AND warehouse_id IS NULL)))"
)


def upgrade() -> None:
    for name, type_ in (
        ("scope", sa.String(16)),
        ("category", sa.String(64)),
        ("direction", sa.String(8)),
        ("classification", sa.String(16)),
        ("member_count", sa.Integer()),
    ):
        op.add_column("incidents", sa.Column(name, type_, nullable=True), schema=SCHEMA)

    op.drop_constraint(
        "ck_incidents_subject", "incidents", schema=SCHEMA, type_="check"
    )
    op.drop_constraint("ck_incidents_type", "incidents", schema=SCHEMA, type_="check")
    op.create_check_constraint(
        "ck_incidents_type",
        "incidents",
        "type in ('spike', 'drop', 'shipment_delay', 'systemic')",
        schema=SCHEMA,
    )
    op.create_check_constraint(
        "ck_incidents_subject", "incidents", NEW_SUBJECT_CHECK, schema=SCHEMA
    )
    op.create_index(
        "ix_incidents_systemic_key",
        "incidents",
        ["scope", "warehouse_id", "category", "direction", "type", "first_seen"],
        schema=SCHEMA,
    )

    op.add_column(
        "incident_days",
        sa.Column("systemic_incident_id", sa.String(16), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "incident_days",
        sa.Column("member_count", sa.Integer(), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "incident_days",
        sa.Column("classification", sa.String(16), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "incident_days",
        sa.Column("reason", sa.String(255), nullable=True),
        schema=SCHEMA,
    )
    op.create_foreign_key(
        "incident_days_systemic_incident_id_fkey",
        "incident_days",
        "incidents",
        ["systemic_incident_id"],
        ["incident_id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_incident_days_systemic",
        "incident_days",
        ["systemic_incident_id"],
        schema=SCHEMA,
    )


def downgrade() -> None:
    # The days and events of the systemic incidents go with them (ON DELETE
    # CASCADE); SKU days that were linked to them keep their row, unlinked.
    op.execute(f"DELETE FROM {SCHEMA}.incidents WHERE type = 'systemic'")

    op.drop_index(
        "ix_incident_days_systemic", table_name="incident_days", schema=SCHEMA
    )
    op.drop_constraint(
        "incident_days_systemic_incident_id_fkey",
        "incident_days",
        schema=SCHEMA,
        type_="foreignkey",
    )

    for name in ("reason", "classification", "member_count", "systemic_incident_id"):
        op.drop_column("incident_days", name, schema=SCHEMA)

    op.drop_index("ix_incidents_systemic_key", table_name="incidents", schema=SCHEMA)
    op.drop_constraint(
        "ck_incidents_subject", "incidents", schema=SCHEMA, type_="check"
    )
    op.drop_constraint("ck_incidents_type", "incidents", schema=SCHEMA, type_="check")
    op.create_check_constraint(
        "ck_incidents_type",
        "incidents",
        "type in ('spike', 'drop', 'shipment_delay')",
        schema=SCHEMA,
    )
    op.create_check_constraint(
        "ck_incidents_subject", "incidents", OLD_SUBJECT_CHECK, schema=SCHEMA
    )

    for name in ("member_count", "classification", "direction", "category", "scope"):
        op.drop_column("incidents", name, schema=SCHEMA)
