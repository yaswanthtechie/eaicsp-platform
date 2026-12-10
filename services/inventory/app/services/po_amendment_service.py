from datetime import UTC, date, datetime
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.goods_receipt import GoodsReceipt, GoodsReceiptItem
from app.models.purchase_order import PurchaseOrder, PurchaseOrderVersion
from app.services.outbox_service import record_event


def _get_received_quantity(db: Session, po: PurchaseOrder) -> int:
    qty = (
        db.query(func.coalesce(func.sum(GoodsReceiptItem.quantity_received), 0))
        .join(GoodsReceipt, GoodsReceipt.receipt_id == GoodsReceiptItem.receipt_id)
        .filter(GoodsReceipt.po_id == po.po_id, GoodsReceiptItem.sku_id == po.sku_id)
        .scalar()
    )
    return int(qty or 0)


def _ensure_initial_version_snapshot(
    db: Session,
    po: PurchaseOrder,
) -> int:
    """
    Ensure version 1 exists in purchase_order_versions before creating version >= 2.
    Returns the current highest version number for this PO.
    """
    latest = (
        db.query(PurchaseOrderVersion)
        .filter(PurchaseOrderVersion.po_id == po.po_id)
        .order_by(PurchaseOrderVersion.version.desc())
        .first()
    )
    if latest is not None:
        return int(latest.version)

    initial_ver = int(getattr(po, "version", 1) or 1)
    snapshot = PurchaseOrderVersion(
        po_id=po.po_id,
        version=initial_ver,
        sku_id=po.sku_id,
        warehouse_id=po.warehouse_id,
        supplier_id=po.supplier_id,
        quantity=int(po.quantity),
        unit_cost=float(po.unit_cost),
        expected_cost=float(po.expected_cost),
        expected_date=po.expected_date,
        status=po.status,
        approval_status=po.approval_status,
        changed_by="system",
        reason="initial",
        created_at=po.created_at or datetime.now(UTC),
    )
    db.add(snapshot)
    db.flush()
    return initial_ver


def amend_purchase_order(
    *,
    db: Session,
    po_id: str,
    quantity: Optional[int],
    expected_date: Optional[date],
    reason: str,
    changed_by: str,
    commit: bool = True,
) -> PurchaseOrder:
    """
    Amend an approved purchase order's quantity and/or expected_date, creating
    a new immutable version row and emitting inventory.po.amended via outbox.
    """
    if quantity is None and expected_date is None:
        raise ValueError("At least one of quantity or expected_date must be provided")
    if quantity is not None and quantity <= 0:
        raise ValueError("Quantity must be greater than zero")

    # Note: SQLite ignores FOR UPDATE; in Postgres this locks the PO row, while
    # the UniqueConstraint("po_id", "version") backs both dialects against races.
    po = (
        db.query(PurchaseOrder)
        .filter(PurchaseOrder.po_id == po_id)
        .with_for_update()
        .first()
    )
    if po is None:
        raise LookupError(f"Purchase order {po_id} not found")
    if po.status == "received":
        raise ValueError(f"Cannot amend fully received purchase order {po_id}")
    if po.status == "cancelled":
        raise ValueError(f"Cannot amend cancelled purchase order {po_id}")
    if po.approval_status != "approved":
        raise ValueError(f"Only approved purchase orders can be amended ({po_id})")

    received_qty = _get_received_quantity(db, po)
    old_quantity = int(po.quantity)
    new_quantity = int(quantity) if quantity is not None else old_quantity
    if new_quantity < received_qty:
        raise ValueError(
            f"Amended quantity ({new_quantity}) cannot be less than already received quantity ({received_qty})"
        )

    old_expected_date = po.expected_date
    new_expected_date = (
        expected_date if expected_date is not None else old_expected_date
    )

    current_version = _ensure_initial_version_snapshot(db, po)
    new_version = current_version + 1

    old_expected_cost = float(po.expected_cost)
    new_expected_cost = round(float(new_quantity) * float(po.unit_cost), 2)
    value_delta = abs(new_expected_cost - old_expected_cost)
    needs_reapproval = value_delta > settings.PO_AMEND_REAPPROVAL_VALUE_THRESHOLD

    po.quantity = new_quantity
    po.expected_cost = new_expected_cost
    po.expected_date = new_expected_date
    po.version = new_version
    if needs_reapproval:
        # Flow A uses "pending_vp_approval" as the status checked by
        # POST /purchase-orders/{po_id}/approve (require_roles("procurement_manager")).
        po.approval_status = "pending_vp_approval"

    now = datetime.now(UTC)
    ver_row = PurchaseOrderVersion(
        po_id=po.po_id,
        version=new_version,
        sku_id=po.sku_id,
        warehouse_id=po.warehouse_id,
        supplier_id=po.supplier_id,
        quantity=new_quantity,
        unit_cost=float(po.unit_cost),
        expected_cost=new_expected_cost,
        expected_date=new_expected_date,
        status=po.status,
        approval_status=po.approval_status,
        changed_by=changed_by,
        reason=reason,
        created_at=now,
    )
    db.add(ver_row)

    record_event(
        db=db,
        event_type="inventory.po.amended",
        aggregate_type="purchase_order",
        aggregate_id=po.po_id,
        payload={
            "po_id": po.po_id,
            "version": new_version,
            "old_quantity": old_quantity,
            "new_quantity": new_quantity,
            "old_expected_date": old_expected_date.isoformat()
            if old_expected_date is not None
            else None,
            "new_expected_date": new_expected_date.isoformat()
            if new_expected_date is not None
            else None,
            "reason": reason,
            "changed_by": changed_by,
            "requires_reapproval": needs_reapproval,
        },
    )

    if commit:
        db.commit()
        db.refresh(po)
    else:
        db.flush()
    return po


def cancel_purchase_order(
    *,
    db: Session,
    po_id: str,
    reason: str,
    cancelled_by: str,
    commit: bool = True,
) -> PurchaseOrder:
    """
    Cancel a purchase order with a reason.
    If goods are partially received, cancels only the unreceived quantity and
    closes the PO as 'partially_received'. Otherwise sets status to 'cancelled'.
    """
    # Note: SQLite ignores FOR UPDATE; in Postgres this locks the PO row, while
    # the UniqueConstraint("po_id", "version") backs both dialects against races.
    po = (
        db.query(PurchaseOrder)
        .filter(PurchaseOrder.po_id == po_id)
        .with_for_update()
        .first()
    )
    if po is None:
        raise LookupError(f"Purchase order {po_id} not found")
    if po.status == "received":
        raise ValueError(f"Cannot cancel fully received purchase order {po_id}")
    if po.status == "cancelled":
        raise ValueError(f"Purchase order {po_id} is already cancelled")

    received_qty = _get_received_quantity(db, po)
    old_quantity = int(po.quantity)
    old_expected_date = po.expected_date
    if received_qty > 0 and old_quantity <= received_qty:
        raise ValueError(f"Purchase order {po_id} has no unreceived quantity to cancel")

    current_version = _ensure_initial_version_snapshot(db, po)
    new_version = current_version + 1

    if received_qty > 0:
        cancelled_qty = old_quantity - received_qty
        new_quantity = received_qty
        po.quantity = new_quantity
        po.expected_cost = round(float(new_quantity) * float(po.unit_cost), 2)
        po.status = "partially_received"
    else:
        cancelled_qty = old_quantity
        new_quantity = 0
        po.status = "cancelled"

    po.version = new_version
    now = datetime.now(UTC)
    ver_row = PurchaseOrderVersion(
        po_id=po.po_id,
        version=new_version,
        sku_id=po.sku_id,
        warehouse_id=po.warehouse_id,
        supplier_id=po.supplier_id,
        quantity=int(po.quantity),
        unit_cost=float(po.unit_cost),
        expected_cost=float(po.expected_cost),
        expected_date=po.expected_date,
        status=po.status,
        approval_status=po.approval_status,
        changed_by=cancelled_by,
        reason=reason,
        created_at=now,
    )
    db.add(ver_row)

    record_event(
        db=db,
        event_type="inventory.po.cancelled",
        aggregate_type="purchase_order",
        aggregate_id=po.po_id,
        payload={
            "po_id": po.po_id,
            "version": new_version,
            "old_quantity": old_quantity,
            "new_quantity": new_quantity,
            "old_expected_date": old_expected_date.isoformat()
            if old_expected_date is not None
            else None,
            "new_expected_date": po.expected_date.isoformat()
            if po.expected_date is not None
            else None,
            "cancelled_quantity": cancelled_qty,
            "reason": reason,
            "cancelled_by": cancelled_by,
        },
    )

    if commit:
        db.commit()
        db.refresh(po)
    else:
        db.flush()
    return po


def list_purchase_order_versions(
    *,
    db: Session,
    po_id: str,
) -> list[PurchaseOrderVersion]:
    po = db.query(PurchaseOrder).filter(PurchaseOrder.po_id == po_id).first()
    if po is None:
        raise LookupError(f"Purchase order {po_id} not found")

    versions = (
        db.query(PurchaseOrderVersion)
        .filter(PurchaseOrderVersion.po_id == po_id)
        .order_by(PurchaseOrderVersion.version.asc())
        .all()
    )
    if not versions:
        # Return synthesized v1 view without mutating on GET
        return [
            PurchaseOrderVersion(
                po_id=po.po_id,
                version=int(getattr(po, "version", 1) or 1),
                sku_id=po.sku_id,
                warehouse_id=po.warehouse_id,
                supplier_id=po.supplier_id,
                quantity=int(po.quantity),
                unit_cost=float(po.unit_cost),
                expected_cost=float(po.expected_cost),
                expected_date=po.expected_date,
                status=po.status,
                approval_status=po.approval_status,
                changed_by="system",
                reason="initial",
                created_at=po.created_at,
            )
        ]
    return versions


def get_purchase_order_version(
    *,
    db: Session,
    po_id: str,
    version: int,
) -> PurchaseOrderVersion:
    versions = list_purchase_order_versions(db=db, po_id=po_id)
    for ver in versions:
        if int(ver.version) == version:
            return ver
    raise LookupError(f"Version {version} not found for purchase order {po_id}")
