import json
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core import config as app_config
from app.database import SessionLocal, get_db_now
from app.main import app
from app.models.auth_audit_logs import AuthAuditLog
from app.models.failed_login_attempts import FailedLoginAttempt
from app.models.refresh_token import RefreshToken
from app.models.users import User
from app.services.audit_service import (
    ACCOUNT_LOCKED,
    ACCOUNT_UNLOCKED,
    LOGIN_FAILED,
    LOGIN_SUCCESS,
    LOGOUT,
    PASSWORD_RESET,
    REFRESH_TOKEN_REUSE,
    ROLE_CHANGED,
    SERVICE_KEY_CREATED,
    SERVICE_KEY_REVOKED,
    TOKEN_REFRESH,
    TOKEN_REVOKED,
    create_audit_log,
    sanitize_audit_details,
)
from app.services.auth_service import hash_token

client = TestClient(app)


@pytest.fixture(autouse=True)
def clean_security_state():
    db = SessionLocal()
    try:
        db.query(FailedLoginAttempt).delete()
        for u in db.query(User).all():
            u.locked_until = None
        db.commit()
    finally:
        db.close()


def unique_email(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}@company.com"


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def login_as_ceo() -> dict:
    resp = client.post(
        "/api/v1/auth/login",
        data={"username": "ceo@company.com", "password": os.environ["CEO_PASSWORD"]},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def login_as_vp() -> dict:
    resp = client.post(
        "/api/v1/auth/login",
        data={
            "username": "vpoperations@company.com",
            "password": os.environ["VP_OPERATIONS_PASSWORD"],
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def create_test_user(
    admin_token: str,
    email: str,
    password: str = "TestUser@12345",
    role: str = "analyst",
) -> dict:
    resp = client.post(
        "/api/v1/admin/users",
        headers=auth_header(admin_token),
        json={
            "email": email,
            "full_name": "Test User",
            "password": password,
            "role": role,
        },
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()


# ============================================================
# 1. MODEL EXTENSION & BACKWARD COMPATIBILITY
# ============================================================


def test_auth_audit_log_extended_fields():
    """Verify actor, target, outcome, user_agent, and timestamp fields on AuthAuditLog."""
    db = SessionLocal()
    try:
        log = create_audit_log(
            db=db,
            event_type="TEST_EVENT",
            email="actor@example.com",
            actor="actor@example.com",
            target="target@example.com",
            ip_address="127.0.0.1",
            user_agent="TestAgent/1.0",
            outcome="SUCCESS",
            details={"action": "test", "status": "ok"},
        )
        db.commit()
        db.refresh(log)

        assert log.id is not None
        assert log.actor == "actor@example.com"
        assert log.target == "target@example.com"
        assert log.outcome == "SUCCESS"
        assert log.ip_address == "127.0.0.1"
        assert log.user_agent == "TestAgent/1.0"
        assert log.timestamp is not None
        assert log.created_at is not None
        assert json.loads(log.details)["action"] == "test"
    finally:
        db.close()


# ============================================================
# 2. SECRET EXCLUSION GUARANTEE (Criterion 3)
# ============================================================


def test_audit_secret_sanitization_excludes_credentials():
    """Verify passwords, tokens, API keys, and credentials are never stored in audit details."""
    sensitive_dict = {
        "username": "user@example.com",
        "password": "SuperSecretPassword123!",
        "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.dummy",
        "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.secret",
        "api_key": "pk_live_1234567890abcdef",
        "client_secret": "sk_test_abcdef987654321",
        "nested": {
            "token": "tok_123",
            "safe_field": "public_data",
        },
    }

    sanitized = sanitize_audit_details(sensitive_dict)
    assert sanitized is not None
    data = json.loads(sanitized)

    assert data["password"] == "[REDACTED]"
    assert data["refresh_token"] == "[REDACTED]"
    assert data["access_token"] == "[REDACTED]"
    assert data["api_key"] == "[REDACTED]"
    assert data["client_secret"] == "[REDACTED]"
    assert data["nested"]["token"] == "[REDACTED]"
    assert data["nested"]["safe_field"] == "public_data"

    # Also verify string pattern redaction
    raw_text = (
        "Failed attempt with Authorization: Bearer secret-jwt-value and password=myPass"
    )
    sanitized_text = sanitize_audit_details(raw_text)
    assert sanitized_text is not None
    assert "secret-jwt-value" not in sanitized_text
    assert "Bearer [REDACTED]" in sanitized_text


# ============================================================
# 3. AUTH EVENTS: LOGIN, REFRESH, LOGOUT (Criterion 2)
# ============================================================


def test_login_success_and_failure_auditing():
    """Verify LOGIN_SUCCESS and LOGIN_FAILED events with actor, target, outcome."""
    ceo = login_as_ceo()
    email = unique_email("login_audit")
    password = "CorrectPass@123"
    create_test_user(ceo["access_token"], email=email, password=password)

    # 1. Login Failure
    fail_resp = client.post(
        "/api/v1/auth/login",
        data={"username": email, "password": "WrongPassword@123"},
        headers={"User-Agent": "TestBrowser/1.0"},
    )
    assert fail_resp.status_code == 401

    db = SessionLocal()
    try:
        fail_log = (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.email == email.lower(),
                AuthAuditLog.event_type == LOGIN_FAILED,
            )
            .order_by(AuthAuditLog.id.desc())
            .first()
        )
        assert fail_log is not None
        assert fail_log.actor == email.lower()
        assert fail_log.target == email.lower()
        assert fail_log.outcome == "FAILURE"
        assert fail_log.user_agent == "TestBrowser/1.0"

        # 2. Login Success
        success_resp = client.post(
            "/api/v1/auth/login",
            data={"username": email, "password": password},
            headers={"User-Agent": "TestBrowser/1.0"},
        )
        assert success_resp.status_code == 200

        succ_log = (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.email == email.lower(),
                AuthAuditLog.event_type == LOGIN_SUCCESS,
            )
            .order_by(AuthAuditLog.id.desc())
            .first()
        )
        assert succ_log is not None
        assert succ_log.actor == email.lower()
        assert succ_log.target == email.lower()
        assert succ_log.outcome == "SUCCESS"
        assert succ_log.user_agent == "TestBrowser/1.0"
    finally:
        db.close()


def test_token_refresh_and_reuse_auditing():
    """Verify TOKEN_REFRESH on rotation and REFRESH_TOKEN_REUSE on revoked replay."""
    ceo = login_as_ceo()
    email = unique_email("refresh_audit")
    password = "CorrectPass@123"
    create_test_user(ceo["access_token"], email=email, password=password)

    login_resp = client.post(
        "/api/v1/auth/login",
        data={"username": email, "password": password},
    ).json()
    first_refresh = login_resp["refresh_token"]

    # Refresh token rotation
    refresh_resp = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": first_refresh},
        headers={"User-Agent": "RefreshAgent/1.0"},
    )
    assert refresh_resp.status_code == 200
    assert refresh_resp.json()["refresh_token"]

    db = SessionLocal()
    try:
        ref_log = (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.email == email.lower(),
                AuthAuditLog.event_type == TOKEN_REFRESH,
            )
            .order_by(AuthAuditLog.id.desc())
            .first()
        )
        assert ref_log is not None
        assert ref_log.outcome == "SUCCESS"
        assert ref_log.actor == email.lower()

        # Backdate revoked_at beyond the grace period so replay triggers reuse detection
        old_token_row = (
            db.query(RefreshToken)
            .filter(RefreshToken.token == hash_token(first_refresh))
            .one()
        )
        old_token_row.revoked_at = get_db_now(db) - timedelta(
            seconds=app_config.REFRESH_TOKEN_GRACE_PERIOD_SECONDS + 5
        )
        db.commit()

        # Replay the already-revoked refresh token after grace period expiry
        replay_resp = client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": first_refresh},
            headers={"User-Agent": "ReplayAgent/1.0"},
        )
        assert replay_resp.status_code == 401

        reuse_log = (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.event_type == REFRESH_TOKEN_REUSE,
                AuthAuditLog.actor == email.lower(),
            )
            .order_by(AuthAuditLog.id.desc())
            .first()
        )
        assert reuse_log is not None
        assert reuse_log.outcome == "FAILURE"
        assert reuse_log.actor == email.lower()
        assert reuse_log.target == email.lower()
        assert reuse_log.email == email.lower()
        assert reuse_log.ip_address is not None
        assert reuse_log.user_agent == "ReplayAgent/1.0"
        assert first_refresh not in (reuse_log.details or "")
    finally:
        db.close()


def test_logout_auditing():
    """Verify LOGOUT audit record is created on /logout."""
    ceo = login_as_ceo()
    email = unique_email("logout_audit")
    password = "CorrectPass@123"
    create_test_user(ceo["access_token"], email=email, password=password)

    login_data = client.post(
        "/api/v1/auth/login",
        data={"username": email, "password": password},
    ).json()

    logout_resp = client.post(
        "/api/v1/auth/logout",
        headers={
            **auth_header(login_data["access_token"]),
            "User-Agent": "LogoutAgent/1.0",
        },
        json={"refresh_token": login_data["refresh_token"]},
    )
    assert logout_resp.status_code == 200

    db = SessionLocal()
    try:
        log = (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.email == email.lower(),
                AuthAuditLog.event_type == LOGOUT,
            )
            .order_by(AuthAuditLog.id.desc())
            .first()
        )
        assert log is not None
        assert log.outcome == "SUCCESS"
        assert log.actor == email.lower()
        assert log.target == email.lower()
    finally:
        db.close()


# ============================================================
# 4. ADMIN EVENTS: ROLE CHANGE & SERVICE KEYS
# ============================================================


def test_role_change_and_service_key_auditing():
    """Verify ROLE_CHANGED, TOKEN_REVOKED, SERVICE_KEY_CREATED, SERVICE_KEY_REVOKED
    record actor, target, outcome, ip_address, and user_agent."""
    ceo = login_as_ceo()
    email = unique_email("role_sk_audit")
    pwd = "TestUser@12345"
    created = create_test_user(ceo["access_token"], email=email, password=pwd)
    user_id = created["user_id"]

    # Create an active session for the user so admin session revocation can be verified
    user_login = client.post(
        "/api/v1/auth/login",
        data={"username": email, "password": pwd},
    )
    assert user_login.status_code == 200
    sessions_resp = client.get(
        f"/api/v1/admin/users/{user_id}/sessions",
        headers=auth_header(ceo["access_token"]),
    )
    assert sessions_resp.status_code == 200
    session_id = sessions_resp.json()[0]["id"]

    # 1. Role Change
    role_resp = client.patch(
        f"/api/v1/admin/users/{user_id}/role",
        headers={
            **auth_header(ceo["access_token"]),
            "User-Agent": "AdminRoleAgent/1.0",
        },
        json={"role": "warehouse_manager"},
    )
    assert role_resp.status_code == 200

    # 2. Admin Session Revocation
    sess_revoke_resp = client.delete(
        f"/api/v1/admin/users/{user_id}/sessions/{session_id}",
        headers={
            **auth_header(ceo["access_token"]),
            "User-Agent": "AdminSessionAgent/1.0",
        },
    )
    assert sess_revoke_resp.status_code == 200

    # 3. Service Key Creation
    sk_resp = client.post(
        "/api/v1/admin/service-keys",
        headers={
            **auth_header(ceo["access_token"]),
            "User-Agent": "AdminKeyCreateAgent/1.0",
        },
        json={"service_name": "inventory-service"},
    )
    assert sk_resp.status_code in (200, 201)
    key_id = sk_resp.json()["id"]

    # 4. Service Key Revocation
    revoke_resp = client.delete(
        f"/api/v1/admin/service-keys/{key_id}",
        headers={
            **auth_header(ceo["access_token"]),
            "User-Agent": "AdminKeyRevokeAgent/1.0",
        },
    )
    assert revoke_resp.status_code == 200

    db = SessionLocal()
    try:
        # Check role change log
        rc_log = (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.target == email.lower(),
                AuthAuditLog.event_type == ROLE_CHANGED,
            )
            .order_by(AuthAuditLog.id.desc())
            .first()
        )
        assert rc_log is not None
        assert rc_log.actor == "ceo@company.com"
        assert rc_log.target == email.lower()
        assert rc_log.outcome == "SUCCESS"
        assert rc_log.ip_address is not None
        assert rc_log.user_agent == "AdminRoleAgent/1.0"

        # Check admin session revocation log
        tr_log = (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.target == email.lower(),
                AuthAuditLog.event_type == TOKEN_REVOKED,
            )
            .order_by(AuthAuditLog.id.desc())
            .first()
        )
        assert tr_log is not None
        assert tr_log.actor == "ceo@company.com"
        assert tr_log.target == email.lower()
        assert tr_log.outcome == "SUCCESS"
        assert tr_log.ip_address is not None
        assert tr_log.user_agent == "AdminSessionAgent/1.0"

        # Check service key creation
        sk_create_log = (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.event_type == SERVICE_KEY_CREATED,
                AuthAuditLog.target == "inventory-service",
            )
            .order_by(AuthAuditLog.id.desc())
            .first()
        )
        assert sk_create_log is not None
        assert sk_create_log.actor == "ceo@company.com"
        assert sk_create_log.outcome == "SUCCESS"
        assert sk_create_log.ip_address is not None
        assert sk_create_log.user_agent == "AdminKeyCreateAgent/1.0"

        # Check service key revocation
        sk_revoke_log = (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.event_type == SERVICE_KEY_REVOKED,
                AuthAuditLog.target == "inventory-service",
            )
            .order_by(AuthAuditLog.id.desc())
            .first()
        )
        assert sk_revoke_log is not None
        assert sk_revoke_log.actor == "ceo@company.com"
        assert sk_revoke_log.outcome == "SUCCESS"
        assert sk_revoke_log.ip_address is not None
        assert sk_revoke_log.user_agent == "AdminKeyRevokeAgent/1.0"
    finally:
        db.close()


# ============================================================
# 5. LOCKOUT, ENUMERATION RESISTANCE & UNLOCK (Criteria 4 & 6)
# ============================================================


def test_account_lockout_and_anti_enumeration():
    """
    Verify threshold N locks the account (423).
    Verify that existing and non-existing accounts behave identically
    (no account enumeration via status code or timing).
    """
    ceo = login_as_ceo()
    existing_email = unique_email("lock_exist")
    non_existent_email = unique_email("lock_nonexist")
    create_test_user(ceo["access_token"], email=existing_email)

    # 1. Existing user: attempts 1-4 return 401; 5th returns 423
    for attempt in range(4):
        r = client.post(
            "/api/v1/auth/login",
            data={"username": existing_email, "password": "WrongPassword"},
        )
        assert r.status_code == 401, f"Expected 401 on attempt {attempt + 1}"

    fifth_existing = client.post(
        "/api/v1/auth/login",
        data={"username": existing_email, "password": "WrongPassword"},
    )
    assert fifth_existing.status_code == 423
    assert (
        "Account is temporarily locked" in fifth_existing.json()["detail"]
        or "locked" in fifth_existing.json()["detail"].lower()
    )

    # 6th attempt while locked returns 423
    sixth_existing = client.post(
        "/api/v1/auth/login",
        data={"username": existing_email, "password": "WrongPassword"},
    )
    assert sixth_existing.status_code == 423

    # Clear IP attempts so the non-existent user test has a clean IP rate-limit bucket
    db = SessionLocal()
    try:
        db.query(FailedLoginAttempt).delete()
        db.commit()
    finally:
        db.close()

    # 2. Non-existent user: attempts 1-4 return 401; 5th returns 423
    for attempt in range(4):
        r = client.post(
            "/api/v1/auth/login",
            data={"username": non_existent_email, "password": "WrongPassword"},
        )
        assert r.status_code == 401, f"Expected 401 on attempt {attempt + 1}"

    fifth_nonexist = client.post(
        "/api/v1/auth/login",
        data={"username": non_existent_email, "password": "WrongPassword"},
    )
    assert fifth_nonexist.status_code == 423
    assert (
        "Account is temporarily locked" in fifth_nonexist.json()["detail"]
        or "locked" in fifth_nonexist.json()["detail"].lower()
    )

    # 6th attempt while locked returns 423
    sixth_nonexist = client.post(
        "/api/v1/auth/login",
        data={"username": non_existent_email, "password": "WrongPassword"},
    )
    assert sixth_nonexist.status_code == 423

    # Verify ACCOUNT_LOCKED audit record emitted
    db = SessionLocal()
    try:
        exist_lock_log = (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.email == existing_email.lower(),
                AuthAuditLog.event_type == ACCOUNT_LOCKED,
            )
            .first()
        )
        assert exist_lock_log is not None
        assert exist_lock_log.outcome == "FAILURE"

        nonexist_lock_log = (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.email == non_existent_email.lower(),
                AuthAuditLog.event_type == ACCOUNT_LOCKED,
            )
            .first()
        )
        assert nonexist_lock_log is not None
        assert nonexist_lock_log.outcome == "FAILURE"
    finally:
        db.close()


def test_lockout_expiry_and_account_unlocked_event():
    """Verify account unlocks after lockout period expires and emits ACCOUNT_UNLOCKED."""
    ceo = login_as_ceo()
    email = unique_email("unlock_expiry")
    password = "CorrectPass@123"
    create_test_user(ceo["access_token"], email=email, password=password)

    # Trigger lockout
    for _ in range(5):
        client.post(
            "/api/v1/auth/login",
            data={"username": email, "password": "WrongPassword"},
        )

    # Manually expire the lockout timestamp in the database
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == email.lower()).first()
        assert user is not None
        assert user.locked_until is not None
        # Set locked_until to 10 minutes in the past
        user.locked_until = datetime.now(UTC) - timedelta(minutes=10)
        # Clear IP failed attempts so IP rate limiter does not shadow account unlock
        db.query(FailedLoginAttempt).delete()
        db.commit()
    finally:
        db.close()

    # Next login with correct credentials should unlock and succeed
    login_resp = client.post(
        "/api/v1/auth/login",
        data={"username": email, "password": password},
    )
    assert login_resp.status_code == 200

    # Verify ACCOUNT_UNLOCKED event was created
    db = SessionLocal()
    try:
        unlock_log = (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.email == email.lower(),
                AuthAuditLog.event_type == ACCOUNT_UNLOCKED,
            )
            .first()
        )
        assert unlock_log is not None
        assert unlock_log.outcome == "SUCCESS"
    finally:
        db.close()


# ============================================================
# 6. ADMIN-ONLY GET /api/v1/audit (Criterion 7)
# ============================================================


def test_audit_endpoint_authorization_admin_only():
    """
    Verify GET /api/v1/audit is accessible ONLY to platform administrators:
      - platform_admin, ceo, vp_operations -> 200 OK
      - analyst, supplier -> 403 Forbidden
      - auditor -> 403 Forbidden (explicit policy requirement!)
    """
    ceo = login_as_ceo()
    vp = login_as_vp()

    # 1. CEO -> 200
    r_ceo = client.get("/api/v1/audit", headers=auth_header(ceo["access_token"]))
    assert r_ceo.status_code == 200
    assert "items" in r_ceo.json()
    assert "total" in r_ceo.json()

    # 2. VP Operations -> 200
    r_vp = client.get("/api/v1/audit", headers=auth_header(vp["access_token"]))
    assert r_vp.status_code == 200

    # 3. Create platform_admin, auditor, analyst users
    admin_email = unique_email("plt_admin")
    auditor_email = unique_email("auditor_user")
    analyst_email = unique_email("analyst_user")
    pwd = "TestUser@12345"

    create_test_user(
        ceo["access_token"], email=admin_email, password=pwd, role="platform_admin"
    )
    create_test_user(
        ceo["access_token"], email=auditor_email, password=pwd, role="auditor"
    )
    create_test_user(
        ceo["access_token"], email=analyst_email, password=pwd, role="analyst"
    )

    plt_admin_token = client.post(
        "/api/v1/auth/login", data={"username": admin_email, "password": pwd}
    ).json()["access_token"]
    auditor_token = client.post(
        "/api/v1/auth/login", data={"username": auditor_email, "password": pwd}
    ).json()["access_token"]
    analyst_token = client.post(
        "/api/v1/auth/login", data={"username": analyst_email, "password": pwd}
    ).json()["access_token"]

    # 4. platform_admin -> 200
    r_plt = client.get("/api/v1/audit", headers=auth_header(plt_admin_token))
    assert r_plt.status_code == 200

    # 5. analyst -> 403
    r_analyst = client.get("/api/v1/audit", headers=auth_header(analyst_token))
    assert r_analyst.status_code == 403

    # 6. auditor -> 403 (Explicit requirement: Do not grant auditor access if admin-only is required)
    r_auditor = client.get("/api/v1/audit", headers=auth_header(auditor_token))
    assert r_auditor.status_code == 403


def test_legacy_audit_endpoints_allow_auditor_and_deny_unauthorized():
    """Verify legacy /api/v1/admin/audit-logs and /api/v1/admin/audit/export use
    require_permission_or_role('audit:read', 'ceo', 'vp_operations'):
      - auditor (has audit:read) -> 200 OK
      - platform_admin (has audit:read) -> 200 OK
      - ceo, vp_operations -> 200 OK
      - analyst, supplier (neither audit:read nor allowed admin role) -> 403 Forbidden
    """
    ceo = login_as_ceo()
    vp = login_as_vp()

    admin_email = unique_email("plt_admin_legacy")
    auditor_email = unique_email("auditor_legacy")
    analyst_email = unique_email("analyst_legacy")
    supplier_email = unique_email("supplier_legacy")
    pwd = "TestUser@12345"

    create_test_user(
        ceo["access_token"], email=admin_email, password=pwd, role="platform_admin"
    )
    create_test_user(
        ceo["access_token"], email=auditor_email, password=pwd, role="auditor"
    )
    create_test_user(
        ceo["access_token"], email=analyst_email, password=pwd, role="analyst"
    )
    create_test_user(
        ceo["access_token"], email=supplier_email, password=pwd, role="supplier"
    )

    plt_admin_token = client.post(
        "/api/v1/auth/login", data={"username": admin_email, "password": pwd}
    ).json()["access_token"]
    auditor_token = client.post(
        "/api/v1/auth/login", data={"username": auditor_email, "password": pwd}
    ).json()["access_token"]
    analyst_token = client.post(
        "/api/v1/auth/login", data={"username": analyst_email, "password": pwd}
    ).json()["access_token"]
    supplier_token = client.post(
        "/api/v1/auth/login", data={"username": supplier_email, "password": pwd}
    ).json()["access_token"]

    # 1. Auditor with audit:read -> 200 on both existing legacy endpoints
    assert (
        client.get(
            "/api/v1/admin/audit-logs",
            headers=auth_header(auditor_token),
        ).status_code
        == 200
    )
    assert (
        client.get(
            "/api/v1/admin/audit/export",
            headers=auth_header(auditor_token),
        ).status_code
        == 200
    )
    assert (
        client.get(
            "/api/v1/admin/audit/export?output_format=json",
            headers=auth_header(auditor_token),
        ).status_code
        == 200
    )

    # 2. Users without audit:read and without allowed admin roles -> 403 on both endpoints
    for unauth_token in (analyst_token, supplier_token):
        assert (
            client.get(
                "/api/v1/admin/audit-logs",
                headers=auth_header(unauth_token),
            ).status_code
            == 403
        )
        assert (
            client.get(
                "/api/v1/admin/audit/export",
                headers=auth_header(unauth_token),
            ).status_code
            == 403
        )

    # 3. CEO -> 200 on both legacy endpoints
    assert (
        client.get(
            "/api/v1/admin/audit-logs",
            headers=auth_header(ceo["access_token"]),
        ).status_code
        == 200
    )
    assert (
        client.get(
            "/api/v1/admin/audit/export",
            headers=auth_header(ceo["access_token"]),
        ).status_code
        == 200
    )

    # 4. VP Operations -> 200 on both legacy endpoints
    assert (
        client.get(
            "/api/v1/admin/audit-logs",
            headers=auth_header(vp["access_token"]),
        ).status_code
        == 200
    )
    assert (
        client.get(
            "/api/v1/admin/audit/export",
            headers=auth_header(vp["access_token"]),
        ).status_code
        == 200
    )

    # 5. Platform Admin -> 200 on both legacy endpoints
    assert (
        client.get(
            "/api/v1/admin/audit-logs",
            headers=auth_header(plt_admin_token),
        ).status_code
        == 200
    )
    assert (
        client.get(
            "/api/v1/admin/audit/export",
            headers=auth_header(plt_admin_token),
        ).status_code
        == 200
    )


def test_audit_endpoint_filters_and_pagination():
    """Verify event, actor, date filters, and newest-first pagination."""
    ceo = login_as_ceo()

    # Query with event filter
    r_event = client.get(
        "/api/v1/audit?event=LOGIN_SUCCESS&limit=10",
        headers=auth_header(ceo["access_token"]),
    )
    assert r_event.status_code == 200
    data = r_event.json()
    assert all(item["event_type"] == "LOGIN_SUCCESS" for item in data["items"])

    # Query with pagination and check newest-first ordering
    r_page = client.get(
        "/api/v1/audit?limit=5&offset=0",
        headers=auth_header(ceo["access_token"]),
    )
    assert r_page.status_code == 200
    page_data = r_page.json()
    assert len(page_data["items"]) <= 5
    if len(page_data["items"]) >= 2:
        # Check descending order
        t0 = page_data["items"][0]["created_at"]
        t1 = page_data["items"][1]["created_at"]
        assert t0 >= t1


# ============================================================
# 7. APPEND-ONLY TAMPER RESISTANCE (Criterion 8)
# ============================================================


def test_append_only_orm_protection():
    """Verify SQLAlchemy event listeners prevent UPDATE and DELETE on AuthAuditLog."""
    db = SessionLocal()
    try:
        log = AuthAuditLog(
            event_type="TEST_TAMPER",
            email="tamper@company.com",
            outcome="SUCCESS",
        )
        db.add(log)
        db.commit()
        db.refresh(log)

        # Attempt ORM update
        log.details = "modified"
        with pytest.raises(Exception, match="auth_audit_logs records are append-only"):
            db.commit()

        db.rollback()

        # Attempt ORM delete
        log_to_del = db.query(AuthAuditLog).filter(AuthAuditLog.id == log.id).first()
        assert log_to_del is not None
        db.delete(log_to_del)
        with pytest.raises(Exception, match="auth_audit_logs records are append-only"):
            db.commit()

        db.rollback()
    finally:
        db.close()


def test_append_only_database_trigger_protection():
    """Verify raw database triggers prevent direct SQL UPDATE and DELETE."""
    from app.database import engine
    from scripts.migrate_auth_audit_logs import run_migration as run_audit_migration

    run_audit_migration(engine)

    db = SessionLocal()
    try:
        # Insert a raw test log
        db.execute(
            text(
                "INSERT INTO auth_audit_logs (event_type, email, outcome, created_at) "
                "VALUES ('RAW_TRIGGER_TEST', 'raw@company.com', 'SUCCESS', CURRENT_TIMESTAMP)"
            )
        )
        db.commit()

        # Attempt direct SQL UPDATE - trigger should abort
        with pytest.raises(SQLAlchemyError):
            db.execute(
                text(
                    "UPDATE auth_audit_logs SET details = 'hacked' "
                    "WHERE email = 'raw@company.com'"
                )
            )
            db.commit()

        db.rollback()

        # Attempt direct SQL DELETE - trigger should abort
        with pytest.raises(SQLAlchemyError):
            db.execute(
                text("DELETE FROM auth_audit_logs WHERE email = 'raw@company.com'")
            )
            db.commit()

        db.rollback()
    finally:
        db.close()


# ============================================================
# 8. DIRECT DB ASSERTIONS FOR ALL SYNTHETIC CREDENTIALS & EXPORT SANITIZATION
# ============================================================


def test_direct_db_row_secret_sanitization():
    """
    Direct DB row assertions verifying that synthetic credentials are never persisted:
      - password
      - access_token
      - refresh_token
      - token
      - authorization
      - api_key
      - secret
      - client_secret
      - otp
      - credential
    Verifies dicts, lists, raw JWTs, URL query params, embedded JSON strings,
    and actor/target/email normalization.
    """
    from app.services.audit_export_service import export_audit_logs

    db = SessionLocal()
    try:
        synthetic_secrets = {
            "password": "SyntheticSecretPassword123!",
            "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.synthetic_access",
            "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.synthetic_refresh",
            "token": "synthetic-token-value-xyz",
            "authorization": "Bearer synthetic_auth_token_999",
            "api_key": "pk_live_synthetic_api_key_12345678",
            "secret": "top_synthetic_secret_value",
            "client_secret": "sk_test_synthetic_client_secret_888",
            "otp": "987654",
            "credential": "synthetic_credential_blob",
        }

        # 1. Test persistence via create_audit_log with dictionary details
        log_dict = create_audit_log(
            db=db,
            event_type="TEST_SYNTHETIC_CREDENTIALS",
            email="clean_user@example.com",
            actor="clean_user@example.com",
            target="resource_target",
            outcome="SUCCESS",
            details=synthetic_secrets,
        )
        db.commit()
        db.refresh(log_dict)

        # Direct DB row inspection
        db_log = db.query(AuthAuditLog).filter(AuthAuditLog.id == log_dict.id).one()
        assert db_log.details is not None
        details_json = json.loads(db_log.details)
        for field, secret_val in synthetic_secrets.items():
            assert details_json[field] == "[REDACTED]"
            assert secret_val not in db_log.details

        # 2. Test persistence with nested embedded JSON, raw JWT, and query params
        complex_details = (
            "User requested https://auth.company.com/callback?code=123"
            "&token=synthetic-url-token&password=synthetic-url-password&client_secret=synthetic-url-secret "
            "with raw jwt eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.synthetic_signature "
            'and payload: {"credential": "synthetic-cred-val", "otp": "123456"}'
        )
        log_complex = create_audit_log(
            db=db,
            event_type="TEST_SYNTHETIC_STRINGS",
            email="actor@example.com?token=leak_token",
            actor="Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.leak_jwt",
            target="target_actor",
            outcome="SUCCESS",
            details=complex_details,
        )
        db.commit()
        db.refresh(log_complex)

        db_complex = (
            db.query(AuthAuditLog).filter(AuthAuditLog.id == log_complex.id).one()
        )
        assert "synthetic-url-token" not in db_complex.details
        assert "synthetic-url-password" not in db_complex.details
        assert "synthetic-url-secret" not in db_complex.details
        assert "synthetic_signature" not in db_complex.details
        assert "synthetic-cred-val" not in db_complex.details
        assert "leak_jwt" not in db_complex.actor
        assert "leak_token" not in db_complex.email

        # 3. Test export sanitization (CSV and JSON)
        csv_export = export_audit_logs(db, output_format="csv")
        json_export = export_audit_logs(db, output_format="json")

        for secret_val in synthetic_secrets.values():
            assert secret_val not in csv_export
            assert secret_val not in json_export

        assert "synthetic-url-token" not in csv_export
        assert "synthetic-url-token" not in json_export
        assert "leak_jwt" not in csv_export
        assert "leak_jwt" not in json_export
    finally:
        db.close()


# ============================================================
# 9. FAILED ATTEMPT RESET ON SUCCESSFUL LOGIN & NO DUPLICATE EVENTS
# ============================================================


def test_failed_attempts_reset_on_successful_login():
    """Verify that a successful login resets the failed attempt counter."""
    ceo = login_as_ceo()
    email = unique_email("reset_counter")
    password = "CorrectPassword@123"
    create_test_user(ceo["access_token"], email=email, password=password)

    # 3 failed attempts
    for _ in range(3):
        r = client.post(
            "/api/v1/auth/login",
            data={"username": email, "password": "WrongPassword"},
        )
        assert r.status_code == 401

    db = SessionLocal()
    try:
        attempts = (
            db.query(FailedLoginAttempt)
            .filter(FailedLoginAttempt.email == email.lower())
            .count()
        )
        assert attempts == 3
    finally:
        db.close()

    # 1 successful login
    succ_resp = client.post(
        "/api/v1/auth/login",
        data={"username": email, "password": password},
    )
    assert succ_resp.status_code == 200

    # FailedLoginAttempt records should be cleared
    db = SessionLocal()
    try:
        attempts_after = (
            db.query(FailedLoginAttempt)
            .filter(FailedLoginAttempt.email == email.lower())
            .count()
        )
        assert attempts_after == 0
    finally:
        db.close()

    # 4 new failed attempts should NOT lock the account (requires 5 fresh failures)
    for _ in range(4):
        r = client.post(
            "/api/v1/auth/login",
            data={"username": email, "password": "WrongPassword"},
        )
        assert r.status_code == 401

    # 5th failure triggers lockout (423)
    fifth = client.post(
        "/api/v1/auth/login",
        data={"username": email, "password": "WrongPassword"},
    )
    assert fifth.status_code == 423


def test_no_duplicate_audit_events_on_lockout_and_success():
    """Verify no duplicate audit events are generated on lockout or login."""
    ceo = login_as_ceo()
    email = unique_email("no_dup_events")
    password = "CorrectPassword@123"
    create_test_user(ceo["access_token"], email=email, password=password)

    db = SessionLocal()
    try:
        # Clear existing logs for this email
        db.query(AuthAuditLog).filter(AuthAuditLog.email == email.lower()).delete()
        db.commit()
    finally:
        db.close()

    # 5 failed logins
    for _ in range(5):
        client.post(
            "/api/v1/auth/login",
            data={"username": email, "password": "WrongPassword"},
        )

    db = SessionLocal()
    try:
        lockout_events = (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.email == email.lower(),
                AuthAuditLog.event_type == ACCOUNT_LOCKED,
            )
            .all()
        )
        # Exactly one ACCOUNT_LOCKED event
        assert len(lockout_events) == 1

        failed_events = (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.email == email.lower(),
                AuthAuditLog.event_type == LOGIN_FAILED,
            )
            .all()
        )
        # Exactly 4 LOGIN_FAILED events (5th was ACCOUNT_LOCKED, not double-counted)
        assert len(failed_events) == 4
    finally:
        db.close()


# ============================================================
# 10. IP RATE LIMITING ISOLATION & DATE FILTERING BOUNDARIES
# ============================================================


def test_ip_rate_limiting_isolation():
    """Verify IP rate limiting isolates limits per client IP."""
    ceo = login_as_ceo()
    email_a = unique_email("ip_iso_a")
    email_b = unique_email("ip_iso_b")
    password = "TestPassword@123"
    create_test_user(ceo["access_token"], email=email_a, password=password)
    create_test_user(ceo["access_token"], email=email_b, password=password)

    # Failed logins for email_a
    for _ in range(4):
        r = client.post(
            "/api/v1/auth/login",
            data={"username": email_a, "password": "WrongPassword"},
        )
        assert r.status_code == 401

    # Verify that email_b can still attempt login without being affected
    r_b = client.post(
        "/api/v1/auth/login",
        data={"username": email_b, "password": password},
    )
    assert r_b.status_code == 200


def test_audit_date_boundary_filtering():
    """Verify from_date and to_date boundary filtering on GET /api/v1/audit."""
    ceo = login_as_ceo()

    now = datetime.now(UTC)
    t_before = now - timedelta(hours=2)
    t_after = now + timedelta(hours=2)

    # Query with future from_date -> should return 0 items
    future_iso = (now + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    r_future = client.get(
        "/api/v1/audit",
        params={"from_date": future_iso},
        headers=auth_header(ceo["access_token"]),
    )
    assert r_future.status_code == 200
    assert r_future.json()["total"] == 0
    assert len(r_future.json()["items"]) == 0

    # Query with valid range covering current events
    r_range = client.get(
        "/api/v1/audit",
        params={
            "from_date": t_before.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "to_date": t_after.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "limit": 5,
        },
        headers=auth_header(ceo["access_token"]),
    )
    assert r_range.status_code == 200
    assert r_range.json()["total"] >= 1

    # Validation: invalid limit (e.g. limit=0 or limit=1001) returns 422
    assert (
        client.get(
            "/api/v1/audit?limit=0", headers=auth_header(ceo["access_token"])
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/v1/audit?limit=1001", headers=auth_header(ceo["access_token"])
        ).status_code
        == 422
    )


# ============================================================
# 11. ADVANCED SECRET SANITIZATION: URL-ENCODED, MASKED, TRACEBACKS
# ============================================================


def test_secret_sanitization_url_encoded_masked_and_tracebacks():
    """Verify URL-encoded credentials, partially masked credentials, and exception
    tracebacks are thoroughly sanitized in audit records and database rows.
    """
    db = SessionLocal()
    try:
        # 1. URL-encoded & masked credentials in string details
        raw_text = (
            "Callback received with ?token%3Dsecret_url_tok_12345 "
            "and body &client_secret%3Dsecret_client_code_888 "
            "and bare api key pk_live_1234567890abcdef "
            "and partially masked key sk_live_987654**** "
            "and masked password password=MyPass****"
        )
        log1 = create_audit_log(
            db=db,
            event_type="TEST_URL_MASKED",
            email="clean@company.com",
            outcome="SUCCESS",
            details=raw_text,
        )
        db.commit()
        db.refresh(log1)

        db_log1 = db.query(AuthAuditLog).filter(AuthAuditLog.id == log1.id).one()
        assert "secret_url_tok" not in db_log1.details
        assert "secret_client_code" not in db_log1.details
        assert "1234567890abcdef" not in db_log1.details
        assert "sk_live_987654" not in db_log1.details
        assert "MyPass" not in db_log1.details

        # 2. Exception traceback containing passwords and tokens
        traceback_str = (
            "Traceback (most recent call last):\n"
            '  File "services/platform/app/services/auth_service.py", line 432, in login_user\n'
            "    verify_password(password='TracebackSecretPassword!123', password_hash=...)\n"
            "ValueError: Token verification failed for raw token eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.traceback_token_sig\n"
        )
        log2 = create_audit_log(
            db=db,
            event_type="TEST_TRACEBACK",
            email="actor@example.com",
            outcome="FAILURE",
            details=traceback_str,
        )
        db.commit()
        db.refresh(log2)

        db_log2 = db.query(AuthAuditLog).filter(AuthAuditLog.id == log2.id).one()
        assert "TracebackSecretPassword" not in db_log2.details
        assert "traceback_token_sig" not in db_log2.details
        assert "[REDACTED]" in db_log2.details
    finally:
        db.close()


# ============================================================
# 12. CONCURRENT LOCKOUT EXPIRY & INCORRECT CREDENTIAL BEHAVIOR
# ============================================================


def test_lockout_expiry_concurrent_requests_and_incorrect_credentials():
    """Verify:
    1. Multiple concurrent requests after lockout expiry emit EXACTLY ONE ACCOUNT_UNLOCKED event.
    2. Expiry followed by INCORRECT credentials returns 401 (not 423) and starts a clean attempt cycle.
    3. No duplicate ACCOUNT_LOCKED or ACCOUNT_UNLOCKED events.
    """
    import concurrent.futures

    ceo = login_as_ceo()
    email = unique_email("concurrent_expiry")
    password = "CorrectPass@123"
    create_test_user(ceo["access_token"], email=email, password=password)

    # 1. Trigger lockout (5 failures -> 423)
    for _ in range(5):
        client.post(
            "/api/v1/auth/login",
            data={"username": email, "password": "WrongPassword"},
        )

    # Expire the lockout timestamp in the database
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == email.lower()).first()
        assert user is not None
        assert user.locked_until is not None
        user.locked_until = datetime.now(UTC) - timedelta(minutes=5)
        # Clear IP rate limit table so concurrent requests are not blocked by IP bucket
        db.query(FailedLoginAttempt).delete()
        db.commit()
    finally:
        db.close()

    # 2. Fire 5 concurrent login requests with correct credentials
    def do_login():
        return client.post(
            "/api/v1/auth/login",
            data={"username": email, "password": password},
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(do_login) for _ in range(5)]
        responses = [f.result() for f in futures]

    # All should receive 200 OK
    for r in responses:
        assert r.status_code == 200, r.text

    # Verify database has EXACTLY ONE ACCOUNT_UNLOCKED event
    db = SessionLocal()
    try:
        unlocked_events = (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.email == email.lower(),
                AuthAuditLog.event_type == ACCOUNT_UNLOCKED,
            )
            .all()
        )
        assert len(unlocked_events) == 1, (
            f"Expected 1 ACCOUNT_UNLOCKED, got {len(unlocked_events)}"
        )
    finally:
        db.close()

    # 3. Test expiry followed by INCORRECT credentials
    email_fail = unique_email("expiry_wrong_cred")
    create_test_user(ceo["access_token"], email=email_fail, password=password)

    # Trigger lockout
    for _ in range(5):
        client.post(
            "/api/v1/auth/login",
            data={"username": email_fail, "password": "WrongPassword"},
        )

    # Expire lockout timestamp
    db = SessionLocal()
    try:
        u_fail = db.query(User).filter(User.email == email_fail.lower()).first()
        u_fail.locked_until = datetime.now(UTC) - timedelta(minutes=5)
        db.query(FailedLoginAttempt).delete()
        db.commit()
    finally:
        db.close()

    # First attempt after expiry with INCORRECT password
    first_post_expiry = client.post(
        "/api/v1/auth/login",
        data={"username": email_fail, "password": "StillWrongPassword"},
    )
    # Must be 401 Unauthorized (attempt 1/5), NOT 423 Locked!
    assert first_post_expiry.status_code == 401, (
        f"Expected 401 on first failure post-expiry, got {first_post_expiry.status_code}"
    )

    # Exactly 1 ACCOUNT_UNLOCKED was emitted when the expired lock cleared
    db = SessionLocal()
    try:
        unlocked_count = (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.email == email_fail.lower(),
                AuthAuditLog.event_type == ACCOUNT_UNLOCKED,
            )
            .count()
        )
        assert unlocked_count == 1
    finally:
        db.close()


def test_service_key_creation_atomic_rollback_on_audit_failure(monkeypatch):
    """Verify service API key creation and rotation roll back completely if audit logging fails."""
    from app.models.service_api_keys import ServiceAPIKey
    from app.routes import admin_routes

    ceo = login_as_ceo()
    new_service = f"atomic-new-{uuid.uuid4().hex[:8]}"
    existing_service = f"atomic-rot-{uuid.uuid4().hex[:8]}"

    # Seed one existing service key successfully so we can also test key rotation rollback
    ok_resp = client.post(
        "/api/v1/admin/service-keys",
        headers=auth_header(ceo["access_token"]),
        json={"service_name": existing_service},
    )
    assert ok_resp.status_code == 201

    db = SessionLocal()
    try:
        seeded = (
            db.query(ServiceAPIKey)
            .filter(ServiceAPIKey.service_name == existing_service)
            .one()
        )
        original_hash = seeded.key_hash
    finally:
        db.close()

    def failing_audit_log(*args, **kwargs):
        raise RuntimeError("Simulated audit logging failure")

    monkeypatch.setattr(admin_routes, "create_audit_log", failing_audit_log)
    non_raising_client = TestClient(app, raise_server_exceptions=False)

    # 1. Creating a brand-new service key must fail and persist no key row
    fail_create = non_raising_client.post(
        "/api/v1/admin/service-keys",
        headers=auth_header(ceo["access_token"]),
        json={"service_name": new_service},
    )
    assert fail_create.status_code == 500

    # 2. Rotating an existing service key must fail and leave original key_hash intact
    fail_rotate = non_raising_client.post(
        "/api/v1/admin/service-keys",
        headers=auth_header(ceo["access_token"]),
        json={"service_name": existing_service},
    )
    assert fail_rotate.status_code == 500

    db = SessionLocal()
    try:
        assert (
            db.query(ServiceAPIKey)
            .filter(ServiceAPIKey.service_name == new_service)
            .first()
            is None
        )
        assert (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.event_type == SERVICE_KEY_CREATED,
                AuthAuditLog.target == new_service,
            )
            .first()
            is None
        )

        rot_row = (
            db.query(ServiceAPIKey)
            .filter(ServiceAPIKey.service_name == existing_service)
            .one()
        )
        assert rot_row.key_hash == original_hash
    finally:
        db.close()


# ============================================================
# 13. PHASE 2 SECRET SANITIZATION HARDENING TESTS
# ============================================================


def test_phase2_bare_platform_service_keys_and_key_names_redacted():
    """Verify bare Platform sk_<token> keys and extended sensitive key names
    (service_key, x-api-key, passwd, pwd) are redacted across DB rows and exports.
    Also verify benign text, normal IPs, and normal User-Agents are preserved.
    """
    from app.core.service_auth import generate_service_api_key
    from app.services.audit_export_service import export_audit_logs

    bare_service_key = generate_service_api_key()
    synthetic_secrets = {
        "bare_sk": bare_service_key,
        "service_key_val": "svc-key-synthetic-998877",
        "x_api_key_val": "x-api-synthetic-112233",
        "passwd_val": "passwd-synthetic-445566",
        "pwd_val": "pwd-synthetic-778899",
        "quoted_space_pass": "my spaced secret pass 123",
    }

    db = SessionLocal()
    try:
        # 1. Dict with new sensitive keys + bare sk_ key inside benign-looking message
        dict_log = create_audit_log(
            db=db,
            event_type="TEST_PHASE2_KEYS",
            email="clean.phase2@company.com",
            ip_address="2001:db8:85a3::8a2e:370:7334",
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0",
            details={
                "service_key": synthetic_secrets["service_key_val"],
                "x-api-key": synthetic_secrets["x_api_key_val"],
                "passwd": synthetic_secrets["passwd_val"],
                "pwd": synthetic_secrets["pwd_val"],
                "note": f"Caller submitted bare key {bare_service_key} for sk_ok task_completed",
            },
        )
        db.commit()
        db.refresh(dict_log)

        row1 = db.query(AuthAuditLog).filter(AuthAuditLog.id == dict_log.id).one()
        assert row1.ip_address == "2001:db8:85a3::8a2e:370:7334"
        assert (
            row1.user_agent == "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0"
        )
        parsed1 = json.loads(row1.details)
        assert parsed1["service_key"] == "[REDACTED]"
        assert parsed1["x-api-key"] == "[REDACTED]"
        assert parsed1["passwd"] == "[REDACTED]"
        assert parsed1["pwd"] == "[REDACTED]"
        assert "sk_ok task_completed" in parsed1["note"]
        assert bare_service_key not in row1.details
        for secret_val in synthetic_secrets.values():
            if secret_val != synthetic_secrets["quoted_space_pass"]:
                assert secret_val not in row1.details

        # 2. Key-value text patterns (service_key, x-api-key, passwd, pwd, quoted spaces)
        kv_text = (
            f"x-api-key: {synthetic_secrets['x_api_key_val']}, "
            f"service_key={synthetic_secrets['service_key_val']}, "
            f"passwd={synthetic_secrets['passwd_val']}, "
            f"user_pwd={synthetic_secrets['pwd_val']}, "
            f'password="{synthetic_secrets["quoted_space_pass"]}", '
            f"raw={bare_service_key}"
        )
        kv_log = create_audit_log(
            db=db,
            event_type="TEST_PHASE2_KV",
            email="clean.kv@company.com",
            details=kv_text,
        )
        db.commit()
        db.refresh(kv_log)

        row2 = db.query(AuthAuditLog).filter(AuthAuditLog.id == kv_log.id).one()
        for secret_val in synthetic_secrets.values():
            assert secret_val not in row2.details
        assert "password=" in row2.details

        # 3. Verify absence in CSV & JSON exports
        csv_out = export_audit_logs(db, output_format="csv", limit=5000)
        json_out = export_audit_logs(db, output_format="json", limit=5000)
        for secret_val in synthetic_secrets.values():
            assert secret_val not in csv_out
            assert secret_val not in json_out
    finally:
        db.close()


def test_phase2_url_encoded_user_agent_non_string_and_nested_json():
    """Verify URL-encoded multi-percent values, tainted user_agent/ip_address,
    non-string fallback details (Exception/bytes/tuple), and nested embedded JSON.
    """
    from app.services.audit_export_service import export_audit_logs

    encoded_secret_part1 = "url_sec_part1"
    encoded_secret_part2 = "part2_trailing"
    ua_secret = "ua_bearer_secret_98765"
    ip_secret = "ip_token_leak_54321"
    exc_secret = "ExcSecretPass!999"
    bytes_secret = "BytesSecretTok_111"
    nested_secret = "NestedJsonSecret_777"

    db = SessionLocal()
    try:
        # 1. URL-encoded query value containing %2B, %3D, %20 followed by %26next%3Dhome
        url_details = (
            f"Redirect https://app.example.com/cb"
            f"%3Ftoken%3D{encoded_secret_part1}%2B{encoded_secret_part2}%3D%3D%26next%3Dhome"
        )
        url_log = create_audit_log(
            db=db,
            event_type="TEST_PHASE2_URL",
            email="clean.url@company.com",
            ip_address=f"10.0.0.5?token={ip_secret}",
            user_agent=f"CustomClient/2.0 Authorization: Bearer {ua_secret}",
            details=url_details,
        )
        db.commit()
        db.refresh(url_log)

        row_url = db.query(AuthAuditLog).filter(AuthAuditLog.id == url_log.id).one()
        assert encoded_secret_part1 not in row_url.details
        assert encoded_secret_part2 not in row_url.details
        assert "%26next%3Dhome" in row_url.details
        assert ua_secret not in row_url.user_agent
        assert "CustomClient/2.0" in row_url.user_agent
        assert ip_secret not in row_url.ip_address

        # 2. Non-string details: Exception, bytes, and tuple
        exc_log = create_audit_log(
            db=db,
            event_type="TEST_PHASE2_EXC",
            email="clean.exc@company.com",
            details=ValueError(f"Login failed: password='{exc_secret}'"),
        )
        bytes_log = create_audit_log(
            db=db,
            event_type="TEST_PHASE2_BYTES",
            email="clean.bytes@company.com",
            details=f"token={bytes_secret}".encode(),
        )
        tuple_log = create_audit_log(
            db=db,
            event_type="TEST_PHASE2_TUPLE",
            email="clean.tuple@company.com",
            details=({"pwd": nested_secret}, "ok"),
        )
        # 3. Deeply nested JSON embedded inside plain string
        embedded_nested = (
            'Context payload: {"outer": {"users": [{"service_key": "'
            + nested_secret
            + '", "status": "active"}]}} end'
        )
        nested_log = create_audit_log(
            db=db,
            event_type="TEST_PHASE2_NESTED",
            email="clean.nested@company.com",
            details=embedded_nested,
        )
        db.commit()

        row_exc = db.query(AuthAuditLog).filter(AuthAuditLog.id == exc_log.id).one()
        row_bytes = db.query(AuthAuditLog).filter(AuthAuditLog.id == bytes_log.id).one()
        row_tuple = db.query(AuthAuditLog).filter(AuthAuditLog.id == tuple_log.id).one()
        row_nested = (
            db.query(AuthAuditLog).filter(AuthAuditLog.id == nested_log.id).one()
        )

        assert exc_secret not in row_exc.details
        assert bytes_secret not in row_bytes.details
        assert nested_secret not in row_tuple.details
        assert nested_secret not in row_nested.details
        assert '"status": "active"' in row_nested.details

        # Verify exports omit all synthetic secrets
        csv_out = export_audit_logs(db, output_format="csv", limit=5000)
        json_out = export_audit_logs(db, output_format="json", limit=5000)
        for sec in (
            encoded_secret_part1,
            encoded_secret_part2,
            ua_secret,
            ip_secret,
            exc_secret,
            bytes_secret,
            nested_secret,
        ):
            assert sec not in csv_out
            assert sec not in json_out
    finally:
        db.close()


# ============================================================
# 14. PHASE 3 LOCKOUT, RATE-LIMIT & FORCE-RESET HARDENING TESTS
# ============================================================


def test_nonexistent_account_window_calculation_and_expiry(monkeypatch):
    """Verify non-existent account lockout uses window M (not duration L) for attempt
    counting, clears cleanly on lockout expiry, and treats existing/non-existing
    accounts symmetrically without enumeration.
    """
    from app.core import config as app_config

    monkeypatch.setattr(app_config, "LOGIN_LOCKOUT_THRESHOLD", 5)
    monkeypatch.setattr(app_config, "LOGIN_LOCKOUT_WINDOW_MINUTES", 5)
    monkeypatch.setattr(app_config, "LOGIN_LOCKOUT_DURATION_MINUTES", 30)
    monkeypatch.setattr(app_config, "LOGIN_RATE_LIMIT_PER_MINUTE", 50)

    ceo = login_as_ceo()
    existing_email = unique_email("win_exist")
    nonexistent_email = unique_email("win_nonexist")
    create_test_user(ceo["access_token"], email=existing_email)

    now = datetime.now(UTC)
    db = SessionLocal()
    try:
        # Insert 3 expired-window attempts (10 min ago > window M=5, < duration L=30)
        for email_addr in (existing_email, nonexistent_email):
            for _ in range(3):
                db.add(
                    FailedLoginAttempt(
                        email=email_addr.lower(),
                        ip_address="192.0.2.10",
                        attempted_at=now - timedelta(minutes=10),
                    )
                )
        db.commit()
    finally:
        db.close()

    # 2 fresh failures within window M=5 (total 5 in last 30m, only 2 in window M=5)
    for email_addr in (existing_email, nonexistent_email):
        for _ in range(2):
            r = client.post(
                "/api/v1/auth/login",
                data={"username": email_addr, "password": "WrongPassword"},
            )
            assert r.status_code == 401

        # Next attempt must STILL return 401 (NOT prematurely 423 using duration L=30)
        r_check = client.post(
            "/api/v1/auth/login",
            data={"username": email_addr, "password": "WrongPassword"},
        )
        assert r_check.status_code == 401
        assert r_check.json() == {"detail": "Invalid credentials"}

        # Reset failed attempts for this completed account so shared testclient IP
        # does not block the next account in this test.
        db = SessionLocal()
        try:
            db.query(FailedLoginAttempt).filter(
                FailedLoginAttempt.email == email_addr.lower()
            ).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()

    db = SessionLocal()
    try:
        # Neither account should have an ACCOUNT_LOCKED audit entry yet
        assert (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.email.in_(
                    [existing_email.lower(), nonexistent_email.lower()]
                ),
                AuthAuditLog.event_type == ACCOUNT_LOCKED,
            )
            .count()
            == 0
        )
    finally:
        db.close()


def test_lockout_lifecycle_no_duplicates_and_fresh_relock(monkeypatch):
    """Verify:
    - Active lockout emits only ONE ACCOUNT_LOCKED across multiple 423 requests.
    - Lockout expiry emits ONE ACCOUNT_UNLOCKED and clears old failures.
    - Fresh threshold N failures trigger a SECOND legitimate ACCOUNT_LOCKED event.
    - Works identically for both existing and non-existent accounts.
    """
    from app.core import config as app_config

    monkeypatch.setattr(app_config, "LOGIN_LOCKOUT_THRESHOLD", 3)
    monkeypatch.setattr(app_config, "LOGIN_LOCKOUT_WINDOW_MINUTES", 15)
    monkeypatch.setattr(app_config, "LOGIN_LOCKOUT_DURATION_MINUTES", 10)
    monkeypatch.setattr(app_config, "LOGIN_RATE_LIMIT_PER_MINUTE", 50)

    ceo = login_as_ceo()
    exist_email = unique_email("relock_exist")
    nonexist_email = unique_email("relock_nonexist")
    create_test_user(ceo["access_token"], email=exist_email)

    for target_email in (exist_email, nonexist_email):
        # Clear IP attempts between accounts so secondary IP throttle stays below 3
        db = SessionLocal()
        try:
            db.query(FailedLoginAttempt).delete()
            db.commit()
        finally:
            db.close()

        # Cycle 1: 2 failures -> 401, 3rd -> 423
        for _ in range(2):
            assert (
                client.post(
                    "/api/v1/auth/login",
                    data={"username": target_email, "password": "WrongPassword"},
                ).status_code
                == 401
            )
        assert (
            client.post(
                "/api/v1/auth/login",
                data={"username": target_email, "password": "WrongPassword"},
            ).status_code
            == 423
        )

        # Repeated attempts during active lockout -> 423 without duplicate ACCOUNT_LOCKED
        for _ in range(3):
            assert (
                client.post(
                    "/api/v1/auth/login",
                    data={"username": target_email, "password": "WrongPassword"},
                ).status_code
                == 423
            )

        db = SessionLocal()
        try:
            assert (
                db.query(AuthAuditLog)
                .filter(
                    AuthAuditLog.email == target_email.lower(),
                    AuthAuditLog.event_type == ACCOUNT_LOCKED,
                )
                .count()
                == 1
            )
            # Simulate lockout expiration in DB (and clear IP attempts from other accounts)
            user = db.query(User).filter(User.email == target_email.lower()).first()
            if user is not None:
                user.locked_until = datetime.now(UTC) - timedelta(minutes=11)
            else:
                db.query(FailedLoginAttempt).filter(
                    FailedLoginAttempt.email == target_email.lower()
                ).update(
                    {"attempted_at": datetime.now(UTC) - timedelta(minutes=11)},
                    synchronize_session=False,
                )
            db.commit()
        finally:
            db.close()

        # Post-expiry cycle 2: 1st failure unlocks (401), 2nd -> 401, 3rd -> fresh 423
        assert (
            client.post(
                "/api/v1/auth/login",
                data={"username": target_email, "password": "WrongPassword"},
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/v1/auth/login",
                data={"username": target_email, "password": "WrongPassword"},
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/v1/auth/login",
                data={"username": target_email, "password": "WrongPassword"},
            ).status_code
            == 423
        )

        db = SessionLocal()
        try:
            assert (
                db.query(AuthAuditLog)
                .filter(
                    AuthAuditLog.email == target_email.lower(),
                    AuthAuditLog.event_type == ACCOUNT_UNLOCKED,
                )
                .count()
                == 1
            )
            assert (
                db.query(AuthAuditLog)
                .filter(
                    AuthAuditLog.email == target_email.lower(),
                    AuthAuditLog.event_type == ACCOUNT_LOCKED,
                )
                .count()
                == 2
            )
        finally:
            db.close()


def test_dynamic_ip_rate_limit_configuration_and_redis_fail_closed(monkeypatch):
    """Verify:
    - LOGIN_RATE_LIMIT_PER_MINUTE is enforced dynamically (e.g. 3/min) without static caching.
    - Dynamic LOGIN_LOCKOUT_THRESHOLD / WINDOW_MINUTES govern IP failed-login throttling
      (no conflicting hardcoded MAX_ATTEMPTS=5 or '15 minutes' message).
    - Redis failure fails closed with HTTP 503.
    """
    import redis

    from app.core import config as app_config
    from app.services import rate_limit_service

    # 1. Lower Redis LOGIN_RATE_LIMIT_PER_MINUTE to 3 dynamically
    monkeypatch.setattr(app_config, "LOGIN_RATE_LIMIT_PER_MINUTE", 3)
    monkeypatch.setattr(app_config, "LOGIN_LOCKOUT_THRESHOLD", 10)

    for i in range(3):
        r = client.post(
            "/api/v1/auth/login",
            data={"username": unique_email(f"dyn_rl_{i}"), "password": "Wrong"},
        )
        assert r.status_code == 401

    r_blocked = client.post(
        "/api/v1/auth/login",
        data={"username": unique_email("dyn_rl_over"), "password": "Wrong"},
    )
    assert r_blocked.status_code == 429
    assert "Too many requests" in r_blocked.json()["detail"]

    # 2. Raise LOGIN_RATE_LIMIT_PER_MINUTE=25 and set threshold=7, window=10m
    import fakeredis

    fresh_fake = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(rate_limit_service, "get_redis", lambda: fresh_fake)
    monkeypatch.setattr(app_config, "LOGIN_RATE_LIMIT_PER_MINUTE", 25)
    monkeypatch.setattr(app_config, "LOGIN_LOCKOUT_THRESHOLD", 7)
    monkeypatch.setattr(app_config, "LOGIN_LOCKOUT_WINDOW_MINUTES", 10)

    db = SessionLocal()
    try:
        db.query(FailedLoginAttempt).delete()
        db.commit()
    finally:
        db.close()

    # 6 failed attempts from same IP across unknown users should NOT hit old MAX_ATTEMPTS=5
    for i in range(7):
        r = client.post(
            "/api/v1/auth/login",
            data={"username": unique_email(f"dyn_ip_{i}"), "password": "Wrong"},
        )
        assert r.status_code == 401

    # 8th attempt hits configured threshold 7 with configured 10-minute window message
    r_ip_limit = client.post(
        "/api/v1/auth/login",
        data={"username": unique_email("dyn_ip_over"), "password": "Wrong"},
    )
    assert r_ip_limit.status_code == 429
    assert r_ip_limit.json()["detail"] == (
        "Too many login attempts. Try again after 10 minutes."
    )

    # 3. Redis failure fails closed with HTTP 503
    class FailingRedis:
        def eval(self, *args, **kwargs):
            raise redis.ConnectionError("Simulated Redis outage")

    monkeypatch.setattr(rate_limit_service, "get_redis", lambda: FailingRedis())
    r_503 = client.post(
        "/api/v1/auth/login",
        data={"username": unique_email("redis_down"), "password": "Wrong"},
    )
    assert r_503.status_code == 503


def test_force_reset_password_clears_lockout_emits_audits_and_rolls_back(monkeypatch):
    """Verify admin force-reset-password:
    - Clears user.locked_until and that user's FailedLoginAttempt rows only.
    - Allows immediate login with new password.
    - Emits PASSWORD_RESET and ACCOUNT_UNLOCKED with actor, target, ip, user_agent, no password leak.
    - Rolls back all DB mutations if audit logging fails.
    """
    from app.routes import admin_routes

    ceo = login_as_ceo()
    target_email = unique_email("force_reset_locked")
    other_email = unique_email("force_reset_other")
    old_pw = "OldPassword@12345"
    new_pw = "NewResetSecret@98765"

    created = create_test_user(ceo["access_token"], email=target_email, password=old_pw)
    user_id = created["user_id"]

    # Trigger lockout on target_email (5 failed logins) and add a failed attempt for other_email
    for _ in range(5):
        client.post(
            "/api/v1/auth/login",
            data={"username": target_email, "password": "WrongPassword"},
        )

    db = SessionLocal()
    try:
        db.add(
            FailedLoginAttempt(
                email=other_email.lower(),
                ip_address="198.51.100.9",
                attempted_at=datetime.now(UTC),
            )
        )
        db.commit()
    finally:
        db.close()

    # Confirm locked before force reset
    assert (
        client.post(
            "/api/v1/auth/login",
            data={"username": target_email, "password": old_pw},
        ).status_code
        == 423
    )

    # Execute admin force-reset-password
    reset_resp = client.post(
        f"/api/v1/admin/users/{user_id}/force-reset-password",
        headers={
            **auth_header(ceo["access_token"]),
            "User-Agent": "AdminForceResetAgent/1.0",
        },
        json={"new_password": new_pw},
    )
    assert reset_resp.status_code == 200

    db = SessionLocal()
    try:
        u = db.query(User).filter(User.id == user_id).one()
        assert u.locked_until is None
        assert (
            db.query(FailedLoginAttempt)
            .filter(FailedLoginAttempt.email == target_email.lower())
            .count()
            == 0
        )
        # Other user's failed attempts preserved
        assert (
            db.query(FailedLoginAttempt)
            .filter(FailedLoginAttempt.email == other_email.lower())
            .count()
            == 1
        )

        # Clear IP attempts from testclient so login with new_pw tests account state cleanly
        db.query(FailedLoginAttempt).delete()
        db.commit()

        pw_log = (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.event_type == PASSWORD_RESET,
                AuthAuditLog.target == target_email.lower(),
            )
            .order_by(AuthAuditLog.id.desc())
            .first()
        )
        assert pw_log is not None
        assert pw_log.actor == "ceo@company.com"
        assert pw_log.outcome == "SUCCESS"
        assert pw_log.ip_address is not None
        assert pw_log.user_agent == "AdminForceResetAgent/1.0"
        assert new_pw not in (pw_log.details or "")

        unlock_log = (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.event_type == ACCOUNT_UNLOCKED,
                AuthAuditLog.target == target_email.lower(),
            )
            .order_by(AuthAuditLog.id.desc())
            .first()
        )
        assert unlock_log is not None
        assert unlock_log.actor == "ceo@company.com"
        assert unlock_log.outcome == "SUCCESS"
        assert unlock_log.ip_address is not None
        assert unlock_log.user_agent == "AdminForceResetAgent/1.0"
        assert new_pw not in (unlock_log.details or "")
    finally:
        db.close()

    # User can immediately log in with new password
    login_ok = client.post(
        "/api/v1/auth/login",
        data={"username": target_email, "password": new_pw},
    )
    assert login_ok.status_code == 200

    # Rollback verification: lock again, inject audit failure on force-reset
    for _ in range(5):
        client.post(
            "/api/v1/auth/login",
            data={"username": target_email, "password": "WrongPassword"},
        )

    db = SessionLocal()
    try:
        u_before = db.query(User).filter(User.id == user_id).one()
        hash_before = u_before.password
        locked_before = u_before.locked_until
        assert locked_before is not None
    finally:
        db.close()

    def failing_audit(*args, **kwargs):
        raise RuntimeError("Audit failure during force-reset")

    monkeypatch.setattr(admin_routes, "create_audit_log", failing_audit)
    non_raising = TestClient(app, raise_server_exceptions=False)
    fail_resp = non_raising.post(
        f"/api/v1/admin/users/{user_id}/force-reset-password",
        headers=auth_header(ceo["access_token"]),
        json={"new_password": "ShouldRollbackPass@123"},
    )
    assert fail_resp.status_code == 500

    db = SessionLocal()
    try:
        u_after = db.query(User).filter(User.id == user_id).one()
        assert u_after.password == hash_before
        assert u_after.locked_until is not None
        assert (
            db.query(FailedLoginAttempt)
            .filter(FailedLoginAttempt.email == target_email.lower())
            .count()
            >= 5
        )
    finally:
        db.close()


def test_concurrent_lockout_and_unlock_across_simulated_workers(monkeypatch):
    """Bypass in-process threading.Lock (_get_bucket_lock) to simulate concurrent
    multi-worker DB + Redis execution for lockout and unlock transitions.
    """
    import concurrent.futures
    import contextlib

    from app.core import config as app_config
    from app.services import auth_service

    monkeypatch.setattr(app_config, "LOGIN_LOCKOUT_THRESHOLD", 3)
    monkeypatch.setattr(app_config, "LOGIN_RATE_LIMIT_PER_MINUTE", 100)
    monkeypatch.setattr(
        auth_service, "_get_bucket_lock", lambda *a, **kw: contextlib.nullcontext()
    )

    ceo = login_as_ceo()
    exist_email = unique_email("conc_worker_exist")
    nonexist_email = unique_email("conc_worker_nonexist")
    pw = "ValidPass@123"
    create_test_user(ceo["access_token"], email=exist_email, password=pw)

    for target_email in (exist_email, nonexist_email):
        db = SessionLocal()
        try:
            db.query(FailedLoginAttempt).delete()
            db.commit()
        finally:
            db.close()

        # Pre-seed threshold - 1 (2) failures so next concurrent burst crosses threshold=3
        for _ in range(2):
            assert (
                client.post(
                    "/api/v1/auth/login",
                    data={"username": target_email, "password": "WrongPassword"},
                ).status_code
                == 401
            )

        def attempt_wrong_login(email_addr: str = target_email):
            s = SessionLocal()
            try:
                return auth_service.login_user(
                    db=s,
                    username=email_addr,
                    password="WrongPassword",
                    client_ip="198.51.100.50",
                )
            except Exception as exc:  # noqa: BLE001
                return exc
            finally:
                s.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: attempt_wrong_login(), range(4)))

        assert any(getattr(r, "status_code", None) == 423 for r in results), (
            f"Expected at least one 423 lockout response, got {results}"
        )

        db = SessionLocal()
        try:
            locked_count = (
                db.query(AuthAuditLog)
                .filter(
                    AuthAuditLog.email == target_email.lower(),
                    AuthAuditLog.event_type == ACCOUNT_LOCKED,
                )
                .count()
            )
            assert locked_count == 1, (
                f"Expected exactly 1 ACCOUNT_LOCKED for {target_email}, got {locked_count}"
            )
        finally:
            db.close()

    # Now test concurrent DB-level unlock for expired existing user without _get_bucket_lock
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.email == exist_email.lower()).one()
        u.locked_until = datetime.now(UTC) - timedelta(minutes=20)
        db.commit()
        uid = u.id
    finally:
        db.close()

    def concurrent_db_unlock():
        s = SessionLocal()
        try:
            usr = s.query(User).filter(User.id == uid).one()
            return auth_service.is_account_locked(usr, db=s, client_ip="198.51.100.50")
        finally:
            s.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        unlock_results = list(pool.map(lambda _: concurrent_db_unlock(), range(4)))

    assert all(res is False for res in unlock_results)

    db = SessionLocal()
    try:
        unlocked_count = (
            db.query(AuthAuditLog)
            .filter(
                AuthAuditLog.email == exist_email.lower(),
                AuthAuditLog.event_type == ACCOUNT_UNLOCKED,
            )
            .count()
        )
        assert unlocked_count == 1, (
            f"Expected exactly 1 ACCOUNT_UNLOCKED, got {unlocked_count}"
        )
    finally:
        db.close()


# ============================================================
# 15. PHASE 4 API FILTERING, PAGINATION & CONTRACT ALIGNMENT
# ============================================================


def test_audit_api_comprehensive_filtering_pagination_and_ordering():
    """Verify GET /api/v1/audit filtering (event, event_type alias, actor, target,
    from_date/to_date including non-UTC offsets, combined filters, empty results),
    pagination boundaries (default limit/offset, non-overlapping slices, last page,
    beyond-total offset, limit=1000 max), newest-first & identical-timestamp tie-breaking,
    outcome representation, UTC timestamp serialization, and HTTP 422 validation.
    """
    from datetime import timezone

    ceo = login_as_ceo()
    headers = auth_header(ceo["access_token"])

    actor_a = unique_email("p4_actor_a")
    actor_b = unique_email("p4_actor_b")
    target_x = unique_email("p4_target_x")
    target_y = unique_email("p4_target_y")

    base_time = datetime(2030, 1, 15, 12, 0, 0, tzinfo=UTC)
    db = SessionLocal()
    try:
        # 5 deterministic records; two share identical base_time + 2s to test id DESC tie-breaker
        records = [
            AuthAuditLog(
                event_type=LOGIN_FAILED,
                actor=actor_a,
                target=target_x,
                email=actor_a,
                outcome="FAILURE",
                details='{"step": 1}',
                created_at=base_time,
            ),
            AuthAuditLog(
                event_type=ROLE_CHANGED,
                actor=actor_a,
                target=target_x,
                email=target_x,
                outcome="SUCCESS",
                details='{"step": 2}',
                created_at=base_time + timedelta(seconds=1),
            ),
            AuthAuditLog(
                event_type=ROLE_CHANGED,
                actor=actor_a,
                target=target_y,
                email=target_y,
                outcome="SUCCESS",
                details='{"step": 3}',
                created_at=base_time + timedelta(seconds=2),
            ),
            AuthAuditLog(
                event_type=ROLE_CHANGED,
                actor=actor_a,
                target=target_x,
                email=target_x,
                outcome="SUCCESS",
                details='{"step": 4}',
                created_at=base_time + timedelta(seconds=2),
            ),
            AuthAuditLog(
                event_type=SERVICE_KEY_CREATED,
                actor=actor_b,
                target="inventory-service",
                email=actor_b,
                outcome="SUCCESS",
                details='{"step": 5}',
                created_at=base_time + timedelta(seconds=3),
            ),
        ]
        db.add_all(records)
        db.commit()
    finally:
        db.close()

    # 1. Default pagination parameters (limit=50, offset=0) and UTC timezone serialization
    r_default = client.get("/api/v1/audit", headers=headers)
    assert r_default.status_code == 200
    default_body = r_default.json()
    assert default_body["limit"] == 50
    assert default_body["offset"] == 0
    assert default_body["total"] >= 5
    first_item = default_body["items"][0]
    assert first_item["timestamp"].endswith(("Z", "+00:00"))
    assert first_item["created_at"].endswith(("Z", "+00:00"))
    assert datetime.fromisoformat(first_item["timestamp"]).tzinfo is not None

    # 2. Event & event_type alias (case-insensitive) + event precedence
    r_evt = client.get(
        "/api/v1/audit",
        params={"event": "role_changed", "actor": actor_a.upper()},
        headers=headers,
    )
    assert r_evt.status_code == 200
    assert r_evt.json()["total"] == 3
    assert all(i["event_type"] == ROLE_CHANGED for i in r_evt.json()["items"])
    assert all(i["outcome"] == "SUCCESS" for i in r_evt.json()["items"])

    r_alias = client.get(
        "/api/v1/audit",
        params={"event_type": "login_failed", "actor": actor_a},
        headers=headers,
    )
    assert r_alias.status_code == 200
    assert r_alias.json()["total"] == 1
    assert r_alias.json()["items"][0]["outcome"] == "FAILURE"

    # 3. Target filter + combined filters (event + actor + target + date range)
    r_target = client.get(
        "/api/v1/audit",
        params={"target": target_x.upper()},
        headers=headers,
    )
    assert r_target.status_code == 200
    assert r_target.json()["total"] == 3

    r_combined = client.get(
        "/api/v1/audit",
        params={
            "event": ROLE_CHANGED,
            "actor": actor_a,
            "target": target_x,
            "from_date": (base_time + timedelta(seconds=1)).isoformat(),
            "to_date": (base_time + timedelta(seconds=2)).isoformat(),
        },
        headers=headers,
    )
    assert r_combined.status_code == 200
    combined_items = r_combined.json()["items"]
    assert r_combined.json()["total"] == 2
    # Newest-first + identical timestamp tie-breaker (step 4 id > step 2 id)
    assert json.loads(combined_items[0]["details"])["step"] == 4
    assert json.loads(combined_items[1]["details"])["step"] == 2

    # 4. Non-UTC timezone offset in from_date / to_date (+05:30)
    ist = timezone(timedelta(hours=5, minutes=30))
    from_ist = (base_time + timedelta(seconds=2)).astimezone(ist).isoformat()
    to_ist = (base_time + timedelta(seconds=3)).astimezone(ist).isoformat()
    r_tz = client.get(
        "/api/v1/audit",
        params={"actor": actor_a, "from_date": from_ist, "to_date": to_ist},
        headers=headers,
    )
    assert r_tz.status_code == 200
    # Matches steps 3 and 4 at base_time + 2s cleanly
    assert r_tz.json()["total"] == 2
    assert json.loads(r_tz.json()["items"][0]["details"])["step"] == 4
    assert json.loads(r_tz.json()["items"][1]["details"])["step"] == 3

    # 5. Pagination pages, last page, beyond-total offset, and stable ordering
    p1 = client.get(
        "/api/v1/audit",
        params={"actor": actor_a, "limit": 2, "offset": 0},
        headers=headers,
    ).json()
    p2 = client.get(
        "/api/v1/audit",
        params={"actor": actor_a, "limit": 2, "offset": 2},
        headers=headers,
    ).json()
    p_beyond = client.get(
        "/api/v1/audit",
        params={"actor": actor_a, "limit": 2, "offset": 10},
        headers=headers,
    ).json()

    assert p1["total"] == 4
    assert len(p1["items"]) == 2
    assert len(p2["items"]) == 2
    assert p_beyond["total"] == 4
    assert p_beyond["items"] == []
    assert [json.loads(i["details"])["step"] for i in p1["items"]] == [4, 3]
    assert [json.loads(i["details"])["step"] for i in p2["items"]] == [2, 1]

    # 6. Empty result sets (unknown event string returns 200 empty, not 422)
    r_empty = client.get(
        "/api/v1/audit",
        params={"event": "NON_EXISTENT_CUSTOM_EVENT"},
        headers=headers,
    )
    assert r_empty.status_code == 200
    assert r_empty.json()["total"] == 0
    assert r_empty.json()["items"] == []

    # 7. Max limit boundary (1000 allowed, 1001 rejected) & HTTP 422 validation
    assert (
        client.get("/api/v1/audit", params={"limit": 1000}, headers=headers).status_code
        == 200
    )
    for bad_params in (
        {"limit": 0},
        {"limit": -1},
        {"limit": 1001},
        {"offset": -1},
        {"limit": "not-an-int"},
        {"from_date": "not-a-timestamp"},
        {"to_date": "invalid-date"},
    ):
        bad_resp = client.get("/api/v1/audit", params=bad_params, headers=headers)
        assert bad_resp.status_code == 422, f"Expected 422 for {bad_params}"
        assert "detail" in bad_resp.json()


def test_audit_openapi_contract_matches_live_api():
    """Validate contracts/openapi/audit_contract.json against live FastAPI OpenAPI schema,
    emitted event constants, and live API / export JSON responses.
    """
    from pathlib import Path

    from app.services import audit_service

    repo_root = Path(__file__).resolve().parents[3]
    contract_path = repo_root / "contracts" / "openapi" / "audit_contract.json"
    assert contract_path.exists(), f"Missing contract file: {contract_path}"

    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    live_openapi = app.openapi()

    # 1. All documented paths & GET methods exist in live FastAPI schema
    for path_str in (
        "/api/v1/audit",
        "/api/v1/admin/audit-logs",
        "/api/v1/admin/audit/export",
    ):
        assert path_str in contract["paths"]
        assert path_str in live_openapi["paths"]
        assert "get" in contract["paths"][path_str]
        assert "get" in live_openapi["paths"][path_str]

    # 2. Validate /api/v1/audit parameters, defaults, bounds, and status codes
    contract_audit_op = contract["paths"]["/api/v1/audit"]["get"]
    live_audit_op = live_openapi["paths"]["/api/v1/audit"]["get"]

    contract_params = {p["name"]: p for p in contract_audit_op["parameters"]}
    live_params = {p["name"]: p for p in live_audit_op["parameters"]}
    assert set(contract_params) == set(live_params)

    assert contract_params["limit"]["schema"]["default"] == 50
    assert contract_params["limit"]["schema"]["minimum"] == 1
    assert contract_params["limit"]["schema"]["maximum"] == 1000
    assert contract_params["offset"]["schema"]["default"] == 0
    assert contract_params["offset"]["schema"]["minimum"] == 0
    assert "enum" not in contract_params["event"]["schema"]
    assert "422" in contract_audit_op["responses"]

    # Check event list documented in /api/v1/audit `event` description covers all audit_service events
    audit_event_constants = audit_service.FAILURE_EVENTS | audit_service.SUCCESS_EVENTS
    for evt in audit_event_constants:
        assert evt in contract_params["event"]["description"], (
            f"Event {evt} missing from contract documentation"
        )

    # 3. Validate live API responses against contract component schemas
    ceo = login_as_ceo()
    headers = auth_header(ceo["access_token"])

    # Unauthenticated -> 401
    assert client.get("/api/v1/audit").status_code == 401

    # Authenticated /api/v1/audit -> AuditLogPaginationResponse & AuditLogEntry
    resp_audit = client.get("/api/v1/audit?limit=5", headers=headers)
    assert resp_audit.status_code == 200
    body_audit = resp_audit.json()
    page_schema = contract["components"]["schemas"]["AuditLogPaginationResponse"]
    entry_schema = contract["components"]["schemas"]["AuditLogEntry"]

    for req_field in page_schema["required"]:
        assert req_field in body_audit
    assert len(body_audit["items"]) >= 1
    for item in body_audit["items"]:
        for req_field in entry_schema["required"]:
            assert req_field in item
        assert item["outcome"] in entry_schema["properties"]["outcome"]["enum"]
        assert set(item.keys()) == set(entry_schema["properties"].keys())

    # Legacy /api/v1/admin/audit-logs -> LegacyAuditLogResponse
    resp_legacy = client.get("/api/v1/admin/audit-logs", headers=headers)
    assert resp_legacy.status_code == 200
    legacy_schema = contract["components"]["schemas"]["LegacyAuditLogResponse"]
    legacy_items = resp_legacy.json()
    assert isinstance(legacy_items, list) and len(legacy_items) >= 1
    for req_field in legacy_schema["required"]:
        assert req_field in legacy_items[0]
    assert set(legacy_items[0].keys()) == set(legacy_schema["properties"].keys())

    # Export /api/v1/admin/audit/export JSON & CSV -> AuditExportEntry
    resp_export_json = client.get(
        "/api/v1/admin/audit/export?output_format=json&limit=5", headers=headers
    )
    assert resp_export_json.status_code == 200
    export_schema = contract["components"]["schemas"]["AuditExportEntry"]
    export_items = resp_export_json.json()
    assert isinstance(export_items, list) and len(export_items) >= 1
    for req_field in export_schema["required"]:
        assert req_field in export_items[0]
    assert export_items[0]["outcome"] in export_schema["properties"]["outcome"]["enum"]
    assert datetime.fromisoformat(export_items[0]["timestamp"]).tzinfo is not None

    # Validate export respects non-UTC timezone filter
    from datetime import timezone

    ist = timezone(timedelta(hours=5, minutes=30))
    now_ist = datetime.now(ist)
    resp_export_tz = client.get(
        "/api/v1/admin/audit/export",
        params={
            "output_format": "json",
            "from_date": (now_ist - timedelta(minutes=5)).isoformat(),
            "to_date": (now_ist + timedelta(minutes=5)).isoformat(),
        },
        headers=headers,
    )
    assert resp_export_tz.status_code == 200
    assert len(resp_export_tz.json()) >= 1


def test_kafka_user_locked_not_published_on_commit_failure_and_published_post_commit(
    monkeypatch, published_events
):
    """Verify Kafka platform.user.locked is never emitted if DB commit fails,
    runs only after DB commit persists locked_until, and Kafka failures never undo locks.
    """
    from app.core import config as app_config
    from app.core.token_cache import token_cache
    from app.services import auth_service

    monkeypatch.setattr(app_config, "LOGIN_LOCKOUT_THRESHOLD", 3)
    monkeypatch.setattr(app_config, "LOGIN_RATE_LIMIT_PER_MINUTE", 100)

    ceo = login_as_ceo()
    email = unique_email("kafka_tx_order")
    create_test_user(ceo["access_token"], email=email, password="ValidPass@123")

    for _ in range(2):
        assert (
            client.post(
                "/api/v1/auth/login",
                data={"username": email, "password": "WrongPassword"},
            ).status_code
            == 401
        )

    published_events.clear()
    cache_calls: list[int] = []
    orig_invalidate = token_cache.invalidate_user
    monkeypatch.setattr(
        token_cache,
        "invalidate_user",
        lambda uid: (cache_calls.append(uid), orig_invalidate(uid))[1],
    )

    # 1. Fail DB commit at threshold -> rolled back, zero Kafka/cache side effects
    with monkeypatch.context() as mp:
        db_fail = SessionLocal()
        try:
            orig_commit = db_fail.commit
            real_log_failed = auth_service.log_failed_login
            fail_on_lock = {"arm": False}

            def guarded_log_failed(db, email, ip_address):
                real_log_failed(db=db, email=email, ip_address=ip_address)
                fail_on_lock["arm"] = True

            def guarded_commit():
                if fail_on_lock["arm"]:
                    raise RuntimeError("simulated DB commit failure during lock")
                return orig_commit()

            mp.setattr(auth_service, "log_failed_login", guarded_log_failed)
            mp.setattr(db_fail, "commit", guarded_commit)

            with pytest.raises(RuntimeError, match="simulated DB commit failure"):
                auth_service.login_user(
                    db=db_fail,
                    username=email,
                    password="WrongPassword",
                    client_ip="198.51.100.70",
                )
        finally:
            db_fail.close()

    assert not [
        e for e in published_events if e["event_type"] == "platform.user.locked"
    ]
    assert cache_calls == []

    db_check = SessionLocal()
    try:
        user_row = db_check.query(User).filter(User.email == email.lower()).one()
        assert user_row.locked_until is None
        locked_audits = (
            db_check.query(AuthAuditLog)
            .filter(
                AuthAuditLog.email == email.lower(),
                AuthAuditLog.event_type == ACCOUNT_LOCKED,
            )
            .count()
        )
        assert locked_audits == 0
    finally:
        db_check.close()

    # 2. Successful lock: publish_event runs ONLY after DB commit shows locked_until != None
    observed_db_locked_during_publish: list[bool] = []
    orig_pub = auth_service.publish_event

    def spy_publish(evt_type: str, payload: dict):
        if evt_type == "platform.user.locked":
            probe = SessionLocal()
            try:
                u_probe = probe.query(User).filter(User.id == payload["user_id"]).one()
                observed_db_locked_during_publish.append(
                    u_probe.locked_until is not None
                )
            finally:
                probe.close()
        return orig_pub(evt_type, payload)

    monkeypatch.setattr(auth_service, "publish_event", spy_publish)

    resp_lock = client.post(
        "/api/v1/auth/login",
        data={"username": email, "password": "WrongPassword"},
    )
    assert resp_lock.status_code == 423
    assert observed_db_locked_during_publish == [True]
    locked_events = [
        e for e in published_events if e["event_type"] == "platform.user.locked"
    ]
    assert len(locked_events) == 1

    # 3. Kafka exception on a locked user must never undo an already-committed lock
    db_clr = SessionLocal()
    try:
        db_clr.query(FailedLoginAttempt).delete()
        db_clr.commit()
    finally:
        db_clr.close()

    email2 = unique_email("kafka_err_resilient")
    create_test_user(ceo["access_token"], email=email2, password="ValidPass@123")
    with monkeypatch.context() as mp:
        mp.setattr(
            auth_service,
            "publish_event",
            lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("Kafka down")),
        )
        statuses = [
            client.post(
                "/api/v1/auth/login",
                data={"username": email2, "password": "WrongPassword"},
            ).status_code
            for _ in range(3)
        ]
    assert statuses == [401, 401, 423]
    db_verify = SessionLocal()
    try:
        u2 = db_verify.query(User).filter(User.email == email2.lower()).one()
        assert u2.locked_until is not None
        db_verify.query(FailedLoginAttempt).delete()
        db_verify.commit()
    finally:
        db_verify.close()

    # 4. Concurrent attempts when already locked do not emit duplicate Kafka events
    import concurrent.futures
    import contextlib

    published_events.clear()
    email3 = unique_email("kafka_concurrent_lock")
    create_test_user(ceo["access_token"], email=email3, password="ValidPass@123")
    for _ in range(2):
        assert (
            client.post(
                "/api/v1/auth/login",
                data={"username": email3, "password": "WrongPassword"},
            ).status_code
            == 401
        )

    with monkeypatch.context() as mp:
        mp.setattr(
            auth_service, "_get_bucket_lock", lambda *a, **kw: contextlib.nullcontext()
        )

        def concurrent_fail():
            s = SessionLocal()
            try:
                try:
                    auth_service.login_user(
                        db=s,
                        username=email3,
                        password="WrongPassword",
                        client_ip="198.51.100.75",
                    )
                except Exception as exc:  # noqa: BLE001
                    return getattr(exc, "status_code", 500)
            finally:
                s.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            conc_codes = list(pool.map(lambda _: concurrent_fail(), range(4)))
    assert all(c == 423 for c in conc_codes), conc_codes
    assert (
        len([e for e in published_events if e["event_type"] == "platform.user.locked"])
        == 1
    )


def test_nonexistent_lockout_commit_failure_retry_and_redis_fallback(monkeypatch):
    """Verify nonexistent-account lockout:
    1. Failed DB commit releases owned Redis guard so retries still emit ACCOUNT_LOCKED.
    2. Concurrent workers with Redis failure deduplicate to exactly 1 ACCOUNT_LOCKED.
    """
    import concurrent.futures
    import contextlib

    import redis

    from app.core import config as app_config
    from app.services import auth_service

    monkeypatch.setattr(app_config, "LOGIN_LOCKOUT_THRESHOLD", 3)
    monkeypatch.setattr(app_config, "LOGIN_RATE_LIMIT_PER_MINUTE", 100)

    # 1. DB commit failure releases Redis guard so next retry records ACCOUNT_LOCKED
    ghost_retry = unique_email("ghost_commit_fail")
    for _ in range(2):
        assert (
            client.post(
                "/api/v1/auth/login",
                data={"username": ghost_retry, "password": "WrongPassword"},
            ).status_code
            == 401
        )

    with monkeypatch.context() as mp:
        db = SessionLocal()
        try:
            orig_commit = db.commit
            real_log_failed = auth_service.log_failed_login
            arm = {"lock_stage": False}

            def arm_after_attempt(db, email, ip_address):
                real_log_failed(db=db, email=email, ip_address=ip_address)
                arm["lock_stage"] = True

            def fail_lock_commit():
                if arm["lock_stage"]:
                    raise RuntimeError("simulated DB commit outage")
                return orig_commit()

            mp.setattr(auth_service, "log_failed_login", arm_after_attempt)
            mp.setattr(db, "commit", fail_lock_commit)

            with pytest.raises(RuntimeError, match="simulated DB commit outage"):
                auth_service.login_user(
                    db=db,
                    username=ghost_retry,
                    password="WrongPassword",
                    client_ip="198.51.100.71",
                )
        finally:
            db.close()

    # Redis guard must NOT remain stuck after DB rollback
    guard_key = auth_service._nonexistent_lock_guard_key(ghost_retry.lower())
    assert auth_service.get_redis().get(guard_key) is None

    # Retry succeeds (423) and writes exactly 1 ACCOUNT_LOCKED
    retry_resp = client.post(
        "/api/v1/auth/login",
        data={"username": ghost_retry, "password": "WrongPassword"},
    )
    assert retry_resp.status_code == 423

    db_chk = SessionLocal()
    try:
        assert (
            db_chk.query(AuthAuditLog)
            .filter(
                AuthAuditLog.email == ghost_retry.lower(),
                AuthAuditLog.event_type == ACCOUNT_LOCKED,
            )
            .count()
            == 1
        )
        # Clear IP attempt bucket before Part 2
        db_chk.query(FailedLoginAttempt).delete()
        db_chk.commit()
    finally:
        db_chk.close()

    # 2. Concurrent requests when Redis raises RedisError during guard acquisition
    ghost_fallback = unique_email("ghost_redis_down")
    for _ in range(2):
        assert (
            client.post(
                "/api/v1/auth/login",
                data={"username": ghost_fallback, "password": "WrongPassword"},
            ).status_code
            == 401
        )

    real_redis = auth_service.get_redis()

    class BrokenGuardRedis:
        def __getattr__(self, name):
            return getattr(real_redis, name)

        def set(self, *_args, **_kwargs):
            raise redis.ConnectionError("Redis SET outage")

    monkeypatch.setattr(
        auth_service, "_get_bucket_lock", lambda *a, **kw: contextlib.nullcontext()
    )
    monkeypatch.setattr(auth_service, "get_redis", lambda: BrokenGuardRedis())

    def attempt_worker():
        s = SessionLocal()
        try:
            try:
                auth_service.login_user(
                    db=s,
                    username=ghost_fallback,
                    password="WrongPassword",
                    client_ip="198.51.100.72",
                )
            except Exception as exc:  # noqa: BLE001
                return getattr(exc, "status_code", type(exc).__name__)
        finally:
            s.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        worker_outcomes = list(pool.map(lambda _: attempt_worker(), range(4)))

    assert all(code == 423 for code in worker_outcomes), worker_outcomes

    db_fb = SessionLocal()
    try:
        assert (
            db_fb.query(AuthAuditLog)
            .filter(
                AuthAuditLog.email == ghost_fallback.lower(),
                AuthAuditLog.event_type == ACCOUNT_LOCKED,
            )
            .count()
            == 1
        )
    finally:
        db_fb.close()


def test_audit_outcome_validation_central_api_and_export():
    """Verify valid, invalid, missing, and case-normalized audit outcomes
    are validated centrally before insertion and aligned across API and export.
    """
    from pydantic import ValidationError

    from app.schemas.admin import AuditLogEntryResponse, AuditLogResponse
    from app.services import audit_service
    from app.services.audit_export_service import export_audit_logs

    assert audit_service.VALID_AUDIT_OUTCOMES == ("SUCCESS", "FAILURE")

    db = SessionLocal()
    try:
        marker = unique_email("outcome_check")

        # 1. Explicit valid + case/whitespace-normalized outcomes
        r_lower = create_audit_log(
            db,
            event_type=LOGIN_SUCCESS,
            email=marker,
            outcome="  success  ",
            details="lowercase normalized",
        )
        r_mixed = create_audit_log(
            db,
            event_type=LOGIN_FAILED,
            email=marker,
            outcome="FaIlUrE",
            details="mixed case normalized",
        )
        # 2. Missing outcome infers centrally from FAILURE_EVENTS vs SUCCESS
        r_missing_fail = create_audit_log(
            db,
            event_type=audit_service.RATE_LIMIT_EXCEEDED,
            email=marker,
            outcome=None,
            details="missing defaults to FAILURE for failure event",
        )
        r_missing_succ = create_audit_log(
            db,
            event_type=LOGIN_SUCCESS,
            email=marker,
            outcome=None,
            details="missing defaults to SUCCESS for success event",
        )
        db.commit()

        assert r_lower.outcome == "SUCCESS"
        assert r_mixed.outcome == "FAILURE"
        assert r_missing_fail.outcome == "FAILURE"
        assert r_missing_succ.outcome == "SUCCESS"

        # 3. Invalid outcomes rejected BEFORE DB insertion
        before_count = (
            db.query(AuthAuditLog).filter(AuthAuditLog.email == marker).count()
        )
        for bad_outcome in ("", "   ", "UNKNOWN", "WARN", "ERROR"):
            with pytest.raises(ValueError, match="Invalid audit outcome"):
                create_audit_log(
                    db,
                    event_type=LOGIN_SUCCESS,
                    email=marker,
                    outcome=bad_outcome,
                )
            with pytest.raises(ValueError, match="Invalid audit outcome"):
                AuthAuditLog(
                    event_type=LOGIN_SUCCESS,
                    email=marker,
                    outcome=bad_outcome,
                )
        after_count = (
            db.query(AuthAuditLog).filter(AuthAuditLog.email == marker).count()
        )
        assert after_count == before_count

        # 4. Schema normalization and rejection
        entry = AuditLogEntryResponse.model_validate(
            {
                "id": 1,
                "event_type": LOGIN_SUCCESS,
                "outcome": " failure ",
                "timestamp": datetime.now(UTC),
                "created_at": datetime.now(UTC),
            }
        )
        assert entry.outcome == "FAILURE"
        with pytest.raises(ValidationError):
            AuditLogResponse.model_validate(
                {
                    "id": 1,
                    "user_id": None,
                    "event_type": LOGIN_SUCCESS,
                    "outcome": "INVALID",
                    "created_at": datetime.now(UTC),
                }
            )

        # 5. Legacy export endpoint/service emits lowercase outcomes ('success' / 'failure' / 'unknown')
        exported_json = json.loads(
            export_audit_logs(
                db, event_type=audit_service.RATE_LIMIT_EXCEEDED, output_format="json"
            )
        )
        assert exported_json
        assert all(
            row["outcome"] in ("success", "failure", "unknown") for row in exported_json
        )
        assert exported_json[-1]["outcome"] == "failure"
    finally:
        db.close()


def test_password_reset_concurrency_and_transaction_rollback(monkeypatch):
    """Verify:
    1. Concurrent requests for the same password-reset token allow only ONE completion.
    2. Failure during audit logging / commit rolls back password, token, sessions,
       and lockout atomically without side effects.
    3. Force-reset invalidates pending reset tokens and clears only target user attempts.
    """
    import concurrent.futures
    import threading

    import fakeredis
    import redis

    from app.core import redis_client as app_redis_client
    from app.core import revocation_store
    from app.core.security import verify_password
    from app.core.token_cache import token_cache
    from app.models.password_reset_tokens import PasswordResetToken
    from app.services import auth_service, rate_limit_service

    # Test-scoped fake Redis so rate limiting & token cache work without an
    # external Redis server. Probes once for fakeredis Lua support; genuine Lua
    # script or argument errors in eval() are never caught or suppressed.
    class _UnitFakeRedis:
        def __init__(self) -> None:
            self._fake = fakeredis.FakeRedis(decode_responses=True)
            self._rl_lock = threading.Lock()
            self._rl_windows: dict[str, list[float]] = {}
            self._lua_available = False
            try:
                self._lua_available = self._fake.eval("return 1", 0) == 1
            except (redis.RedisError, ImportError, OSError):
                self._lua_available = False

        def __getattr__(self, name):
            return getattr(self._fake, name)

        def eval(self, script, numkeys, *keys_and_args):
            if self._lua_available:
                return self._fake.eval(script, numkeys, *keys_and_args)

            # In-memory sliding-window fallback used ONLY when the fakeredis
            # Lua runtime is unavailable (this path does not exercise Lua).
            if script != rate_limit_service.RATE_LIMIT_SCRIPT:
                raise ValueError("Unexpected Lua script in fallback eval()")
            if int(numkeys) != 1 or len(keys_and_args) < 4:
                raise ValueError(
                    f"Expected 1 key and >=4 rate-limit args, got numkeys={numkeys}, args={len(keys_and_args)}"
                )
            key = str(keys_and_args[0])
            now_ts = float(keys_and_args[1])
            cutoff = float(keys_and_args[2])
            max_requests = int(keys_and_args[3])
            with self._rl_lock:
                bucket = [ts for ts in self._rl_windows.get(key, []) if ts > cutoff]
                if len(bucket) >= max_requests:
                    self._rl_windows[key] = bucket
                    return 0
                bucket.append(now_ts)
                self._rl_windows[key] = bucket
                return 1

    fake_redis = _UnitFakeRedis()
    monkeypatch.setattr(app_redis_client, "redis_client", fake_redis)
    monkeypatch.setattr(revocation_store, "get_redis", lambda: fake_redis)
    monkeypatch.setattr("app.core.token_cache.get_redis", lambda: fake_redis)
    monkeypatch.setattr(rate_limit_service, "get_redis", lambda: fake_redis)
    monkeypatch.setattr(auth_service, "get_redis", lambda: fake_redis)

    ceo = login_as_ceo()
    email = unique_email("pw_reset_race")
    bystander_email = unique_email("pw_reset_bystander")
    orig_pw = "OrigResetPass@123"
    create_test_user(ceo["access_token"], email=email, password=orig_pw)

    user_login = client.post(
        "/api/v1/auth/login", data={"username": email, "password": orig_pw}
    )
    assert user_login.status_code == 200
    old_refresh = user_login.json()["refresh_token"]
    old_refresh_hash = hash_token(old_refresh)

    # Seed failed attempts for BOTH target user and bystander, and lock target user
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == email.lower()).one()
        uid = user.id
        orig_hash = user.password
        user.locked_until = datetime.now(UTC) + timedelta(minutes=15)
        db.add(
            FailedLoginAttempt(
                email=email.lower(),
                ip_address="198.51.100.80",
                attempted_at=datetime.now(UTC),
            )
        )
        db.add(
            FailedLoginAttempt(
                email=bystander_email.lower(),
                ip_address="198.51.100.81",
                attempted_at=datetime.now(UTC),
            )
        )
        db.commit()
    finally:
        db.close()

    assert (
        client.post(
            "/api/v1/auth/password-reset/request", json={"email": email}
        ).status_code
        == 200
    )

    db = SessionLocal()
    try:
        tok_row = (
            db.query(PasswordResetToken)
            .filter(
                PasswordResetToken.user_id == uid, PasswordResetToken.used.is_(False)
            )
            .order_by(PasswordResetToken.id.desc())
            .first()
        )
        assert tok_row is not None
        reset_tok = tok_row.token
    finally:
        db.close()

    # 1. Audit failure inside reset_password must roll back ALL changes cleanly
    cache_invalidations: list[int] = []
    orig_inv = token_cache.invalidate_user
    with monkeypatch.context() as mp:
        mp.setattr(
            token_cache,
            "invalidate_user",
            lambda u: (cache_invalidations.append(u), orig_inv(u))[1],
        )
        mp.setattr(
            auth_service,
            "create_audit_log",
            lambda *_a, **_kw: (_ for _ in ()).throw(
                RuntimeError("audit write failed")
            ),
        )

        db_fail = SessionLocal()
        try:
            with pytest.raises(RuntimeError, match="audit write failed"):
                auth_service.reset_password(db_fail, reset_tok, "RolledBackPass@123")
        finally:
            db_fail.close()

    assert cache_invalidations == []

    db_after_fail = SessionLocal()
    try:
        u_after = db_after_fail.query(User).filter(User.id == uid).one()
        t_after = (
            db_after_fail.query(PasswordResetToken)
            .filter(PasswordResetToken.token == reset_tok)
            .one()
        )
        r_after = (
            db_after_fail.query(RefreshToken)
            .filter(RefreshToken.token == old_refresh_hash)
            .one()
        )
        assert u_after.password == orig_hash
        assert verify_password(orig_pw, u_after.password)
        assert u_after.locked_until is not None
        assert t_after.used is False
        assert r_after.is_revoked is False
        assert (
            db_after_fail.query(AuthAuditLog)
            .filter(
                AuthAuditLog.user_id == uid, AuthAuditLog.event_type == PASSWORD_RESET
            )
            .count()
            == 0
        )
    finally:
        db_after_fail.close()

    # 2. Fire 5 concurrent reset_password calls for the SAME token
    def try_reset(idx: int) -> str:
        s = SessionLocal()
        try:
            auth_service.reset_password(s, reset_tok, f"ConcurrentNewPass{idx}@123")
            return "200"
        except Exception as exc:  # noqa: BLE001
            return str(getattr(exc, "status_code", exc))
        finally:
            s.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        outcomes = list(pool.map(try_reset, range(5)))

    assert outcomes.count("200") == 1, outcomes
    assert outcomes.count("400") == 4, outcomes

    db_ok = SessionLocal()
    try:
        u_ok = db_ok.query(User).filter(User.id == uid).one()
        assert u_ok.locked_until is None
        assert (
            db_ok.query(FailedLoginAttempt)
            .filter(FailedLoginAttempt.email == email.lower())
            .count()
            == 0
        )
        assert (
            db_ok.query(FailedLoginAttempt)
            .filter(FailedLoginAttempt.email == bystander_email.lower())
            .count()
            == 1
        )
        assert (
            db_ok.query(RefreshToken)
            .filter(RefreshToken.token == old_refresh_hash)
            .one()
        ).is_revoked is True
        assert (
            db_ok.query(AuthAuditLog)
            .filter(
                AuthAuditLog.user_id == uid, AuthAuditLog.event_type == PASSWORD_RESET
            )
            .count()
            == 1
        )
        assert (
            db_ok.query(AuthAuditLog)
            .filter(
                AuthAuditLog.user_id == uid, AuthAuditLog.event_type == ACCOUNT_UNLOCKED
            )
            .count()
            == 1
        )
    finally:
        db_ok.close()

    # 3. Admin force-reset invalidates any newly issued pending password-reset token
    assert (
        client.post(
            "/api/v1/auth/password-reset/request", json={"email": email}
        ).status_code
        == 200
    )
    db_pending = SessionLocal()
    try:
        pending_tok = (
            db_pending.query(PasswordResetToken)
            .filter(
                PasswordResetToken.user_id == uid, PasswordResetToken.used.is_(False)
            )
            .one()
            .token
        )
    finally:
        db_pending.close()

    force_resp = client.post(
        f"/api/v1/admin/users/{uid}/force-reset-password",
        headers=auth_header(ceo["access_token"]),
        json={"new_password": "AdminForcedPass@123"},
    )
    assert force_resp.status_code == 200

    stale_reset = client.post(
        "/api/v1/auth/password-reset/reset",
        json={"token": pending_tok, "new_password": "StaleTokenPass@123"},
    )
    assert stale_reset.status_code == 400


def test_audit_export_legacy_lowercase_outcomes_and_compatibility():
    """Verify CSV and JSON audit exports preserve legacy lowercase outcome values
    ('success', 'failure', 'unknown') including legacy rows with missing or unknown
    outcomes, while internal DB/API representations remain canonical uppercase.
    """
    import csv
    import io
    from types import SimpleNamespace

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.database import Base
    from app.services.audit_export_service import (
        _resolve_export_outcome,
        export_audit_logs,
        get_audit_outcome,
    )

    assert get_audit_outcome(LOGIN_SUCCESS) == "success"
    assert get_audit_outcome(LOGIN_FAILED) == "failure"
    assert get_audit_outcome("LEGACY_UNRECOGNIZED_EVENT") == "unknown"

    # Legacy objects with missing, blank, or 'unknown' outcomes
    assert (
        _resolve_export_outcome(
            SimpleNamespace(outcome="unknown", event_type=LOGIN_SUCCESS)
        )
        == "unknown"
    )
    assert (
        _resolve_export_outcome(
            SimpleNamespace(outcome=" UNKNOWN ", event_type=LOGIN_FAILED)
        )
        == "unknown"
    )
    assert (
        _resolve_export_outcome(
            SimpleNamespace(outcome=None, event_type="LEGACY_CUSTOM_ACTION")
        )
        == "unknown"
    )
    assert (
        _resolve_export_outcome(SimpleNamespace(outcome="", event_type=LOGIN_FAILED))
        == "failure"
    )
    assert (
        _resolve_export_outcome(SimpleNamespace(outcome=None, event_type=LOGIN_SUCCESS))
        == "success"
    )

    # Isolated DB for legacy raw-SQL rows so the shared append-only session table
    # keeps only canonical SUCCESS/FAILURE rows expected by AuditLogResponse.
    legacy_engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=legacy_engine)
    LegacySession = sessionmaker(bind=legacy_engine)
    legacy_event = f"LEGACY_UNKNOWN_{uuid.uuid4().hex[:6].upper()}"
    legacy_db = LegacySession()
    try:
        legacy_db.execute(
            text(
                "INSERT INTO auth_audit_logs (event_type, email, outcome, details) "
                "VALUES (:evt, :email, :outcome, :details)"
            ),
            {
                "evt": legacy_event,
                "email": unique_email("exp_unk"),
                "outcome": "unknown",
                "details": "legacy unrecognized action",
            },
        )
        legacy_db.execute(
            text(
                "INSERT INTO auth_audit_logs (event_type, email, outcome, details) "
                "VALUES (:evt, :email, :outcome, :details)"
            ),
            {
                "evt": "CUSTOM_UNMAPPED_EVENT",
                "email": unique_email("exp_blank_unk"),
                "outcome": "",
                "details": "legacy missing outcome for unmapped event",
            },
        )
        legacy_db.commit()

        json_unk = json.loads(
            export_audit_logs(legacy_db, output_format="json", limit=100)
        )
        assert len(json_unk) == 2
        assert all(row["outcome"] == "unknown" for row in json_unk)

        csv_unk = list(
            csv.DictReader(
                io.StringIO(
                    export_audit_logs(legacy_db, output_format="csv", limit=100)
                )
            )
        )
        assert len(csv_unk) == 2
        assert all(row["outcome"] == "unknown" for row in csv_unk)
    finally:
        legacy_db.close()
        legacy_engine.dispose()

    ceo = login_as_ceo()
    marker_success = unique_email("exp_succ")
    marker_fail = unique_email("exp_fail")

    db = SessionLocal()
    try:
        succ_row = create_audit_log(
            db,
            event_type=LOGIN_SUCCESS,
            email=marker_success,
            outcome="SUCCESS",
            details={"password": "TopSecretValue", "note": "ok"},
        )
        fail_row = create_audit_log(
            db,
            event_type=LOGIN_FAILED,
            email=f"=cmd|'{marker_fail}",
            outcome="FAILURE",
            details="=1+1 password=LeakTest",
        )
        db.commit()
        assert succ_row.outcome == "SUCCESS"
        assert fail_row.outcome == "FAILURE"

        # Verify JSON & CSV export returns lowercase success/failure with redaction & CSV safety
        json_succ = json.loads(
            export_audit_logs(
                db, event_type=LOGIN_SUCCESS, output_format="json", limit=5000
            )
        )
        matched_succ = [
            r for r in json_succ if r["actor_email"] == marker_success.lower()
        ]
        assert matched_succ and matched_succ[-1]["outcome"] == "success"
        assert "TopSecretValue" not in matched_succ[-1]["details"]

        csv_fail = export_audit_logs(
            db, event_type=LOGIN_FAILED, output_format="csv", limit=5000
        )
        csv_rows = list(csv.DictReader(io.StringIO(csv_fail)))
        matched_fail = [r for r in csv_rows if marker_fail.lower() in r["actor_email"]]
        assert matched_fail
        assert matched_fail[-1]["outcome"] == "failure"
        assert matched_fail[-1]["actor_email"].startswith("'=")
        assert matched_fail[-1]["details"].startswith("'=")
        assert "LeakTest" not in matched_fail[-1]["details"]
    finally:
        db.close()

    # HTTP /api/v1/admin/audit/export returns lowercase; /api/v1/audit returns uppercase
    r_http_json = client.get(
        f"/api/v1/admin/audit/export?output_format=json&event_type={LOGIN_FAILED}&limit=5",
        headers=auth_header(ceo["access_token"]),
    )
    assert r_http_json.status_code == 200
    assert r_http_json.json() and all(
        r["outcome"] == "failure" for r in r_http_json.json()
    )

    r_http_csv = client.get(
        f"/api/v1/admin/audit/export?output_format=csv&event_type={LOGIN_SUCCESS}&limit=5",
        headers=auth_header(ceo["access_token"]),
    )
    assert r_http_csv.status_code == 200
    http_csv_rows = list(csv.DictReader(io.StringIO(r_http_csv.text)))
    assert http_csv_rows and all(r["outcome"] == "success" for r in http_csv_rows)

    r_audit_api = client.get(
        f"/api/v1/audit?event={LOGIN_SUCCESS}&limit=5",
        headers=auth_header(ceo["access_token"]),
    )
    assert r_audit_api.status_code == 200
    assert all(item["outcome"] == "SUCCESS" for item in r_audit_api.json()["items"])


def test_audit_log_field_length_truncation_and_oversized_user_agent_login():
    """Verify actor (255), target (255), and user_agent (500) are safely trimmed after
    sanitization without exposing trailing secrets, normal lengths are unchanged,
    and failed logins with oversized User-Agent return 401 rather than 500.
    """
    db = SessionLocal()
    try:
        normal_actor = "Normal.Actor@Example.com"
        normal_target = "Normal.Target@Example.com"
        normal_ua = "Mozilla/5.0 (Platform Test)"
        normal_row = create_audit_log(
            db,
            event_type=LOGIN_SUCCESS,
            actor=normal_actor,
            target=normal_target,
            email=normal_actor,
            user_agent=normal_ua,
        )
        db.commit()
        assert normal_row.actor == normal_actor.lower()
        assert normal_row.target == normal_target.lower()
        assert normal_row.user_agent == normal_ua

        # Oversized values with embedded secrets placed past and across the boundary
        oversized_actor = f"ActorPrefix_{'A' * 250}_password=ActorSecretValue99"
        oversized_target = f"TargetPrefix_{'T' * 250}_Bearer TokenSecret99"
        oversized_ua = (
            f"UA/{'X' * 490} Authorization: Bearer VerySecretTokenValue123456 "
            f"password=AnotherSecretValue999 {'Y' * 50}"
        )

        trimmed_row = create_audit_log(
            db,
            event_type=LOGIN_FAILED,
            actor=oversized_actor,
            target=oversized_target,
            email=oversized_actor,
            user_agent=oversized_ua,
            details="oversized field check",
        )
        db.commit()
        db.refresh(trimmed_row)

        assert trimmed_row.actor is not None
        assert len(trimmed_row.actor) == 255
        assert trimmed_row.actor.startswith("actorprefix_")
        assert "actorsecretvalue99" not in trimmed_row.actor

        assert trimmed_row.target is not None
        assert len(trimmed_row.target) == 255
        assert trimmed_row.target.startswith("targetprefix_")
        assert "tokensecret99" not in trimmed_row.target

        assert trimmed_row.email is not None
        assert len(trimmed_row.email) == 255

        assert trimmed_row.user_agent is not None
        assert len(trimmed_row.user_agent) == 500
        assert "VerySecretTokenValue123456" not in trimmed_row.user_agent
        assert "AnotherSecretValue999" not in trimmed_row.user_agent
    finally:
        db.close()

    # Failed login with >500-char User-Agent must return 401, not 500
    email = unique_email("oversized_ua_login")
    long_ua = f"OversizedAgent/{'Z' * 1100} token=SensitiveHeaderSecret"
    resp = client.post(
        "/api/v1/auth/login",
        data={"username": email, "password": "WrongPassword"},
        headers={"User-Agent": long_ua},
    )
    assert resp.status_code == 401

    db_chk = SessionLocal()
    try:
        logged = (
            db_chk.query(AuthAuditLog)
            .filter(
                AuthAuditLog.email == email.lower(),
                AuthAuditLog.event_type == LOGIN_FAILED,
            )
            .order_by(AuthAuditLog.id.desc())
            .first()
        )
        assert logged is not None
        assert logged.user_agent is not None
        assert len(logged.user_agent) == 500
        assert "SensitiveHeaderSecret" not in logged.user_agent
    finally:
        db_chk.close()


def test_audit_details_deterministic_json_serialization():
    """Verify JSON details serialization is deterministic and valid RFC 8259 JSON
    while preserving plain-text Text column compatibility.
    """
    d1 = sanitize_audit_details(
        {"z": 1, "a": {"y": 2, "x": 3}, 10: "numeric_key", "password": "secret"}
    )
    d2 = sanitize_audit_details(
        {"password": "secret", 10: "numeric_key", "a": {"x": 3, "y": 2}, "z": 1}
    )
    assert d1 is not None and d1 == d2
    parsed = json.loads(d1)
    assert parsed == {
        "10": "numeric_key",
        "a": {"x": 3, "y": 2},
        "password": "[REDACTED]",
        "z": 1,
    }

    # Non-finite floats become valid JSON strings (no bare NaN/Infinity tokens)
    nan_serialized = sanitize_audit_details({"metric": float("nan")})
    assert nan_serialized is not None
    assert json.loads(nan_serialized) == {"metric": "nan"}

    # Plain string details remain readable text
    assert sanitize_audit_details("Login Successful") == "Login Successful"


def test_security_int_env_validation(monkeypatch):
    """Verify security-sensitive integer environment variables fail loudly on
    invalid/non-positive/out-of-range values while preserving defaults when absent or blank.
    """
    import importlib

    from app.core import config as app_config

    key = "LOGIN_LOCKOUT_THRESHOLD"

    with monkeypatch.context() as mp:
        # Absent or blank -> default
        mp.delenv(key, raising=False)
        assert app_config._get_int_env(key, 5) == 5
        mp.setenv(key, "   ")
        assert app_config._get_int_env(key, 5) == 5

        # Valid positive integer
        mp.setenv(key, " 7 ")
        assert app_config._get_int_env(key, 5) == 7

        # Invalid strings, zero, negative, and out-of-range rejected loudly
        for bad_val in ("abc", "3.5", "true", "0", "-1", "1000001"):
            mp.setenv(key, bad_val)
            with pytest.raises(ValueError):
                app_config._get_int_env(key, 5)

    # Module-level reload raises ValueError on invalid configured security threshold
    try:
        for env_name in (
            "LOGIN_LOCKOUT_THRESHOLD",
            "LOGIN_LOCKOUT_WINDOW_MINUTES",
            "LOGIN_LOCKOUT_DURATION_MINUTES",
            "LOGIN_RATE_LIMIT_PER_MINUTE",
        ):
            with monkeypatch.context() as mp:
                mp.setenv(env_name, "0")
                with pytest.raises(ValueError):
                    importlib.reload(app_config)
    finally:
        importlib.reload(app_config)
