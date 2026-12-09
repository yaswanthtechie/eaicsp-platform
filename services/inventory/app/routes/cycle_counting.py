from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.auth import require_permission, require_roles
from app.database import get_db
from app.schemas.cycle_counting import (
    CycleCountSubmitRequest,
    CycleCountSubmitResponse,
    CycleCountTaskListResponse,
    StockAdjustmentListResponse,
    StockAdjustmentRejectRequest,
    StockAdjustmentResponse,
    StockLedgerListResponse,
)
from app.services.cycle_count_service import (
    approve_stock_adjustment,
    list_due_cycle_counts,
    list_stock_adjustments,
    reject_stock_adjustment,
    submit_cycle_count,
)
from app.services.reservation_service import InsufficientAvailableStockError
from app.services.stock_ledger_service import get_stock_ledger

router = APIRouter(tags=["Cycle Counting & Stock Ledger"])


@router.get(
    "/ledger/{sku_id}/{warehouse_id}",
    response_model=StockLedgerListResponse,
    dependencies=[Depends(require_permission("inventory:read"))],
    summary="Read stock ledger for a SKU and warehouse (R16-B7)",
)
def read_stock_ledger_route(
    sku_id: str,
    warehouse_id: str,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    return get_stock_ledger(
        db=db,
        sku_id=sku_id,
        warehouse_id=warehouse_id,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/cycle-counts/due",
    response_model=CycleCountTaskListResponse,
    dependencies=[Depends(require_permission("inventory:read"))],
    summary="List due cycle count tasks for a warehouse (R16-B7)",
)
def list_due_cycle_counts_route(
    warehouse_id: Optional[str] = Query(default=None),
    as_of_date: Optional[date] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    return list_due_cycle_counts(
        db=db,
        warehouse_id=warehouse_id,
        as_of_date=as_of_date,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/cycle-counts/{count_id}/submit",
    response_model=CycleCountSubmitResponse,
    summary="Submit a cycle count and create/apply stock adjustment (R16-B7)",
)
def submit_cycle_count_route(
    count_id: str,
    data: CycleCountSubmitRequest,
    db: Session = Depends(get_db),
    auth=Depends(require_permission("inventory:write")),
):
    caller = data.counted_by or (
        str(auth.get("user_id"))
        if isinstance(auth, dict) and auth.get("user_id") is not None
        else "system"
    )
    try:
        return submit_cycle_count(
            db=db,
            count_id=count_id,
            counted_quantity=data.counted_quantity,
            counted_by=caller,
            reason=data.reason,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except InsufficientAvailableStockError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.get(
    "/adjustments",
    response_model=StockAdjustmentListResponse,
    dependencies=[Depends(require_permission("inventory:read"))],
    summary="List stock adjustments with optional filters (R16-B7)",
)
def list_stock_adjustments_route(
    warehouse_id: Optional[str] = Query(default=None),
    sku_id: Optional[str] = Query(default=None),
    adjustment_status: Optional[str] = Query(default=None, alias="status"),
    reason: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    return list_stock_adjustments(
        db=db,
        warehouse_id=warehouse_id,
        sku_id=sku_id,
        status=adjustment_status,
        reason=reason,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/adjustments/{adjustment_id}/approve",
    response_model=StockAdjustmentResponse,
    summary="Approve a pending stock adjustment (warehouse_manager only) (R16-B7)",
)
def approve_stock_adjustment_route(
    adjustment_id: str,
    db: Session = Depends(get_db),
    auth: dict = Depends(require_roles("warehouse_manager")),
):
    approver = (
        str(auth.get("user_id"))
        if isinstance(auth, dict) and auth.get("user_id") is not None
        else "warehouse_manager"
    )
    try:
        return approve_stock_adjustment(
            db=db,
            adjustment_id=adjustment_id,
            approved_by=approver,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except InsufficientAvailableStockError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.post(
    "/adjustments/{adjustment_id}/reject",
    response_model=StockAdjustmentResponse,
    summary="Reject a pending stock adjustment (warehouse_manager only) (R16-B7)",
)
def reject_stock_adjustment_route(
    adjustment_id: str,
    data: Optional[StockAdjustmentRejectRequest] = None,
    db: Session = Depends(get_db),
    auth: dict = Depends(require_roles("warehouse_manager")),
):
    reviewer = (
        str(auth.get("user_id"))
        if isinstance(auth, dict) and auth.get("user_id") is not None
        else "warehouse_manager"
    )
    try:
        return reject_stock_adjustment(
            db=db,
            adjustment_id=adjustment_id,
            rejected_by=reviewer,
            rejection_reason=data.rejection_reason if data else None,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
