from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

RETURN_STATUSES = ("QUARANTINED", "DISPOSED")


class StockReturn(Base):
    """Returned inventory held in quarantine pending inspection and disposition."""

    __tablename__ = "stock_returns"

    return_id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
        default=lambda: f"RET-{uuid4().hex[:12].upper()}",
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

    quantity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    source: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    reason: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    po_id: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        index=True,
    )

    supplier_id: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        index=True,
    )

    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="QUARANTINED",
        index=True,
    )

    restocked_quantity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    scrapped_quantity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    returned_to_supplier_quantity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    disposition_po_id: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    disposition_supplier_id: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        index=True,
    )

    disposition_notes: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    received_by: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
    )

    received_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(UTC),
    )

    inspected_by: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
    )

    inspected_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint(
            "quantity > 0",
            name="ck_stock_returns_quantity_positive",
        ),
        CheckConstraint(
            "status IN ('QUARANTINED', 'DISPOSED')",
            name="ck_stock_returns_status",
        ),
        CheckConstraint(
            "restocked_quantity >= 0 AND scrapped_quantity >= 0 "
            "AND returned_to_supplier_quantity >= 0",
            name="ck_stock_returns_disposition_non_negative",
        ),
        Index(
            "ix_stock_returns_status_wh_sup",
            "status",
            "warehouse_id",
            "supplier_id",
        ),
    )
