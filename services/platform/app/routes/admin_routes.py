import json
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.dependencies import (
    ensure_can_grant_role,
    ensure_can_manage_user,
    require_any_role,
    require_permission_or_role,
    require_role,
)
from app.core.password_validator import validate_password
from app.core.revocation_store import revoke_family_cache
from app.core.security import hash_password
from app.core.service_auth import (
    generate_service_api_key,
    hash_service_api_key,
)
from app.core.token_cache import token_cache
from app.database import get_db, get_db_now
from app.models.auth_audit_logs import AuthAuditLog
from app.models.failed_login_attempts import FailedLoginAttempt
from app.models.password_reset_tokens import PasswordResetToken
from app.models.refresh_token import RefreshToken
from app.models.role_change_history import RoleChangeHistory
from app.models.roles import Role as RoleModel
from app.models.service_api_keys import ServiceAPIKey
from app.models.users import User
from app.routes.auth_routes import get_client_ip
from app.schemas.admin import (
    AuditLogResponse,
    SecurityDashboardResponse,
    ServiceAPIKeyCreateRequest,
    ServiceAPIKeyCreateResponse,
    ServiceAPIKeyResponse,
)
from app.schemas.auth import SessionResponse
from app.schemas.user import (
    AdminCreateUserRequest,
    ForceResetPasswordRequest,
    RoleChangeHistoryResponse,
    RoleChangeRequest,
    UserResponse,
)
from app.services.abuse_dashboard_service import get_abuse_dashboard
from app.services.audit_export_service import export_audit_logs
from app.services.audit_service import (
    ACCOUNT_LOCKED,
    ACCOUNT_UNLOCKED,
    LOGIN_FAILED,
    PASSWORD_RESET,
    ROLE_CHANGED,
    SERVICE_KEY_CREATED,
    SERVICE_KEY_REVOKED,
    TOKEN_REVOKED,
    create_audit_log,
)

router = APIRouter(prefix="/api/v1/admin", tags=["Admin"])


class AdminTestResponse(BaseModel):
    message: str
    user: UserResponse


@router.get("/test", response_model=AdminTestResponse)
def admin_test(user=Depends(require_role("ceo", "vp_operations", "platform_admin"))):
    return {
        "message": "Admin access granted",
        "user": {
            "user_id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role.name if user.role else None,
            "is_active": user.is_active,
        },
    }


# ============================================================
# LIST USERS
# ============================================================
@router.get("/users", response_model=list[UserResponse])
def list_users(
    db: Session = Depends(get_db),
    current_user=Depends(
        require_permission_or_role("user:read", "ceo", "vp_operations")
    ),
):
    users = db.query(User).order_by(User.id).all()

    return [
        {
            "user_id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role.name if user.role else None,
            "is_active": user.is_active,
        }
        for user in users
    ]


# ============================================================
# CREATE USER
# ============================================================


@router.post("/users", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    request: AdminCreateUserRequest,
    db: Session = Depends(get_db),
    current_user=Depends(
        require_permission_or_role("user:manage", "ceo", "vp_operations")
    ),
):
    email = request.email.lower()

    existing = db.query(User).filter(User.email == email).first()

    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="User already exists"
        )

    validate_password(request.password)
    role_id = None
    role_name = None
    if request.role is not None:
        role = db.query(RoleModel).filter(RoleModel.name == request.role.value).first()

        if role is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid role"
            )
        ensure_can_grant_role(current_user, role.name)

        role_id = role.id
        role_name = role.name
    now = datetime.now(UTC)

    user = User(
        email=email,
        full_name=request.full_name,
        password=hash_password(request.password),
        role_id=role_id,
        is_active=True,
        password_changed_at=now,
        password_expires_at=now + timedelta(days=90),
    )

    db.add(user)
    db.commit()
    db.refresh(user)

    if role_name is not None:
        history = RoleChangeHistory(
            user_id=user.id,
            old_role=None,
            new_role=role_name,
            changed_by=current_user.id,
        )

        db.add(history)
        db.commit()

    return {
        "user_id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role.name if user.role else None,
        "is_active": user.is_active,
    }


# ============================================================
# DEACTIVATE USER
# ============================================================
@router.patch("/users/{user_id}/deactivate", response_model=UserResponse)
def deactivate_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(
        require_permission_or_role("user:manage", "ceo", "vp_operations")
    ),
):
    user = db.query(User).filter(User.id == user_id).first()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )

    if user.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot deactivate your own account",
        )

    ensure_can_manage_user(current_user, user)

    # Deactivate account
    user.is_active = False
    # Revoke all active refresh tokens/sessions
    now = get_db_now(db)
    active_family_ids = [
        row[0]
        for row in db.query(RefreshToken.family_id)
        .filter(
            RefreshToken.user_id == user.id,
            RefreshToken.is_revoked.is_(False),
            RefreshToken.family_id.isnot(None),
        )
        .distinct()
        .all()
        if row[0] is not None
    ]
    db.query(RefreshToken).filter(
        RefreshToken.user_id == user.id,
        RefreshToken.is_revoked.is_(False),
    ).update(
        {RefreshToken.is_revoked: True, RefreshToken.revoked_at: now},
        synchronize_session=False,
    )

    # Remove all cached access-token responses
    token_cache.invalidate_user(user.id)
    db.commit()
    db.refresh(user)

    for fid in active_family_ids:
        if fid:
            revoke_family_cache(fid)

    return {
        "user_id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role.name if user.role else None,
        "is_active": user.is_active,
    }


# ============================================================
# ASSIGN ROLE
# ============================================================


@router.patch("/users/{user_id}/role", response_model=UserResponse)
def change_user_role(
    user_id: int,
    request: RoleChangeRequest,
    http_request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(
        require_permission_or_role("role:assign", "ceo", "vp_operations")
    ),
):

    user = db.query(User).filter(User.id == user_id).first()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )

    new_role = db.query(RoleModel).filter(RoleModel.name == request.role.value).first()

    if new_role is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid role"
        )
    ensure_can_manage_user(current_user, user)
    ensure_can_grant_role(current_user, new_role.name, target_user_id=user.id)

    old_role = user.role.name if user.role else None

    if old_role == new_role.name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="User already has this role"
        )

    user.role_id = new_role.id

    token_cache.invalidate_user(user.id)

    history = RoleChangeHistory(
        user_id=user.id,
        old_role=old_role,
        new_role=new_role.name,
        changed_by=current_user.id,
    )

    db.add(history)
    create_audit_log(
        db=db,
        event_type=ROLE_CHANGED,
        user_id=user.id,
        email=user.email,
        actor=current_user.email,
        target=user.email,
        ip_address=get_client_ip(http_request),
        user_agent=http_request.headers.get("user-agent"),
        details=(
            f"Role changed from {old_role} to {new_role.name} by user {current_user.id}"
        ),
        outcome="SUCCESS",
    )
    db.commit()
    db.refresh(user)

    return {
        "user_id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role.name if user.role else None,
        "is_active": user.is_active,
    }


# ============================================================
# ROLE CHANGE HISTORY
# ============================================================


@router.get(
    "/users/{user_id}/role-history", response_model=list[RoleChangeHistoryResponse]
)
def role_change_history(
    user_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(
        require_permission_or_role("role:assign", "ceo", "vp_operations")
    ),
):
    user = db.query(User).filter(User.id == user_id).first()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )

    history = (
        db.query(RoleChangeHistory)
        .filter(RoleChangeHistory.user_id == user_id)
        .order_by(
            RoleChangeHistory.changed_at.desc(),
            RoleChangeHistory.id.desc(),
        )
        .all()
    )

    return [
        {
            "id": item.id,
            "user_id": item.user_id,
            "old_role": item.old_role,
            "new_role": item.new_role,
            "changed_by": item.changed_by,
            "changed_at": item.changed_at.isoformat(),
        }
        for item in history
    ]


# ============================================================
# FORCE RESET PASSWORD
# ============================================================


@router.post("/users/{user_id}/force-reset-password")
def force_reset_password(
    user_id: int,
    request: ForceResetPasswordRequest,
    http_request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(
        require_permission_or_role("user:manage", "ceo", "vp_operations")
    ),
):
    user = db.query(User).filter(User.id == user_id).first()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )
    ensure_can_manage_user(current_user, user)

    validate_password(request.new_password)

    now = get_db_now(db)
    client_ip = get_client_ip(http_request)
    user_agent = http_request.headers.get("user-agent")

    try:
        user.password = hash_password(request.new_password)
        user.password_changed_at = now
        user.password_expires_at = now + timedelta(days=90)

        was_locked = user.locked_until is not None
        user.locked_until = None

        db.query(FailedLoginAttempt).filter(
            FailedLoginAttempt.email == user.email.lower(),
        ).delete(synchronize_session=False)

        active_family_ids = [
            row[0]
            for row in db.query(RefreshToken.family_id)
            .filter(
                RefreshToken.user_id == user.id,
                RefreshToken.is_revoked.is_(False),
                RefreshToken.family_id.isnot(None),
            )
            .distinct()
            .all()
            if row[0] is not None
        ]

        db.query(RefreshToken).filter(
            RefreshToken.user_id == user.id,
            RefreshToken.is_revoked.is_(False),
        ).update(
            {
                RefreshToken.is_revoked: True,
                RefreshToken.revoked_at: now,
            },
            synchronize_session=False,
        )

        db.query(PasswordResetToken).filter(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used.is_(False),
        ).update(
            {PasswordResetToken.used: True},
            synchronize_session=False,
        )

        create_audit_log(
            db=db,
            event_type=PASSWORD_RESET,
            user_id=user.id,
            email=user.email,
            actor=current_user.email,
            target=user.email,
            ip_address=client_ip,
            user_agent=user_agent,
            details=f"Password force-reset by admin {current_user.id}",
            outcome="SUCCESS",
        )

        if was_locked:
            create_audit_log(
                db=db,
                event_type=ACCOUNT_UNLOCKED,
                user_id=user.id,
                email=user.email,
                actor=current_user.email,
                target=user.email,
                ip_address=client_ip,
                user_agent=user_agent,
                details=(
                    "Account unlocked via admin force password reset "
                    f"by admin {current_user.id}"
                ),
                outcome="SUCCESS",
            )

        db.commit()
        db.refresh(user)
    except Exception:
        db.rollback()
        raise

    token_cache.invalidate_user(user.id)

    for fid in active_family_ids:
        revoke_family_cache(fid)

    return {"message": "Password reset successfully"}


# ============================================================
# ACTIVE SESSIONS
# ============================================================
@router.get("/users/{user_id}/sessions", response_model=list[SessionResponse])
def list_user_sessions(
    user_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(
        require_permission_or_role("user:read", "ceo", "vp_operations")
    ),
):
    user = db.query(User).filter(User.id == user_id).first()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )

    now = datetime.now(UTC)

    sessions = (
        db.query(RefreshToken)
        .filter(
            RefreshToken.user_id == user_id,
            RefreshToken.is_revoked.is_(False),
            RefreshToken.expires_at > now,
        )
        .order_by(RefreshToken.created_at.desc())
        .all()
    )

    return [
        {
            "id": session.id,
            "user_id": session.user_id,
            "created_at": (
                session.created_at.isoformat()
                if session.created_at is not None
                else None
            ),
            "expires_at": session.expires_at.isoformat(),
            "is_revoked": session.is_revoked,
        }
        for session in sessions
    ]


# ============================================================
# REVOKE SESSION
# ============================================================
@router.delete("/users/{user_id}/sessions/{session_id}")
def revoke_user_session(
    user_id: int,
    session_id: int,
    http_request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(
        require_permission_or_role("user:manage", "ceo", "vp_operations")
    ),
):
    session = (
        db.query(RefreshToken)
        .filter(RefreshToken.id == session_id, RefreshToken.user_id == user_id)
        .first()
    )

    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Session not found"
        )

    target = db.query(User).filter(User.id == user_id).first()
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )
    ensure_can_manage_user(current_user, target)

    if session.is_revoked:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Session already revoked"
        )

    now = get_db_now(db)
    session.is_revoked = True
    session.revoked_at = now
    family_id_to_revoke = session.family_id
    if family_id_to_revoke:
        db.query(RefreshToken).filter(
            RefreshToken.family_id == family_id_to_revoke,
            RefreshToken.is_revoked.is_(False),
        ).update(
            {RefreshToken.is_revoked: True, RefreshToken.revoked_at: now},
            synchronize_session=False,
        )

    create_audit_log(
        db=db,
        event_type=TOKEN_REVOKED,
        user_id=user_id,
        email=target.email,
        actor=current_user.email,
        target=target.email,
        ip_address=get_client_ip(http_request),
        user_agent=http_request.headers.get("user-agent"),
        details=(f"Session {session_id} revoked by user {current_user.id}"),
        outcome="SUCCESS",
    )

    db.commit()

    if family_id_to_revoke:
        revoke_family_cache(family_id_to_revoke)

    return {"message": "Session revoked successfully"}


# ============================================================
# AUDIT LOGS
# ============================================================
@router.get(
    "/audit-logs",
    response_model=list[AuditLogResponse],
)
def get_audit_logs(
    user_id: int | None = Query(default=None),
    event_type: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_permission_or_role("audit:read", "ceo", "vp_operations")
    ),
):
    query = db.query(AuthAuditLog)

    if user_id is not None:
        query = query.filter(AuthAuditLog.user_id == user_id)

    if event_type is not None:
        query = query.filter(AuthAuditLog.event_type == event_type)

    return query.order_by(AuthAuditLog.created_at.desc()).limit(500).all()


# ============================================================
# SECURITY DASHBOARD
# ============================================================


@router.get(
    "/security-dashboard",
    response_model=SecurityDashboardResponse,
)
def security_dashboard(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role("ceo", "vp_operations")),
):

    now = datetime.now(UTC)
    last_24_hours = now - timedelta(hours=24)
    last_7_days = now - timedelta(days=7)

    # --------------------------------------------------------
    # 1. FAILED LOGIN TRENDS
    # --------------------------------------------------------
    failed_login_24h = (
        db.query(AuthAuditLog)
        .filter(
            AuthAuditLog.event_type == LOGIN_FAILED,
            AuthAuditLog.created_at >= last_24_hours,
        )
        .count()
    )

    failed_login_7d = (
        db.query(AuthAuditLog)
        .filter(
            AuthAuditLog.event_type == LOGIN_FAILED,
            AuthAuditLog.created_at >= last_7_days,
        )
        .count()
    )

    failed_login_trends = {
        "last_24_hours": failed_login_24h,
        "last_7_days": failed_login_7d,
    }

    # --------------------------------------------------------
    # 2. CURRENTLY ACTIVE SESSIONS
    # --------------------------------------------------------
    active_sessions = (
        db.query(
            RefreshToken,
            User.email,
        )
        .join(
            User,
            User.id == RefreshToken.user_id,
        )
        .filter(
            RefreshToken.is_revoked.is_(False),
            RefreshToken.expires_at > now,
            User.is_active.is_(True),
        )
        .order_by(RefreshToken.created_at.desc())
        .all()
    )

    active_session_data = [
        {
            "session_id": session.id,
            "user_id": session.user_id,
            "email": email,
            "created_at": (
                session.created_at.isoformat()
                if session.created_at is not None
                else None
            ),
            "expires_at": session.expires_at.isoformat(),
        }
        for session, email in active_sessions
    ]

    # --------------------------------------------------------
    # 3. RECENT ROLE CHANGES
    # --------------------------------------------------------
    role_changes = (
        db.query(RoleChangeHistory)
        .order_by(
            RoleChangeHistory.changed_at.desc(),
            RoleChangeHistory.id.desc(),
        )
        .limit(20)
        .all()
    )

    role_change_data = [
        {
            "id": item.id,
            "user_id": item.user_id,
            "old_role": item.old_role,
            "new_role": item.new_role,
            "changed_by": item.changed_by,
            "changed_at": item.changed_at.isoformat(),
        }
        for item in role_changes
    ]

    # --------------------------------------------------------
    # 4. LOCKOUT EVENTS
    # --------------------------------------------------------
    lockout_events = (
        db.query(AuthAuditLog)
        .filter(AuthAuditLog.event_type == ACCOUNT_LOCKED)
        .order_by(AuthAuditLog.created_at.desc())
        .limit(20)
        .all()
    )

    # --------------------------------------------------------
    # FINAL DASHBOARD RESPONSE
    # --------------------------------------------------------
    return {
        "failed_login_trends": failed_login_trends,
        "currently_active_sessions": len(active_session_data),
        "active_sessions": active_session_data,
        "recent_role_changes": role_change_data,
        "lockout_events": lockout_events,
    }


# ============================================================
# ISSUE SERVICE API KEY
# ============================================================


@router.post(
    "/service-keys",
    response_model=ServiceAPIKeyCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_service_api_key(
    request: ServiceAPIKeyCreateRequest,
    http_request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role("ceo", "vp_operations")),
):
    service_name = request.service_name.strip()
    if not service_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="service_name is required",
        )

    # Generate raw API key
    api_key = generate_service_api_key()

    if request.expires_at is not None and request.expires_at <= datetime.now(UTC):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="expires_at must be in the future",
        )

    # Hash before storing
    key_hash = hash_service_api_key(api_key)

    existing = (
        db.query(ServiceAPIKey)
        .filter(ServiceAPIKey.service_name == service_name)
        .first()
    )
    try:
        if existing is not None:
            # Re-issue / rotate key for the existing service identity to enforce uniqueness
            existing.key_hash = key_hash  # type: ignore[assignment]
            existing.is_active = True  # type: ignore[assignment]
            existing.expires_at = request.expires_at  # type: ignore[assignment]
            existing.created_by = current_user.id  # type: ignore[assignment]
            service_key = existing
        else:
            service_key = ServiceAPIKey(
                service_name=service_name,
                key_hash=key_hash,
                is_active=True,
                expires_at=request.expires_at,
                created_by=current_user.id,
            )
            db.add(service_key)

        db.flush()

        create_audit_log(
            db=db,
            event_type=SERVICE_KEY_CREATED,
            user_id=current_user.id,
            email=current_user.email,
            actor=current_user.email,
            target=service_key.service_name,
            ip_address=get_client_ip(http_request),
            user_agent=http_request.headers.get("user-agent"),
            details=(
                f"Service API key created for "
                f"{service_key.service_name} "
                f"by admin {current_user.id}"
            ),
            outcome="SUCCESS",
        )

        db.commit()
        db.refresh(service_key)
    except Exception:
        db.rollback()
        raise

    return {
        "id": service_key.id,
        "service_name": service_key.service_name,
        "api_key": api_key,
        "expires_at": service_key.expires_at,
        "is_active": service_key.is_active,
    }


# ============================================================
# LIST SERVICE API KEYS
# ============================================================


@router.get(
    "/service-keys",
    response_model=list[ServiceAPIKeyResponse],
)
def list_service_api_keys(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role("ceo", "vp_operations")),
):
    service_keys = (
        db.query(ServiceAPIKey).order_by(ServiceAPIKey.created_at.desc()).all()
    )

    return [
        {
            "id": key.id,
            "service_name": key.service_name,
            "expires_at": key.expires_at,
            "is_active": key.is_active,
            "created_at": key.created_at,
            "last_used_at": key.last_used_at,
        }
        for key in service_keys
    ]


# ============================================================
# REVOKE SERVICE API KEY
# ============================================================


@router.delete("/service-keys/{key_id}")
def revoke_service_api_key(
    key_id: int,
    http_request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role("ceo", "vp_operations")),
):
    service_key = db.query(ServiceAPIKey).filter(ServiceAPIKey.id == key_id).first()

    if service_key is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Service API key not found",
        )

    if not service_key.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Service API key already revoked",
        )

    service_key.is_active = False

    create_audit_log(
        db=db,
        event_type=SERVICE_KEY_REVOKED,
        user_id=current_user.id,
        email=current_user.email,
        actor=current_user.email,
        target=service_key.service_name,
        ip_address=get_client_ip(http_request),
        user_agent=http_request.headers.get("user-agent"),
        details=(
            f"Service API key {key_id} "
            f"for {service_key.service_name} "
            f"revoked by admin {current_user.id}"
        ),
        outcome="SUCCESS",
    )

    db.commit()

    return {
        "message": "Service API key revoked successfully",
        "key_id": key_id,
    }


# ============================================================
# AUDIT EXPORT
# ============================================================
@router.get("/audit/export")
def audit_export(
    from_date: datetime | None = Query(
        default=None,
        description="Export events from this timestamp",
    ),
    to_date: datetime | None = Query(
        default=None,
        description="Export events up to this timestamp",
    ),
    event_type: str | None = Query(
        default=None,
        description="Filter by authentication event type",
    ),
    limit: int = Query(
        default=1000,
        ge=1,
        le=5000,
        description="Maximum number of audit records to export",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        description="Number of audit records to skip",
    ),
    output_format: str = Query(
        default="csv",
        pattern="^(csv|json)$",
        description="Export format",
    ),
    current_user: User = Depends(
        require_permission_or_role("audit:read", "ceo", "vp_operations")
    ),
    db: Session = Depends(get_db),
):
    result = export_audit_logs(
        db=db,
        from_date=from_date,
        to_date=to_date,
        event_type=event_type,
        limit=limit,
        offset=offset,
        output_format=output_format,
    )

    if output_format.lower() == "json":
        return JSONResponse(content=json.loads(result))

    return StreamingResponse(
        iter([result]),
        media_type="text/csv",
        headers={"Content-Disposition": ("attachment; filename=auth_audit_export.csv")},
    )


# ============================================================
# RATELIMITING / ABUSE DETECTION DASHBOARD
# ============================================================


@router.get("/abuse/dashboard")
def abuse_dashboard(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role("ceo", "vp_operations")),
):
    return get_abuse_dashboard(db)
