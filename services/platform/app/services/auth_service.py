import hashlib
import logging
import secrets
import threading
import uuid
from collections import defaultdict
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import jwt
import redis
from fastapi import HTTPException, status
from jwt.exceptions import InvalidTokenError
from sqlalchemy import CursorResult, func, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core import config as app_config
from app.core.config import (
    LOGIN_LOCKOUT_DURATION_MINUTES,
    LOGIN_LOCKOUT_THRESHOLD,
    LOGIN_LOCKOUT_WINDOW_MINUTES,
)
from app.core.event_publisher import publish_event
from app.core.password_validator import validate_password
from app.core.redis_client import get_redis
from app.core.revocation_store import (
    is_family_revoked_in_cache,
    revoke_family_cache,
    set_family_active_token,
)
from app.core.security import (
    build_access_claims,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.core.token_cache import token_cache
from app.database import get_db_now
from app.models.auth_audit_logs import (
    AUDIT_OUTCOME_FAILURE,
    AUDIT_OUTCOME_SUCCESS,
    AuthAuditLog,
)
from app.models.failed_login_attempts import FailedLoginAttempt
from app.models.password_reset_tokens import PasswordResetToken
from app.models.refresh_token import RefreshToken
from app.models.users import User
from app.schemas.auth import RegisterRequest
from app.services.audit_service import (
    ACCOUNT_LOCKED,
    ACCOUNT_UNLOCKED,
    LOGIN_FAILED,
    LOGIN_SUCCESS,
    MFA_FAILED,
    MFA_VERIFIED,
    PASSWORD_RESET,
    REFRESH_TOKEN_REUSE,
    TOKEN_REFRESH,
    TOKEN_REVOKED,
    create_audit_log,
)
from app.services.email_service import MockEmailService
from app.services.mfa_service import create_mfa_challenge, verify_mfa_challenge
from app.services.rate_limit_service import (
    LOGIN_BRUTE_FORCE,
    check_rate_limit,
)

logger = logging.getLogger("auth_requests")

# ============================================================
# LOGIN SECURITY CONFIGURATION
# ============================================================

MAX_ATTEMPTS = LOGIN_LOCKOUT_THRESHOLD

# Failed attempts are counted within this window
WINDOW = timedelta(minutes=LOGIN_LOCKOUT_WINDOW_MINUTES)

# Account remains locked for this duration
LOCKOUT_DURATION = timedelta(minutes=LOGIN_LOCKOUT_DURATION_MINUTES)


def get_lockout_threshold() -> int:
    return app_config.LOGIN_LOCKOUT_THRESHOLD


def get_lockout_window() -> timedelta:
    return timedelta(minutes=app_config.LOGIN_LOCKOUT_WINDOW_MINUTES)


def get_lockout_duration() -> timedelta:
    return timedelta(minutes=app_config.LOGIN_LOCKOUT_DURATION_MINUTES)


RESET_TOKEN_EXPIRE_MINUTES = 15
# Generated once per process to avoid skipping password verification
# when the supplied username does not match an account.
DUMMY_PASSWORD_HASH = hash_password(secrets.token_urlsafe(32))

# ============================================================
# REFRESH TOKEN
# ============================================================


def save_refresh_token(
    db: Session,
    user_id: int,
    token: str,
    expires_at: datetime,
    family_id: str | None = None,
):
    token_hash = hash_token(token)

    if family_id is None:
        try:
            payload = decode_token(token)
            family_id = payload.get("family_id")
        except InvalidTokenError:
            pass
    if family_id is None:
        family_id = str(uuid.uuid4())

    refresh = RefreshToken(
        user_id=user_id,
        token=token_hash,
        expires_at=expires_at,
        family_id=family_id,
    )

    db.add(refresh)

    return refresh


def get_refresh_token(
    db: Session,
    token: str,
):
    now = get_db_now(db)
    token_hash = hash_token(token)

    refresh = (
        db.query(RefreshToken)
        .filter(
            RefreshToken.token == token_hash,
            RefreshToken.is_revoked.is_(False),
            RefreshToken.expires_at > now,
        )
        .first()
    )

    if refresh is None:
        return None

    user = db.query(User).filter(User.id == refresh.user_id).first()

    if user is None:
        return None

    # Deactivated users cannot use refresh tokens
    if not user.is_active:
        return None

    return refresh


def revoke_refresh_token(
    db: Session,
    token: str,
):
    token_hash = hash_token(token)
    refresh = (
        db.query(RefreshToken)
        .filter(
            RefreshToken.token == token_hash,
        )
        .first()
    )

    if refresh is None:
        return False
    refresh.is_revoked = True
    refresh.revoked_at = datetime.now(UTC)
    return True


def revoke_token_family(
    db: Session,
    family_id: str,
) -> None:
    if not family_id:
        return
    now = get_db_now(db)
    db.query(RefreshToken).filter(
        RefreshToken.family_id == family_id,
        RefreshToken.is_revoked.is_(False),
    ).update(
        {RefreshToken.is_revoked: True, RefreshToken.revoked_at: now},
        synchronize_session=False,
    )
    db.commit()
    revoke_family_cache(
        family_id,
        ttl_seconds=app_config.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
    )


def logout_family(
    db: Session,
    refresh: RefreshToken | None = None,
    *,
    family_id: str | None = None,
    user_id: int | None = None,
) -> None:
    """Revoke all refresh tokens in the family and cache family revocation after DB commit."""
    now = get_db_now(db)
    fam_id = refresh.family_id if refresh is not None else family_id
    uid = refresh.user_id if refresh is not None else user_id

    if fam_id:
        db.query(RefreshToken).filter(
            RefreshToken.family_id == fam_id,
            RefreshToken.is_revoked.is_(False),
        ).update(
            {RefreshToken.is_revoked: True, RefreshToken.revoked_at: now},
            synchronize_session=False,
        )
    elif refresh is not None:
        refresh.is_revoked = True
        refresh.revoked_at = now

    if uid is not None:
        create_audit_log(
            db=db,
            event_type=TOKEN_REVOKED,
            user_id=uid,
            details="Refresh token family and access token revoked during logout",
        )

    db.commit()

    if fam_id:
        revoke_family_cache(
            fam_id,
            ttl_seconds=app_config.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        )


def rotate_refresh_token(
    db: Session,
    raw_token: str,
    client_ip: str | None = None,
    user_agent: str | None = None,
) -> dict[str, str]:
    """Rotate a refresh token atomically under the same family.

    Enforces:
    - Single-winner atomic database UPDATE.
    - Configurable grace period window (default: 10s) for in-flight concurrent requests.
    - Token family reuse detection when an ancestor is replayed with active descendants.
    - Fast-path Redis caching and cache reconstruction from DB.
    - Redis cache writes occur strictly AFTER PostgreSQL commits.
    """
    try:
        payload = decode_token(raw_token)
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        ) from None

    if payload.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )

    token_hash = hash_token(raw_token)
    request_db_time = get_db_now(db)

    # Fast-path Redis cache check for family revocation
    family_id_claim = payload.get("family_id")
    if family_id_claim and is_family_revoked_in_cache(family_id_claim):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or revoked refresh token",
        )

    # Atomic PostgreSQL UPDATE to check and mark the refresh token as used
    stmt = (
        update(RefreshToken)
        .where(
            RefreshToken.token == token_hash,
            RefreshToken.is_revoked.is_(False),
            RefreshToken.expires_at > request_db_time,
        )
        .values(
            is_revoked=True,
            revoked_at=request_db_time,
        )
    )
    result = cast(CursorResult[Any], db.execute(stmt))

    if result.rowcount == 0:
        # Atomic update failed: token not found, expired, or already used/revoked
        existing = (
            db.query(RefreshToken).filter(RefreshToken.token == token_hash).first()
        )

        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or revoked refresh token",
            )

        expires_at = existing.expires_at
        if expires_at is not None:
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=UTC)
            if expires_at <= request_db_time:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid or expired refresh token",
                )

        # Token was already revoked / used.
        # Check whether this request arrived within the configurable grace period.
        revoked_at = existing.revoked_at
        if revoked_at is not None:
            if revoked_at.tzinfo is None:
                revoked_at = revoked_at.replace(tzinfo=UTC)
            elapsed_at_arrival = (request_db_time - revoked_at).total_seconds()
        else:
            elapsed_at_arrival = 999999.0

        if (
            -app_config.REFRESH_TOKEN_GRACE_PERIOD_SECONDS
            <= elapsed_at_arrival
            <= app_config.REFRESH_TOKEN_GRACE_PERIOD_SECONDS
        ):
            # Concurrent in-flight request or loser within grace period: return 401 without family revocation.
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or revoked refresh token",
            )

        # Token arrived after grace period (> 10s).
        # Check for genuine reuse:
        # Only treat as genuine reuse if the family actually has active descendants to revoke!
        # If the family was already legitimately revoked (e.g. via logout, password reset,
        # admin session revocation, or previous reuse revocation), there are no active tokens
        # to revoke, and classifying it as a new reuse event would trigger a false security alert.
        fam_id = existing.family_id
        if fam_id:
            active_descendants = (
                db.query(RefreshToken)
                .filter(
                    RefreshToken.family_id == fam_id,
                    RefreshToken.is_revoked.is_(False),
                )
                .update(
                    {
                        RefreshToken.is_revoked: True,
                        RefreshToken.revoked_at: request_db_time,
                    },
                    synchronize_session=False,
                )
            )
            if active_descendants > 0:
                try:
                    existing_user = (
                        db.query(User).filter(User.id == existing.user_id).first()
                    )
                    sub_claim = payload.get("sub")
                    reuse_email = (
                        existing_user.email
                        if existing_user is not None
                        else (sub_claim if isinstance(sub_claim, str) else None)
                    )
                    logger.warning(
                        "Refresh token reuse detected: user_id=%s, family_id=%s. Entire token family revoked.",
                        existing.user_id,
                        fam_id,
                    )
                    create_audit_log(
                        db=db,
                        event_type=REFRESH_TOKEN_REUSE,
                        user_id=existing.user_id,
                        email=reuse_email,
                        actor=reuse_email,
                        target=reuse_email,
                        ip_address=client_ip,
                        user_agent=user_agent,
                        details=f"Revoked refresh token reuse detected for family_id={fam_id}",
                        outcome=AUDIT_OUTCOME_FAILURE,
                    )
                    create_audit_log(
                        db=db,
                        event_type=TOKEN_REVOKED,
                        user_id=existing.user_id,
                        email=reuse_email,
                        actor=reuse_email,
                        target=reuse_email,
                        ip_address=client_ip,
                        user_agent=user_agent,
                        details=f"Token reuse detected for family_id={fam_id}. Entire token family revoked.",
                        outcome=AUDIT_OUTCOME_SUCCESS,
                    )
                    db.commit()
                except Exception:
                    db.rollback()
                    raise

                # Invalidate caches strictly AFTER DB commit
                token_cache.invalidate_user(existing.user_id)
                revoke_family_cache(
                    fam_id,
                    ttl_seconds=app_config.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
                )
            else:
                db.rollback()
        else:
            db.rollback()

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or revoked refresh token",
        )

    # Atomic update succeeded: 1 row transitioned from active to revoked
    refresh = db.query(RefreshToken).filter(RefreshToken.token == token_hash).first()
    if refresh is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or revoked refresh token",
        )

    user = db.query(User).filter(User.id == refresh.user_id).first()

    if user is None or not user.is_active:
        if refresh.family_id:
            revoke_token_family(db, refresh.family_id)
        else:
            db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid user"
        )

    if user.role is None:
        if refresh.family_id:
            revoke_token_family(db, refresh.family_id)
        else:
            db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid user"
        )

    family_id = refresh.family_id or family_id_claim or str(uuid.uuid4())

    new_access_token = create_access_token(build_access_claims(user))
    new_refresh_token = create_refresh_token(
        {
            "sub": user.email,
            "user_id": user.id,
        },
        family_id=family_id,
    )

    new_refresh_expires_at = request_db_time + timedelta(
        days=app_config.REFRESH_TOKEN_EXPIRE_DAYS
    )

    # Save new refresh token under the same family and audit rotation atomically
    try:
        save_refresh_token(
            db=db,
            user_id=user.id,
            token=new_refresh_token,
            expires_at=new_refresh_expires_at,
            family_id=family_id,
        )

        create_audit_log(
            db=db,
            event_type=TOKEN_REFRESH,
            user_id=user.id,
            email=user.email,
            actor=user.email,
            target=user.email,
            ip_address=client_ip,
            user_agent=user_agent,
            details=f"Refresh token rotated for family_id={family_id}",
            outcome=AUDIT_OUTCOME_SUCCESS,
        )

        db.commit()
    except Exception:
        db.rollback()
        raise

    # Update active token hash in Redis cache (best-effort, after DB commit)
    new_token_hash = hash_token(new_refresh_token)
    set_family_active_token(
        family_id,
        new_token_hash,
        ttl_seconds=app_config.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
    )

    return {
        "access_token": new_access_token,
        "refresh_token": new_refresh_token,
        "token_type": "bearer",
    }


# ============================================================
# FAILED LOGIN TRACKING
# ============================================================


def log_failed_login(
    db: Session,
    email: str,
    ip_address: str,
):
    failed_attempt = FailedLoginAttempt(
        email=email.lower(),
        ip_address=ip_address,
        attempted_at=datetime.now(UTC),
    )

    db.add(failed_attempt)
    db.commit()


def get_recent_attempts_by_email(
    db: Session,
    email: str,
):
    cutoff = datetime.now(UTC) - get_lockout_window()

    return (
        db.query(FailedLoginAttempt)
        .filter(
            FailedLoginAttempt.email == email.lower(),
            FailedLoginAttempt.attempted_at >= cutoff,
        )
        .count()
    )


def get_recent_attempts_by_ip(
    db: Session,
    ip_address: str,
):
    cutoff = datetime.now(UTC) - get_lockout_window()

    return (
        db.query(FailedLoginAttempt)
        .filter(
            FailedLoginAttempt.ip_address == ip_address,
            FailedLoginAttempt.attempted_at >= cutoff,
        )
        .count()
    )


# ============================================================
# LOGIN RATE LIMITING
# ============================================================


def check_login_rate_limit(
    db: Session,
    email: str,
    client_ip: str,
):
    """
    Enforce per-IP login rate limiting using the existing Redis rate limiter
    (Criterion 5), and maintain IP-level failed attempt throttling.
    """
    check_rate_limit(
        db=db,
        ip_address=client_ip,
        endpoint="/api/v1/auth/login",
        abuse_event_type=LOGIN_BRUTE_FORCE,
    )

    ip_attempts = get_recent_attempts_by_ip(
        db=db,
        ip_address=client_ip,
    )
    if ip_attempts >= get_lockout_threshold():
        window_minutes = app_config.LOGIN_LOCKOUT_WINDOW_MINUTES
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many login attempts. Try again after {window_minutes} minutes.",
        )


# ============================================================
# ACCOUNT LOCKOUT HELPER
# ============================================================


_RELEASE_LOCK_GUARD_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
end
return 0
"""

_nonexistent_fallback_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
_nonexistent_fallback_locks_guard = threading.Lock()


def _get_nonexistent_fallback_lock(username: str) -> threading.Lock:
    with _nonexistent_fallback_locks_guard:
        return _nonexistent_fallback_locks[username]


def _is_postgresql_session(db: Session) -> bool:
    bind = db.get_bind()
    return bind is not None and bind.dialect.name == "postgresql"


def _nonexistent_pg_lock_key(username: str) -> int:
    digest = hashlib.sha256(f"nonexistent_lock:{username}".encode()).digest()[:8]
    return int.from_bytes(digest, "big", signed=True)


def _acquire_nonexistent_pg_advisory_lock(db: Session, username: str) -> None:
    if _is_postgresql_session(db):
        db.execute(
            text("SELECT pg_advisory_xact_lock(:lock_key)"),
            {"lock_key": _nonexistent_pg_lock_key(username)},
        )


def _has_active_nonexistent_lock(
    db: Session,
    username: str,
    now_utc: datetime,
    duration: timedelta,
) -> bool:
    existing_lock = (
        db.query(AuthAuditLog)
        .filter(
            AuthAuditLog.email == username,
            AuthAuditLog.event_type.in_([ACCOUNT_LOCKED, ACCOUNT_UNLOCKED]),
        )
        .order_by(
            AuthAuditLog.created_at.desc(),
            AuthAuditLog.id.desc(),
        )
        .first()
    )
    if existing_lock is None or existing_lock.event_type != ACCOUNT_LOCKED:
        return False

    locked_at = existing_lock.created_at
    if locked_at.tzinfo is None:
        locked_at = locked_at.replace(tzinfo=UTC)
    return locked_at + duration > now_utc


def _release_redis_lock_guard(guard_key: str, guard_token: str) -> None:
    try:
        get_redis().eval(_RELEASE_LOCK_GUARD_SCRIPT, 1, guard_key, guard_token)
    except redis.RedisError as exc:
        logger.warning(
            "Failed to release Redis nonexistent lock guard %s after DB rollback: %s",
            guard_key,
            exc,
        )


def _nonexistent_lock_guard_key(username: str) -> str:
    return f"platform:nonexistent_lock:{username}"


def _is_nonexistent_account_locked(
    db: Session,
    username: str,
    client_ip: str | None = None,
) -> bool:
    """
    Check lockout status for a non-existent account consistently with real users:
    - A non-existent account enters lockout only after reaching threshold N within window M
      (recorded by ACCOUNT_LOCKED).
    - Once locked, it remains locked for duration L (regardless of window M).
    - When duration L expires, failed attempts for the username are cleared atomically
      across workers and one ACCOUNT_UNLOCKED audit event is recorded.
    """
    attempt_count, latest_attempt_at = (
        db.query(
            func.count(FailedLoginAttempt.id),
            func.max(FailedLoginAttempt.attempted_at),
        )
        .filter(FailedLoginAttempt.email == username)
        .one()
    )
    if (
        not attempt_count
        or attempt_count < get_lockout_threshold()
        or latest_attempt_at is None
    ):
        return False

    last_lock_event = (
        db.query(AuthAuditLog)
        .filter(
            AuthAuditLog.email == username,
            AuthAuditLog.event_type.in_([ACCOUNT_LOCKED, ACCOUNT_UNLOCKED]),
        )
        .order_by(AuthAuditLog.created_at.desc(), AuthAuditLog.id.desc())
        .first()
    )
    if last_lock_event is None or last_lock_event.event_type != ACCOUNT_LOCKED:
        return False

    now = datetime.now(UTC)
    duration = get_lockout_duration()

    locked_at = last_lock_event.created_at
    if locked_at.tzinfo is None:
        locked_at = locked_at.replace(tzinfo=UTC)

    attempt_at = latest_attempt_at
    if attempt_at.tzinfo is None:
        attempt_at = attempt_at.replace(tzinfo=UTC)

    # Active if both the recorded ACCOUNT_LOCKED timestamp and latest attempt are within duration L.
    if locked_at + duration > now and attempt_at + duration > now:
        return True

    # Lockout duration has expired: atomically clear failed attempts so only one worker unlocks.
    deleted = (
        db.query(FailedLoginAttempt)
        .filter(
            FailedLoginAttempt.email == username,
            FailedLoginAttempt.attempted_at <= now,
        )
        .delete(synchronize_session=False)
    )
    if deleted > 0:
        try:
            create_audit_log(
                db=db,
                event_type=ACCOUNT_UNLOCKED,
                user_id=None,
                email=username,
                actor=username,
                target=username,
                ip_address=client_ip,
                details="Account unlocked after lockout period expired",
                outcome=AUDIT_OUTCOME_SUCCESS,
            )
            db.commit()
        except Exception:
            db.rollback()
            raise
        try:
            get_redis().delete(_nonexistent_lock_guard_key(username))
        except redis.RedisError as exc:
            logger.warning(
                "Failed to delete Redis nonexistent lock guard for %s after unlock: %s",
                username,
                exc,
            )
    else:
        db.rollback()

    return False


def is_account_locked(
    user: User,
    db: Session | None = None,
    client_ip: str | None = None,
) -> bool:
    """
    Returns True when the account is currently locked.

    If the lock period has expired, the lock is cleared atomically across
    all processes/workers and an ACCOUNT_UNLOCKED audit event is recorded.
    """

    if not user.locked_until:
        return False

    now = datetime.now(UTC)

    locked_until = user.locked_until

    # SQLite can return timezone-naive datetime values.
    if locked_until.tzinfo is None:
        locked_until = locked_until.replace(tzinfo=UTC)

    if locked_until > now:
        return True

    # Lock period expired.
    if db is not None:
        # Atomic database-level conditional update (works across all worker processes):
        # Only ONE worker process will match locked_until <= now and update to NULL.
        updated = (
            db.query(User)
            .filter(
                User.id == user.id,
                User.locked_until.is_not(None),
                User.locked_until <= now,
            )
            .update({"locked_until": None}, synchronize_session=False)
        )

        if updated > 0:
            user.locked_until = None

            # Reset failed login attempts counter so user starts with a clean slate
            db.query(FailedLoginAttempt).filter(
                FailedLoginAttempt.email == user.email.lower(),
            ).delete(synchronize_session=False)

            create_audit_log(
                db=db,
                event_type=ACCOUNT_UNLOCKED,
                user_id=user.id,
                email=user.email,
                actor=user.email,
                target=user.email,
                ip_address=client_ip,
                details="Account unlocked after lockout period expired",
                outcome="SUCCESS",
            )
            db.commit()
            return False
        else:
            # Another concurrent worker process has already unlocked the account.
            db.rollback()
            db.refresh(user)
            if user.locked_until:
                current_lu = user.locked_until
                if current_lu.tzinfo is None:
                    current_lu = current_lu.replace(tzinfo=UTC)
                if current_lu > now:
                    return True
            user.locked_until = None
            return False
    else:
        user.locked_until = None

    return False


# ============================================================
# RATE LIMIT LOCKS
# ============================================================
# One lock per email account bucket
_rate_limit_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)

_rate_limit_locks_guard = threading.Lock()


def _get_bucket_lock(
    email: str,
    client_ip: str | None = None,
) -> threading.Lock:

    key = f"auth:{email.lower().strip()}"

    with _rate_limit_locks_guard:
        return _rate_limit_locks[key]


# ============================================================
# REGISTER
# ============================================================


def register_user(
    db: Session,
    request: RegisterRequest,
):
    email_address = request.email.lower()

    existing = db.query(User).filter(User.email == email_address).first()

    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User already exists",
        )

    # Validate password before hashing
    validate_password(request.password)

    hashed_password = hash_password(request.password)
    now = get_db_now(db)
    user = User(
        email=email_address,
        full_name=request.full_name,
        password=hashed_password,
        role_id=None,
        is_active=True,
        password_changed_at=now,
        password_expires_at=now + timedelta(days=90),
    )

    db.add(user)
    db.commit()
    db.refresh(user)
    return {"message": "User registered successfully"}


# ============================================================
# BASIC LOGIN
# ============================================================


def login(
    db: Session,
    username: str,
    password: str,
):
    username = username.lower()

    user = db.query(User).filter(User.email == username).first()

    password_hash = user.password if user is not None else DUMMY_PASSWORD_HASH

    if not verify_password(password, password_hash):
        return None

    return user


# ============================================================
# LOGIN
# ============================================================
def login_user(
    db: Session,
    username: str,
    password: str,
    client_ip: str,
    user_agent: str | None = None,
):
    username = username.strip().lower()

    lock = _get_bucket_lock(
        username,
        client_ip,
    )

    with lock:
        # ----------------------------------------------------
        # 1. Find user
        # ----------------------------------------------------

        user = db.query(User).filter(User.email == username).first()

        # ----------------------------------------------------
        # 2. Check account lockout FIRST (Criterion 6: no user enumeration)
        # ----------------------------------------------------

        if user is not None:
            if is_account_locked(user, db=db, client_ip=client_ip):
                raise HTTPException(
                    status_code=status.HTTP_423_LOCKED,
                    detail="Account is temporarily locked. Try again later.",
                )
        else:
            if _is_nonexistent_account_locked(db, username, client_ip=client_ip):
                raise HTTPException(
                    status_code=status.HTTP_423_LOCKED,
                    detail="Account is temporarily locked. Try again later.",
                )

        # ----------------------------------------------------
        # 3. Check login rate limit via Redis (Criterion 5)
        # ----------------------------------------------------

        check_login_rate_limit(
            db=db,
            email=username,
            client_ip=client_ip,
        )

        # ----------------------------------------------------
        # 4. Validate username/password
        # ----------------------------------------------------

        password_hash = user.password if user is not None else DUMMY_PASSWORD_HASH
        password_is_valid = verify_password(password, password_hash)

        if user is None or not password_is_valid:
            # Record failed attempt
            log_failed_login(
                db=db,
                email=username,
                ip_address=client_ip,
            )

            # Count attempts for this email within window M
            attempts = get_recent_attempts_by_email(
                db=db,
                email=username,
            )

            # ------------------------------------------------
            # 5. Lock account after threshold N
            # ------------------------------------------------

            if attempts >= get_lockout_threshold():
                should_audit_lock = True
                locked_user_id: int | None = None
                lock_until_time: datetime | None = None
                redis_guard_key: str | None = None
                redis_guard_token: str | None = None

                with ExitStack() as fallback_stack:
                    try:
                        if user is not None:
                            now_utc = datetime.now(UTC)
                            lock_until_time = now_utc + get_lockout_duration()
                            rows_locked = (
                                db.query(User)
                                .filter(
                                    User.id == user.id,
                                    (User.locked_until.is_(None))
                                    | (User.locked_until <= now_utc),
                                )
                                .update(
                                    {"locked_until": lock_until_time},
                                    synchronize_session=False,
                                )
                            )
                            if rows_locked > 0:
                                locked_user_id = user.id
                            else:
                                should_audit_lock = False
                        else:
                            # Non-existent account:
                            # 1. On PostgreSQL, acquire a per-email pg_advisory_xact_lock
                            #    so concurrent workers serialize across processes even if
                            #    Redis is unavailable.
                            # 2. Check persisted active lockout in DB first.
                            # 3. Acquire a token-owned Redis SET NX guard; if DB commit
                            #    fails, the owner token is released so retries can log
                            #    ACCOUNT_LOCKED.
                            # 4. If Redis raises RedisError on SQLite, fall back to a
                            #    per-username process lock + fresh snapshot DB check.
                            now_utc = datetime.now(UTC)
                            duration = get_lockout_duration()
                            _acquire_nonexistent_pg_advisory_lock(db, username)

                            if _has_active_nonexistent_lock(
                                db, username, now_utc, duration
                            ):
                                should_audit_lock = False
                            else:
                                candidate_key = _nonexistent_lock_guard_key(username)
                                candidate_token = uuid.uuid4().hex
                                lock_ttl = max(1, int(duration.total_seconds()))
                                try:
                                    acquired = bool(
                                        get_redis().set(
                                            candidate_key,
                                            candidate_token,
                                            nx=True,
                                            ex=lock_ttl,
                                        )
                                    )
                                    if acquired:
                                        redis_guard_key = candidate_key
                                        redis_guard_token = candidate_token
                                    else:
                                        should_audit_lock = False
                                except redis.RedisError as exc:
                                    logger.warning(
                                        "Redis unavailable for nonexistent lock guard "
                                        "(%s); falling back to DB deduplication: %s",
                                        username,
                                        exc,
                                    )
                                    if not _is_postgresql_session(db):
                                        fallback_stack.enter_context(
                                            _get_nonexistent_fallback_lock(username)
                                        )
                                        db.rollback()
                                    if _has_active_nonexistent_lock(
                                        db, username, datetime.now(UTC), duration
                                    ):
                                        should_audit_lock = False

                        if should_audit_lock:
                            create_audit_log(
                                db=db,
                                event_type=ACCOUNT_LOCKED,
                                user_id=user.id if user else None,
                                email=username,
                                actor=username,
                                target=username,
                                ip_address=client_ip,
                                user_agent=user_agent,
                                details=(
                                    f"Account locked after {get_lockout_threshold()} "
                                    "failed login attempts"
                                ),
                                outcome=AUDIT_OUTCOME_FAILURE,
                            )

                        db.commit()
                    except Exception:
                        db.rollback()
                        if (
                            redis_guard_key is not None
                            and redis_guard_token is not None
                        ):
                            _release_redis_lock_guard(
                                redis_guard_key, redis_guard_token
                            )
                        raise

                # Execute side effects ONLY after DB transaction commits.
                if (
                    locked_user_id is not None
                    and user is not None
                    and lock_until_time is not None
                ):
                    user.locked_until = lock_until_time
                    token_cache.invalidate_user(locked_user_id)
                    try:
                        publish_event(
                            "platform.user.locked",
                            {
                                "user_id": locked_user_id,
                            },
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(
                            "Failed to publish platform.user.locked for user_id=%s: %s",
                            locked_user_id,
                            exc,
                        )

                raise HTTPException(
                    status_code=status.HTTP_423_LOCKED,
                    detail=(
                        "Account is temporarily locked "
                        "after multiple failed login attempts."
                    ),
                )

            # ------------------------------------------------
            # 6. Normal failed login
            # ------------------------------------------------

            create_audit_log(
                db=db,
                event_type=LOGIN_FAILED,
                user_id=user.id if user else None,
                email=username,
                actor=username,
                target=username,
                ip_address=client_ip,
                user_agent=user_agent,
                details="Invalid credentials",
                outcome="FAILURE",
            )

            db.commit()

            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid credentials",
            )

        # ----------------------------------------------------
        # 7. Check account active
        # ----------------------------------------------------

        if not user.is_active:
            create_audit_log(
                db=db,
                event_type=LOGIN_FAILED,
                user_id=user.id,
                email=user.email,
                actor=user.email,
                target=user.email,
                ip_address=client_ip,
                user_agent=user_agent,
                details="Inactive user",
                outcome="FAILURE",
            )

            db.commit()

            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid credentials",
            )

        # ----------------------------------------------------
        # 8. Check role
        # ----------------------------------------------------

        if not user.role:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User role is not assigned",
            )

        # ----------------------------------------------------
        # 9. Check password expiry
        # ----------------------------------------------------

        now = get_db_now(db)

        if user.password_expires_at:
            password_expires_at = user.password_expires_at

            if password_expires_at.tzinfo is None:
                password_expires_at = password_expires_at.replace(tzinfo=UTC)

            if password_expires_at <= now:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=("Password has expired. Please reset your password."),
                )

        # ----------------------------------------------------
        # 10-11. MFA challenge (if enabled) OR tokens
        # ----------------------------------------------------

        if app_config.MFA_ENABLED:
            challenge_id, otp = create_mfa_challenge(user_id=user.id)

            MockEmailService.send_mfa_otp(
                email=user.email,
                otp=otp,
            )

            login_response = {
                "mfa_required": True,
                "challenge_id": challenge_id,
                "message": "OTP sent. Verify the OTP to complete login.",
            }

            audit_details = "Password authentication successful; MFA required"

        else:
            access_token = create_access_token(build_access_claims(user))

            refresh_token = create_refresh_token(
                {
                    "sub": user.email,
                    "user_id": user.id,
                }
            )

            save_refresh_token(
                db=db,
                user_id=user.id,
                token=refresh_token,
                expires_at=(
                    datetime.now(UTC)
                    + timedelta(days=app_config.REFRESH_TOKEN_EXPIRE_DAYS)
                ),
            )

            login_response = {
                "access_token": access_token,
                "refresh_token": refresh_token,
                "token_type": "bearer",
            }

            audit_details = "Login Successful"

        # ----------------------------------------------------
        # 12. Successful password authentication audit
        # ----------------------------------------------------

        create_audit_log(
            db=db,
            event_type=LOGIN_SUCCESS,
            user_id=user.id,
            email=user.email,
            actor=user.email,
            target=user.email,
            ip_address=client_ip,
            user_agent=user_agent,
            details=audit_details,
            outcome="SUCCESS",
        )

        logger.info(
            "Password authentication succeeded | user_id=%s | role=%s | %s",
            user.id,
            user.role.name,
            audit_details,
        )

        # ----------------------------------------------------
        # 13. Clear failed attempts
        # ----------------------------------------------------

        db.query(FailedLoginAttempt).filter(
            FailedLoginAttempt.email == username,
        ).delete(
            synchronize_session=False,
        )

        db.commit()

        # ----------------------------------------------------
        # 14. Return MFA challenge / tokens
        # ----------------------------------------------------
        return login_response


# ============================================================
# PASSWORD RESET REQUEST
# ============================================================


def request_password_reset(
    db: Session,
    email: str,
):
    email = email.lower()

    user = db.query(User).filter(User.email == email).with_for_update().first()

    if user is None:
        return

    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(UTC) + timedelta(minutes=RESET_TOKEN_EXPIRE_MINUTES)

    try:
        # Invalidate all previous unused reset tokens atomically with new token creation
        db.query(PasswordResetToken).filter(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used.is_(False),
        ).update(
            {
                PasswordResetToken.used: True,
            },
            synchronize_session=False,
        )

        reset_token = PasswordResetToken(
            user_id=user.id,
            token=token,
            expires_at=expires_at,
            used=False,
        )

        db.add(reset_token)
        db.commit()
    except Exception:
        db.rollback()
        raise

    MockEmailService.send_password_reset_email(
        email=user.email,
        reset_token=token,
    )


# ============================================================
# PASSWORD RESET
# ============================================================


def reset_password(
    db: Session,
    token: str,
    new_password: str,
):
    reset_token = (
        db.query(PasswordResetToken).filter(PasswordResetToken.token == token).first()
    )

    if reset_token is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid password reset token",
        )

    if reset_token.used:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password reset token already used",
        )

    now = get_db_now(db)

    expires_at = reset_token.expires_at

    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)

    if expires_at <= now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password reset token has expired",
        )

    user = db.query(User).filter(User.id == reset_token.user_id).first()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid password reset token",
        )

    # Validate new password before entering atomic write transaction
    validate_password(new_password)
    new_password_hash = hash_password(new_password)

    try:
        # Atomically claim the token so two concurrent requests cannot consume it twice
        try:
            claimed = (
                db.query(PasswordResetToken)
                .filter(
                    PasswordResetToken.id == reset_token.id,
                    PasswordResetToken.used.is_(False),
                    PasswordResetToken.expires_at > now,
                )
                .update(
                    {PasswordResetToken.used: True},
                    synchronize_session=False,
                )
            )
        except OperationalError:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Password reset token already used",
            ) from None

        if claimed == 0:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Password reset token already used",
            )

        # Update password and lifecycle dates
        user.password = new_password_hash
        user.password_changed_at = now
        user.password_expires_at = now + timedelta(days=90)

        # Unlock account and clear failed attempts for this user after successful reset
        was_locked = user.locked_until is not None
        user.locked_until = None

        db.query(FailedLoginAttempt).filter(
            FailedLoginAttempt.email == user.email.lower(),
        ).delete(synchronize_session=False)

        if was_locked:
            create_audit_log(
                db=db,
                event_type=ACCOUNT_UNLOCKED,
                user_id=user.id,
                email=user.email,
                actor=user.email,
                target=user.email,
                details="Account unlocked via password reset",
                outcome=AUDIT_OUTCOME_SUCCESS,
            )

        # Collect active family IDs before revoking refresh tokens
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

        # Revoke all active refresh tokens and record revocation time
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

        create_audit_log(
            db=db,
            event_type=PASSWORD_RESET,
            user_id=user.id,
            email=user.email,
            actor=user.email,
            target=user.email,
            details="Password reset completed",
            outcome=AUDIT_OUTCOME_SUCCESS,
        )

        db.commit()

    except HTTPException:
        raise
    except Exception:
        db.rollback()
        raise

    # Invalidate cached auth tokens only after transaction commits
    token_cache.invalidate_user(user.id)

    # Evict Redis family cache after successful DB commit
    for fid in active_family_ids:
        if fid:
            revoke_family_cache(fid)


def complete_mfa_login(
    db: Session, challenge_id: str, otp: str, client_ip: str
) -> dict:
    """Verify the OTP for a pending MFA challenge and issue tokens."""

    user_id = verify_mfa_challenge(challenge_id, otp)

    user = (
        db.query(User).filter(User.id == user_id).first()
        if user_id is not None
        else None
    )

    if user is None or not user.is_active or user.role is None:
        create_audit_log(
            db=db,
            event_type=MFA_FAILED,
            user_id=user.id if user else None,
            email=user.email if user else None,
            ip_address=client_ip,
            details="MFA verification failed (invalid, expired, reused or wrong OTP)",
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired MFA code",
        )

    access_token = create_access_token(build_access_claims(user))
    refresh_token = create_refresh_token({"sub": user.email, "user_id": user.id})

    save_refresh_token(
        db=db,
        user_id=user.id,
        token=refresh_token,
        expires_at=datetime.now(UTC)
        + timedelta(days=app_config.REFRESH_TOKEN_EXPIRE_DAYS),
    )

    create_audit_log(
        db=db,
        event_type=MFA_VERIFIED,
        user_id=user.id,
        email=user.email,
        ip_address=client_ip,
        details="MFA verification successful; tokens issued",
    )
    db.commit()

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
    }
