"""Create stock_ledger, cycle_count_tasks, and stock_adjustments tables

Revision ID: 012_stock_ledger_cycle_count
Revises: 011_idempotency_records
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "012_stock_ledger_cycle_count"
down_revision: Union[str, None] = "011_idempotency_records"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if "stock_ledger" not in tables:
        op.create_table(
            "stock_ledger",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("sku_id", sa.String(64), nullable=False),
            sa.Column("warehouse_id", sa.String(64), nullable=False),
            sa.Column("change", sa.Integer(), nullable=False),
            sa.Column("quantity_before", sa.Integer(), nullable=False),
            sa.Column("quantity_after", sa.Integer(), nullable=False),
            sa.Column("reason", sa.String(64), nullable=False),
            sa.Column("reference", sa.String(128), nullable=True),
            sa.Column("changed_by", sa.String(128), nullable=False),
            sa.Column("timestamp", sa.DateTime(), nullable=False),
            sa.CheckConstraint(
                "quantity_after >= 0",
                name="ck_stock_ledger_quantity_after_non_negative",
            ),
        )
        op.create_index("ix_stock_ledger_sku_id", "stock_ledger", ["sku_id"])
        op.create_index(
            "ix_stock_ledger_warehouse_id", "stock_ledger", ["warehouse_id"]
        )
        op.create_index("ix_stock_ledger_timestamp", "stock_ledger", ["timestamp"])

    if "cycle_count_tasks" not in tables:
        op.create_table(
            "cycle_count_tasks",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("count_id", sa.String(64), nullable=False),
            sa.Column("sku_id", sa.String(64), nullable=False),
            sa.Column("warehouse_id", sa.String(64), nullable=False),
            sa.Column("abc_class", sa.String(8), nullable=False),
            sa.Column("frequency_days", sa.Integer(), nullable=False),
            sa.Column("due_date", sa.Date(), nullable=False),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("counted_quantity", sa.Integer(), nullable=True),
            sa.Column("system_quantity_at_count", sa.Integer(), nullable=True),
            sa.Column("counted_by", sa.String(128), nullable=True),
            sa.Column("counted_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index(
            "ix_cycle_count_tasks_count_id",
            "cycle_count_tasks",
            ["count_id"],
            unique=True,
        )
        op.create_index("ix_cycle_count_tasks_sku_id", "cycle_count_tasks", ["sku_id"])
        op.create_index(
            "ix_cycle_count_tasks_warehouse_id",
            "cycle_count_tasks",
            ["warehouse_id"],
        )
        op.create_index(
            "ix_cycle_count_tasks_due_date", "cycle_count_tasks", ["due_date"]
        )

    if "stock_adjustments" not in tables:
        op.create_table(
            "stock_adjustments",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("adjustment_id", sa.String(64), nullable=False),
            sa.Column("count_id", sa.String(64), nullable=True),
            sa.Column("sku_id", sa.String(64), nullable=False),
            sa.Column("warehouse_id", sa.String(64), nullable=False),
            sa.Column("system_quantity", sa.Integer(), nullable=False),
            sa.Column("counted_quantity", sa.Integer(), nullable=False),
            sa.Column("variance", sa.Integer(), nullable=False),
            sa.Column("variance_percent", sa.Float(), nullable=False),
            sa.Column("reason", sa.String(32), nullable=False),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("requires_approval", sa.Boolean(), nullable=False),
            sa.Column("requested_by", sa.String(128), nullable=False),
            sa.Column("approved_by", sa.String(128), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(), nullable=True),
            sa.Column("rejection_reason", sa.String(255), nullable=True),
            sa.Column("ledger_entry_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index(
            "ix_stock_adjustments_adjustment_id",
            "stock_adjustments",
            ["adjustment_id"],
            unique=True,
        )
        op.create_index(
            "ix_stock_adjustments_count_id", "stock_adjustments", ["count_id"]
        )
        op.create_index("ix_stock_adjustments_sku_id", "stock_adjustments", ["sku_id"])
        op.create_index(
            "ix_stock_adjustments_warehouse_id",
            "stock_adjustments",
            ["warehouse_id"],
        )


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if "stock_adjustments" in tables:
        op.drop_table("stock_adjustments")
    if "cycle_count_tasks" in tables:
        op.drop_table("cycle_count_tasks")
    if "stock_ledger" in tables:
        op.drop_table("stock_ledger")
