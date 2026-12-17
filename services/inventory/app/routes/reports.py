from typing import Literal

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
)
from sqlalchemy.orm import Session

from app.core.auth import require_permission, require_roles
from app.database import get_db
from app.schemas.inventory_report import (
    InventoryValueReportResponse,
)
from app.schemas.lot import NearExpiryReportResponse
from app.services.inventory_report_service import (
    generate_inventory_value_report,
)
from app.services.lot_service import get_near_expiry_report

router = APIRouter(
    prefix="/reports",
    tags=["Reports"],
)


@router.get(
    "/inventory-value",
    response_model=InventoryValueReportResponse,
)
async def inventory_value_report(
    valuation_method: Literal[
        "fifo",
        "weighted_average",
    ] = "fifo",
    db: Session = Depends(get_db),
    auth=Depends(
        require_roles(
            "analyst",
            "warehouse_manager",
            "vp_operations",
            "ceo",
        )
    ),
):
    try:
        return generate_inventory_value_report(
            db=db,
            valuation_method=valuation_method,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


@router.get(
    "/near-expiry",
    response_model=NearExpiryReportResponse,
    dependencies=[Depends(require_permission("inventory:read"))],
    summary="Get near-expiry stock lots report (R16-B10)",
    description=(
        "Read-only paginated report of stock lots expiring within `days` (defaults to "
        "NEAR_EXPIRY_DAYS from config). `inventory.stock.expiring` events are emitted "
        "separately by the scheduled near-expiry worker using NEAR_EXPIRY_DAYS."
    ),
    responses={
        200: {"description": "Paginated near-expiry lots report"},
        400: {"description": "Invalid days filter"},
        401: {"description": "Missing or invalid token"},
        403: {"description": "Insufficient permissions"},
    },
)
def near_expiry_report(
    days: int | None = Query(
        default=None,
        ge=1,
        le=3650,
        description="Near-expiry lookahead window in days (defaults to config NEAR_EXPIRY_DAYS)",
    ),
    sku_id: str | None = Query(
        default=None,
        pattern=r"^SKU-\d{6}$",
        description="Optional canonical SKU ID filter",
    ),
    warehouse_id: str | None = Query(
        default=None,
        pattern=r"^WH-[A-Z]{3}-\d{2}$",
        description="Optional canonical warehouse ID filter",
    ),
    include_expired: bool = Query(
        default=False,
        description="Also include lots already past expiry_date",
    ),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    try:
        return get_near_expiry_report(
            db=db,
            days=days,
            sku_id=sku_id,
            warehouse_id=warehouse_id,
            include_expired=include_expired,
            limit=limit,
            offset=offset,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc
