"""Let the incident tables hold stock shrinkage incidents (R16-K9)

A shrinkage incident is the flagged days of one SKU at one warehouse where stock
disappeared without a sale (src/stock_shrinkage.py), grouped like a sales
incident (type shrinkage). It carries the numbers of its latest day: gap (units
that disappeared), gap_pct (its share of the expected on-hand), expected_on_hand
and actual_on_hand. incident_days gets the same four columns, so every day keeps
its own numbers. The type column takes shrinkage, and the subject check keeps
every shrinkage row complete.

Existing sales, shipment delay and systemic incidents are not changed. The
downgrade deletes the shrinkage incidents (and their days and events): the old
tables cannot hold them.

Revision ID: 005_shrinkage_incidents
Revises: 004_anomaly_feedback
Create Date: 2026-12-17 09:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "005_shrinkage_incidents"
down_revision: str | None = "004_anomaly_feedback"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "anomaly"

OLD_SUBJECT_CHECK = (
    "(type in ('spike', 'drop') AND sku_id IS NOT NULL "
    "AND warehouse_id IS NOT NULL) "
    "OR (type = 'shipment_delay' AND (carrier IS NOT NULL "
    "OR (origin_city IS NOT NULL AND warehouse_id IS NOT NULL))) "
    "OR (type = 'systemic' AND sku_id IS NULL "
    "AND direction IN ('spike', 'drop') "
    "AND classification IN ('data_issue', 'business_event') "
    "AND member_count IS NOT NULL AND member_count >= 0 "
    "AND ((scope = 'warehouse' AND warehouse_id IS NOT NULL "
    "AND category IS NULL) "
    "OR (scope = 'category' AND category IS NOT NULL "
    "AND warehouse_id IS NULL)))"
)

NEW_SUBJECT_CHECK = (
    OLD_SUBJECT_CHECK + " "
    "OR (type = 'shrinkage' AND sku_id IS NOT NULL "
    "AND warehouse_id IS NOT NULL AND gap IS NOT NULL AND gap >= 0 "
    "AND gap_pct IS NOT NULL AND gap_pct >= 0 AND gap_pct <= 1 "
    "AND expected_on_hand IS NOT NULL AND expected_on_hand >= 0 "
    "AND actual_on_hand IS NOT NULL AND actual_on_hand >= 0)"
)

OLD_TYPES = "type in ('spike', 'drop', 'shipment_delay', 'systemic')"
NEW_TYPES = "type in ('spike', 'drop', 'shipment_delay', 'systemic', 'shrinkage')"

COLUMNS = (
    ("gap", sa.Integer),
    ("gap_pct", sa.Float),
    ("expected_on_hand", sa.Integer),
    ("actual_on_hand", sa.Integer),
)


def upgrade() -> None:
    for table in ("incidents", "incident_days"):
        for name, type_ in COLUMNS:
            op.add_column(table, sa.Column(name, type_(), nullable=True), schema=SCHEMA)

    op.drop_constraint(
        "ck_incidents_subject", "incidents", schema=SCHEMA, type_="check"
    )
    op.drop_constraint("ck_incidents_type", "incidents", schema=SCHEMA, type_="check")
    op.create_check_constraint(
        "ck_incidents_type", "incidents", NEW_TYPES, schema=SCHEMA
    )
    op.create_check_constraint(
        "ck_incidents_subject", "incidents", NEW_SUBJECT_CHECK, schema=SCHEMA
    )


def downgrade() -> None:
    # The days and events go with the incidents (ON DELETE CASCADE).
    op.execute(f"DELETE FROM {SCHEMA}.incidents WHERE type = 'shrinkage'")

    op.drop_constraint(
        "ck_incidents_subject", "incidents", schema=SCHEMA, type_="check"
    )
    op.drop_constraint("ck_incidents_type", "incidents", schema=SCHEMA, type_="check")
    op.create_check_constraint(
        "ck_incidents_type", "incidents", OLD_TYPES, schema=SCHEMA
    )
    op.create_check_constraint(
        "ck_incidents_subject", "incidents", OLD_SUBJECT_CHECK, schema=SCHEMA
    )

    for table in ("incident_days", "incidents"):
        for name, _ in reversed(COLUMNS):
            op.drop_column(table, name, schema=SCHEMA)
