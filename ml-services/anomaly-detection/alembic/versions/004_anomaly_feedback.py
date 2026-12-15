"""Feedback labels on anomalies (R16-K7)

Two new tables in schema anomaly: feedback (the current label of each anomaly)
and feedback_history (every version of it). No existing table changes. There
is no foreign key to the incident tables, so rebuilding them keeps the labels.

The downgrade drops both tables, and the labels with them.

Revision ID: 004_anomaly_feedback
Revises: 003_systemic_incidents
Create Date: 2026-12-14 09:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "004_anomaly_feedback"
down_revision: str | None = "003_systemic_incidents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "anomaly"

LABEL_CHECK = "label in ('true_issue', 'expected', 'false_alarm')"


def _label_columns():
    return [
        sa.Column("label", sa.String(16), nullable=False),
        sa.Column("note", sa.String(1000), nullable=True),
        sa.Column("labelled_by", sa.String(128), nullable=False),
        sa.Column("service", sa.String(64), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "feedback",
        sa.Column("anomaly_id", sa.String(25), primary_key=True),
        sa.Column("incident_id", sa.String(16), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("incident_type", sa.String(16), nullable=False),
        sa.Column("sku_id", sa.String(32), nullable=True),
        sa.Column("warehouse_id", sa.String(32), nullable=True),
        *_label_columns(),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(LABEL_CHECK, name="ck_feedback_label"),
        schema=SCHEMA,
    )
    op.create_table(
        "feedback_history",
        sa.Column(
            "anomaly_id",
            sa.String(25),
            sa.ForeignKey(f"{SCHEMA}.feedback.anomaly_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("revision", sa.Integer(), primary_key=True, autoincrement=False),
        *_label_columns(),
        sa.Column("labelled_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(LABEL_CHECK, name="ck_feedback_history_label"),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("feedback_history", schema=SCHEMA)
    op.drop_table("feedback", schema=SCHEMA)
