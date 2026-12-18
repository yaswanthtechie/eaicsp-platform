from sqlalchemy.orm import Session

from app.models.inventory import Inventory
from app.services.lot_service import (
    InsufficientLotStockError,
    add_unallocated_lot_stock,
    consume_lots_fefo,
    has_lots,
)
from app.services.stock_ledger_service import apply_stock_change
from app.services.valuation_service import (
    add_cost_layer,
    consume_cost_layers,
)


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


def get_parent_warehouse(
    db: Session,
    sku_id: str,
    warehouse_id: str,
):
    current = get_inventory(
        db=db,
        sku_id=sku_id,
        warehouse_id=warehouse_id,
    )

    if current is None:
        return None

    if not current.parent_warehouse_id:
        return None

    return get_inventory(
        db=db,
        sku_id=sku_id,
        warehouse_id=current.parent_warehouse_id,
    )


def transfer_stock(
    db: Session,
    sku_id: str,
    source_warehouse_id: str,
    destination_warehouse_id: str,
    quantity: int,
):
    if quantity <= 0:
        raise ValueError("Transfer quantity must be greater than zero")

    if source_warehouse_id == destination_warehouse_id:
        raise ValueError("Source and destination warehouses cannot be the same")

    source = (
        db.query(Inventory)
        .filter(
            Inventory.sku_id == sku_id,
            Inventory.warehouse_id == source_warehouse_id,
        )
        .with_for_update()
        .first()
    )

    destination = (
        db.query(Inventory)
        .filter(
            Inventory.sku_id == sku_id,
            Inventory.warehouse_id == destination_warehouse_id,
        )
        .with_for_update()
        .first()
    )

    if source is None:
        raise ValueError(f"Source inventory not found: {sku_id}/{source_warehouse_id}")

    if destination is None:
        raise ValueError(
            f"Destination inventory not found: {sku_id}/{destination_warehouse_id}"
        )

    from app.services.reservation_service import (
        expire_stale_reservations_for_inventory,
    )

    expire_stale_reservations_for_inventory(db=db, inventory=source)

    if source.available_quantity < quantity:
        raise ValueError(
            f"Insufficient available stock in source warehouse: {source_warehouse_id}"
        )

    # -----------------------------------------------------
    # M3 COST LAYERS
    #
    # Remove the transferred quantity from the source
    # using FIFO and create matching cost layers at the
    # destination.
    # -----------------------------------------------------

    consumed_layers = consume_cost_layers(
        db=db,
        sku_id=sku_id,
        warehouse_id=source_warehouse_id,
        quantity=quantity,
    )

    consumed_quantity = sum(
        layer_quantity for layer_quantity, _unit_cost in consumed_layers
    )

    if consumed_quantity < quantity:
        raise ValueError(
            "Insufficient cost-layer quantity "
            f"for source warehouse: {source_warehouse_id}"
        )

    transfer_ref = f"{source_warehouse_id}->{destination_warehouse_id}"
    if has_lots(db, sku_id, source_warehouse_id):
        try:
            consumed_lots = consume_lots_fefo(
                db=db,
                inventory=source,
                quantity=quantity,
                reason="transfer_out",
                reference=transfer_ref,
            )
        except InsufficientLotStockError as exc:
            raise ValueError(str(exc)) from exc
        if consumed_lots is not None:
            for src_lot, taken_qty in consumed_lots:
                add_unallocated_lot_stock(
                    db=db,
                    inventory=destination,
                    quantity=taken_qty,
                    reason="transfer_in",
                    reference=transfer_ref,
                    lot_number=src_lot.lot_number,
                    expiry_date=src_lot.expiry_date,
                )
    else:
        apply_stock_change(
            db=db,
            inventory=source,
            delta=-quantity,
            reason="transfer_out",
            reference=transfer_ref,
        )
        apply_stock_change(
            db=db,
            inventory=destination,
            delta=quantity,
            reason="transfer_in",
            reference=transfer_ref,
        )

    # A transfer changes stock in both warehouses: both are new versions.
    source.version += 1
    destination.version += 1

    # Preserve the source FIFO costs at the destination.
    for layer_quantity, unit_cost in consumed_layers:
        add_cost_layer(
            db=db,
            sku_id=sku_id,
            warehouse_id=destination_warehouse_id,
            category=destination.category,
            quantity=layer_quantity,
            unit_cost=unit_cost,
        )


def create_supplier_po(
    sku_id: str,
    warehouse_id: str,
    quantity: int,
):
    if quantity <= 0:
        return None

    return {
        "sku_id": sku_id,
        "warehouse_id": warehouse_id,
        "quantity": quantity,
        "status": "supplier_required",
    }


def fulfill_shortage(
    db: Session,
    sku_id: str,
    warehouse_id: str,
    required_quantity: int,
):
    if required_quantity <= 0:
        raise ValueError("Required quantity must be greater than zero")

    local = get_inventory(
        db=db,
        sku_id=sku_id,
        warehouse_id=warehouse_id,
    )

    if local is None:
        raise ValueError(f"Inventory not found: {sku_id}/{warehouse_id}")

    if local.quantity_on_hand >= required_quantity:
        return {
            "status": "sufficient_stock",
            "sku_id": sku_id,
            "warehouse_id": warehouse_id,
            "required_quantity": required_quantity,
            "transferred_quantity": 0,
            "supplier_quantity": 0,
            "transfers": [],
            "supplier_po": None,
        }

    shortage = required_quantity - local.quantity_on_hand

    transfers = []

    # -----------------------------------------------------
    # M1 MULTI-ECHELON TRAVERSAL
    #
    # Keep track of every warehouse visited.
    # This prevents an infinite loop such as:
    #
    # WH-A -> WH-B -> WH-A -> WH-B ...
    # -----------------------------------------------------

    current_warehouse_id = warehouse_id

    visited_warehouse_ids = {warehouse_id}

    while shortage > 0:
        parent = get_parent_warehouse(
            db=db,
            sku_id=sku_id,
            warehouse_id=current_warehouse_id,
        )

        if parent is None:
            break

        # -------------------------------------------------
        # CYCLE DETECTION
        # -------------------------------------------------

        if parent.warehouse_id in visited_warehouse_ids:
            raise ValueError(
                "Warehouse hierarchy contains a cycle at "
                f"{parent.warehouse_id}. "
                "Fix parent_warehouse_id "
                "for this SKU before requesting fulfilment."
            )

        visited_warehouse_ids.add(parent.warehouse_id)

        available_stock = max(
            parent.quantity_on_hand,
            0,
        )

        transfer_quantity = min(
            shortage,
            available_stock,
        )

        if transfer_quantity > 0:
            transfer_stock(
                db=db,
                sku_id=sku_id,
                source_warehouse_id=parent.warehouse_id,
                destination_warehouse_id=warehouse_id,
                quantity=transfer_quantity,
            )

            transfers.append(
                {
                    "from_warehouse": parent.warehouse_id,
                    "to_warehouse": warehouse_id,
                    "quantity": transfer_quantity,
                }
            )

            shortage -= transfer_quantity

        # Continue searching from the parent warehouse.
        current_warehouse_id = parent.warehouse_id

    # -----------------------------------------------------
    # REMAINING SHORTAGE
    #
    # Anything that could not be fulfilled by the
    # warehouse hierarchy becomes supplier quantity.
    # -----------------------------------------------------

    supplier_quantity = shortage

    supplier_po = create_supplier_po(
        sku_id=sku_id,
        warehouse_id=warehouse_id,
        quantity=supplier_quantity,
    )

    transferred_quantity = sum(transfer["quantity"] for transfer in transfers)

    # -----------------------------------------------------
    # COMMIT THE COMPLETE NETWORK OPERATION
    # -----------------------------------------------------

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

    # Invalidate cache for destination and all source warehouses involved,
    # passing each row's committed version to the cache fence.
    from app.services.cache_service import invalidate_inventory_cache

    for touched_warehouse in {warehouse_id, *(t["from_warehouse"] for t in transfers)}:
        touched = get_inventory(db=db, sku_id=sku_id, warehouse_id=touched_warehouse)
        invalidate_inventory_cache(
            sku_id,
            touched_warehouse,
            version=touched.version if touched is not None else None,
        )

    if supplier_quantity > 0:
        fulfillment_status = "supplier_required"
    else:
        fulfillment_status = "fulfilled_from_network"

    return {
        "status": fulfillment_status,
        "sku_id": sku_id,
        "warehouse_id": warehouse_id,
        "required_quantity": required_quantity,
        "transferred_quantity": transferred_quantity,
        "supplier_quantity": supplier_quantity,
        "transfers": transfers,
        "supplier_po": supplier_po,
    }
