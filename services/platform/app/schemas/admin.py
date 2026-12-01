from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.auth_audit_logs import (
    AUDIT_OUTCOME_SUCCESS,
    AuditOutcome,
    normalize_audit_outcome,
)
from app.schemas.user import RoleChangeHistoryResponse


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _normalize_schema_outcome(value: object) -> object:
    if isinstance(value, str):
        return normalize_audit_outcome(value)
    return value


class AuditLogResponse(BaseModel):
    id: int
    user_id: int | None
    event_type: str
    actor: str | None = None
    target: str | None = None
    outcome: AuditOutcome = AUDIT_OUTCOME_SUCCESS
    email: str | None = None
    ip_address: str | None = None
    user_agent: str | None = None
    details: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @field_validator("outcome", mode="before")
    @classmethod
    def _validate_outcome(cls, value: object) -> object:
        return _normalize_schema_outcome(value)

    @field_validator("created_at", mode="before")
    @classmethod
    def _normalize_created_at_utc(cls, value: datetime) -> datetime:
        if isinstance(value, datetime):
            return _ensure_utc(value)
        return value


class AuditLogEntryResponse(BaseModel):
    id: int
    event_type: str
    actor: str | None = None
    target: str | None = None
    outcome: AuditOutcome = AUDIT_OUTCOME_SUCCESS
    ip_address: str | None = None
    user_agent: str | None = None
    user_id: int | None = None
    email: str | None = None
    details: str | None = None
    timestamp: datetime
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @field_validator("outcome", mode="before")
    @classmethod
    def _validate_outcome(cls, value: object) -> object:
        return _normalize_schema_outcome(value)

    @field_validator("timestamp", "created_at", mode="before")
    @classmethod
    def _normalize_datetimes_utc(cls, value: datetime) -> datetime:
        if isinstance(value, datetime):
            return _ensure_utc(value)
        return value


class AuditLogPaginationResponse(BaseModel):
    items: list[AuditLogEntryResponse]
    total: int
    limit: int
    offset: int


# ============================================================
# SECURITY DASHBOARD RESPONSE SCHEMAS
# ============================================================
class FailedLoginTrendResponse(BaseModel):
    last_24_hours: int
    last_7_days: int


class ActiveSessionResponse(BaseModel):
    session_id: int
    user_id: int
    email: str
    created_at: str | None = None
    expires_at: str


class SecurityDashboardResponse(BaseModel):
    failed_login_trends: FailedLoginTrendResponse
    currently_active_sessions: int
    active_sessions: list[ActiveSessionResponse]
    recent_role_changes: list[RoleChangeHistoryResponse]
    lockout_events: list[AuditLogResponse]


class ServiceAPIKeyCreateRequest(BaseModel):
    service_name: str = Field(..., min_length=1)
    expires_at: datetime | None = None


class ServiceAPIKeyCreateResponse(BaseModel):
    id: int
    service_name: str
    api_key: str
    expires_at: datetime | None = None
    is_active: bool


class ServiceAPIKeyResponse(BaseModel):
    id: int
    service_name: str
    expires_at: datetime | None = None
    is_active: bool
    created_at: datetime
    last_used_at: datetime | None = None
