from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import require_permission
from app.database import get_db
from app.schemas.lot import StockLotListResponse
from app.services.lot_service import list_lots

router = APIRouter(
    prefix="/lots",
    tags=["Lots"],
)


@router.get(
    "",
    response_model=StockLotListResponse,
    dependencies=[Depends(require_permission("inventory:read"))],
    summary="List stock lots in FEFO order (R16-B10)",
    description=(
        "Returns paginated stock lots filtered optionally by sku_id and warehouse_id, "
        "ordered earliest expiry first then oldest receipt."
    ),
    responses={
        200: {"description": "Paginated list of stock lots"},
        401: {"description": "Missing or invalid token"},
        403: {"description": "Insufficient permissions"},
    },
)
def list_lots_route(
    sku_id: str | None = Query(
        default=None,
        pattern=r"^SKU-\d{6}$",
        description="Optional canonical SKU ID filter (e.g. SKU-000123)",
    ),
    warehouse_id: str | None = Query(
        default=None,
        pattern=r"^WH-[A-Z]{3}-\d{2}$",
        description="Optional canonical warehouse ID filter (e.g. WH-BLR-01)",
    ),
    include_empty: bool = Query(
        default=False,
        description="Include depleted lots with quantity_on_hand == 0",
    ),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    return list_lots(
        db=db,
        sku_id=sku_id,
        warehouse_id=warehouse_id,
        include_empty=include_empty,
        limit=limit,
        offset=offset,
    )
