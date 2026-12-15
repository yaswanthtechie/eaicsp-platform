"""Add purchase_orders.version and purchase_order_versions table

Revision ID: 013_po_versions
Revises: 012_stock_ledger_cycle_count
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "013_po_versions"
down_revision: Union[str, None] = "012_stock_ledger_cycle_count"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if "purchase_orders" in tables:
        cols = {c["name"] for c in inspector.get_columns("purchase_orders")}
        if "version" not in cols:
            op.add_column(
                "purchase_orders",
                sa.Column(
                    "version",
                    sa.Integer(),
                    nullable=False,
                    server_default="1",
                ),
            )

    if "purchase_order_versions" not in tables:
        op.create_table(
            "purchase_order_versions",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                "po_id",
                sa.String(),
                sa.ForeignKey("purchase_orders.po_id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("sku_id", sa.String(), nullable=False),
            sa.Column("warehouse_id", sa.String(), nullable=False),
            sa.Column("supplier_id", sa.String(), nullable=False),
            sa.Column("quantity", sa.Integer(), nullable=False),
            sa.Column("unit_cost", sa.Float(), nullable=False),
            sa.Column("expected_cost", sa.Float(), nullable=False),
            sa.Column("expected_date", sa.Date(), nullable=True),
            sa.Column("status", sa.String(), nullable=False),
            sa.Column("approval_status", sa.String(), nullable=False),
            sa.Column("changed_by", sa.String(), nullable=False),
            sa.Column("reason", sa.String(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint(
                "po_id", "version", name="uq_po_versions_po_id_version"
            ),
        )
        op.create_index(
            "ix_purchase_order_versions_po_id",
            "purchase_order_versions",
            ["po_id"],
        )


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if "purchase_order_versions" in tables:
        op.drop_table("purchase_order_versions")

    if "purchase_orders" in tables:
        cols = {c["name"] for c in inspector.get_columns("purchase_orders")}
        if "version" in cols:
            op.drop_column("purchase_orders", "version")
