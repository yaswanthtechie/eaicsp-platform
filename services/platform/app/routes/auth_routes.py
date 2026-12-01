import logging
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.core.config import TRUST_PROXY
from app.core.dependencies import get_current_user, oauth2_scheme
from app.core.permissions import ROLE_PERMISSIONS
from app.core.revocation_store import is_token_revoked, revoke_token
from app.core.security import (
    build_access_claims,
    create_access_token,
    create_refresh_token,
    decode_token,
)
from app.core.service_auth import verify_service_api_key
from app.core.token_cache import token_cache
from app.database import get_db
from app.models.refresh_token import RefreshToken
from app.models.users import User
from app.schemas.auth import (
    AccessTokenResponse,
    LogoutRequest,
    MFAChallengeResponse,
    MFATokenResponse,
    MFAVerifyRequest,
    PasswordResetConfirm,
    PasswordResetRequest,
    RefreshRequest,
    RegisterRequest,
    SSOLoginRequest,
    SSOTokenResponse,
    TokenResponse,
    VerifyResponse,
)
from app.services.audit_service import (
    LOGOUT,
    REFRESH_TOKEN_REUSE,
    TOKEN_REFRESH,
    TOKEN_REVOKED,
    create_audit_log,
)
from app.services.auth_service import (
    complete_mfa_login,
    get_refresh_token,
    login_user,
    register_user,
    request_password_reset,
    reset_password,
    save_refresh_token,
)
from app.services.rate_limit_service import (
    MFA_ABUSE,
    RATE_LIMIT_EXCEEDED,
    SSO_ABUSE,
    check_rate_limit,
)
from app.services.sso_service import mock_sso_login

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])


def get_client_ip(request: Request) -> str:
    # Only trust X-Forwarded-For when we are actually behind a proxy we control.
    # Otherwise any caller can forge it and reset their own rate-limit bucket.
    if TRUST_PROXY:
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


# ============================================================
# REGISTER
# ============================================================


@router.post("/register")
def register(request: RegisterRequest, db: Session = Depends(get_db)):
    return register_user(db=db, request=request)


# ============================================================
# LOGIN
# ============================================================


@router.post("/login", response_model=TokenResponse | MFAChallengeResponse)
def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):

    client_ip = get_client_ip(request)
    user_agent = request.headers.get("user-agent")

    return login_user(
        db=db,
        username=form_data.username,
        password=form_data.password,
        client_ip=client_ip,
        user_agent=user_agent,
    )


# ============================================================
# REFRESH TOKEN
# ============================================================


@router.post("/refresh", response_model=AccessTokenResponse)
def refresh_token(
    request: Request,
    body: RefreshRequest,
    db: Session = Depends(get_db),
):
    client_ip = get_client_ip(request)
    user_agent = request.headers.get("user-agent")

    try:
        payload = decode_token(body.refresh_token)

    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        ) from None

    if payload.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )

    refresh = get_refresh_token(db=db, token=body.refresh_token)

    if refresh is None:
        # Check if this token was previously revoked (refresh-token reuse detection)
        revoked = (
            db.query(RefreshToken)
            .filter(
                RefreshToken.token == body.refresh_token,
                RefreshToken.is_revoked.is_(True),
            )
            .first()
        )
        if revoked:
            revoked_user = db.query(User).filter(User.id == revoked.user_id).first()
            sub_claim = payload.get("sub")
            reuse_email = (
                revoked_user.email
                if revoked_user is not None
                else (sub_claim if isinstance(sub_claim, str) else None)
            )
            create_audit_log(
                db=db,
                event_type=REFRESH_TOKEN_REUSE,
                user_id=revoked.user_id,
                email=reuse_email,
                actor=reuse_email,
                target=reuse_email,
                ip_address=client_ip,
                user_agent=user_agent,
                details="Revoked refresh token reuse attempted",
                outcome="FAILURE",
            )
            db.commit()

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or revoked refresh token",
        )

    user = db.query(User).filter(User.id == refresh.user_id).first()

    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid user"
        )

    if user.role is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid user"
        )
    new_access_token = create_access_token(build_access_claims(user))

    new_refresh_token = create_refresh_token(
        {
            "sub": user.email,
            "user_id": user.id,
        }
    )

    new_refresh_expires_at = datetime.now(UTC) + timedelta(days=7)

    # Revoke the old refresh token.
    refresh.is_revoked = True

    # Save the new refresh token.
    save_refresh_token(
        db=db,
        user_id=user.id,
        token=new_refresh_token,
        expires_at=new_refresh_expires_at,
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
        details="Refresh token rotated and access token issued",
        outcome="SUCCESS",
    )

    db.commit()

    return {
        "access_token": new_access_token,
        "refresh_token": new_refresh_token,
        "token_type": "bearer",
    }


# ============================================================
# PERMISSIONS
# ============================================================


@router.get("/me/permissions")
def my_permissions(user=Depends(get_current_user)):
    if user.role is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User role has not been assigned",
        )

    role = user.role.name

    permissions = ROLE_PERMISSIONS.get(role, set())

    return {
        "role": role,
        "permissions": sorted(permissions),
    }


# ============================================================
# LOGOUT
# ============================================================
@router.post("/logout")
def logout(
    request: Request,
    body: LogoutRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    access_token: str = Depends(oauth2_scheme),
):

    client_ip = get_client_ip(request)
    user_agent = request.headers.get("user-agent")

    refresh = (
        db.query(RefreshToken).filter(RefreshToken.token == body.refresh_token).first()
    )

    if refresh is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Refresh token not found",
        )
    if refresh.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot revoke another user's session",
        )

    if refresh.is_revoked:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Refresh token already revoked",
        )

        # --------------------------------------------------------
    # Revoke the access token in shared Redis FIRST.
    #
    # If Redis cannot store the revocation, stop with 503 and
    # commit nothing: logout must never report success while the
    # access token is still valid on other instances. The user
    # can simply retry.
    # --------------------------------------------------------
    payload = decode_token(access_token)
    remaining_ttl = int(payload.get("exp", 0) - datetime.now(UTC).timestamp())

    if remaining_ttl > 0 and not revoke_token(access_token, remaining_ttl):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Logout is temporarily unavailable. Please try again.",
        )

    token_cache.delete(access_token)

    refresh.is_revoked = True

    create_audit_log(
        db=db,
        event_type=LOGOUT,
        user_id=current_user.id,
        email=current_user.email,
        actor=current_user.email,
        target=current_user.email,
        ip_address=client_ip,
        user_agent=user_agent,
        details="User logged out; refresh and access tokens revoked",
        outcome="SUCCESS",
    )

    create_audit_log(
        db=db,
        event_type=TOKEN_REVOKED,
        user_id=refresh.user_id,
        email=current_user.email,
        actor=current_user.email,
        target=current_user.email,
        ip_address=client_ip,
        user_agent=user_agent,
        details="Refresh token and access token revoked during logout",
        outcome="SUCCESS",
    )

    db.commit()

    return {"message": "Logged out successfully"}


# ============================================================
# PASSWORD REQUEST
# ============================================================
@router.post("/password-reset/request")
def password_reset_request(
    payload: PasswordResetRequest,
    db: Session = Depends(get_db),
):
    request_password_reset(
        db=db,
        email=payload.email,
    )

    return {"message": "If the account exists, a password reset token has been sent."}


# ============================================================
# PASSWORD CONFIRM
# ============================================================
@router.post("/password-reset/reset")
def password_reset_confirm(
    payload: PasswordResetConfirm,
    db: Session = Depends(get_db),
):
    reset_password(
        db=db,
        token=payload.token,
        new_password=payload.new_password,
    )

    return {"message": "Password has been reset successfully."}


# ============================================================
# SERVICE-VERIFY
# ============================================================

logger = logging.getLogger("platform.request")


@router.post("/service-verify")
def service_verify(
    service=Depends(verify_service_api_key),
):
    return {
        "authenticated": True,
        "service": service["service"],
        "auth_type": service["auth_type"],
    }


# ============================================================
# VERIFY
# ============================================================
@router.post(
    "/verify",
    response_model=VerifyResponse,
)
def verify_access_token(
    request: Request,
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
    x_caller_service: str | None = Header(
        default=None,
        alias="X-Caller-Service",
    ),
):

    client_ip = get_client_ip(request)

    # The header identifies the calling service for per-service rate
    # limiting. It is optional: callers that omit it share an "unknown"
    # bucket rather than being rejected, so /verify keeps its Round 5
    # contract (200 on a valid token, 401 on an invalid one).
    caller_service = (
        x_caller_service.strip().lower()
        if x_caller_service and x_caller_service.strip()
        else "unknown"
    )

    # -------------------------------------------------
    # ONE rate-limit check
    # Per-service bucket:
    # inventory:/api/v1/auth/verify
    # supplier:/api/v1/auth/verify
    # compliance:/api/v1/auth/verify
    # -------------------------------------------------
    check_rate_limit(
        db=db,
        ip_address=client_ip,
        endpoint="/api/v1/auth/verify",
        abuse_event_type=RATE_LIMIT_EXCEEDED,
        caller_service=caller_service,
    )

    # -------------------------------------------------
    # Check cache BEFORE JWT decode and DB query
    # -------------------------------------------------
    # -------------------------------------------------
    # Check shared Redis revocation BEFORE cache
    # -------------------------------------------------
    if is_token_revoked(token):
        logger.info("Token verification rejected: token revoked")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token revoked",
        )

    # -------------------------------------------------
    # Check cache AFTER revocation check
    # -------------------------------------------------
    cached_response = token_cache.get(token)

    if cached_response is not None:
        if "user_uuid" not in cached_response:
            logger.info(
                "Token verification cache HIT has legacy format (missing user_uuid); evicting and treating as MISS"
            )
            token_cache.delete(token)
            cached_response = None
        else:
            logger.info("Token verification cache HIT")
            return cached_response

    logger.info("Token verification cache MISS")

    # -------------------------------------------------
    # Cache miss -> decode JWT
    # -------------------------------------------------
    try:
        payload = decode_token(token)

        if payload.get("type") != "access":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired token",
            )

        email = payload.get("sub")

        if not email:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired token",
            )

        email = email.lower()

    except HTTPException:
        raise

    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        ) from None

    except Exception:  # noqa: BLE001 - Convert unexpected token errors to 401.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        ) from None
    # -------------------------------------------------
    # DB lookup only on cache MISS
    # -------------------------------------------------
    user = db.query(User).filter(User.email == email).first()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )

    if user.email.lower() != email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )
    # -------------------------------------------------
    # locked users cannot verify existing tokens
    # -------------------------------------------------
    if user.locked_until is not None:
        locked_until = user.locked_until

        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=UTC)

        if locked_until > datetime.now(UTC):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired token",
            )

    # -------------------------------------------------
    # include fine-grained permissions
    # -------------------------------------------------
    role = user.role.name if user.role else None
    permissions = sorted(ROLE_PERMISSIONS.get(role, set())) if role else []

    response_data = {
        "valid": True,
        "user_id": user.id,
        "user_uuid": str(user.user_uuid),
        "email": user.email,
        "full_name": user.full_name,
        "role": role,
        "supplier_id": user.supplier_id,
        "is_active": user.is_active,
        "permissions": permissions,
    }

    # -------------------------------------------------
    # JWT expiration when calculating TTL
    # -------------------------------------------------
    cache_ttl = 60

    exp = payload.get("exp")

    if exp is not None:
        remaining_seconds = int(exp - datetime.now(UTC).timestamp())

        if remaining_seconds <= 0:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired token",
            )

        cache_ttl = min(60, remaining_seconds)

    token_cache.set(
        token,
        response_data,
        user_id=user.id,
        ttl_seconds=cache_ttl,
    )
    return response_data


# ============================================================
# MFA-VERIFY
# ============================================================
@router.post("/mfa/verify", response_model=MFATokenResponse)
def verify_mfa(
    request: Request,
    body: MFAVerifyRequest,
    db: Session = Depends(get_db),
):
    client_ip = get_client_ip(request)

    check_rate_limit(
        db=db,
        ip_address=client_ip,
        endpoint="/api/v1/auth/mfa/verify",
        abuse_event_type=MFA_ABUSE,
    )

    return complete_mfa_login(
        db=db,
        challenge_id=body.challenge_id,
        otp=body.otp,
        client_ip=client_ip,
    )


# ============================================================
# SSO-LOGIN
# ============================================================
@router.post(
    "/sso/login",
    response_model=SSOTokenResponse,
)
def sso_login(
    request: Request,
    body: SSOLoginRequest,
    db: Session = Depends(get_db),
):
    client_ip = get_client_ip(request)

    check_rate_limit(
        db=db,
        ip_address=client_ip,
        endpoint="/api/v1/auth/sso/login",
        abuse_event_type=SSO_ABUSE,
    )

    return mock_sso_login(
        db=db,
        provider=body.provider,
        assertion=body.assertion,
        client_ip=client_ip,
    )
