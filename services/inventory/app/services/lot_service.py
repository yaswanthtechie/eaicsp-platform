import logging
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.inventory import Inventory
from app.models.product import Product
from app.models.stock_lot import ReservationLotAllocation, StockLot
from app.services.outbox_service import record_event
from app.services.stock_ledger_service import apply_stock_change

logger = logging.getLogger(__name__)


class LotValidationError(ValueError):
    """Raised when lot_number or expiry_date fails product/receipt rules (HTTP 422)."""


class InsufficientLotStockError(ValueError):
    """Raised when non-expired available lot quantity is insufficient for allocation/issue."""


def is_lot_expired(lot: StockLot, *, as_of_date: date | None = None) -> bool:
    """Return True when the lot has an expiry_date strictly before `as_of_date` (UTC)."""
    if lot.expiry_date is None:
        return False
    today = as_of_date or datetime.now(UTC).date()
    return lot.expiry_date < today


def _product_tracks_expiry(db: Session, sku_id: str) -> bool:
    product = db.query(Product).filter(Product.sku_id == sku_id).first()
    return bool(product is not None and product.tracks_expiry)


def _lock_lots_fefo(
    db: Session,
    sku_id: str,
    warehouse_id: str,
) -> list[StockLot]:
    """
    Lock and return all lots for (sku_id, warehouse_id) in FEFO order:
    dated lots first (earliest expiry_date, then oldest received_at, then lot_id),
    followed by undated non-perishable lots (oldest received_at, then lot_id).
    Caller must hold the row lock on `Inventory` first.
    """
    return (
        db.query(StockLot)
        .filter(
            StockLot.sku_id == sku_id,
            StockLot.warehouse_id == warehouse_id,
        )
        .order_by(
            StockLot.expiry_date.is_(None).asc(),
            StockLot.expiry_date.asc(),
            StockLot.received_at.asc(),
            StockLot.lot_id.asc(),
        )
        .with_for_update()
        .all()
    )


def _record_expiring_event_if_needed(
    *,
    db: Session,
    lot: StockLot,
    window_days: int,
    as_of_date: date,
    now: datetime,
) -> bool:
    """
    Emit `inventory.stock.expiring` once when a non-empty lot enters the near-expiry window.
    Returns True if an event was emitted, False otherwise.
    """
    if (
        lot.near_expiry_notified_at is not None
        or lot.expiry_date is None
        or int(lot.quantity_on_hand) <= 0
    ):
        return False

    days_until = (lot.expiry_date - as_of_date).days
    if days_until < 0 or days_until > window_days:
        return False

    lot.near_expiry_notified_at = now
    record_event(
        db=db,
        event_type="inventory.stock.expiring",
        aggregate_type="stock_lot",
        aggregate_id=lot.lot_id,
        payload={
            "lot_id": lot.lot_id,
            "lot_number": lot.lot_number,
            "sku_id": lot.sku_id,
            "warehouse_id": lot.warehouse_id,
            "expiry_date": lot.expiry_date.isoformat(),
            "days_until_expiry": days_until,
            "quantity_on_hand": int(lot.quantity_on_hand),
            "quantity_reserved": int(lot.quantity_reserved or 0),
            "window_days": int(window_days),
        },
        occurred_at=now.isoformat().replace("+00:00", "Z"),
    )
    return True


def receive_lot_stock(
    *,
    db: Session,
    inventory: Inventory,
    quantity: int,
    lot_number: str | None,
    expiry_date: date | None,
    reason: str,
    reference: str | None,
    changed_by: str,
    received_at: datetime,
    default_lot_prefix: str | None = None,
    as_of_date: date | None = None,
) -> StockLot:
    """
    Validate lot/expiry rules for a receipt line, create or increment the StockLot,
    update Inventory + StockLedger atomically via apply_stock_change, and emit
    inventory.stock.expiring if the received lot already sits in the near-expiry window.
    """
    if quantity <= 0:
        raise ValueError("Quantity received must be greater than zero")

    today = as_of_date or received_at.date()
    tracks_expiry = _product_tracks_expiry(db, inventory.sku_id)

    cleaned_lot = lot_number.strip() if lot_number is not None else None
    if lot_number is not None and not cleaned_lot:
        raise LotValidationError("lot_number cannot be blank")

    if expiry_date is not None and expiry_date < today:
        raise LotValidationError(
            f"Cannot receive expired stock for {inventory.sku_id}: "
            f"expiry_date {expiry_date.isoformat()} is in the past"
        )

    if tracks_expiry:
        if not cleaned_lot:
            raise LotValidationError(
                f"lot_number is required for expiry-tracked SKU {inventory.sku_id}"
            )
        if expiry_date is None:
            raise LotValidationError(
                f"expiry_date is required for expiry-tracked SKU {inventory.sku_id}"
            )

    effective_lot_number = cleaned_lot or (
        default_lot_prefix or f"LOT-{uuid4().hex[:10].upper()}"
    )

    lot = (
        db.query(StockLot)
        .filter(
            StockLot.sku_id == inventory.sku_id,
            StockLot.warehouse_id == inventory.warehouse_id,
            StockLot.lot_number == effective_lot_number,
        )
        .with_for_update()
        .first()
    )

    if lot is None:
        lot = StockLot(
            sku_id=inventory.sku_id,
            warehouse_id=inventory.warehouse_id,
            lot_number=effective_lot_number,
            expiry_date=expiry_date,
            quantity_on_hand=0,
            quantity_reserved=0,
            received_at=received_at,
            created_at=received_at,
            updated_at=received_at,
        )
        db.add(lot)
        db.flush()
    elif lot.expiry_date != expiry_date:
        raise LotValidationError(
            f"Lot {effective_lot_number} for {inventory.sku_id} at "
            f"{inventory.warehouse_id} already exists with expiry_date "
            f"{lot.expiry_date} (got {expiry_date})"
        )

    apply_stock_change(
        db=db,
        inventory=inventory,
        delta=quantity,
        reason=reason,
        reference=reference,
        changed_by=changed_by,
        timestamp=received_at,
        lot=lot,
    )

    _record_expiring_event_if_needed(
        db=db,
        lot=lot,
        window_days=settings.NEAR_EXPIRY_DAYS,
        as_of_date=today,
        now=received_at,
    )
    return lot


def validate_positive_lot_input(
    *,
    db: Session,
    sku_id: str,
    lot_number: str | None = None,
    expiry_date: date | None = None,
    as_of_date: date | None = None,
) -> tuple[bool, str | None]:
    """
    Validate lot_number and expiry_date for positive stock additions.
    Returns (tracks_expiry, cleaned_lot_number).
    """
    today = as_of_date or datetime.now(UTC).date()
    tracks_expiry = _product_tracks_expiry(db, sku_id)

    cleaned_lot = lot_number.strip() if lot_number is not None else None
    if lot_number is not None and not cleaned_lot:
        raise LotValidationError("lot_number cannot be blank")

    if expiry_date is not None and expiry_date < today:
        raise LotValidationError(
            f"Cannot receive expired stock for {sku_id}: "
            f"expiry_date {expiry_date.isoformat()} is in the past"
        )

    if tracks_expiry and expiry_date is None:
        raise LotValidationError(
            f"expiry_date is required for expiry-tracked SKU {sku_id}"
        )

    return tracks_expiry, cleaned_lot


def add_unallocated_lot_stock(
    *,
    db: Session,
    inventory: Inventory,
    quantity: int,
    reason: str,
    reference: str | None = None,
    changed_by: str = "system",
    timestamp: datetime | None = None,
    lot_number: str | None = None,
    expiry_date: date | None = None,
) -> StockLot:
    """
    Add stock to an existing matching lot or create a new lot via apply_stock_change.
    Used by transfers-in, opening inventory creation, and positive adjustments so
    Inventory.quantity_on_hand always equals sum(lot.quantity_on_hand).
    """
    now = timestamp or datetime.now(UTC)
    _tracks_expiry, cleaned_lot = validate_positive_lot_input(
        db=db,
        sku_id=inventory.sku_id,
        lot_number=lot_number,
        expiry_date=expiry_date,
        as_of_date=now.date(),
    )
    effective_lot = cleaned_lot or f"LOT-{uuid4().hex[:10].upper()}"

    lot = (
        db.query(StockLot)
        .filter(
            StockLot.sku_id == inventory.sku_id,
            StockLot.warehouse_id == inventory.warehouse_id,
            StockLot.lot_number == effective_lot,
        )
        .with_for_update()
        .first()
    )
    if lot is None:
        lot = StockLot(
            sku_id=inventory.sku_id,
            warehouse_id=inventory.warehouse_id,
            lot_number=effective_lot,
            expiry_date=expiry_date,
            quantity_on_hand=0,
            quantity_reserved=0,
            received_at=now,
            created_at=now,
            updated_at=now,
        )
        db.add(lot)
        db.flush()
    elif expiry_date is not None and lot.expiry_date != expiry_date:
        raise LotValidationError(
            f"Lot {effective_lot} already exists with expiry_date={lot.expiry_date}; "
            f"cannot mix expiry_date={expiry_date}"
        )

    apply_stock_change(
        db=db,
        inventory=inventory,
        delta=quantity,
        reason=reason,
        reference=reference,
        changed_by=changed_by,
        timestamp=now,
        lot=lot,
    )
    return lot


def allocate_lots_for_reservation(
    *,
    db: Session,
    inventory: Inventory,
    reservation_id: str,
    quantity: int,
    as_of_date: date | None = None,
) -> list[ReservationLotAllocation]:
    """
    Allocate `quantity` across non-expired lots in FEFO order under row lock.
    Returns created ReservationLotAllocation rows, or [] if the SKU does not
    track expiry and has no lots yet (backward compatibility for legacy seeded tests).
    """
    today = as_of_date or datetime.now(UTC).date()
    lots = _lock_lots_fefo(db, inventory.sku_id, inventory.warehouse_id)
    tracks_expiry = _product_tracks_expiry(db, inventory.sku_id)

    if not lots and not tracks_expiry:
        return []

    eligible = [
        lot
        for lot in lots
        if not is_lot_expired(lot, as_of_date=today) and lot.available_quantity > 0
    ]
    total_available = sum(lot.available_quantity for lot in eligible)
    if total_available < quantity:
        raise InsufficientLotStockError(
            f"Insufficient non-expired available lot stock for "
            f"{inventory.sku_id}/{inventory.warehouse_id}: "
            f"available={total_available}, requested={quantity}"
        )

    now = datetime.now(UTC)
    remaining = quantity
    allocations: list[ReservationLotAllocation] = []
    for lot in eligible:
        if remaining <= 0:
            break
        take = min(remaining, lot.available_quantity)
        lot.quantity_reserved = int(lot.quantity_reserved or 0) + take
        lot.updated_at = now
        alloc = ReservationLotAllocation(
            reservation_id=reservation_id,
            lot_id=lot.lot_id,
            quantity=take,
        )
        db.add(alloc)
        allocations.append(alloc)
        remaining -= take

    db.flush()
    return allocations


def release_lot_allocations(
    *,
    db: Session,
    reservation_id: str,
) -> None:
    """Release reserved quantities back to the exact lots allocated to `reservation_id`."""
    allocations = (
        db.query(ReservationLotAllocation)
        .filter(ReservationLotAllocation.reservation_id == reservation_id)
        .order_by(ReservationLotAllocation.lot_id.asc())
        .all()
    )
    if not allocations:
        return

    lot_ids = [alloc.lot_id for alloc in allocations]
    lots_by_id = {
        lot.lot_id: lot
        for lot in db.query(StockLot)
        .filter(StockLot.lot_id.in_(lot_ids))
        .order_by(StockLot.lot_id.asc())
        .with_for_update()
        .all()
    }
    now = datetime.now(UTC)
    for alloc in allocations:
        lot = lots_by_id.get(alloc.lot_id)
        if lot is not None:
            lot.quantity_reserved = max(
                0, int(lot.quantity_reserved or 0) - int(alloc.quantity)
            )
            lot.updated_at = now


def confirm_lot_allocations(
    *,
    db: Session,
    inventory: Inventory,
    reservation_id: str,
    changed_by: str = "system",
    timestamp: datetime | None = None,
) -> bool:
    """
    Commit lot allocations for a reservation: decrement each allocated lot's
    quantity_reserved and quantity_on_hand and write a StockLedger entry per lot.
    Returns True if lot allocations were present and applied, False for legacy
    non-lot reservations.
    """
    allocations = (
        db.query(ReservationLotAllocation)
        .join(StockLot, StockLot.lot_id == ReservationLotAllocation.lot_id)
        .filter(ReservationLotAllocation.reservation_id == reservation_id)
        .order_by(
            StockLot.expiry_date.is_(None).asc(),
            StockLot.expiry_date.asc(),
            StockLot.received_at.asc(),
            StockLot.lot_id.asc(),
        )
        .all()
    )
    if not allocations:
        return False

    lot_ids = [alloc.lot_id for alloc in allocations]
    lots_by_id = {
        lot.lot_id: lot
        for lot in db.query(StockLot)
        .filter(StockLot.lot_id.in_(lot_ids))
        .order_by(StockLot.lot_id.asc())
        .with_for_update()
        .all()
    }
    now = timestamp or datetime.now(UTC)

    for alloc in allocations:
        lot = lots_by_id[alloc.lot_id]
        qty = int(alloc.quantity)
        if int(lot.quantity_reserved or 0) < qty:
            raise ValueError(
                f"Lot {lot.lot_number} reserved quantity ({lot.quantity_reserved}) "
                f"is less than allocation ({qty})"
            )
        lot.quantity_reserved = int(lot.quantity_reserved) - qty
        apply_stock_change(
            db=db,
            inventory=inventory,
            delta=-qty,
            reason="reservation_confirm",
            reference=reservation_id,
            changed_by=changed_by,
            timestamp=now,
            lot=lot,
        )

    return True


def consume_lots_fefo(
    *,
    db: Session,
    inventory: Inventory,
    quantity: int,
    reason: str,
    reference: str | None = None,
    changed_by: str = "system",
    timestamp: datetime | None = None,
    as_of_date: date | None = None,
) -> list[tuple[StockLot, int]] | None:
    """
    Consume unreserved `quantity` across non-expired lots in FEFO order, writing
    one StockLedger entry per lot touched.

    Returns list of (lot, taken_qty) pairs, or None if no lots exist and the
    product does not track expiry (legacy fallback).
    """
    if quantity <= 0:
        raise ValueError("Quantity must be greater than zero")

    today = as_of_date or datetime.now(UTC).date()
    lots = _lock_lots_fefo(db, inventory.sku_id, inventory.warehouse_id)
    tracks_expiry = _product_tracks_expiry(db, inventory.sku_id)

    if not lots and not tracks_expiry:
        return None

    eligible = [
        lot
        for lot in lots
        if not is_lot_expired(lot, as_of_date=today) and lot.available_quantity > 0
    ]
    total_available = sum(lot.available_quantity for lot in eligible)
    if total_available < quantity:
        raise InsufficientLotStockError(
            f"Insufficient non-expired available lot stock for "
            f"{inventory.sku_id}/{inventory.warehouse_id}: "
            f"available={total_available}, requested={quantity}"
        )

    now = timestamp or datetime.now(UTC)
    remaining = quantity
    consumed: list[tuple[StockLot, int]] = []

    for lot in eligible:
        if remaining <= 0:
            break
        take = min(remaining, lot.available_quantity)
        apply_stock_change(
            db=db,
            inventory=inventory,
            delta=-take,
            reason=reason,
            reference=reference,
            changed_by=changed_by,
            timestamp=now,
            lot=lot,
        )
        consumed.append((lot, take))
        remaining -= take

    return consumed


def has_lots(db: Session, sku_id: str, warehouse_id: str) -> bool:
    return (
        db.query(StockLot.lot_id)
        .filter(
            StockLot.sku_id == sku_id,
            StockLot.warehouse_id == warehouse_id,
        )
        .first()
        is not None
    )


def list_lots(
    *,
    db: Session,
    sku_id: str | None = None,
    warehouse_id: str | None = None,
    include_empty: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Return paginated stock lots in FEFO order."""
    query = db.query(StockLot)
    if sku_id is not None:
        query = query.filter(StockLot.sku_id == sku_id)
    if warehouse_id is not None:
        query = query.filter(StockLot.warehouse_id == warehouse_id)
    if not include_empty:
        query = query.filter(StockLot.quantity_on_hand > 0)

    total = query.count()
    items = (
        query.order_by(
            StockLot.expiry_date.is_(None).asc(),
            StockLot.expiry_date.asc(),
            StockLot.received_at.asc(),
            StockLot.lot_id.asc(),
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


def emit_near_expiry_events(
    *,
    db: Session,
    as_of_date: date | None = None,
    commit: bool = True,
) -> int:
    """
    Scan lots inside the configured `settings.NEAR_EXPIRY_DAYS` window and emit
    `inventory.stock.expiring` once per lot (idempotent across re-runs via
    `near_expiry_notified_at`). Returns the number of events newly emitted.
    """
    window_days = int(settings.NEAR_EXPIRY_DAYS)
    if window_days <= 0:
        raise ValueError("NEAR_EXPIRY_DAYS must be greater than zero")

    today = as_of_date or datetime.now(UTC).date()
    cutoff = today + timedelta(days=window_days)
    now = datetime.now(UTC)

    candidates = (
        db.query(StockLot)
        .filter(
            StockLot.expiry_date.isnot(None),
            StockLot.expiry_date >= today,
            StockLot.expiry_date <= cutoff,
            StockLot.quantity_on_hand > 0,
            StockLot.near_expiry_notified_at.is_(None),
        )
        .order_by(
            StockLot.expiry_date.asc(),
            StockLot.received_at.asc(),
            StockLot.lot_id.asc(),
        )
        .with_for_update()
        .all()
    )

    emitted = 0
    for lot in candidates:
        if _record_expiring_event_if_needed(
            db=db,
            lot=lot,
            window_days=window_days,
            as_of_date=today,
            now=now,
        ):
            emitted += 1

    if emitted > 0 and commit:
        db.commit()
    elif emitted > 0:
        db.flush()

    return emitted


def get_near_expiry_report(
    *,
    db: Session,
    days: int | None = None,
    sku_id: str | None = None,
    warehouse_id: str | None = None,
    include_expired: bool = False,
    limit: int = 50,
    offset: int = 0,
    as_of_date: date | None = None,
) -> dict[str, Any]:
    """
    Read-only paginated report of stock lots expiring within `days`
    (defaults to `settings.NEAR_EXPIRY_DAYS`). Never writes or emits events.
    """
    window_days = settings.NEAR_EXPIRY_DAYS if days is None else int(days)
    if window_days <= 0:
        raise ValueError("days must be greater than zero")

    today = as_of_date or datetime.now(UTC).date()
    cutoff = today + timedelta(days=window_days)

    query = db.query(StockLot).filter(
        StockLot.expiry_date.isnot(None),
        StockLot.expiry_date <= cutoff,
        StockLot.quantity_on_hand > 0,
    )
    if not include_expired:
        query = query.filter(StockLot.expiry_date >= today)
    if sku_id is not None:
        query = query.filter(StockLot.sku_id == sku_id)
    if warehouse_id is not None:
        query = query.filter(StockLot.warehouse_id == warehouse_id)

    total = query.count()
    lots = (
        query.order_by(
            StockLot.expiry_date.asc(),
            StockLot.received_at.asc(),
            StockLot.lot_id.asc(),
        )
        .offset(offset)
        .limit(limit)
        .all()
    )

    items = [
        {
            "lot_id": lot.lot_id,
            "sku_id": lot.sku_id,
            "warehouse_id": lot.warehouse_id,
            "lot_number": lot.lot_number,
            "expiry_date": lot.expiry_date,
            "days_until_expiry": (lot.expiry_date - today).days
            if lot.expiry_date is not None
            else None,
            "quantity_on_hand": int(lot.quantity_on_hand),
            "quantity_reserved": int(lot.quantity_reserved or 0),
            "available_quantity": lot.available_quantity,
            "received_at": lot.received_at,
        }
        for lot in lots
    ]

    return {
        "days_window": window_days,
        "as_of_date": today,
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
    }
