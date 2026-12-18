import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal, Optional

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.inventory import Inventory
from app.models.stock_ledger import CycleCountTask, StockAdjustment, StockLedger
from app.services.abc_service import classify_skus
from app.services.cache_service import invalidate_inventory_cache
from app.services.inventory_service import check_and_record_low_stock
from app.services.lot_service import (
    InsufficientLotStockError,
    LotValidationError,
    _product_tracks_expiry,
    add_unallocated_lot_stock,
    consume_lots_fefo,
    has_lots,
)
from app.services.outbox_service import record_event
from app.services.reservation_service import (
    InsufficientAvailableStockError,
    expire_stale_reservations_for_inventory,
)
from app.services.stock_ledger_service import apply_stock_change

AdjustmentReason = Literal["count_variance", "damage", "loss", "found", "other"]


def _emit_stock_adjusted_event(
    *,
    db: Session,
    sku_id: str,
    warehouse_id: str,
    quantity_before: int,
    quantity_after: int,
    reason: str,
    adjusted_by: str,
) -> None:
    record_event(
        db=db,
        event_type="inventory.stock.adjusted",
        aggregate_type="inventory",
        aggregate_id=f"{sku_id}:{warehouse_id}",
        payload={
            "sku_id": sku_id,
            "warehouse_id": warehouse_id,
            "quantity_before": quantity_before,
            "quantity_after": quantity_after,
            "reason": reason,
            "adjusted_by": adjusted_by,
        },
    )


def generate_cycle_count_tasks(
    *,
    db: Session,
    warehouse_id: Optional[str] = None,
    as_of_date: Optional[date] = None,
) -> list[CycleCountTask]:
    """
    Generate due cycle count tasks per (sku_id, warehouse_id) using ABC class
    frequencies configured in settings.CYCLE_COUNT_FREQUENCY_DAYS.
    """
    today = as_of_date or date.today()
    inv_query = db.query(Inventory)
    if warehouse_id is not None:
        inv_query = inv_query.filter(Inventory.warehouse_id == warehouse_id)
    inventories = inv_query.all()
    if not inventories:
        return []

    classifications = classify_skus(db)
    existing_tasks = db.query(CycleCountTask).all()
    pending_by_pair: dict[tuple[str, str], CycleCountTask] = {}
    latest_completed_by_pair: dict[tuple[str, str], CycleCountTask] = {}

    for t in existing_tasks:
        pair = (t.sku_id, t.warehouse_id)
        if t.status == "PENDING":
            pending_by_pair[pair] = t
        elif t.status == "COMPLETED":
            prev = latest_completed_by_pair.get(pair)
            if prev is None or (
                t.counted_at is not None
                and (prev.counted_at is None or t.counted_at > prev.counted_at)
            ):
                latest_completed_by_pair[pair] = t

    created: list[CycleCountTask] = []
    for inv in inventories:
        pair = (inv.sku_id, inv.warehouse_id)
        if pair in pending_by_pair:
            continue

        abc_info = classifications.get(pair)
        abc_class = abc_info["abc_tier"] if abc_info else "C"
        freq_days = int(settings.CYCLE_COUNT_FREQUENCY_DAYS.get(abc_class, 180))

        last_done = latest_completed_by_pair.get(pair)
        if last_done is not None and last_done.counted_at is not None:
            next_due = last_done.counted_at.date() + timedelta(days=freq_days)
            if next_due > today:
                continue
            due_dt = next_due
        else:
            due_dt = today

        task = CycleCountTask(
            count_id=f"CNT-{uuid.uuid4().hex[:12].upper()}",
            sku_id=inv.sku_id,
            warehouse_id=inv.warehouse_id,
            abc_class=abc_class,
            frequency_days=freq_days,
            due_date=due_dt,
            status="PENDING",
        )
        db.add(task)
        created.append(task)

    if created:
        db.commit()
        for t in created:
            db.refresh(t)
    return created


def list_due_cycle_counts(
    *,
    db: Session,
    warehouse_id: Optional[str] = None,
    as_of_date: Optional[date] = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Ensure scheduled tasks are generated and return paginated due PENDING tasks."""
    today = as_of_date or date.today()
    generate_cycle_count_tasks(db=db, warehouse_id=warehouse_id, as_of_date=today)

    query = db.query(CycleCountTask).filter(
        CycleCountTask.status == "PENDING",
        CycleCountTask.due_date <= today,
    )
    if warehouse_id is not None:
        query = query.filter(CycleCountTask.warehouse_id == warehouse_id)

    total = query.count()
    items = (
        query.order_by(
            CycleCountTask.due_date.asc(),
            CycleCountTask.abc_class.asc(),
            CycleCountTask.sku_id.asc(),
        )
        .offset(offset)
        .limit(limit)
        .all()
    )
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def _requires_manager_approval(
    variance: int, system_quantity: int
) -> tuple[bool, float]:
    abs_var = abs(variance)
    variance_pct = (
        round((abs_var / system_quantity) * 100.0, 2)
        if system_quantity > 0
        else (100.0 if abs_var > 0 else 0.0)
    )
    needs_approval = (
        abs_var > settings.STOCK_ADJUSTMENT_APPROVAL_UNITS_THRESHOLD
        or variance_pct > settings.STOCK_ADJUSTMENT_APPROVAL_PERCENT_THRESHOLD
    )
    return needs_approval, variance_pct


def submit_cycle_count(
    *,
    db: Session,
    count_id: str,
    counted_quantity: int,
    counted_by: str,
    reason: AdjustmentReason = "count_variance",
) -> dict[str, Any]:
    """
    Submit a physical cycle count.
    - Compares against system stock.
    - Small variances apply immediately via apply_stock_change + outbox event.
    - Large variances (> units or % threshold) create a PENDING_APPROVAL adjustment.
    - Respects active reservations when lowering stock.
    """
    if counted_quantity < 0:
        raise ValueError("Counted quantity cannot be negative")

    task = (
        db.query(CycleCountTask)
        .filter(CycleCountTask.count_id == count_id)
        .with_for_update()
        .first()
    )
    if task is None:
        raise LookupError(f"Cycle count task {count_id} not found")
    if task.status != "PENDING":
        raise ValueError(f"Cycle count task {count_id} is already {task.status}")

    inventory = (
        db.query(Inventory)
        .filter(
            Inventory.sku_id == task.sku_id,
            Inventory.warehouse_id == task.warehouse_id,
        )
        .with_for_update()
        .first()
    )
    if inventory is None:
        raise LookupError(
            f"Inventory not found for {task.sku_id} at {task.warehouse_id}"
        )

    expire_stale_reservations_for_inventory(db=db, inventory=inventory)

    now = datetime.now(UTC)
    system_qty = int(inventory.quantity_on_hand)
    variance = counted_quantity - system_qty

    if variance < 0 and counted_quantity < int(inventory.reserved_quantity):
        raise InsufficientAvailableStockError(
            f"Counted quantity ({counted_quantity}) cannot be below active "
            f"reserved_quantity ({inventory.reserved_quantity})"
        )

    if variance > 0 and _product_tracks_expiry(db, inventory.sku_id):
        raise LotValidationError(
            f"Positive cycle-count adjustment for expiry-tracked SKU {inventory.sku_id} "
            "requires lot expiry_date via goods receipt"
        )

    task.status = "COMPLETED"
    task.counted_quantity = counted_quantity
    task.system_quantity_at_count = system_qty
    task.counted_by = counted_by
    task.counted_at = now

    if variance == 0:
        db.commit()
        db.refresh(task)
        return {"task": task, "adjustment": None}

    needs_approval, variance_pct = _requires_manager_approval(variance, system_qty)
    adjustment = StockAdjustment(
        adjustment_id=f"ADJ-{uuid.uuid4().hex[:12].upper()}",
        count_id=task.count_id,
        sku_id=task.sku_id,
        warehouse_id=task.warehouse_id,
        system_quantity=system_qty,
        counted_quantity=counted_quantity,
        variance=variance,
        variance_percent=variance_pct,
        reason=reason,
        status="PENDING_APPROVAL" if needs_approval else "APPLIED",
        requires_approval=needs_approval,
        requested_by=counted_by,
        created_at=now,
    )
    db.add(adjustment)

    stock_changed = False
    if not needs_approval:
        if variance < 0:
            try:
                consumed = consume_lots_fefo(
                    db=db,
                    inventory=inventory,
                    quantity=abs(variance),
                    reason=reason,
                    reference=task.count_id,
                    changed_by=counted_by,
                    timestamp=now,
                )
            except InsufficientLotStockError as exc:
                raise InsufficientAvailableStockError(str(exc)) from exc
            if consumed is not None:
                ledger_id = (
                    db.query(StockLedger.id)
                    .filter(
                        StockLedger.sku_id == inventory.sku_id,
                        StockLedger.warehouse_id == inventory.warehouse_id,
                    )
                    .order_by(StockLedger.id.desc())
                    .scalar()
                )
            else:
                ledger_entry = apply_stock_change(
                    db=db,
                    inventory=inventory,
                    delta=variance,
                    reason=reason,
                    reference=task.count_id,
                    changed_by=counted_by,
                    timestamp=now,
                )
                ledger_id = ledger_entry.id
        elif has_lots(db, inventory.sku_id, inventory.warehouse_id):
            add_unallocated_lot_stock(
                db=db,
                inventory=inventory,
                quantity=variance,
                reason=reason,
                reference=task.count_id,
                changed_by=counted_by,
                timestamp=now,
                lot_number=f"ADJ-{task.count_id}",
            )
            ledger_id = (
                db.query(StockLedger.id)
                .filter(
                    StockLedger.sku_id == inventory.sku_id,
                    StockLedger.warehouse_id == inventory.warehouse_id,
                )
                .order_by(StockLedger.id.desc())
                .scalar()
            )
        else:
            ledger_entry = apply_stock_change(
                db=db,
                inventory=inventory,
                delta=variance,
                reason=reason,
                reference=task.count_id,
                changed_by=counted_by,
                timestamp=now,
            )
            ledger_id = ledger_entry.id
        inventory.version += 1
        adjustment.ledger_entry_id = ledger_id
        _emit_stock_adjusted_event(
            db=db,
            sku_id=inventory.sku_id,
            warehouse_id=inventory.warehouse_id,
            quantity_before=system_qty,
            quantity_after=counted_quantity,
            reason=reason,
            adjusted_by=counted_by,
        )
        if variance < 0:
            check_and_record_low_stock(
                db=db,
                item=inventory,
                previous_quantity=system_qty,
            )
        stock_changed = True

    db.commit()
    db.refresh(task)
    db.refresh(adjustment)
    if stock_changed:
        db.refresh(inventory)
        invalidate_inventory_cache(
            inventory.sku_id,
            inventory.warehouse_id,
            version=inventory.version,
        )
    return {"task": task, "adjustment": adjustment}


def approve_stock_adjustment(
    *,
    db: Session,
    adjustment_id: str,
    approved_by: str,
) -> StockAdjustment:
    """Approve a pending stock adjustment, applying the change and emitting outbox event."""
    adjustment = (
        db.query(StockAdjustment)
        .filter(StockAdjustment.adjustment_id == adjustment_id)
        .with_for_update()
        .first()
    )
    if adjustment is None:
        raise LookupError(f"Stock adjustment {adjustment_id} not found")
    if adjustment.status != "PENDING_APPROVAL":
        raise ValueError(
            f"Stock adjustment {adjustment_id} is {adjustment.status} and cannot be approved"
        )

    inventory = (
        db.query(Inventory)
        .filter(
            Inventory.sku_id == adjustment.sku_id,
            Inventory.warehouse_id == adjustment.warehouse_id,
        )
        .with_for_update()
        .first()
    )
    if inventory is None:
        raise LookupError(
            f"Inventory not found for {adjustment.sku_id} at {adjustment.warehouse_id}"
        )

    expire_stale_reservations_for_inventory(db=db, inventory=inventory)

    now = datetime.now(UTC)
    qty_before = int(inventory.quantity_on_hand)
    new_qty = qty_before + int(adjustment.variance)
    if new_qty < 0:
        raise ValueError("Stock cannot go below zero")
    if adjustment.variance < 0 and new_qty < int(inventory.reserved_quantity):
        raise InsufficientAvailableStockError(
            f"Adjusted quantity ({new_qty}) cannot be below active "
            f"reserved_quantity ({inventory.reserved_quantity})"
        )
    if int(adjustment.variance) > 0 and _product_tracks_expiry(db, inventory.sku_id):
        raise LotValidationError(
            f"Positive stock adjustment for expiry-tracked SKU {inventory.sku_id} "
            "requires lot expiry_date via goods receipt"
        )

    if int(adjustment.variance) < 0:
        try:
            consumed = consume_lots_fefo(
                db=db,
                inventory=inventory,
                quantity=abs(int(adjustment.variance)),
                reason=adjustment.reason,
                reference=adjustment.adjustment_id,
                changed_by=approved_by,
                timestamp=now,
            )
        except InsufficientLotStockError as exc:
            raise InsufficientAvailableStockError(str(exc)) from exc
        if consumed is not None:
            ledger_id = (
                db.query(StockLedger.id)
                .filter(
                    StockLedger.sku_id == inventory.sku_id,
                    StockLedger.warehouse_id == inventory.warehouse_id,
                )
                .order_by(StockLedger.id.desc())
                .scalar()
            )
        else:
            ledger_entry = apply_stock_change(
                db=db,
                inventory=inventory,
                delta=int(adjustment.variance),
                reason=adjustment.reason,
                reference=adjustment.adjustment_id,
                changed_by=approved_by,
                timestamp=now,
            )
            ledger_id = ledger_entry.id
    elif has_lots(db, inventory.sku_id, inventory.warehouse_id):
        add_unallocated_lot_stock(
            db=db,
            inventory=inventory,
            quantity=int(adjustment.variance),
            reason=adjustment.reason,
            reference=adjustment.adjustment_id,
            changed_by=approved_by,
            timestamp=now,
            lot_number=f"ADJ-{adjustment.adjustment_id}",
        )
        ledger_id = (
            db.query(StockLedger.id)
            .filter(
                StockLedger.sku_id == inventory.sku_id,
                StockLedger.warehouse_id == inventory.warehouse_id,
            )
            .order_by(StockLedger.id.desc())
            .scalar()
        )
    else:
        ledger_entry = apply_stock_change(
            db=db,
            inventory=inventory,
            delta=int(adjustment.variance),
            reason=adjustment.reason,
            reference=adjustment.adjustment_id,
            changed_by=approved_by,
            timestamp=now,
        )
        ledger_id = ledger_entry.id
    inventory.version += 1

    adjustment.status = "APPROVED"
    adjustment.approved_by = approved_by
    adjustment.reviewed_at = now
    adjustment.ledger_entry_id = ledger_id

    _emit_stock_adjusted_event(
        db=db,
        sku_id=inventory.sku_id,
        warehouse_id=inventory.warehouse_id,
        quantity_before=qty_before,
        quantity_after=new_qty,
        reason=adjustment.reason,
        adjusted_by=approved_by,
    )
    if adjustment.variance < 0:
        check_and_record_low_stock(
            db=db,
            item=inventory,
            previous_quantity=qty_before,
        )

    db.commit()
    db.refresh(adjustment)
    db.refresh(inventory)
    invalidate_inventory_cache(
        inventory.sku_id,
        inventory.warehouse_id,
        version=inventory.version,
    )
    return adjustment


def reject_stock_adjustment(
    *,
    db: Session,
    adjustment_id: str,
    rejected_by: str,
    rejection_reason: Optional[str] = None,
) -> StockAdjustment:
    """Reject a pending stock adjustment, leaving inventory unchanged."""
    adjustment = (
        db.query(StockAdjustment)
        .filter(StockAdjustment.adjustment_id == adjustment_id)
        .with_for_update()
        .first()
    )
    if adjustment is None:
        raise LookupError(f"Stock adjustment {adjustment_id} not found")
    if adjustment.status != "PENDING_APPROVAL":
        raise ValueError(
            f"Stock adjustment {adjustment_id} is {adjustment.status} and cannot be rejected"
        )

    adjustment.status = "REJECTED"
    adjustment.approved_by = rejected_by
    adjustment.reviewed_at = datetime.now(UTC)
    adjustment.rejection_reason = rejection_reason

    db.commit()
    db.refresh(adjustment)
    return adjustment


def list_stock_adjustments(
    *,
    db: Session,
    warehouse_id: Optional[str] = None,
    sku_id: Optional[str] = None,
    status: Optional[str] = None,
    reason: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List stock adjustments with optional filters, newest first."""
    query = db.query(StockAdjustment)
    if warehouse_id is not None:
        query = query.filter(StockAdjustment.warehouse_id == warehouse_id)
    if sku_id is not None:
        query = query.filter(StockAdjustment.sku_id == sku_id)
    if status is not None:
        query = query.filter(StockAdjustment.status == status)
    if reason is not None:
        query = query.filter(StockAdjustment.reason == reason)

    total = query.count()
    items = (
        query.order_by(StockAdjustment.created_at.desc(), StockAdjustment.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
    }
