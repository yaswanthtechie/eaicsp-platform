import csv
import io
import json
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.models.auth_audit_logs import (
    AUDIT_OUTCOME_FAILURE,
    AUDIT_OUTCOME_SUCCESS,
    AuthAuditLog,
    normalize_audit_outcome,
)
from app.services.audit_service import (
    FAILURE_EVENTS,
    SUCCESS_EVENTS,
    sanitize_audit_details,
    sanitize_audit_text,
)

# A cell starting with one of these is run as a formula by Excel /
# Google Sheets. Failed-login rows contain the raw username an attacker
# typed, so exported CSV cells must be neutralised.
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(value):
    """Prefix formula-like text with ' so spreadsheets show it as text."""
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def get_audit_outcome(event_type: str) -> str:
    """Return legacy lowercase export outcome ('success', 'failure', or 'unknown')."""
    if event_type in FAILURE_EVENTS:
        return "failure"

    if event_type in SUCCESS_EVENTS:
        return "success"

    return "unknown"


def _resolve_export_outcome(audit: AuthAuditLog) -> str:
    """Map stored outcome to legacy lowercase export values ('success', 'failure', 'unknown')."""
    if isinstance(audit.outcome, str):
        cleaned = audit.outcome.strip().lower()
        if cleaned == "unknown":
            return "unknown"
        if cleaned:
            try:
                canonical = normalize_audit_outcome(audit.outcome)
            except ValueError:
                return get_audit_outcome(audit.event_type)
            if canonical == AUDIT_OUTCOME_FAILURE:
                return "failure"
            if canonical == AUDIT_OUTCOME_SUCCESS:
                return "success"
    return get_audit_outcome(audit.event_type)


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def export_audit_logs(
    db: Session,
    from_date=None,
    to_date=None,
    event_type=None,
    limit: int = 1000,
    offset: int = 0,
    output_format: str = "csv",
):
    query = db.query(AuthAuditLog).order_by(AuthAuditLog.created_at.asc())

    if from_date is not None:
        query = query.filter(AuthAuditLog.created_at >= _normalize_utc(from_date))

    if to_date is not None:
        query = query.filter(AuthAuditLog.created_at <= _normalize_utc(to_date))

    if event_type:
        query = query.filter(
            AuthAuditLog.event_type == event_type.strip().upper()
            if isinstance(event_type, str)
            else event_type
        )

    audit_logs = query.offset(offset).limit(limit).all()

    columns = [
        "timestamp",
        "actor_id",
        "actor_email",
        "action",
        "outcome",
        "ip_address",
        "details",
    ]

    rows = [
        {
            "timestamp": _normalize_utc(audit.created_at).isoformat()
            if audit.created_at
            else "",
            "actor_id": audit.user_id if audit.user_id is not None else "",
            "actor_email": sanitize_audit_text(audit.email or "") or "",
            "action": audit.event_type,
            "outcome": _resolve_export_outcome(audit),
            "ip_address": sanitize_audit_text(audit.ip_address or "") or "",
            "details": sanitize_audit_details(audit.details) or "",
        }
        for audit in audit_logs
    ]

    if output_format.lower() == "json":
        return json.dumps(rows)

    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()
    writer.writerows(
        {key: _csv_safe(value) for key, value in row.items()} for row in rows
    )

    return output.getvalue()
