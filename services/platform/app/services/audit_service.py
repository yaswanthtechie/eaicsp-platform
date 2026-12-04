import json
import math
import re
from typing import Any

from sqlalchemy.orm import Session

from app.models.auth_audit_logs import (
    AUDIT_OUTCOME_FAILURE,
    AUDIT_OUTCOME_SUCCESS,
    VALID_AUDIT_OUTCOMES,
    AuditOutcome,
    AuthAuditLog,
    normalize_audit_outcome,
)

# ============================================================
# Audit Event Types
# ============================================================
LOGIN_SUCCESS = "LOGIN_SUCCESS"
LOGIN_FAILED = "LOGIN_FAILED"
ROLE_CHANGED = "ROLE_CHANGED"
TOKEN_REVOKED = "TOKEN_REVOKED"
PASSWORD_RESET = "PASSWORD_RESET"
ACCOUNT_LOCKED = "ACCOUNT_LOCKED"
ACCOUNT_UNLOCKED = "ACCOUNT_UNLOCKED"
SERVICE_KEY_CREATED = "SERVICE_KEY_CREATED"
SERVICE_KEY_REVOKED = "SERVICE_KEY_REVOKED"
MFA_VERIFIED = "MFA_VERIFIED"
MFA_FAILED = "MFA_FAILED"
SSO_LOGIN = "SSO_LOGIN"
SSO_REJECTED = "SSO_REJECTED"
TOKEN_REFRESH = "TOKEN_REFRESH"
LOGOUT = "LOGOUT"
REFRESH_TOKEN_REUSE = "REFRESH_TOKEN_REUSE"
RATE_LIMIT_EXCEEDED = "RATE_LIMIT_EXCEEDED"

FAILURE_EVENTS = {
    LOGIN_FAILED,
    MFA_FAILED,
    SSO_REJECTED,
    ACCOUNT_LOCKED,
    REFRESH_TOKEN_REUSE,
    RATE_LIMIT_EXCEEDED,
}

SUCCESS_EVENTS = {
    LOGIN_SUCCESS,
    MFA_VERIFIED,
    SSO_LOGIN,
    TOKEN_REVOKED,
    PASSWORD_RESET,
    ROLE_CHANGED,
    SERVICE_KEY_CREATED,
    SERVICE_KEY_REVOKED,
    TOKEN_REFRESH,
    LOGOUT,
    ACCOUNT_UNLOCKED,
}

# ============================================================
# Secret Sanitization for Audit Details
# ============================================================
SENSITIVE_KEY_PATTERNS = {
    "password",
    "passwd",
    "pwd",
    "passphrase",
    "token",
    "refresh_token",
    "access_token",
    "api_key",
    "apikey",
    "service_key",
    "secret",
    "assertion",
    "authorization",
    "credential",
    "otp",
    "private_key",
    "client_secret",
}

_SENSITIVE_KV_NAMES = (
    r"(?:[A-Za-z0-9_-]*(?:password|passwd|passphrase|secret|token|"
    r"api[-_]?key|service[-_]?key|credential|assertion|otp|"
    r"private[-_]?key|authorization)[A-Za-z0-9_-]*|(?:[A-Za-z0-9_-]+[-_])?pwd)"
)

_AUTH_HEADER_PATTERN = re.compile(
    r"(?P<header>Authorization\s*:\s*)(?:(?P<scheme>Bearer|Basic)\s+)?[^\s,'\"}]+",
    re.IGNORECASE,
)
_BEARER_PATTERN = re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)
_JWT_PATTERN = re.compile(
    r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9._-]+(?:\.[A-Za-z0-9._-]+)?\b"
)
_API_KEY_PATTERN = re.compile(
    r"\b(?:(?:sk|pk)_(?:live|test)_[A-Za-z0-9_*\-]{6,}|sk_[A-Za-z0-9_-]{16,}\**)(?![A-Za-z0-9_*\-])",
    re.IGNORECASE,
)
_QUERY_SECRET_PATTERN = re.compile(
    r"([?&](?:password|passwd|pwd|passphrase|token|access_token|refresh_token|"
    r"api_key|apikey|x-api-key|service_key|secret|client_secret|credential|"
    r"assertion|otp|authorization)=)[^&\s'\"]+",
    re.IGNORECASE,
)
_URL_ENCODED_QUERY_SECRET = re.compile(
    r"((?:%3F|%26|[?&])?(?:password|passwd|pwd|passphrase|token|access_token|"
    r"refresh_token|api_key|apikey|x-api-key|service_key|secret|client_secret|"
    r"credential|assertion|otp|authorization)%3D)"
    r"(?:[^%&\s'\"]|%(?!26)[0-9A-Fa-f]{2}|%(?![0-9A-Fa-f]{2}))+",
    re.IGNORECASE,
)
_KV_QUOTED_PATTERN = re.compile(
    rf"""(?P<quote_k>['"]?)\b(?P<key>{_SENSITIVE_KV_NAMES})(?P=quote_k)\s*(?P<sep>[:=])\s*(?P<quote>['"])(?:\\.|(?!(?P=quote)).)*?(?P=quote)""",
    re.IGNORECASE,
)
_KV_UNQUOTED_PATTERN = re.compile(
    rf"""(?P<quote_k>['"]?)\b(?P<key>{_SENSITIVE_KV_NAMES})(?P=quote_k)\s*(?P<sep>[:=])\s*(?!\s*(?:Bearer|Basic)\s+\[REDACTED\])[^\s,'")\]}}]+""",
    re.IGNORECASE,
)


def _is_sensitive_key(key: str) -> bool:
    normalized = key.strip().lower().replace("-", "_")
    return any(sens in normalized for sens in SENSITIVE_KEY_PATTERNS)


MAX_ACTOR_LENGTH = 255
MAX_TARGET_LENGTH = 255
MAX_EMAIL_LENGTH = 255
MAX_IP_ADDRESS_LENGTH = 100
MAX_USER_AGENT_LENGTH = 500


def _sanitize_embedded_json(text: str) -> str:
    if "{" not in text and "[" not in text:
        return text

    decoder = json.JSONDecoder()
    parts: list[str] = []
    pos = 0
    length = len(text)

    while pos < length:
        next_brace = text.find("{", pos)
        next_bracket = text.find("[", pos)
        candidates = [idx for idx in (next_brace, next_bracket) if idx != -1]
        if not candidates:
            parts.append(text[pos:])
            break

        start = min(candidates)
        if start > pos:
            parts.append(text[pos:start])

        try:
            parsed, end = decoder.raw_decode(text, start)
            if isinstance(parsed, (dict, list)):
                parts.append(
                    json.dumps(_sanitize_data(parsed), sort_keys=True, allow_nan=False)
                )
            else:
                parts.append(text[start:end])
            pos = end
        except (json.JSONDecodeError, ValueError, TypeError):
            parts.append(text[start])
            pos = start + 1

    return "".join(parts)


def _sanitize_text(text: str) -> str:
    trimmed = text.strip()
    if (trimmed.startswith("{") and trimmed.endswith("}")) or (
        trimmed.startswith("[") and trimmed.endswith("]")
    ):
        try:
            parsed = json.loads(trimmed)
            return json.dumps(_sanitize_data(parsed), sort_keys=True, allow_nan=False)
        except (json.JSONDecodeError, ValueError, TypeError):
            pass

    # 1. Sanitize any embedded (including nested) JSON objects or arrays inside the string
    redacted = _sanitize_embedded_json(text)

    # 2. Redact Authorization headers and Bearer tokens
    def _replace_auth(match: re.Match) -> str:
        header = match.group("header")
        scheme = match.group("scheme")
        if scheme:
            return f"{header}{scheme} [REDACTED]"
        return f"{header}[REDACTED]"

    redacted = _AUTH_HEADER_PATTERN.sub(_replace_auth, redacted)
    redacted = _BEARER_PATTERN.sub("Bearer [REDACTED]", redacted)

    # 3. Redact raw and masked API keys (including bare Platform sk_<token> keys)
    redacted = _API_KEY_PATTERN.sub("[REDACTED]", redacted)

    # 4. Redact raw JWT tokens
    redacted = _JWT_PATTERN.sub("[REDACTED]", redacted)

    # 5. Redact standard and URL-encoded query parameters
    redacted = _QUERY_SECRET_PATTERN.sub(r"\g<1>[REDACTED]", redacted)
    redacted = _URL_ENCODED_QUERY_SECRET.sub(r"\g<1>[REDACTED]", redacted)

    # 6. Redact quoted and unquoted key-value pairs
    def _replace_kv_quoted(match: re.Match) -> str:
        qk = match.group("quote_k") or ""
        key = match.group("key")
        sep = match.group("sep")
        q = match.group("quote")
        return f"{qk}{key}{qk}{sep}{q}[REDACTED]{q}"

    def _replace_kv_unquoted(match: re.Match) -> str:
        qk = match.group("quote_k") or ""
        key = match.group("key")
        sep = match.group("sep")
        return f"{qk}{key}{qk}{sep}[REDACTED]"

    redacted = _KV_QUOTED_PATTERN.sub(_replace_kv_quoted, redacted)
    redacted = _KV_UNQUOTED_PATTERN.sub(_replace_kv_unquoted, redacted)
    return redacted


def sanitize_audit_text(text: str | None) -> str | None:
    if text is None:
        return None
    return _sanitize_text(text)


def _sanitize_data(data: Any) -> Any:
    if isinstance(data, dict):
        sanitized = {}
        for k, v in data.items():
            key_str = str(k)
            if _is_sensitive_key(key_str):
                sanitized[key_str] = "[REDACTED]"
            else:
                sanitized[key_str] = _sanitize_data(v)
        return sanitized
    if isinstance(data, (list, tuple)):
        return [_sanitize_data(item) for item in data]
    if isinstance(data, str):
        return _sanitize_text(data)
    if isinstance(data, bytes):
        return _sanitize_text(data.decode("utf-8", errors="replace"))
    if isinstance(data, float) and not math.isfinite(data):
        return str(data)
    if data is None or isinstance(data, (int, float, bool)):
        return data
    return _sanitize_text(str(data))


def sanitize_audit_details(details: Any) -> str | None:
    """
    Ensure audit details never contain passwords, tokens, API keys,
    or credential secrets (Criterion 3).
    """
    if details is None:
        return None

    if isinstance(details, (dict, list, tuple)):
        sanitized = _sanitize_data(details)
        return json.dumps(sanitized, sort_keys=True, allow_nan=False)

    if isinstance(details, bytes):
        return _sanitize_text(details.decode("utf-8", errors="replace"))

    if isinstance(details, str):
        return _sanitize_text(details)

    return _sanitize_text(str(details))


# ============================================================
# Audit Outcome Validation & Record Creation
# ============================================================
__all__ = [
    "ACCOUNT_LOCKED",
    "ACCOUNT_UNLOCKED",
    "AUDIT_OUTCOME_FAILURE",
    "AUDIT_OUTCOME_SUCCESS",
    "FAILURE_EVENTS",
    "LOGIN_FAILED",
    "LOGIN_SUCCESS",
    "LOGOUT",
    "MFA_FAILED",
    "MFA_VERIFIED",
    "PASSWORD_RESET",
    "RATE_LIMIT_EXCEEDED",
    "REFRESH_TOKEN_REUSE",
    "ROLE_CHANGED",
    "SERVICE_KEY_CREATED",
    "SERVICE_KEY_REVOKED",
    "SSO_LOGIN",
    "SSO_REJECTED",
    "SUCCESS_EVENTS",
    "TOKEN_REFRESH",
    "TOKEN_REVOKED",
    "VALID_AUDIT_OUTCOMES",
    "AuditOutcome",
    "create_audit_log",
    "normalize_audit_outcome",
    "resolve_audit_outcome",
    "sanitize_audit_details",
    "sanitize_audit_text",
]


def resolve_audit_outcome(
    outcome: str | None,
    event_type: str,
) -> AuditOutcome:
    """Resolve and validate the canonical audit outcome for an event."""
    if outcome is not None:
        return normalize_audit_outcome(outcome)
    if event_type in FAILURE_EVENTS:
        return AUDIT_OUTCOME_FAILURE
    return AUDIT_OUTCOME_SUCCESS


def create_audit_log(
    db: Session,
    event_type: str,
    ip_address: str | None = None,
    user_id: int | None = None,
    email: str | None = None,
    details: Any = None,
    actor: str | None = None,
    target: str | None = None,
    outcome: str | None = None,
    user_agent: str | None = None,
) -> AuthAuditLog:
    """
    Create an append-only audit log entry with actor, target, outcome,
    ip, user_agent, and sanitized details.
    """
    # Normalize and validate outcome before constructing/inserting any record
    normalized_outcome = resolve_audit_outcome(outcome, event_type)

    # Normalize and enforce DB column limits after sanitization/redaction
    if actor is not None:
        actor_clean = _sanitize_text(actor.strip())
        actor_val: str | None = (
            actor_clean.lower()[:MAX_ACTOR_LENGTH] if actor_clean else None
        )
    elif email is not None:
        email_clean = _sanitize_text(email.strip())
        actor_val = email_clean.lower()[:MAX_ACTOR_LENGTH] if email_clean else None
    else:
        actor_val = None

    # Normalize target
    if target is not None:
        target_clean = _sanitize_text(target.strip())
        target_val: str | None = (
            target_clean.lower()[:MAX_TARGET_LENGTH] if target_clean else None
        )
    elif email is not None:
        email_clean = _sanitize_text(email.strip())
        target_val = email_clean.lower()[:MAX_TARGET_LENGTH] if email_clean else None
    else:
        target_val = None

    # Maintain legacy email column
    if email:
        email_clean = _sanitize_text(email.strip())
        legacy_email = email_clean.lower()[:MAX_EMAIL_LENGTH] if email_clean else None
    else:
        legacy_email = actor_val[:MAX_EMAIL_LENGTH] if actor_val is not None else None

    # Sanitize ip_address and user_agent without breaking normal IPs or UAs,
    # then trim to DB column limits so oversized headers cannot trigger DB errors.
    sanitized_ip = (
        _sanitize_text(ip_address.strip())[:MAX_IP_ADDRESS_LENGTH]
        if ip_address is not None
        else None
    )
    sanitized_ua = (
        _sanitize_text(user_agent.strip())[:MAX_USER_AGENT_LENGTH]
        if user_agent is not None
        else None
    )

    sanitized_details = sanitize_audit_details(details)

    audit = AuthAuditLog(
        event_type=event_type,
        user_id=user_id,
        email=legacy_email,
        ip_address=sanitized_ip,
        details=sanitized_details,
        actor=actor_val,
        target=target_val,
        outcome=normalized_outcome,
        user_agent=sanitized_ua,
    )

    db.add(audit)
    db.flush()

    return audit
