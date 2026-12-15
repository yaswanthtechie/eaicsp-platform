"""
Service API key check for the query API (R16-K5).

Same pattern as the other receiving services (see
docs/architecture/service-api-keys.md): the caller sends its Platform-issued
key in the X-API-Key header, and this service asks Platform
(POST /api/v1/auth/service-verify) who the key belongs to.

* no key, or a key that cannot be a Platform key: 401, without calling Platform
* a key Platform rejects (wrong, revoked, expired): 401
* a valid key of a service that may not read the history: 403
* Platform down, slow or answering badly: 503 (fail closed, never open)

The key is never logged and never put in an error message.
"""

import logging
import os

import httpx
from fastapi import Header, HTTPException, status

from . import config

log = logging.getLogger("query_auth")


def allowed_services(environ=None):
    """The service identities that may read the history."""

    value = (os.environ if environ is None else environ).get(
        config.QUERY_API_ALLOWED_SERVICES_ENV, config.QUERY_API_ALLOWED_SERVICES_DEFAULT
    )

    return frozenset(name.strip() for name in value.split(",") if name.strip())


def feedback_services(environ=None):
    """The service identities that may set feedback labels."""

    value = (os.environ if environ is None else environ).get(
        config.FEEDBACK_ALLOWED_SERVICES_ENV, config.FEEDBACK_ALLOWED_SERVICES_DEFAULT
    )

    return frozenset(name.strip() for name in value.split(",") if name.strip())


def platform_verify_url(environ=None):
    base = (os.environ if environ is None else environ).get(
        config.QUERY_API_PLATFORM_URL_ENV, config.QUERY_API_PLATFORM_URL_DEFAULT
    )

    return f"{base.rstrip('/')}/api/v1/auth/service-verify"


def make_client():
    """The HTTP client used to reach Platform (replaced in tests)."""

    return httpx.AsyncClient(timeout=config.QUERY_API_PLATFORM_TIMEOUT_SECONDS)


def _unauthorized(detail):
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)


def _unavailable():
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Authentication service unavailable",
    )


async def verify_service_caller(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> dict:
    """
    FastAPI dependency for the query routes: authenticate the calling service
    and check that it may read the history. Returns Platform's answer
    ({"authenticated": true, "service": ..., "auth_type": "api_key"}).
    """

    key = (x_api_key or "").strip()

    if not key:
        raise _unauthorized("Missing service API key")

    # Platform keys are ASCII; anything else cannot be a key.
    if not key.isascii():
        raise _unauthorized("Invalid service API key")

    try:
        async with make_client() as client:
            response = await client.post(
                platform_verify_url(), headers={"X-API-Key": key}
            )
    except httpx.HTTPError:
        log.warning("Platform service-verify could not be reached.")
        raise _unavailable() from None

    if response.status_code == 401:
        raise _unauthorized("Invalid service API key")

    if response.status_code != 200:
        log.warning("Platform service-verify answered %s.", response.status_code)
        raise _unavailable()

    try:
        caller = response.json()
    except ValueError:
        raise _unavailable() from None

    if not isinstance(caller, dict) or caller.get("authenticated") is not True:
        raise _unauthorized("Invalid service API key")

    service = caller.get("service")

    if service not in allowed_services():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Service is not authorized to read anomaly history",
        )

    return caller
