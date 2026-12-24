from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.models.inventory import Inventory
from app.models.stock_ledger import StockLedger
from app.models.stock_lot import StockLot


def apply_stock_change(
    *,
    db: Session,
    inventory: Inventory,
    delta: int,
    reason: str,
    reference: str | None = None,
    changed_by: str = "system",
    timestamp: datetime | None = None,
    lot: StockLot | None = None,
) -> StockLedger:
    """
    Single entry point for all inventory.quantity_on_hand and stock_lots.quantity_on_hand mutations.
    Updates quantity_on_hand and appends an immutable StockLedger row in the same transaction.
    """
    quantity_before = int(inventory.quantity_on_hand)
    quantity_after = quantity_before + int(delta)
    if quantity_after < 0:
        raise ValueError(
            f"Stock cannot go below zero for {inventory.sku_id} at "
            f"{inventory.warehouse_id} (before={quantity_before}, delta={delta})"
        )

    if lot is not None:
        lot_after = int(lot.quantity_on_hand) + int(delta)
        if lot_after < 0:
            raise ValueError(
                f"Lot stock cannot go below zero for lot {lot.lot_number} "
                f"({inventory.sku_id}/{inventory.warehouse_id})"
            )
        if lot_after < int(lot.quantity_reserved or 0):
            raise ValueError(
                f"Lot quantity_on_hand ({lot_after}) cannot be less than "
                f"quantity_reserved ({lot.quantity_reserved}) for lot {lot.lot_number}"
            )
        lot.quantity_on_hand = lot_after
        lot.updated_at = timestamp or datetime.now(UTC)

    inventory.quantity_on_hand = quantity_after
    entry = StockLedger(
        sku_id=inventory.sku_id,
        warehouse_id=inventory.warehouse_id,
        change=int(delta),
        quantity_before=quantity_before,
        quantity_after=quantity_after,
        reason=reason,
        reference=reference,
        lot_id=lot.lot_id if lot is not None else None,
        lot_number=lot.lot_number if lot is not None else None,
        changed_by=changed_by,
        timestamp=timestamp or datetime.now(UTC),
    )
    db.add(entry)
    db.flush()
    return entry


def get_stock_ledger(
    *,
    db: Session,
    sku_id: str,
    warehouse_id: str,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Return paginated StockLedger entries for a (sku_id, warehouse_id), newest first."""
    base_query = db.query(StockLedger).filter(
        StockLedger.sku_id == sku_id,
        StockLedger.warehouse_id == warehouse_id,
    )
    total = base_query.count()
    items = (
        base_query.order_by(StockLedger.timestamp.desc(), StockLedger.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return {
        "sku_id": sku_id,
        "warehouse_id": warehouse_id,
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def record_reconciliation_entry(
    *,
    db: Session,
    sku_id: str,
    warehouse_id: str,
    inventory: Inventory | None,
    ledger_sum: int,
    target_on_hand: int,
    target_reserved: int | None,
    run_id: str,
    reason: str = "reconciliation",
    changed_by: str = "reconciliation",
    timestamp: datetime | None = None,
) -> StockLedger | None:
    """
    Append a correcting StockLedger row (reason='reconciliation' or 'opening_balance')
    and align Inventory.quantity_on_hand / reserved_quantity in the same transaction
    without ever editing or deleting existing ledger rows.
    """
    if target_on_hand < 0:
        raise ValueError(
            f"Target on-hand stock cannot be negative for {sku_id}/{warehouse_id}"
        )

    now = timestamp or datetime.now(UTC)
    delta = int(target_on_hand) - int(ledger_sum)
    entry: StockLedger | None = None

    if delta != 0:
        entry = StockLedger(
            sku_id=sku_id,
            warehouse_id=warehouse_id,
            change=delta,
            quantity_before=int(ledger_sum),
            quantity_after=int(target_on_hand),
            reason=reason,
            reference=run_id,
            changed_by=changed_by,
            timestamp=now,
        )
        db.add(entry)
        db.flush()

    if inventory is not None:
        changed_inv = False
        if int(inventory.quantity_on_hand) != int(target_on_hand):
            inventory.quantity_on_hand = int(target_on_hand)
            changed_inv = True
        if target_reserved is not None and int(inventory.reserved_quantity or 0) != int(
            target_reserved
        ):
            inventory.reserved_quantity = int(target_reserved)
            changed_inv = True
        if delta != 0 or changed_inv:
            inventory.version = int(inventory.version or 0) + 1

    return entry
