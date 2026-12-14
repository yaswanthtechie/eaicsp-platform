"""
Query API for anomaly and incident history (R16-K5).

    GET /api/v1/anomalies                  filters, newest first, paginated
    GET /api/v1/incidents                  filters, open first, paginated
    GET /api/v1/incidents/{incident_id}    one incident with its anomalies

Every route needs a service API key (src/query_auth.py); /health and the
existing routes are not changed. The logic is in src/incident_queries.py; this
module only checks the parameters and shapes the answers. Contract:
contracts/openapi/anomaly-detection.yaml.
"""

import logging
import re
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import SQLAlchemyError

from . import config, incident_queries
from .query_auth import verify_service_caller
from .query_schemas import (
    AnomalyPage,
    IncidentDetail,
    IncidentPage,
    IncidentState,
    IncidentType,
    Severity,
)
from .sales_incident_store import IncidentDatabaseNotConfigured

log = logging.getLogger("query_routes")

SKU_PATTERN = r"^SKU-[0-9]{6}$"
WAREHOUSE_PATTERN = r"^WH-[A-Z]{3}-[0-9]{2}$"
INCIDENT_ID_TEXT = r"^INC-[0-9a-f]{12}$"
INCIDENT_ID_PATTERN = re.compile(INCIDENT_ID_TEXT)

router = APIRouter(
    prefix="/api/v1",
    tags=["history"],
    dependencies=[Depends(verify_service_caller)],
    responses={
        401: {"description": "Missing or invalid service API key"},
        403: {"description": "Valid key, but the service may not read the history"},
        503: {"description": "Authentication or the history database is unavailable"},
    },
)

Limit = Annotated[
    int,
    Query(ge=1, le=config.QUERY_API_MAX_LIMIT, description="Page size (1 to 500)."),
]
Offset = Annotated[int, Query(ge=0, description="Items to skip.")]
SkuId = Annotated[str | None, Query(pattern=SKU_PATTERN, description="SKU-000123")]
WarehouseId = Annotated[
    str | None, Query(pattern=WAREHOUSE_PATTERN, description="WH-BLR-01")
]
Category = Annotated[
    str | None,
    Query(
        min_length=1,
        max_length=64,
        description="Category of a systemic incident, e.g. Grocery.",
    ),
]


def read_engine():
    """The engine for reading (a dependency, so tests can replace it)."""

    try:
        return incident_queries.get_read_engine()
    except IncidentDatabaseNotConfigured:
        log.error("The incident database is not configured.")
        raise _unavailable() from None


ReadEngine = Annotated[Any, Depends(read_engine)]


def _unavailable():
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Anomaly history is unavailable",
    )


def _read(function, engine, **kwargs):
    """Run a read; a database problem is a 503, never a stack trace."""

    try:
        return function(engine, **kwargs)
    except SQLAlchemyError:
        log.exception("Reading the anomaly history failed.")
        raise _unavailable() from None


@router.get("/anomalies", response_model=AnomalyPage, operation_id="listAnomalies")
def list_anomalies(
    *,
    type: Annotated[IncidentType | None, Query(description="Incident type.")] = None,
    sku_id: SkuId = None,
    warehouse_id: WarehouseId = None,
    severity: Annotated[
        Severity | None, Query(description="Severity of the day.")
    ] = None,
    date_from: Annotated[
        date | None, Query(description="First day, inclusive.")
    ] = None,
    date_to: Annotated[date | None, Query(description="Last day, inclusive.")] = None,
    category: Category = None,
    systemic_incident_id: Annotated[
        str | None,
        Query(
            pattern=INCIDENT_ID_TEXT,
            description="Only the SKU anomaly days this systemic incident covers.",
        ),
    ] = None,
    limit: Limit = config.QUERY_API_DEFAULT_LIMIT,
    offset: Offset = 0,
    engine: ReadEngine,
):
    """The stored anomaly days, newest first."""

    if date_from and date_to and date_from > date_to:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="date_from must not be after date_to",
        )

    result = _read(
        incident_queries.list_anomalies,
        engine,
        type=type,
        sku_id=sku_id,
        warehouse_id=warehouse_id,
        severity=severity,
        date_from=date_from,
        date_to=date_to,
        category=category,
        systemic_incident_id=systemic_incident_id,
        limit=limit,
        offset=offset,
    )

    return {**result, "limit": limit, "offset": offset}


@router.get("/incidents", response_model=IncidentPage, operation_id="listIncidents")
def list_incidents(
    *,
    state: Annotated[IncidentState | None, Query(description="Incident state.")] = None,
    type: Annotated[IncidentType | None, Query(description="Incident type.")] = None,
    severity: Annotated[
        Severity | None, Query(description="Incident severity.")
    ] = None,
    sku_id: SkuId = None,
    warehouse_id: WarehouseId = None,
    category: Category = None,
    limit: Limit = config.QUERY_API_DEFAULT_LIMIT,
    offset: Offset = 0,
    engine: ReadEngine,
):
    """The incidents: those not resolved yet first, the latest seen first."""

    result = _read(
        incident_queries.list_incidents,
        engine,
        state=state,
        type=type,
        severity=severity,
        sku_id=sku_id,
        warehouse_id=warehouse_id,
        category=category,
        limit=limit,
        offset=offset,
    )

    return {**result, "limit": limit, "offset": offset}


@router.get(
    "/incidents/{incident_id}",
    response_model=IncidentDetail,
    operation_id="getIncident",
    responses={404: {"description": "No incident with this id"}},
)
def get_incident(incident_id: str, engine: ReadEngine):
    """One incident with its anomaly days, newest first."""

    # An id that cannot exist is the same as an unknown one.
    found = (
        _read(incident_queries.get_incident, engine, incident_id=incident_id)
        if INCIDENT_ID_PATTERN.fullmatch(incident_id)
        else None
    )

    if found is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found"
        )

    return found
