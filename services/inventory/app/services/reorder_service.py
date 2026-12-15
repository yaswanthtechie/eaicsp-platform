from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.inventory import Inventory
from app.models.product import Product
from app.models.supplier import Supplier, SupplierLeadTime
from app.services import demand_service
from app.services.abc_service import (
    calculate_tier_safety_stock,
    classify_skus,
)
from app.services.lead_time_service import resolve_sku_lead_time
from app.services.safety_stock_service import (
    calculate_service_level_safety_stock,
    classify_abc_by_revenue,
    classify_all_skus_by_revenue,
)

ROLLING_WINDOW_DAYS = 30


def build_reorder_context(
    db: Session,
    demand_days: int = ROLLING_WINDOW_DAYS,
):
    inventories = db.query(Inventory).all()

    inventory_by_sku: dict[str, list[Inventory]] = {}

    for item in inventories:
        inventory_by_sku.setdefault(
            item.sku_id,
            [],
        ).append(item)

    demand = demand_service.calculate_rolling_average_demand_all(
        db=db,
        days=demand_days,
    )

    classifications = classify_skus(db)
    revenue_classifications = (
        classify_all_skus_by_revenue(db) if settings.USE_DYNAMIC_SAFETY_STOCK else {}
    )

    products_by_sku = {p.sku_id: p for p in db.query(Product).all()}
    all_suppliers = db.query(Supplier).order_by(Supplier.unit_cost.asc()).all()
    suppliers_by_id = {s.supplier_id: s for s in all_suppliers}
    cheapest_supplier_by_sku: dict[str, Supplier] = {}
    for s in all_suppliers:
        cheapest_supplier_by_sku.setdefault(s.sku_id, s)
    lead_times_by_pair = {
        (lt.supplier_id, lt.sku_id): lt for lt in db.query(SupplierLeadTime).all()
    }

    return {
        "demand": demand,
        "classifications": classifications,
        "revenue_classifications": revenue_classifications,
        "inventory_by_sku": inventory_by_sku,
        "demand_days": demand_days,
        "products_by_sku": products_by_sku,
        "suppliers_by_id": suppliers_by_id,
        "cheapest_supplier_by_sku": cheapest_supplier_by_sku,
        "lead_times_by_pair": lead_times_by_pair,
    }


def calculate_reorder_point(
    db: Session,
    inventory,
    demand_days: int = ROLLING_WINDOW_DAYS,
    context=None,
):
    def get_value(obj, name):

        if hasattr(obj, name):
            return getattr(obj, name)

        if hasattr(obj, "model_dump"):
            data = obj.model_dump()

            if name in data:
                return data[name]

        if isinstance(obj, dict):
            if name in obj:
                return obj[name]

        raise TypeError(
            f"calculate_reorder_point() requires inventory data containing '{name}'"
        )

    sku_id = get_value(
        inventory,
        "sku_id",
    )

    warehouse_id = get_value(
        inventory,
        "warehouse_id",
    )

    quantity_on_hand = get_value(
        inventory,
        "quantity_on_hand",
    )

    lead_time_days = get_value(
        inventory,
        "lead_time_days",
    )

    safety_stock = get_value(
        inventory,
        "safety_stock",
    )

    if quantity_on_hand < 0:
        raise ValueError("Quantity cannot be negative")

    if lead_time_days < 0:
        raise ValueError("Lead time cannot be negative")

    if safety_stock < 0:
        raise ValueError("Safety stock cannot be negative")

    key = (
        sku_id,
        warehouse_id,
    )

    if context is None:
        rolling_avg_demand = demand_service.calculate_rolling_average_demand(
            db=db,
            sku_id=sku_id,
            warehouse_id=warehouse_id,
            days=demand_days,
        )

    else:
        rolling_avg_demand = context["demand"].get(
            key,
            0.0,
        )

    if rolling_avg_demand is None:
        rolling_avg_demand = 0.0

    if rolling_avg_demand < 0:
        raise ValueError("Demand cannot be negative")

    if context is None:
        classifications = classify_skus(db)
    else:
        classifications = context["classifications"]

    classification = classifications.get(key)
    abc_tier = classification["abc_tier"] if classification else "C"

    if settings.USE_DYNAMIC_SAFETY_STOCK:
        if context is not None and "revenue_classifications" in context:
            revenue_abc = context["revenue_classifications"].get(sku_id)
        else:
            revenue_abc = None

        if revenue_abc is None:
            revenue_abc = classify_abc_by_revenue(db=db, sku_id=sku_id)

        dynamic_result = calculate_service_level_safety_stock(
            db=db,
            sku_id=sku_id,
            warehouse_id=warehouse_id,
            base_safety_stock=safety_stock,
            abc_class=revenue_abc,
            fallback_abc_tier=abc_tier,
        )
        adjusted_safety_stock = dynamic_result["safety_stock"]
    else:
        adjusted_safety_stock = calculate_tier_safety_stock(
            base_safety_stock=safety_stock,
            abc_tier=abc_tier,
        )

    lt_resolution = resolve_sku_lead_time(
        db=db,
        sku_id=sku_id,
        fallback_lead_time_days=int(lead_time_days),
        products_by_sku=context.get("products_by_sku") if context else None,
        suppliers_by_id=context.get("suppliers_by_id") if context else None,
        cheapest_supplier_by_sku=(
            context.get("cheapest_supplier_by_sku") if context else None
        ),
        lead_times_by_pair=context.get("lead_times_by_pair") if context else None,
    )
    effective_lead_time_days = lt_resolution.lead_time_days

    stored_rop = None
    if hasattr(inventory, "reorder_point"):
        stored_rop = inventory.reorder_point
    elif isinstance(inventory, dict):
        stored_rop = inventory.get("reorder_point")

    if stored_rop is not None:
        reorder_point = int(stored_rop)
    else:
        reorder_point = int(
            rolling_avg_demand * effective_lead_time_days + adjusted_safety_stock
        )

    return {
        "reorder_point": reorder_point,
        "rolling_avg_demand": rolling_avg_demand,
        "abc_tier": abc_tier,
        "adjusted_safety_stock": adjusted_safety_stock,
        "lead_time_days": effective_lead_time_days,
        "lead_time_source": lt_resolution.lead_time_source,
    }


def calculate_urgency_score(
    quantity_on_hand: int,
    reorder_point: int,
    avg_daily_demand: float,
):
    if quantity_on_hand < 0:
        raise ValueError("Quantity cannot be negative")

    if reorder_point < 0:
        raise ValueError("Reorder point cannot be negative")

    if avg_daily_demand < 0:
        raise ValueError("Demand cannot be negative")

    if quantity_on_hand >= reorder_point:
        return 0.0

    shortage = reorder_point - quantity_on_hand

    if avg_daily_demand == 0:
        return float(shortage)

    return round(
        shortage / avg_daily_demand,
        2,
    )


def get_reorder_plan(
    db: Session,
    warehouse_id: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> list[dict]:
    """
    Compute sorted reorder-plan entries for items below reorder point,
    optionally filtered by warehouse_id and paginated.
    """
    from app.services.transfer_service import find_transfer_suggestion

    inv_query = db.query(Inventory)
    if warehouse_id is not None:
        inv_query = inv_query.filter(Inventory.warehouse_id == warehouse_id)
    inventories = inv_query.all()

    context = build_reorder_context(db=db)
    result: list[dict] = []

    for inventory in inventories:
        calculation = calculate_reorder_point(
            db=db,
            inventory=inventory,
            context=context,
        )
        reorder_point = calculation["reorder_point"]
        if inventory.quantity_on_hand >= reorder_point:
            continue

        avg_demand = calculation["rolling_avg_demand"]
        urgency_score = calculate_urgency_score(
            quantity_on_hand=int(inventory.quantity_on_hand),
            reorder_point=reorder_point,
            avg_daily_demand=avg_demand,
        )
        transfer = find_transfer_suggestion(
            db=db,
            destination=inventory,
            destination_reorder_point=reorder_point,
            context=context,
        )
        result.append(
            {
                "sku_id": inventory.sku_id,
                "product_name": inventory.product_name,
                "warehouse_id": inventory.warehouse_id,
                "quantity_on_hand": int(inventory.quantity_on_hand),
                "reorder_point": reorder_point,
                "urgency_score": urgency_score,
                "rolling_avg_demand": avg_demand,
                "abc_tier": calculation["abc_tier"],
                "adjusted_safety_stock": calculation["adjusted_safety_stock"],
                "lead_time_days": calculation["lead_time_days"],
                "lead_time_source": calculation["lead_time_source"],
                "transfer_suggestion": transfer,
            }
        )

    result.sort(key=lambda item: item["urgency_score"], reverse=True)
    if limit is not None:
        return result[offset : offset + limit]
    if offset > 0:
        return result[offset:]
    return result
