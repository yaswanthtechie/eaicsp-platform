from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.auth import require_any_permission, require_permission
from app.database import get_db
from app.schemas.returns import (
    ReturnCreateRequest,
    ReturnDispositionRequest,
    ReturnListResponse,
    ReturnResponse,
)
from app.services.idempotency_service import (
    caller_scope,
    execute_idempotent,
    normalize_idempotency_key,
)
from app.services.lot_service import LotValidationError
from app.services.return_service import (
    ReturnAlreadyDisposedError,
    ReturnInsufficientStockError,
    ReturnNotFoundError,
    ReturnValidationError,
    dispose_return,
    list_returns,
    receive_return,
)

router = APIRouter(
    prefix="/returns",
    tags=["Returns & Quarantine"],
)


@router.get(
    "",
    response_model=ReturnListResponse,
    dependencies=[
        Depends(require_any_permission("inventory:read", "inventory:inspect"))
    ],
    summary="List stock returns with optional filters and pagination (R16-B12)",
    responses={
        200: {"description": "Paginated list of stock returns"},
        401: {"description": "Missing or invalid token"},
        403: {"description": "Insufficient permissions"},
    },
)
def list_returns_route(
    status_filter: Optional[Literal["QUARANTINED", "DISPOSED"]] = Query(
        default=None,
        alias="status",
        description="Filter by return status (QUARANTINED or DISPOSED)",
    ),
    warehouse_id: Optional[str] = Query(
        default=None,
        pattern=r"^WH-[A-Z]{3}-\d{2}$",
        description="Optional canonical warehouse ID filter (e.g. WH-BLR-01)",
    ),
    supplier_id: Optional[str] = Query(
        default=None,
        pattern=r"^SUP-\d{5}$",
        description="Optional canonical supplier ID filter (e.g. SUP-00045)",
    ),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    try:
        return list_returns(
            db=db,
            status=status_filter,
            warehouse_id=warehouse_id,
            supplier_id=supplier_id,
            limit=limit,
            offset=offset,
        )
    except (ReturnValidationError, LotValidationError) as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc


@router.post(
    "",
    response_model=ReturnResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Receive returned stock into quarantine (R16-B12)",
    description=(
        "Places returned units into quarantine without increasing sellable on-hand stock. "
        "Requires a mandatory Idempotency-Key header."
    ),
    responses={
        201: {"description": "Return recorded in quarantine"},
        401: {"description": "Missing or invalid token"},
        403: {"description": "Insufficient permissions"},
        404: {"description": "Inventory or Purchase Order not found"},
        409: {"description": "Idempotency-Key conflict with different request body"},
    },
)
def create_return_route(
    data: ReturnCreateRequest,
    idempotency_key: str = Header(
        ...,
        alias="Idempotency-Key",
        description="Mandatory idempotency key for safe request retries.",
    ),
    db: Session = Depends(get_db),
    auth: dict = Depends(require_permission("inventory:write")),
):
    normalized_key = normalize_idempotency_key(idempotency_key)
    if normalized_key is None:
        raise HTTPException(
            status_code=422,
            detail="Idempotency-Key header cannot be blank",
        )

    received_by = str(auth.get("user_id") or auth.get("email") or "system")
    try:
        return execute_idempotent(
            db=db,
            idempotency_key=normalized_key,
            scope=caller_scope("POST:/api/v1/inventory/returns", auth),
            request_payload=data,
            success_status_code=status.HTTP_201_CREATED,
            action=lambda: receive_return(
                db=db,
                data=data,
                received_by=received_by,
            ),
            serialize=lambda ret: ReturnResponse.model_validate(ret),
        )
    except HTTPException:
        raise
    except ReturnNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ReturnInsufficientStockError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except (ReturnValidationError, LotValidationError) as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc


@router.post(
    "/{return_id}/disposition",
    response_model=ReturnResponse,
    status_code=status.HTTP_200_OK,
    summary="Inspect and dispose a quarantined return (R16-B12)",
    description=(
        "Allocates quarantined units across restock, scrap, and return_to_supplier "
        "(must sum to returned quantity). One-time operation; subsequent attempts return 409."
    ),
    responses={
        200: {"description": "Return disposition completed"},
        401: {"description": "Missing or invalid token"},
        403: {"description": "Insufficient permissions (requires inventory:inspect)"},
        404: {"description": "Return, Inventory, or Purchase Order not found"},
        409: {"description": "Return has already been disposed"},
    },
)
def dispose_return_route(
    return_id: str,
    data: ReturnDispositionRequest,
    db: Session = Depends(get_db),
    auth: dict = Depends(require_permission("inventory:inspect")),
):
    inspected_by = str(auth.get("user_id") or auth.get("email") or "system")
    try:
        return dispose_return(
            db=db,
            return_id=return_id,
            data=data,
            inspected_by=inspected_by,
        )
    except ReturnNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ReturnAlreadyDisposedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except (ReturnValidationError, LotValidationError) as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc
