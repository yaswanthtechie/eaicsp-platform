from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.dependencies import require_role
from app.database import get_db
from app.models.auth_audit_logs import AuthAuditLog
from app.models.users import User
from app.schemas.admin import AuditLogEntryResponse, AuditLogPaginationResponse

router = APIRouter(prefix="/api/v1/audit", tags=["Audit"])


def _normalize_query_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


@router.get(
    "",
    response_model=AuditLogPaginationResponse,
    summary="Query security audit logs",
    description="""
    Admin-only query interface for immutable security audit logs (RH2 Issue #406).

    AUTHORIZATION POLICY:
    ---------------------
    This endpoint is strictly restricted to administrative roles:
      - `platform_admin`
      - `ceo`
      - `vp_operations`

    In accordance with the admin-only security policy, the read-only `auditor`
    role is explicitly denied access (HTTP 403 Forbidden). Only authorized
    platform and executive administrators may query the full security audit trail.
    All other business and external roles are also denied access.
    """,
)
@router.get(
    "/",
    response_model=AuditLogPaginationResponse,
    include_in_schema=False,
)
def get_audit_records(
    event: str | None = Query(
        default=None,
        description="Filter by audit event type (e.g. LOGIN_SUCCESS, LOGIN_FAILED, TOKEN_REFRESH, ACCOUNT_LOCKED)",
    ),
    event_type: str | None = Query(
        default=None,
        description="Alias filter for audit event type",
    ),
    actor: str | None = Query(
        default=None,
        description="Filter by actor email or identifier",
    ),
    target: str | None = Query(
        default=None,
        description="Filter by target user or resource",
    ),
    from_date: datetime | None = Query(
        default=None,
        description="Filter records created on or after this timestamp",
    ),
    to_date: datetime | None = Query(
        default=None,
        description="Filter records created on or before this timestamp",
    ),
    limit: int = Query(
        default=50,
        ge=1,
        le=1000,
        description="Maximum number of audit records to return (1-1000)",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        description="Number of audit records to skip for pagination",
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_role("platform_admin", "ceo", "vp_operations")
    ),
):
    query = db.query(AuthAuditLog)

    selected_event = event or event_type
    if selected_event:
        query = query.filter(AuthAuditLog.event_type == selected_event.strip().upper())

    if actor:
        actor_norm = actor.strip().lower()
        query = query.filter(
            (AuthAuditLog.actor == actor_norm) | (AuthAuditLog.email == actor_norm)
        )

    if target:
        target_norm = target.strip().lower()
        query = query.filter(AuthAuditLog.target == target_norm)

    if from_date is not None:
        query = query.filter(AuthAuditLog.created_at >= _normalize_query_utc(from_date))

    if to_date is not None:
        query = query.filter(AuthAuditLog.created_at <= _normalize_query_utc(to_date))

    # Order newest-first
    query = query.order_by(AuthAuditLog.created_at.desc(), AuthAuditLog.id.desc())

    total = query.count()
    items = query.offset(offset).limit(limit).all()

    return AuditLogPaginationResponse(
        items=[AuditLogEntryResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )
