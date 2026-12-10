from datetime import datetime
from typing import Literal

import sqlalchemy as sa
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, validates
from sqlalchemy.sql import func

from app.database import Base

AuditOutcome = Literal["SUCCESS", "FAILURE"]
AUDIT_OUTCOME_SUCCESS: AuditOutcome = "SUCCESS"
AUDIT_OUTCOME_FAILURE: AuditOutcome = "FAILURE"
VALID_AUDIT_OUTCOMES: tuple[AuditOutcome, ...] = (
    AUDIT_OUTCOME_SUCCESS,
    AUDIT_OUTCOME_FAILURE,
)


def normalize_audit_outcome(outcome: str) -> AuditOutcome:
    """Validate and normalize an explicit audit outcome against allowed values."""
    if not isinstance(outcome, str):
        raise ValueError(
            f"Invalid audit outcome {outcome!r}; expected one of {VALID_AUDIT_OUTCOMES}"
        )
    normalized = outcome.strip().upper()
    if normalized == AUDIT_OUTCOME_SUCCESS:
        return AUDIT_OUTCOME_SUCCESS
    if normalized == AUDIT_OUTCOME_FAILURE:
        return AUDIT_OUTCOME_FAILURE
    raise ValueError(
        f"Invalid audit outcome {outcome!r}; expected one of {VALID_AUDIT_OUTCOMES}"
    )


class AuthAuditLog(Base):
    __tablename__ = "auth_audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=True, index=True
    )
    event_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    actor: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    target: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    outcome: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=AUDIT_OUTCOME_SUCCESS
    )
    email: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    ip_address: Mapped[str | None] = mapped_column(String(100), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(500), nullable=True)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    @validates("outcome")
    def _validate_outcome(self, _key: str, value: str) -> AuditOutcome:
        return normalize_audit_outcome(value)

    @property
    def timestamp(self) -> datetime:
        return self.created_at


# Append-only ORM protections: forbid UPDATE and DELETE on AuthAuditLog
@sa.event.listens_for(AuthAuditLog, "before_update")
def _prevent_audit_log_update(mapper, connection, target):
    raise RuntimeError("auth_audit_logs records are append-only and cannot be updated")


@sa.event.listens_for(AuthAuditLog, "before_delete")
def _prevent_audit_log_delete(mapper, connection, target):
    raise RuntimeError("auth_audit_logs records are append-only and cannot be deleted")
