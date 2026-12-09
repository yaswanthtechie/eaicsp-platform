import os

from dotenv import load_dotenv

load_dotenv()

SECRET_KEY = os.environ["SECRET_KEY"]

DATABASE_URL = os.environ["DATABASE_URL"]

ALGORITHM = "HS256"

ACCESS_TOKEN_EXPIRE_MINUTES = 15

REFRESH_TOKEN_EXPIRE_DAYS = 7


def _get_int_env(
    key: str,
    default: int,
    *,
    min_value: int = 1,
    max_value: int | None = 1_000_000,
) -> int:
    val = os.getenv(key)
    if val is None or not val.strip():
        return default
    raw = val.strip()
    try:
        parsed = int(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid integer configuration for {key}: {val!r}") from exc
    if parsed < min_value:
        raise ValueError(f"Configuration {key} must be >= {min_value}, got {parsed}")
    if max_value is not None and parsed > max_value:
        raise ValueError(f"Configuration {key} must be <= {max_value}, got {parsed}")
    return parsed


# ---- Login Lockout & Rate Limiting (RH2) ----------------
LOGIN_LOCKOUT_THRESHOLD = _get_int_env("LOGIN_LOCKOUT_THRESHOLD", 5)
LOGIN_LOCKOUT_WINDOW_MINUTES = _get_int_env("LOGIN_LOCKOUT_WINDOW_MINUTES", 15)
LOGIN_LOCKOUT_DURATION_MINUTES = _get_int_env("LOGIN_LOCKOUT_DURATION_MINUTES", 15)
LOGIN_RATE_LIMIT_PER_MINUTE = _get_int_env("LOGIN_RATE_LIMIT_PER_MINUTE", 20)


def parse_grace_period_seconds(raw_val: str | None = None) -> int:
    """Parse and validate REFRESH_TOKEN_GRACE_PERIOD_SECONDS.

    Enforces non-negative integer values. Falls back to default 10 seconds
    if missing, empty, invalid, or negative.
    """
    if raw_val is None:
        raw_val = os.getenv("REFRESH_TOKEN_GRACE_PERIOD_SECONDS", "10")
    try:
        val = int(str(raw_val).strip())
        if val < 0:
            return 10
        return val
    except (ValueError, TypeError, AttributeError):
        return 10


REFRESH_TOKEN_GRACE_PERIOD_SECONDS = parse_grace_period_seconds()

# Set to true only when the service runs behind a reverse proxy / load balancer
# that sets X-Forwarded-For itself.
TRUST_PROXY = os.getenv("TRUST_PROXY", "false").lower() == "true"

# Services allowed their own /verify rate-limit bucket (X-Caller-Service).
# Any other value shares the "unknown" bucket for that IP, so a client
# cannot reset its limit by sending a new header value on each request.
KNOWN_CALLER_SERVICES = {
    name.strip().lower()
    for name in os.getenv(
        "KNOWN_CALLER_SERVICES",
        "inventory-service,supplier-portal,compliance-service,"
        "procurement-service,frontend,frontend-portal,api-gateway",
    ).split(",")
    if name.strip()
}

# ---- MFA / SSO -----------------------------------------
MFA_ENABLED = os.environ.get("MFA_ENABLED", "false").strip().lower() == "true"

# Dev/demo only. When set, every OTP equals this value. Leave empty
# anywhere real, and a random OTP is generated instead.
MFA_MOCK_OTP = os.environ.get("MFA_MOCK_OTP") or None

MOCK_SSO_ENABLED = os.environ.get("MOCK_SSO_ENABLED", "false").strip().lower() == "true"

# Required only when mock SSO is on. Fails loudly at startup if missing,
# blank or too short: an empty key would let anyone sign assertions.
MOCK_SSO_SECRET = os.environ.get("MOCK_SSO_SECRET", "") if MOCK_SSO_ENABLED else None
if MOCK_SSO_ENABLED and len(MOCK_SSO_SECRET or "") < 32:
    raise RuntimeError(
        "MOCK_SSO_SECRET must be set to at least 32 characters when MOCK_SSO_ENABLED=true"
    )

_KNOWN_PLACEHOLDER_SECRETS = {"replace-with-a-random-secret-at-least-32-characters"}
if MOCK_SSO_ENABLED and MOCK_SSO_SECRET in _KNOWN_PLACEHOLDER_SECRETS:
    raise RuntimeError(
        "MOCK_SSO_SECRET is still the example value; generate a random secret"
    )
