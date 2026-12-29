"""Store why an anomaly fired (R16-K10)

Every anomaly day now carries a short structured explanation (src/explanation.py):
expected, observed, deviation, threshold_used, context, top_factors and a
one-line summary. incident_days gets it for the day, incidents for the latest
day (the one the incident event describes).

Both columns are nullable JSON, so rows stored before this migration are not
touched and still read: their explanation is null. The downgrade drops the
columns (the explanations are lost, nothing else changes).

Revision ID: 006_anomaly_explanations
Revises: 005_shrinkage_incidents
Create Date: 2026-12-21 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "006_anomaly_explanations"
down_revision: str | None = "005_shrinkage_incidents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "anomaly"


def upgrade() -> None:
    for table in ("incidents", "incident_days"):
        op.add_column(
            table, sa.Column("explanation", sa.JSON(), nullable=True), schema=SCHEMA
        )


def downgrade() -> None:
    for table in ("incident_days", "incidents"):
        op.drop_column(table, "explanation", schema=SCHEMA)
