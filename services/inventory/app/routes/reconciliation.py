from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.auth import require_permission
from app.database import get_db
from app.schemas.reconciliation import (
    ReconciliationRunRequest,
    ReconciliationRunResponse,
)
from app.services.reconciliation_service import (
    ReconciliationInProgressError,
    get_latest_reconciliation_run,
    run_reconciliation,
)

router = APIRouter(
    prefix="/reconciliation",
    tags=["Reconciliation"],
)


@router.get(
    "/latest",
    response_model=ReconciliationRunResponse,
    dependencies=[Depends(require_permission("inventory:read"))],
    summary="Get latest stock-ledger reconciliation run (R16-B11)",
    description=(
        "Returns the most recent stock-ledger reconciliation run summary, mismatches, "
        "stuck outbox rows, missing ledger records, and orphan ledger entries."
    ),
    responses={
        200: {"description": "Latest reconciliation run summary and mismatches"},
        401: {"description": "Missing or invalid token"},
        403: {"description": "Insufficient permissions"},
        404: {"description": "No reconciliation runs recorded yet"},
    },
)
def latest_reconciliation_route(db: Session = Depends(get_db)):
    latest = get_latest_reconciliation_run(db=db)
    if latest is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No reconciliation runs found",
        )
    return latest


@router.post(
    "/run",
    response_model=ReconciliationRunResponse,
    status_code=status.HTTP_200_OK,
    summary="Trigger stock-ledger reconciliation (dry-run by default) (R16-B11)",
    description=(
        "Runs set-based stock reconciliation across Inventory, StockLedger, StockReservation, "
        "GoodsReceipt, StockAdjustment, and Outbox. Dry run by default; pass apply=true to repair."
    ),
    responses={
        200: {"description": "Completed reconciliation run summary"},
        400: {"description": "Invalid reconciliation parameter"},
        401: {"description": "Missing or invalid token"},
        403: {"description": "Insufficient permissions"},
        409: {"description": "Another reconciliation apply run is already in progress"},
    },
)
def run_reconciliation_route(
    apply: bool = Query(
        default=False,
        description="Set true to apply correcting ledger entries and update Inventory; false for dry run.",
    ),
    stuck_outbox_seconds: Optional[int] = Query(
        default=None,
        gt=0,
        description="Optional override for stuck outbox threshold in seconds.",
    ),
    body: Optional[ReconciliationRunRequest] = Body(default=None),
    db: Session = Depends(get_db),
    auth: dict = Depends(require_permission("inventory:write")),
):
    effective_apply = apply or (body.apply if body is not None else False)
    effective_threshold = (
        stuck_outbox_seconds
        if stuck_outbox_seconds is not None
        else (body.stuck_outbox_seconds if body is not None else None)
    )
    triggered_by = str(auth.get("email") or auth.get("user_id") or "api")

    try:
        summary = run_reconciliation(
            db=db,
            apply=effective_apply,
            triggered_by=triggered_by,
            stuck_outbox_seconds=effective_threshold,
        )
        return {
            "run_id": summary.run_id,
            "mode": summary.mode,
            "status": summary.status,
            "started_at": summary.started_at,
            "finished_at": summary.finished_at,
            "duration_ms": summary.duration_ms,
            "skus_checked": summary.skus_checked,
            "mismatch_count": summary.mismatch_count,
            "stuck_outbox_count": summary.stuck_outbox_count,
            "missing_ledger_count": summary.missing_ledger_count,
            "orphan_ledger_count": summary.orphan_ledger_count,
            "repaired_count": summary.repaired_count,
            "triggered_by": summary.triggered_by,
            "within_time_limit": summary.within_time_limit,
            "mismatches": summary.mismatches,
            "stuck_outbox": summary.stuck_outbox,
            "missing_ledger_entries": summary.missing_ledger_entries,
            "orphan_ledger_entries": summary.orphan_ledger_entries,
        }
    except ReconciliationInProgressError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
