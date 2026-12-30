"""Add reconciliation_runs table for stock-ledger reconciliation

Revision ID: 015_reconciliation_runs
Revises: 014_lot_expiry_tracking
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "015_reconciliation_runs"
down_revision: Union[str, None] = "014_lot_expiry_tracking"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if "reconciliation_runs" not in tables:
        op.create_table(
            "reconciliation_runs",
            sa.Column("run_id", sa.String(64), primary_key=True),
            sa.Column("mode", sa.String(16), nullable=False),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("started_at", sa.DateTime(), nullable=False),
            sa.Column("finished_at", sa.DateTime(), nullable=True),
            sa.Column("duration_ms", sa.Float(), nullable=True),
            sa.Column("skus_checked", sa.Integer(), nullable=False, server_default="0"),
            sa.Column(
                "mismatch_count", sa.Integer(), nullable=False, server_default="0"
            ),
            sa.Column(
                "stuck_outbox_count", sa.Integer(), nullable=False, server_default="0"
            ),
            sa.Column(
                "missing_ledger_count",
                sa.Integer(),
                nullable=False,
                server_default="0",
            ),
            sa.Column(
                "orphan_ledger_count",
                sa.Integer(),
                nullable=False,
                server_default="0",
            ),
            sa.Column(
                "repaired_count", sa.Integer(), nullable=False, server_default="0"
            ),
            sa.Column("triggered_by", sa.String(128), nullable=False),
            sa.Column("summary_json", sa.Text(), nullable=False),
            sa.Column("error_message", sa.Text(), nullable=True),
        )
        op.create_index(
            "ix_reconciliation_runs_started_at",
            "reconciliation_runs",
            ["started_at"],
        )


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if "reconciliation_runs" in tables:
        op.drop_table("reconciliation_runs")
