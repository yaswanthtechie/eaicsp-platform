from datetime import UTC, date, datetime
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class StockLot(Base):
    """Per-lot/batch stock and optional expiry tracking for FEFO allocation."""

    __tablename__ = "stock_lots"

    lot_id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
        default=lambda: f"LOT-{uuid4().hex[:12].upper()}",
    )

    sku_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
    )

    warehouse_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
    )

    lot_number: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    expiry_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
        index=True,
    )

    quantity_on_hand: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    quantity_reserved: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    received_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(UTC),
    )

    near_expiry_notified_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(UTC),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

    @property
    def available_quantity(self) -> int:
        """Return unreserved physical units in this lot."""
        return int(self.quantity_on_hand) - int(self.quantity_reserved or 0)

    __table_args__ = (
        UniqueConstraint(
            "sku_id",
            "warehouse_id",
            "lot_number",
            name="uq_stock_lots_sku_wh_lot_number",
        ),
        CheckConstraint(
            "quantity_on_hand >= 0",
            name="ck_stock_lots_qty_on_hand_non_negative",
        ),
        CheckConstraint(
            "quantity_reserved >= 0",
            name="ck_stock_lots_qty_reserved_non_negative",
        ),
        CheckConstraint(
            "quantity_reserved <= quantity_on_hand",
            name="ck_stock_lots_reserved_lte_on_hand",
        ),
        Index(
            "ix_stock_lots_fefo",
            "sku_id",
            "warehouse_id",
            "expiry_date",
            "received_at",
        ),
    )


class ReservationLotAllocation(Base):
    """Exact mapping between an ACTIVE/COMMITTED/RELEASED reservation and the lots it holds."""

    __tablename__ = "reservation_lot_allocations"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    reservation_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("stock_reservations.reservation_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    lot_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("stock_lots.lot_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    quantity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "reservation_id",
            "lot_id",
            name="uq_res_lot_alloc_res_lot",
        ),
        CheckConstraint(
            "quantity > 0",
            name="ck_res_lot_alloc_qty_positive",
        ),
    )
