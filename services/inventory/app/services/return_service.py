import re
from datetime import UTC, datetime
from typing import Any, Optional, cast

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.goods_receipt import GoodsReceipt, GoodsReceiptItem
from app.models.inventory import Inventory
from app.models.purchase_order import PurchaseOrder
from app.models.stock_return import RETURN_STATUSES, StockReturn
from app.schemas.events import InventoryStockReturnedPayload
from app.schemas.returns import (
    ReturnCreateRequest,
    ReturnDispositionRequest,
    ReturnSource,
)
from app.services.cache_service import invalidate_inventory_cache
from app.services.lot_service import (
    InsufficientLotStockError,
    LotValidationError,
    add_unallocated_lot_stock,
    consume_lots_fefo,
    has_lots,
    validate_positive_lot_input,
)
from app.services.outbox_service import record_event
from app.services.reservation_service import expire_stale_reservations_for_inventory
from app.services.stock_ledger_service import apply_stock_change
from app.services.valuation_service import add_cost_layer, latest_unit_cost

_CANONICAL_SUPPLIER_RE = re.compile(r"^SUP-\d{5}$")


class ReturnNotFoundError(LookupError):
    """Raised when a return, inventory record, or linked PO does not exist."""


class ReturnAlreadyDisposedError(ValueError):
    """Raised when attempting to dispose a return that is already DISPOSED (HTTP 409)."""


class ReturnInsufficientStockError(ValueError):
    """Raised when unreserved stock is insufficient for receiving_damage (HTTP 409)."""


class ReturnValidationError(ValueError):
    """Raised when return or disposition quantities/links fail validation (HTTP 422)."""


def receive_return(
    *,
    db: Session,
    data: ReturnCreateRequest,
    received_by: str,
) -> StockReturn:
    """
    Record a stock return into quarantine without increasing sellable on-hand stock.
    Caller (execute_idempotent) commits the transaction.
    """
    inventory = (
        db.query(Inventory)
        .filter(
            Inventory.sku_id == data.sku_id,
            Inventory.warehouse_id == data.warehouse_id,
        )
        .with_for_update()
        .first()
    )
    if inventory is None:
        raise ReturnNotFoundError(
            f"Inventory not found for {data.sku_id} at {data.warehouse_id}"
        )

    supplier_id: str | None = None
    if data.po_id is not None:
        po = db.query(PurchaseOrder).filter(PurchaseOrder.po_id == data.po_id).first()
        if po is None:
            raise ReturnNotFoundError(f"Purchase order {data.po_id} not found")
        if po.sku_id != data.sku_id:
            raise ReturnValidationError(
                f"Purchase order {data.po_id} is for SKU {po.sku_id}, not {data.sku_id}"
            )
        if not _CANONICAL_SUPPLIER_RE.match(str(po.supplier_id or "")):
            raise ReturnValidationError(
                f"Purchase order {data.po_id} has non-canonical supplier_id {po.supplier_id!r}"
            )
        supplier_id = str(po.supplier_id)

    now = datetime.now(UTC)
    if data.source == "receiving_damage":
        expire_stale_reservations_for_inventory(db=db, inventory=inventory)
        available_on_hand = int(inventory.quantity_on_hand) - int(
            inventory.reserved_quantity or 0
        )
        if available_on_hand < int(data.quantity):
            raise ReturnInsufficientStockError(
                f"Insufficient unreserved stock for {data.sku_id} at {data.warehouse_id}: "
                f"available={available_on_hand}, requested={data.quantity}"
            )

    ret = StockReturn(
        sku_id=data.sku_id,
        warehouse_id=data.warehouse_id,
        quantity=data.quantity,
        source=data.source.strip(),
        reason=data.reason.strip(),
        po_id=data.po_id,
        supplier_id=supplier_id,
        status="QUARANTINED",
        received_by=received_by,
        received_at=now,
    )
    db.add(ret)
    db.flush()

    inventory.quarantine_quantity = int(inventory.quarantine_quantity or 0) + int(
        data.quantity
    )

    if data.source == "receiving_damage":
        try:
            consumed_lots = consume_lots_fefo(
                db=db,
                inventory=inventory,
                quantity=int(data.quantity),
                reason="return_received",
                reference=ret.return_id,
                changed_by=received_by,
                timestamp=now,
            )
        except InsufficientLotStockError as exc:
            raise ReturnInsufficientStockError(str(exc)) from exc
        if consumed_lots is None:
            apply_stock_change(
                db=db,
                inventory=inventory,
                delta=-int(data.quantity),
                reason="return_received",
                reference=ret.return_id,
                changed_by=received_by,
                timestamp=now,
            )
        inventory.version = int(inventory.version or 0) + 1
        invalidate_inventory_cache(
            inventory.sku_id, inventory.warehouse_id, version=int(inventory.version)
        )
    else:
        apply_stock_change(
            db=db,
            inventory=inventory,
            delta=0,
            reason="return_received",
            reference=ret.return_id,
            changed_by=received_by,
            timestamp=now,
        )
    return ret


def dispose_return(
    *,
    db: Session,
    return_id: str,
    data: ReturnDispositionRequest,
    inspected_by: str,
) -> StockReturn:
    """
    Inspect and dispose a quarantined return atomically (one-time only).
    Locks Inventory -> StockReturn in consistent order, updates quarantine and
    sellable stock, writes append-only StockLedger rows via apply_stock_change,
    and records inventory.stock.returned v1 in the outbox.
    """
    if not return_id:
        raise ReturnValidationError("return_id is required")

    try:
        key_row = (
            db.query(StockReturn.sku_id, StockReturn.warehouse_id, StockReturn.po_id)
            .filter(StockReturn.return_id == return_id)
            .first()
        )
        if key_row is None:
            raise ReturnNotFoundError(f"Return {return_id} not found")

        sku_id, warehouse_id = str(key_row[0]), str(key_row[1])
        orig_po_id = str(key_row[2]) if key_row[2] is not None else None
        restock_qty = int(data.restock_quantity)
        scrap_qty = int(data.scrap_quantity)
        rts_qty = int(data.return_to_supplier_quantity)

        if restock_qty < 0 or scrap_qty < 0 or rts_qty < 0:
            raise ReturnValidationError("Disposition quantities must be non-negative")

        if (
            orig_po_id is not None
            and data.po_id is not None
            and data.po_id != orig_po_id
        ):
            raise ReturnValidationError(
                f"Disposition po_id ({data.po_id}) must match original return po_id ({orig_po_id})"
            )

        linked_po: PurchaseOrder | None = None
        effective_po_id = data.po_id or orig_po_id
        if rts_qty > 0:
            if not effective_po_id:
                raise ReturnValidationError(
                    "po_id is required when return_to_supplier_quantity > 0"
                )
            # Lock PurchaseOrder before Inventory so parallel returns cannot exceed the cap.
            linked_po = (
                db.query(PurchaseOrder)
                .filter(PurchaseOrder.po_id == effective_po_id)
                .with_for_update()
                .first()
            )
            if linked_po is None:
                raise ReturnNotFoundError(f"Purchase order {effective_po_id} not found")

        inventory = (
            db.query(Inventory)
            .filter(
                Inventory.sku_id == sku_id,
                Inventory.warehouse_id == warehouse_id,
            )
            .with_for_update()
            .first()
        )
        if inventory is None:
            raise ReturnNotFoundError(
                f"Inventory not found for {sku_id} at {warehouse_id}"
            )

        ret = (
            db.query(StockReturn)
            .filter(StockReturn.return_id == return_id)
            .with_for_update()
            .first()
        )
        if ret is None:
            raise ReturnNotFoundError(f"Return {return_id} not found")

        if ret.status != "QUARANTINED":
            raise ReturnAlreadyDisposedError(
                f"Return {return_id} is already {ret.status} and cannot be disposed again"
            )

        if restock_qty + scrap_qty + rts_qty != int(ret.quantity):
            raise ReturnValidationError(
                f"Disposition total ({restock_qty + scrap_qty + rts_qty}) must "
                f"equal quarantined quantity ({ret.quantity})"
            )

        if rts_qty > 0:
            assert linked_po is not None and effective_po_id is not None
            if linked_po.sku_id != ret.sku_id:
                raise ReturnValidationError(
                    f"Purchase order {effective_po_id} is for SKU {linked_po.sku_id}, "
                    f"not {ret.sku_id}"
                )
            if not _CANONICAL_SUPPLIER_RE.match(str(linked_po.supplier_id or "")):
                raise ReturnValidationError(
                    f"Purchase order {effective_po_id} has non-canonical "
                    f"supplier_id {linked_po.supplier_id!r}"
                )
            po_status = str(linked_po.status or "").strip().lower()
            if po_status not in {"received", "partially_received"}:
                raise ReturnValidationError(
                    f"Purchase order {effective_po_id} has status '{linked_po.status}' "
                    "and has not been received"
                )

            gr_count = int(
                db.query(func.count(GoodsReceipt.receipt_id))
                .filter(GoodsReceipt.po_id == effective_po_id)
                .scalar()
                or 0
            )
            if gr_count > 0:
                received_on_po = int(
                    db.query(
                        func.coalesce(func.sum(GoodsReceiptItem.quantity_received), 0)
                    )
                    .join(
                        GoodsReceipt,
                        GoodsReceipt.receipt_id == GoodsReceiptItem.receipt_id,
                    )
                    .filter(
                        GoodsReceipt.po_id == effective_po_id,
                        GoodsReceiptItem.sku_id == ret.sku_id,
                    )
                    .scalar()
                    or 0
                )
            else:
                # Legacy /receive endpoint creates no GoodsReceipt rows; fall back to PO quantity.
                received_on_po = int(linked_po.quantity or 0)

            already_returned_on_po = int(
                db.query(
                    func.coalesce(
                        func.sum(StockReturn.returned_to_supplier_quantity), 0
                    )
                )
                .filter(
                    StockReturn.returned_to_supplier_quantity > 0,
                    or_(
                        StockReturn.disposition_po_id == effective_po_id,
                        (
                            StockReturn.disposition_po_id.is_(None)
                            & (StockReturn.po_id == effective_po_id)
                        ),
                    ),
                )
                .scalar()
                or 0
            )
            if already_returned_on_po + rts_qty > received_on_po:
                raise ReturnValidationError(
                    f"Cannot return {rts_qty} units against PO {effective_po_id}: "
                    f"already returned {already_returned_on_po} of {received_on_po} received units"
                )

        if int(inventory.quarantine_quantity or 0) < int(ret.quantity):
            raise ReturnValidationError(
                f"Insufficient quarantine stock ({inventory.quarantine_quantity}) "
                f"to dispose {ret.quantity} units"
            )

        now = datetime.now(UTC)
        inventory.quarantine_quantity = int(inventory.quarantine_quantity) - int(
            ret.quantity
        )

        if restock_qty > 0:
            tracks_expiry, cleaned_lot = validate_positive_lot_input(
                db=db,
                sku_id=sku_id,
                lot_number=data.lot_number,
                expiry_date=data.expiry_date,
                as_of_date=now.date(),
            )
            if tracks_expiry and not cleaned_lot:
                raise LotValidationError(
                    f"lot_number is required for expiry-tracked SKU {sku_id}"
                )
            if (
                tracks_expiry
                or has_lots(db, sku_id, warehouse_id)
                or cleaned_lot is not None
                or data.expiry_date is not None
            ):
                add_unallocated_lot_stock(
                    db=db,
                    inventory=inventory,
                    quantity=restock_qty,
                    reason="return_restocked",
                    reference=ret.return_id,
                    changed_by=inspected_by,
                    timestamp=now,
                    lot_number=cleaned_lot,
                    expiry_date=data.expiry_date,
                )
            else:
                apply_stock_change(
                    db=db,
                    inventory=inventory,
                    delta=restock_qty,
                    reason="return_restocked",
                    reference=ret.return_id,
                    changed_by=inspected_by,
                    timestamp=now,
                )
            inventory.version = int(inventory.version or 0) + 1
            unit_cost = latest_unit_cost(
                db=db, sku_id=sku_id, warehouse_id=warehouse_id
            )
            if unit_cost is not None:
                add_cost_layer(
                    db=db,
                    sku_id=sku_id,
                    warehouse_id=warehouse_id,
                    category=inventory.category,
                    quantity=restock_qty,
                    unit_cost=unit_cost,
                    received_at=now,
                )

        if scrap_qty > 0:
            apply_stock_change(
                db=db,
                inventory=inventory,
                delta=0,
                reason="return_scrapped",
                reference=ret.return_id,
                changed_by=inspected_by,
                timestamp=now,
            )

        if rts_qty > 0:
            apply_stock_change(
                db=db,
                inventory=inventory,
                delta=0,
                reason="return_to_supplier",
                reference=ret.return_id,
                changed_by=inspected_by,
                timestamp=now,
            )

        ret.status = "DISPOSED"
        ret.restocked_quantity = restock_qty
        ret.scrapped_quantity = scrap_qty
        ret.returned_to_supplier_quantity = rts_qty
        ret.disposition_notes = data.notes
        ret.inspected_by = inspected_by
        ret.inspected_at = now
        if linked_po is not None:
            ret.disposition_po_id = linked_po.po_id
            ret.disposition_supplier_id = linked_po.supplier_id
            if ret.supplier_id is None:
                ret.supplier_id = linked_po.supplier_id

        event_payload = InventoryStockReturnedPayload(
            return_id=ret.return_id,
            sku_id=ret.sku_id,
            warehouse_id=ret.warehouse_id,
            quantity=int(ret.quantity),
            source=cast(ReturnSource, ret.source),
            reason=ret.reason,
            status="DISPOSED",
            restocked_quantity=restock_qty,
            scrapped_quantity=scrap_qty,
            returned_to_supplier_quantity=rts_qty,
            po_id=ret.disposition_po_id or ret.po_id,
            supplier_id=ret.disposition_supplier_id or ret.supplier_id,
            inspected_by=inspected_by,
            inspected_at=now,
        )
        record_event(
            db=db,
            event_type="inventory.stock.returned",
            aggregate_type="stock_return",
            aggregate_id=ret.return_id,
            payload=event_payload.model_dump(mode="json"),
            occurred_at=now.isoformat().replace("+00:00", "Z"),
        )

        db.commit()
        db.refresh(ret)
        if restock_qty > 0:
            db.refresh(inventory)
            invalidate_inventory_cache(
                sku_id,
                warehouse_id,
                version=int(inventory.version),
            )
        return ret

    except Exception:
        db.rollback()
        raise


def list_returns(
    *,
    db: Session,
    status: Optional[str] = None,
    warehouse_id: Optional[str] = None,
    supplier_id: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Return paginated StockReturn records filtered by status, warehouse, and supplier."""
    query = db.query(StockReturn)

    if status is not None:
        if status not in RETURN_STATUSES:
            raise ReturnValidationError(
                f"Invalid status {status!r}. Must be one of: {', '.join(RETURN_STATUSES)}"
            )
        query = query.filter(StockReturn.status == status)

    if warehouse_id is not None:
        query = query.filter(StockReturn.warehouse_id == warehouse_id)

    if supplier_id is not None:
        query = query.filter(
            or_(
                StockReturn.supplier_id == supplier_id,
                StockReturn.disposition_supplier_id == supplier_id,
            )
        )

    total = query.count()
    items = (
        query.order_by(StockReturn.received_at.desc(), StockReturn.return_id.desc())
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
