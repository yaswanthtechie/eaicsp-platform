import csv
import io
import logging
from typing import Optional

from fastapi import HTTPException, UploadFile
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.models.inventory import Inventory
from app.models.stock_lot import StockLot
from app.schemas.inventory import (
    InventoryCreate,
    InventoryUpdate,
)
from app.services.cache_service import invalidate_inventory_cache
from app.services.compliance_client import (
    ComplianceBlockedError,
    ComplianceServiceError,
)
from app.services.lot_service import (
    InsufficientLotStockError,
    _product_tracks_expiry,
    add_unallocated_lot_stock,
    consume_lots_fefo,
    has_lots,
    validate_positive_lot_input,
)
from app.services.outbox_service import record_event
from app.services.purchase_order_service import (
    create_draft_po_for_inventory,
)
from app.services.reorder_service import (
    build_reorder_context,
    calculate_reorder_point,
    calculate_urgency_score,
)
from app.services.stock_ledger_service import apply_stock_change
from app.services.valuation_service import (
    add_cost_layer,
    consume_cost_layers,
    latest_unit_cost,
)

logger = logging.getLogger(__name__)


def check_and_record_low_stock(
    db: Session,
    item: Inventory,
    previous_quantity: Optional[int] = None,
) -> None:
    """
    Check if inventory level is below reorder point and record an
    inventory.stock.low event in the transactional outbox table.

    Deduplication semantics:
    - On decrement/update (previous_quantity provided): the event fires ONLY
      when stock crosses below the reorder point (i.e. was >= reorder_point and
      now < reorder_point). Subsequent decrements while stock is already below
      the threshold do NOT emit duplicate events.
    - On creation (previous_quantity is None): the event fires if stock starts
      below the reorder point.
    """
    try:
        calculation = calculate_reorder_point(db=db, inventory=item)
        reorder_point = calculation.get("reorder_point", 0)

        dropped_below = (
            (
                previous_quantity >= reorder_point
                and item.quantity_on_hand < reorder_point
            )
            if previous_quantity is not None
            else (item.quantity_on_hand < reorder_point)
        )

        if dropped_below:
            record_event(
                db=db,
                event_type="inventory.stock.low",
                aggregate_type="inventory",
                aggregate_id=f"{item.sku_id}:{item.warehouse_id}",
                payload={
                    "sku_id": item.sku_id,
                    "warehouse_id": item.warehouse_id,
                    "quantity_on_hand": item.quantity_on_hand,
                    "reorder_point": reorder_point,
                    "safety_stock": calculation.get(
                        "adjusted_safety_stock", item.safety_stock
                    ),
                    "avg_daily_demand": calculation.get(
                        "rolling_avg_demand", item.avg_daily_demand
                    ),
                },
            )
    except Exception as exc:  # noqa: BLE001 - best-effort low-stock event must never fail physical stock movement
        logger.warning("Could not calculate reorder point for low stock event: %s", exc)


logger = logging.getLogger(__name__)
MAX_UPLOAD_BYTES = 5 * 1024 * 1024

REQUIRED_CSV_COLUMNS = (
    "sku_id",
    "product_name",
    "warehouse_id",
    "category",
    "quantity_on_hand",
    "lead_time_days",
    "safety_stock",
    "warehouse_type",
    "parent_warehouse_id",
)


class InventoryOperationError(Exception):
    """Raised for inventory operation errors."""

    pass


# =========================================================
# RESPONSE
# =========================================================


def inventory_response(
    inventory: Inventory,
    db: Session,
):
    calculation = calculate_reorder_point(
        db=db,
        inventory=inventory,
    )

    return {
        "sku_id": inventory.sku_id,
        "product_name": inventory.product_name,
        "warehouse_id": inventory.warehouse_id,
        "category": inventory.category,
        "quantity_on_hand": inventory.quantity_on_hand,
        "reorder_point": calculation["reorder_point"],
        "avg_daily_demand": calculation["rolling_avg_demand"],
        "lead_time_days": inventory.lead_time_days,
        "safety_stock": calculation["adjusted_safety_stock"],
        "warehouse_type": inventory.warehouse_type,
        "parent_warehouse_id": (inventory.parent_warehouse_id),
        "version": inventory.version,
    }


# =========================================================
# AUTOMATIC M2 PURCHASE ORDER
# =========================================================


def generate_draft_po_if_required(
    db: Session,
    inventory: Inventory,
):
    """
    Automatically generate a draft purchase order
    when the inventory quantity is below its reorder point.
    ...
    Returns:
        PurchaseOrder object when a PO is created/existing.
        None when reorder is not required.
    """

    # -----------------------------------------------------
    # ROUND 9 - COMPLIANCE FAILURE MODE
    #
    # Fail closed on the PO, never on the stock movement.
    # Every caller runs this after (or as part of) a stock
    # change, so a Compliance problem must not turn that
    # change into an error. No PO is created, and the
    # warning makes the skipped reorder visible.
    # -----------------------------------------------------

    try:
        return create_draft_po_for_inventory(
            db=db,
            inventory=inventory,
        )

    except ComplianceBlockedError as exc:
        logger.warning(
            "Automatic PO not created for %s at %s: "
            "Compliance returned %s for supplier %s (%s). "
            "Stock is below reorder point; manual follow-up "
            "required.",
            inventory.sku_id,
            inventory.warehouse_id,
            exc.decision,
            exc.supplier_id,
            exc.reason,
        )
        return None

    except ComplianceServiceError as exc:
        logger.warning(
            "Automatic PO not created for %s at %s: "
            "Compliance check failed (%s). It will be retried "
            "on the next stock movement for this SKU.",
            inventory.sku_id,
            inventory.warehouse_id,
            exc,
        )
        return None


# =========================================================
# CREATE
# =========================================================


def create_inventory(
    db: Session,
    inventory,
):
    """
    Create one inventory record.

    The service returns the SQLAlchemy Inventory object.
    The route is responsible for building the response.
    """

    existing = get_inventory(
        db=db,
        sku_id=inventory.sku_id,
        warehouse_id=inventory.warehouse_id,
    )

    if existing:
        raise ValueError("Inventory already exists")

    # -----------------------------------------------------
    # MILESTONE 1:
    # A warehouse cannot be its own parent.
    # -----------------------------------------------------

    if (
        inventory.parent_warehouse_id
        and inventory.parent_warehouse_id == inventory.warehouse_id
    ):
        raise ValueError("parent_warehouse_id cannot be the warehouse itself")

    opening_qty = int(inventory.quantity_on_hand)
    if opening_qty > 0 and _product_tracks_expiry(db, inventory.sku_id):
        raise ValueError(
            "Initial stock for expiry-tracked products must be received via goods receipts with lot_number and expiry_date"
        )

    item = Inventory(
        sku_id=inventory.sku_id,
        product_name=inventory.product_name,
        warehouse_id=inventory.warehouse_id,
        category=inventory.category,
        quantity_on_hand=0,
        lead_time_days=inventory.lead_time_days,
        safety_stock=inventory.safety_stock,
        warehouse_type=inventory.warehouse_type,
        parent_warehouse_id=inventory.parent_warehouse_id,
    )

    db.add(item)

    try:
        db.flush()

        # -------------------------------------------------
        # MILESTONE 3 & R16-B10:
        # Opening stock gets a cost layer and an opening lot.
        # -------------------------------------------------

        if opening_qty > 0:
            add_unallocated_lot_stock(
                db=db,
                inventory=item,
                quantity=opening_qty,
                reason="opening_stock",
            )
            opening_unit_cost = inventory.unit_cost

            if opening_unit_cost is None:
                opening_unit_cost = latest_unit_cost(
                    db=db,
                    sku_id=item.sku_id,
                    warehouse_id=item.warehouse_id,
                )

            if opening_unit_cost is not None:
                add_cost_layer(
                    db=db,
                    sku_id=item.sku_id,
                    warehouse_id=item.warehouse_id,
                    category=item.category,
                    quantity=opening_qty,
                    unit_cost=opening_unit_cost,
                )

        # -------------------------------------------------
        # MILESTONE 2:
        # Validate reorder/demand logic before committing.
        #
        # This ensures invalid demand data cannot leave
        # behind a partially-created inventory record.
        # -------------------------------------------------

        try:
            generate_draft_po_if_required(
                db=db,
                inventory=item,
            )
        except ValueError as exc:
            message = str(exc)

            if "Negative demand" in message:
                raise

            # Supplier configuration may be missing.
            # Inventory creation should still succeed.
            pass

        check_and_record_low_stock(db=db, item=item)

        db.commit()
        db.refresh(item)
        invalidate_inventory_cache(item.sku_id, item.warehouse_id, version=item.version)

    except Exception:
        db.rollback()
        raise

    return item


# =========================================================
# GET ALL
# =========================================================


def get_all_inventory(
    db: Session,
):
    return db.query(Inventory).all()


# =========================================================
# GET SINGLE
# =========================================================


def get_inventory(
    db: Session,
    sku_id: str,
    warehouse_id: str,
):
    return (
        db.query(Inventory)
        .filter(
            Inventory.sku_id == sku_id,
            Inventory.warehouse_id == warehouse_id,
        )
        .first()
    )


# =========================================================
# UPDATE
# =========================================================


def update_inventory(
    db: Session,
    sku_id: str,
    warehouse_id: str,
    inventory: InventoryUpdate,
):
    item = (
        db.query(Inventory)
        .filter(
            Inventory.sku_id == sku_id,
            Inventory.warehouse_id == warehouse_id,
        )
        .with_for_update()
        .first()
    )

    if item is None:
        return None

    # -----------------------------------------------------
    # MILESTONE 4:
    # OPTIMISTIC LOCKING
    # -----------------------------------------------------

    if item.version != inventory.version:
        raise HTTPException(
            status_code=409,
            detail=(
                "Inventory record was modified by another user. "
                f"Current version is {item.version}, "
                f"but the request used version {inventory.version}. "
                "Refresh the inventory record and try again."
            ),
        )

    data = inventory.model_dump(
        exclude_unset=True,
        exclude={"version"},
    )

    # -----------------------------------------------------
    # MILESTONE 1:
    # Prevent self-parent configuration.
    # -----------------------------------------------------

    if data.get("parent_warehouse_id") == warehouse_id:
        raise HTTPException(
            status_code=400,
            detail=("parent_warehouse_id cannot be the warehouse itself"),
        )

    old_quantity = item.quantity_on_hand

    if "quantity_on_hand" in data:
        new_quantity = data["quantity_on_hand"]

        if new_quantity < 0:
            raise HTTPException(
                status_code=400,
                detail="Quantity cannot be negative",
            )
    else:
        new_quantity = old_quantity

    quantity_delta = new_quantity - old_quantity

    if quantity_delta < 0:
        from app.services.reservation_service import (
            expire_stale_reservations_for_inventory,
        )

        expire_stale_reservations_for_inventory(db=db, inventory=item)
        if new_quantity < int(item.reserved_quantity):
            raise HTTPException(
                status_code=409,
                detail="Cannot reduce quantity below reserved_quantity",
            )

    tracks_expiry = False
    cleaned_lot: str | None = None
    if quantity_delta > 0:
        tracks_expiry, cleaned_lot = validate_positive_lot_input(
            db=db,
            sku_id=sku_id,
            lot_number=inventory.lot_number,
            expiry_date=inventory.expiry_date,
        )

    # -----------------------------------------------------
    # Apply normal field updates.
    # -----------------------------------------------------

    for key, value in data.items():
        if key in {"quantity_on_hand", "lot_number", "expiry_date"}:
            continue
        setattr(
            item,
            key,
            value,
        )

    if quantity_delta < 0:
        try:
            consumed_lots = consume_lots_fefo(
                db=db,
                inventory=item,
                quantity=abs(quantity_delta),
                reason="inventory_update",
            )
        except InsufficientLotStockError as exc:
            raise HTTPException(
                status_code=409,
                detail=str(exc),
            ) from exc
        if consumed_lots is None:
            apply_stock_change(
                db=db,
                inventory=item,
                delta=quantity_delta,
                reason="inventory_update",
            )
    elif quantity_delta > 0:
        if (
            tracks_expiry
            or has_lots(db, sku_id, warehouse_id)
            or cleaned_lot is not None
            or inventory.expiry_date is not None
        ):
            add_unallocated_lot_stock(
                db=db,
                inventory=item,
                quantity=quantity_delta,
                reason="inventory_update",
                lot_number=cleaned_lot,
                expiry_date=inventory.expiry_date,
            )
        else:
            apply_stock_change(
                db=db,
                inventory=item,
                delta=quantity_delta,
                reason="inventory_update",
            )

    try:
        # -------------------------------------------------
        # MILESTONE 3:
        # Stock leaving the warehouse consumes FIFO layers.
        # -------------------------------------------------

        if quantity_delta < 0:
            quantity_removed = abs(quantity_delta)

            consumed = consume_cost_layers(
                db=db,
                sku_id=sku_id,
                warehouse_id=warehouse_id,
                quantity=quantity_removed,
            )

            consumed_quantity = sum(quantity for quantity, _unit_cost in consumed)

            if consumed_quantity != quantity_removed:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Insufficient cost-layer quantity "
                        f"for {sku_id}/{warehouse_id}. "
                        "Cannot decrease inventory without "
                        "matching cost layers."
                    ),
                )

        # -------------------------------------------------
        # MILESTONE 3:
        # Stock entering the warehouse gets a new layer.
        # -------------------------------------------------

        elif quantity_delta > 0:
            unit_cost = latest_unit_cost(
                db=db,
                sku_id=sku_id,
                warehouse_id=warehouse_id,
            )

            if unit_cost is not None:
                add_cost_layer(
                    db=db,
                    sku_id=sku_id,
                    warehouse_id=warehouse_id,
                    category=item.category,
                    quantity=quantity_delta,
                    unit_cost=unit_cost,
                )

        # -------------------------------------------------
        # MILESTONE 4:
        # Increment version after validations succeed.
        # -------------------------------------------------

        item.version += 1

        check_and_record_low_stock(db=db, item=item, previous_quantity=old_quantity)

        db.commit()
        db.refresh(item)
        invalidate_inventory_cache(item.sku_id, item.warehouse_id, version=item.version)

    except HTTPException:
        db.rollback()
        raise

    except Exception:
        db.rollback()
        raise

    # -----------------------------------------------------
    # MILESTONE 2:
    # Automatic draft PO generation after the inventory
    # update has successfully committed.
    #
    # This is intentionally outside the inventory transaction.
    # -----------------------------------------------------

    try:
        generate_draft_po_if_required(
            db=db,
            inventory=item,
        )
    except ValueError:
        # Inventory update must not fail only because a
        # supplier is unavailable or no supplier exists.
        pass

    return inventory_response(
        item,
        db,
    )


# =========================================================
# DELETE
# =========================================================


def delete_inventory(
    db: Session,
    sku_id: str,
    warehouse_id: str,
):
    # Lock and refresh the row so the closing entry uses the current quantity.
    item = (
        db.query(Inventory)
        .filter(Inventory.sku_id == sku_id, Inventory.warehouse_id == warehouse_id)
        .populate_existing()
        .with_for_update()
        .first()
    )

    if item is None:
        return False

    if int(item.quarantine_quantity or 0) > 0:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Cannot delete inventory for {sku_id}/{warehouse_id} while "
                f"{item.quarantine_quantity} units are in quarantine"
            ),
        )

    deleted_version = item.version

    try:
        # Always written, even at 0: reconciliation starts counting after it.
        apply_stock_change(
            db=db,
            inventory=item,
            delta=-int(item.quantity_on_hand),
            reason="inventory_deleted",
        )
        db.query(StockLot).filter(
            StockLot.sku_id == sku_id, StockLot.warehouse_id == warehouse_id
        ).delete(synchronize_session=False)
        db.delete(item)
        db.commit()
        # Fence above the last version so an in-flight read can't re-cache
        # the deleted row.
        invalidate_inventory_cache(sku_id, warehouse_id, version=deleted_version + 1)

    except Exception:
        db.rollback()
        raise

    return True


# =========================================================
# LOW STOCK
# =========================================================


def get_low_stock_items(
    db: Session,
):
    inventories = db.query(Inventory).all()

    if not inventories:
        return []

    context = build_reorder_context(
        db=db,
    )

    result = []

    for inventory in inventories:
        calculation = calculate_reorder_point(
            db=db,
            inventory=inventory,
            context=context,
        )

        reorder_point = calculation["reorder_point"]

        # At exactly ROP there is no reorder.
        if inventory.quantity_on_hand >= reorder_point:
            continue

        avg_demand = calculation["rolling_avg_demand"]

        urgency_score = calculate_urgency_score(
            quantity_on_hand=(inventory.quantity_on_hand),
            reorder_point=reorder_point,
            avg_daily_demand=avg_demand,
        )

        if urgency_score <= 1:
            urgency_days = 1

        elif urgency_score <= 3:
            urgency_days = 3

        else:
            urgency_days = 5

        result.append(
            {
                "sku_id": inventory.sku_id,
                "product_name": inventory.product_name,
                "warehouse_id": inventory.warehouse_id,
                "quantity_on_hand": (inventory.quantity_on_hand),
                "reorder_point": reorder_point,
                "urgency_days": urgency_days,
            }
        )

    return result


# =========================================================
# SINGLE SKU SIMULATION
# =========================================================


def simulate_demand_spike(
    db: Session,
    sku_id: str,
    warehouse_id: str,
    demand_spike_percent: float,
):
    inventory = get_inventory(
        db=db,
        sku_id=sku_id,
        warehouse_id=warehouse_id,
    )

    if inventory is None:
        return None

    calculation = calculate_reorder_point(
        db=db,
        inventory=inventory,
    )

    current_demand = calculation["rolling_avg_demand"]

    adjusted_safety_stock = calculation["adjusted_safety_stock"]

    new_demand = current_demand * (1 + demand_spike_percent / 100)

    new_reorder_point = int(
        new_demand * inventory.lead_time_days + adjusted_safety_stock
    )

    needs_reorder = inventory.quantity_on_hand < new_reorder_point

    suggested_order_qty = max(
        new_reorder_point - inventory.quantity_on_hand,
        0,
    )

    return {
        "sku_id": inventory.sku_id,
        "current_quantity": (inventory.quantity_on_hand),
        "new_reorder_point": new_reorder_point,
        "needs_reorder": needs_reorder,
        "suggested_order_qty": suggested_order_qty,
    }


# =========================================================
# BULK UPDATE
# =========================================================


def bulk_update_inventory(
    updates: list,
    db: Session,
):
    """
    Atomically update multiple inventory rows.

    PostgreSQL row-level locking prevents lost updates.
    Updates are locked in deterministic order to reduce
    deadlock risk.

    Cost layers are updated together with inventory quantity:
    - decrease -> consume FIFO layers
    - increase -> add a layer using latest known unit cost
    """

    updated_items = []
    previous_quantities: dict[tuple[str, str], int] = {}

    ordered_updates = sorted(
        updates,
        key=lambda update: (
            update.sku_id,
            update.warehouse_id,
        ),
    )

    try:
        for update in ordered_updates:
            item = (
                db.query(Inventory)
                .filter(
                    Inventory.sku_id == update.sku_id,
                    Inventory.warehouse_id == update.warehouse_id,
                )
                .with_for_update()
                .first()
            )

            if item is None:
                raise ValueError(
                    f"Inventory not found for {update.sku_id}/{update.warehouse_id}"
                )

            old_quantity = item.quantity_on_hand
            previous_quantities[(item.sku_id, item.warehouse_id)] = old_quantity

            new_quantity = old_quantity + update.quantity_delta

            if new_quantity < 0:
                raise ValueError(
                    "Inventory quantity cannot be "
                    "negative for "
                    f"{update.sku_id}/"
                    f"{update.warehouse_id}"
                )

            if update.quantity_delta < 0:
                from app.services.reservation_service import (
                    expire_stale_reservations_for_inventory,
                )

                expire_stale_reservations_for_inventory(db=db, inventory=item)
                if new_quantity < int(item.reserved_quantity):
                    raise ValueError(
                        "Insufficient available stock for "
                        f"{update.sku_id}/"
                        f"{update.warehouse_id}"
                    )

            tracks_expiry = False
            cleaned_lot: str | None = None
            if update.quantity_delta > 0:
                tracks_expiry, cleaned_lot = validate_positive_lot_input(
                    db=db,
                    sku_id=update.sku_id,
                    lot_number=update.lot_number,
                    expiry_date=update.expiry_date,
                )

            # -------------------------------------------------
            # MILESTONE 3:
            # Handle cost layers before changing quantity.
            # -------------------------------------------------

            if update.quantity_delta < 0:
                quantity_removed = abs(update.quantity_delta)

                consumed = consume_cost_layers(
                    db=db,
                    sku_id=update.sku_id,
                    warehouse_id=update.warehouse_id,
                    quantity=quantity_removed,
                )

                consumed_quantity = sum(quantity for quantity, _unit_cost in consumed)

                if consumed_quantity != quantity_removed:
                    raise ValueError(
                        "Insufficient cost-layer quantity "
                        "for "
                        f"{update.sku_id}/"
                        f"{update.warehouse_id}"
                    )

            elif update.quantity_delta > 0:
                unit_cost = latest_unit_cost(
                    db=db,
                    sku_id=update.sku_id,
                    warehouse_id=update.warehouse_id,
                )

                if unit_cost is not None:
                    add_cost_layer(
                        db=db,
                        sku_id=update.sku_id,
                        warehouse_id=update.warehouse_id,
                        category=item.category,
                        quantity=update.quantity_delta,
                        unit_cost=unit_cost,
                    )

            if update.quantity_delta < 0:
                try:
                    consumed_lots = consume_lots_fefo(
                        db=db,
                        inventory=item,
                        quantity=abs(update.quantity_delta),
                        reason="bulk_update",
                    )
                except InsufficientLotStockError as exc:
                    raise ValueError(str(exc)) from exc
                if consumed_lots is None:
                    apply_stock_change(
                        db=db,
                        inventory=item,
                        delta=update.quantity_delta,
                        reason="bulk_update",
                    )
            elif update.quantity_delta > 0:
                if (
                    tracks_expiry
                    or has_lots(db, update.sku_id, update.warehouse_id)
                    or cleaned_lot is not None
                    or update.expiry_date is not None
                ):
                    add_unallocated_lot_stock(
                        db=db,
                        inventory=item,
                        quantity=update.quantity_delta,
                        reason="bulk_update",
                        lot_number=cleaned_lot,
                        expiry_date=update.expiry_date,
                    )
                else:
                    apply_stock_change(
                        db=db,
                        inventory=item,
                        delta=update.quantity_delta,
                        reason="bulk_update",
                    )

            item.version += 1

            updated_items.append(item)

        for item in updated_items:
            prev_qty = previous_quantities.get((item.sku_id, item.warehouse_id))
            check_and_record_low_stock(db=db, item=item, previous_quantity=prev_qty)

        db.commit()

        for item in updated_items:
            db.refresh(item)
            invalidate_inventory_cache(
                item.sku_id, item.warehouse_id, version=item.version
            )

    except Exception:
        db.rollback()
        raise

    # -----------------------------------------------------
    # MILESTONE 2:
    # Generate draft POs only after the complete bulk
    # inventory transaction has succeeded.
    # -----------------------------------------------------

    for item in updated_items:
        try:
            generate_draft_po_if_required(
                db=db,
                inventory=item,
            )
        except ValueError:
            # Do not invalidate the successful bulk inventory
            # update because supplier data is unavailable.
            pass

    return updated_items


# =========================================================
# CSV BULK UPLOAD
# =========================================================


def bulk_upload_csv(
    db: Session,
    file: UploadFile,
):
    raw_content = file.file.read(MAX_UPLOAD_BYTES + 1)

    if len(raw_content) > MAX_UPLOAD_BYTES:
        raise ValueError("File is larger than the 5MB limit")

    if isinstance(raw_content, bytes):
        try:
            text_content = raw_content.decode("utf-8")

        except UnicodeDecodeError as exc:
            raise ValueError("File must be a UTF-8 encoded CSV") from exc
    else:
        text_content = str(raw_content)

    reader = csv.DictReader(io.StringIO(text_content))

    if reader.fieldnames is None:
        raise ValueError("CSV file is empty")

    missing_columns = [
        column for column in REQUIRED_CSV_COLUMNS if column not in reader.fieldnames
    ]

    if missing_columns:
        raise ValueError(
            "CSV is missing required column(s): " + ", ".join(missing_columns)
        )

    new_items = []
    seen_keys = set()

    for row_number, row in enumerate(
        reader,
        start=2,
    ):
        try:
            parsed = InventoryCreate.model_validate(
                {column: row[column] for column in REQUIRED_CSV_COLUMNS}
            )

        except ValidationError as exc:
            first = exc.errors()[0]

            field = first["loc"][0] if first["loc"] else "row"

            raise ValueError(f"Row {row_number}: {field} - {first['msg']}") from exc

        # -----------------------------------------------------
        # Prevent CSV self-parent records.
        # -----------------------------------------------------

        if (
            parsed.parent_warehouse_id
            and parsed.parent_warehouse_id == parsed.warehouse_id
        ):
            raise ValueError(
                f"Row {row_number}: parent_warehouse_id cannot be the warehouse itself"
            )

        key = (
            parsed.sku_id,
            parsed.warehouse_id,
        )

        if key in seen_keys:
            raise ValueError(
                f"Row {row_number}: duplicate entry "
                f"for {parsed.sku_id}/"
                f"{parsed.warehouse_id}"
            )

        seen_keys.add(key)

        existing = get_inventory(
            db=db,
            sku_id=parsed.sku_id,
            warehouse_id=parsed.warehouse_id,
        )

        if existing:
            continue

        new_items.append(
            Inventory(
                sku_id=parsed.sku_id,
                product_name=parsed.product_name,
                warehouse_id=parsed.warehouse_id,
                category=parsed.category,
                quantity_on_hand=(parsed.quantity_on_hand),
                lead_time_days=(parsed.lead_time_days),
                safety_stock=(parsed.safety_stock),
                warehouse_type=(parsed.warehouse_type),
                parent_warehouse_id=(parsed.parent_warehouse_id),
            )
        )

    try:
        db.add_all(new_items)
        db.commit()
        invalidate_inventory_cache()

    except Exception:
        db.rollback()
        raise

    # -----------------------------------------------------
    # MILESTONE 2:
    # Automatically generate draft POs for newly uploaded
    # inventory records that are already below ROP.
    # -----------------------------------------------------

    for item in new_items:
        try:
            generate_draft_po_if_required(
                db=db,
                inventory=item,
            )
        except ValueError:
            pass

    return {
        "message": "CSV uploaded successfully",
        "total_records": len(new_items),
    }


# =========================================================
# WHAT-IF SIMULATION
# =========================================================


def what_if_simulation(
    db: Session,
    spike_percent: float,
):
    """
    Simulate demand growth without modifying inventory.

    No purchase orders are created here because this is
    intentionally a read-only simulation.
    """

    inventories = db.query(Inventory).all()

    if not inventories:
        return {
            "spike_percent": spike_percent,
            "total_items": 0,
            "affected_items": 0,
            "total_suggested_order_qty": 0,
            "details": [],
        }

    context = build_reorder_context(
        db=db,
    )

    result = []

    for inventory in inventories:
        calculation = calculate_reorder_point(
            db=db,
            inventory=inventory,
            context=context,
        )

        current_demand = calculation["rolling_avg_demand"]

        adjusted_safety_stock = calculation["adjusted_safety_stock"]

        new_demand = current_demand * (1 + spike_percent / 100)

        new_reorder_point = int(
            new_demand * inventory.lead_time_days + adjusted_safety_stock
        )

        needs_reorder = inventory.quantity_on_hand < new_reorder_point

        suggested_order_qty = max(
            new_reorder_point - inventory.quantity_on_hand,
            0,
        )

        result.append(
            {
                "sku_id": inventory.sku_id,
                "current_quantity": (inventory.quantity_on_hand),
                "new_reorder_point": (new_reorder_point),
                "needs_reorder": needs_reorder,
                "suggested_order_qty": (suggested_order_qty),
            }
        )

    return {
        "spike_percent": spike_percent,
        "total_items": len(result),
        "affected_items": sum(1 for item in result if item["needs_reorder"]),
        "total_suggested_order_qty": sum(
            item["suggested_order_qty"] for item in result
        ),
        "details": result,
    }


def decrement_stock(
    db: Session,
    *,
    sku_id: str,
    warehouse_id: str,
    quantity: int,
) -> Inventory:
    """
    Decrement stock for a SKU/warehouse under row lock: expires stale holds,
    consumes FIFO cost layers, consumes lots FEFO (or legacy stock when no lots
    exist for non-expiry products), increments version, records low-stock event,
    and triggers automatic draft PO check after commit.
    """
    from app.services.reservation_service import (
        InsufficientAvailableStockError,
        ensure_available_stock,
    )

    if quantity <= 0:
        raise HTTPException(
            status_code=400,
            detail="Quantity must be greater than zero",
        )

    try:
        item = (
            db.query(Inventory)
            .filter(
                Inventory.sku_id == sku_id,
                Inventory.warehouse_id == warehouse_id,
            )
            .with_for_update()
            .first()
        )
        if item is None:
            raise HTTPException(status_code=404, detail="Inventory not found")

        try:
            ensure_available_stock(db=db, inventory=item, quantity=quantity)
        except InsufficientAvailableStockError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        consumed_layers = consume_cost_layers(
            db=db,
            sku_id=sku_id,
            warehouse_id=warehouse_id,
            quantity=quantity,
        )
        consumed_quantity = sum(
            layer_quantity for layer_quantity, _unit_cost in consumed_layers
        )
        uncosted_quantity = quantity - consumed_quantity
        if uncosted_quantity > 0:
            logger.warning(
                "Decrement of %s units of %s at %s exceeded available cost layers "
                "by %s units; valuation for this SKU is incomplete until stock is "
                "received against a PO.",
                quantity,
                sku_id,
                warehouse_id,
                uncosted_quantity,
            )

        old_quantity = int(item.quantity_on_hand)
        try:
            consumed_lots = consume_lots_fefo(
                db=db,
                inventory=item,
                quantity=quantity,
                reason="decrement",
            )
        except InsufficientLotStockError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        if consumed_lots is None:
            apply_stock_change(
                db=db,
                inventory=item,
                delta=-quantity,
                reason="decrement",
            )

        item.version += 1
        check_and_record_low_stock(db=db, item=item, previous_quantity=old_quantity)

        db.commit()
        db.refresh(item)
        invalidate_inventory_cache(sku_id, warehouse_id, version=item.version)

        try:
            generate_draft_po_if_required(db=db, inventory=item)
        except ValueError:
            pass

        return item
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
