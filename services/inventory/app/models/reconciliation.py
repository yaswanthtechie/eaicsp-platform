from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ReconciliationRun(Base):
    """Persisted audit history of stock-ledger reconciliation and repair runs."""

    __tablename__ = "reconciliation_runs"

    run_id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
        default=lambda: f"REC-{uuid4().hex[:12].upper()}",
    )

    mode: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="dry_run",
    )

    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="RUNNING",
    )

    started_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(UTC),
        index=True,
    )

    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
    )

    duration_ms: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )

    skus_checked: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    mismatch_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    stuck_outbox_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    missing_ledger_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    orphan_ledger_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    repaired_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    triggered_by: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        default="cli",
    )

    summary_json: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="{}",
    )

    error_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
