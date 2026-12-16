"""Add lot and expiry tracking tables and columns

Revision ID: 014_lot_expiry_tracking
Revises: 013_po_versions
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "014_lot_expiry_tracking"
down_revision: Union[str, None] = "013_po_versions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if "products" in tables:
        cols = {c["name"] for c in inspector.get_columns("products")}
        if "tracks_expiry" not in cols:
            op.add_column(
                "products",
                sa.Column(
                    "tracks_expiry",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.false(),
                ),
            )

    if "goods_receipt_items" in tables:
        cols = {c["name"] for c in inspector.get_columns("goods_receipt_items")}
        if "lot_id" not in cols:
            op.add_column(
                "goods_receipt_items",
                sa.Column("lot_id", sa.String(64), nullable=True),
            )
        if "lot_number" not in cols:
            op.add_column(
                "goods_receipt_items",
                sa.Column("lot_number", sa.String(64), nullable=True),
            )
        if "expiry_date" not in cols:
            op.add_column(
                "goods_receipt_items",
                sa.Column("expiry_date", sa.Date(), nullable=True),
            )

    if "stock_ledger" in tables:
        cols = {c["name"] for c in inspector.get_columns("stock_ledger")}
        if "lot_id" not in cols:
            op.add_column(
                "stock_ledger",
                sa.Column("lot_id", sa.String(64), nullable=True),
            )
            op.create_index("ix_stock_ledger_lot_id", "stock_ledger", ["lot_id"])
        if "lot_number" not in cols:
            op.add_column(
                "stock_ledger",
                sa.Column("lot_number", sa.String(64), nullable=True),
            )

    if "stock_lots" not in tables:
        op.create_table(
            "stock_lots",
            sa.Column("lot_id", sa.String(64), primary_key=True),
            sa.Column("sku_id", sa.String(64), nullable=False),
            sa.Column("warehouse_id", sa.String(64), nullable=False),
            sa.Column("lot_number", sa.String(64), nullable=False),
            sa.Column("expiry_date", sa.Date(), nullable=True),
            sa.Column("quantity_on_hand", sa.Integer(), nullable=False),
            sa.Column(
                "quantity_reserved",
                sa.Integer(),
                nullable=False,
                server_default="0",
            ),
            sa.Column("received_at", sa.DateTime(), nullable=False),
            sa.Column("near_expiry_notified_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint(
                "sku_id",
                "warehouse_id",
                "lot_number",
                name="uq_stock_lots_sku_wh_lot_number",
            ),
            sa.CheckConstraint(
                "quantity_on_hand >= 0",
                name="ck_stock_lots_qty_on_hand_non_negative",
            ),
            sa.CheckConstraint(
                "quantity_reserved >= 0",
                name="ck_stock_lots_qty_reserved_non_negative",
            ),
            sa.CheckConstraint(
                "quantity_reserved <= quantity_on_hand",
                name="ck_stock_lots_reserved_lte_on_hand",
            ),
        )
        op.create_index("ix_stock_lots_sku_id", "stock_lots", ["sku_id"])
        op.create_index("ix_stock_lots_warehouse_id", "stock_lots", ["warehouse_id"])
        op.create_index("ix_stock_lots_expiry_date", "stock_lots", ["expiry_date"])
        op.create_index(
            "ix_stock_lots_fefo",
            "stock_lots",
            ["sku_id", "warehouse_id", "expiry_date", "received_at"],
        )

    if "reservation_lot_allocations" not in tables:
        op.create_table(
            "reservation_lot_allocations",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                "reservation_id",
                sa.String(64),
                sa.ForeignKey("stock_reservations.reservation_id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "lot_id",
                sa.String(64),
                sa.ForeignKey("stock_lots.lot_id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("quantity", sa.Integer(), nullable=False),
            sa.UniqueConstraint(
                "reservation_id",
                "lot_id",
                name="uq_res_lot_alloc_res_lot",
            ),
            sa.CheckConstraint(
                "quantity > 0",
                name="ck_res_lot_alloc_qty_positive",
            ),
        )
        op.create_index(
            "ix_reservation_lot_allocations_reservation_id",
            "reservation_lot_allocations",
            ["reservation_id"],
        )
        op.create_index(
            "ix_reservation_lot_allocations_lot_id",
            "reservation_lot_allocations",
            ["lot_id"],
        )


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if "reservation_lot_allocations" in tables:
        op.drop_table("reservation_lot_allocations")

    if "stock_lots" in tables:
        op.drop_table("stock_lots")

    if "stock_ledger" in tables:
        cols = {c["name"] for c in inspector.get_columns("stock_ledger")}
        if "lot_number" in cols:
            op.drop_column("stock_ledger", "lot_number")
        if "lot_id" in cols:
            op.drop_index("ix_stock_ledger_lot_id", table_name="stock_ledger")
            op.drop_column("stock_ledger", "lot_id")

    if "goods_receipt_items" in tables:
        cols = {c["name"] for c in inspector.get_columns("goods_receipt_items")}
        for col in ("expiry_date", "lot_number", "lot_id"):
            if col in cols:
                op.drop_column("goods_receipt_items", col)

    if "products" in tables:
        cols = {c["name"] for c in inspector.get_columns("products")}
        if "tracks_expiry" in cols:
            op.drop_column("products", "tracks_expiry")
