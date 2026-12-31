"""Add inventory.quarantine_quantity and stock_returns table

Revision ID: 016_returns_quarantine
Revises: 015_reconciliation_runs
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "016_returns_quarantine"
down_revision: Union[str, None] = "015_reconciliation_runs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if "inventory" in tables:
        cols = {c["name"] for c in inspector.get_columns("inventory")}
        if "quarantine_quantity" not in cols:
            op.add_column(
                "inventory",
                sa.Column(
                    "quarantine_quantity",
                    sa.Integer(),
                    nullable=False,
                    server_default="0",
                ),
            )
            with op.batch_alter_table("inventory") as batch_op:
                batch_op.create_check_constraint(
                    "ck_inventory_quarantine_quantity_non_negative",
                    "quarantine_quantity >= 0",
                )

    if "stock_returns" not in tables:
        op.create_table(
            "stock_returns",
            sa.Column("return_id", sa.String(64), primary_key=True),
            sa.Column("sku_id", sa.String(64), nullable=False),
            sa.Column("warehouse_id", sa.String(64), nullable=False),
            sa.Column("quantity", sa.Integer(), nullable=False),
            sa.Column("source", sa.String(64), nullable=False),
            sa.Column("reason", sa.String(255), nullable=False),
            sa.Column("po_id", sa.String(64), nullable=True),
            sa.Column("supplier_id", sa.String(64), nullable=True),
            sa.Column(
                "status",
                sa.String(32),
                nullable=False,
                server_default="QUARANTINED",
            ),
            sa.Column(
                "restocked_quantity",
                sa.Integer(),
                nullable=False,
                server_default="0",
            ),
            sa.Column(
                "scrapped_quantity",
                sa.Integer(),
                nullable=False,
                server_default="0",
            ),
            sa.Column(
                "returned_to_supplier_quantity",
                sa.Integer(),
                nullable=False,
                server_default="0",
            ),
            sa.Column("disposition_po_id", sa.String(64), nullable=True),
            sa.Column("disposition_supplier_id", sa.String(64), nullable=True),
            sa.Column("disposition_notes", sa.Text(), nullable=True),
            sa.Column("received_by", sa.String(128), nullable=False),
            sa.Column("received_at", sa.DateTime(), nullable=False),
            sa.Column("inspected_by", sa.String(128), nullable=True),
            sa.Column("inspected_at", sa.DateTime(), nullable=True),
            sa.CheckConstraint(
                "quantity > 0",
                name="ck_stock_returns_quantity_positive",
            ),
            sa.CheckConstraint(
                "status IN ('QUARANTINED', 'DISPOSED')",
                name="ck_stock_returns_status",
            ),
            sa.CheckConstraint(
                "restocked_quantity >= 0 AND scrapped_quantity >= 0 "
                "AND returned_to_supplier_quantity >= 0",
                name="ck_stock_returns_disposition_non_negative",
            ),
        )
        op.create_index("ix_stock_returns_sku_id", "stock_returns", ["sku_id"])
        op.create_index(
            "ix_stock_returns_warehouse_id", "stock_returns", ["warehouse_id"]
        )
        op.create_index("ix_stock_returns_po_id", "stock_returns", ["po_id"])
        op.create_index(
            "ix_stock_returns_supplier_id", "stock_returns", ["supplier_id"]
        )
        op.create_index("ix_stock_returns_status", "stock_returns", ["status"])
        op.create_index(
            "ix_stock_returns_disposition_supplier_id",
            "stock_returns",
            ["disposition_supplier_id"],
        )
        op.create_index(
            "ix_stock_returns_status_wh_sup",
            "stock_returns",
            ["status", "warehouse_id", "supplier_id"],
        )


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if "stock_returns" in tables:
        op.drop_table("stock_returns")

    if "inventory" in tables:
        cols = {c["name"] for c in inspector.get_columns("inventory")}
        if "quarantine_quantity" in cols:
            with op.batch_alter_table("inventory") as batch_op:
                batch_op.drop_constraint(
                    "ck_inventory_quarantine_quantity_non_negative",
                    type_="check",
                )
            op.drop_column("inventory", "quarantine_quantity")
