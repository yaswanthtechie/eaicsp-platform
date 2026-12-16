from datetime import UTC, date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    Integer,
    String,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class StockLedger(Base):
    """
    Append-only audit ledger of every inventory quantity_on_hand change.
    Rows are never updated or deleted.
    """

    __tablename__ = "stock_ledger"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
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

    change: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    quantity_before: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    quantity_after: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    reason: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    reference: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
    )

    lot_id: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        index=True,
    )

    lot_number: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    changed_by: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        default="system",
    )

    timestamp: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(UTC),
        index=True,
    )

    __table_args__ = (
        CheckConstraint(
            "quantity_after >= 0",
            name="ck_stock_ledger_quantity_after_non_negative",
        ),
    )


@event.listens_for(StockLedger, "before_update")
def _prevent_stock_ledger_update(_mapper, _connection, _target) -> None:
    raise ValueError("stock_ledger rows are immutable and cannot be updated")


@event.listens_for(StockLedger, "before_delete")
def _prevent_stock_ledger_delete(_mapper, _connection, _target) -> None:
    raise ValueError("stock_ledger rows are immutable and cannot be deleted")


class CycleCountTask(Base):
    """Scheduled cycle count task per (sku_id, warehouse_id) based on ABC class."""

    __tablename__ = "cycle_count_tasks"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    count_id: Mapped[str] = mapped_column(
        String(64),
        unique=True,
        nullable=False,
        index=True,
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

    abc_class: Mapped[str] = mapped_column(
        String(8),
        nullable=False,
    )

    frequency_days: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    due_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
        index=True,
    )

    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="PENDING",
    )

    counted_quantity: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    system_quantity_at_count: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    counted_by: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
    )

    counted_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(UTC),
    )


class StockAdjustment(Base):
    """Stock variance adjustment created from a cycle count or manual adjustment."""

    __tablename__ = "stock_adjustments"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    adjustment_id: Mapped[str] = mapped_column(
        String(64),
        unique=True,
        nullable=False,
        index=True,
    )

    count_id: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        index=True,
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

    system_quantity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    counted_quantity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    variance: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    variance_percent: Mapped[float] = mapped_column(
        Float,
        nullable=False,
    )

    reason: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="APPLIED",
    )

    requires_approval: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )

    requested_by: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
    )

    approved_by: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
    )

    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
    )

    rejection_reason: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    ledger_entry_id: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(UTC),
    )
