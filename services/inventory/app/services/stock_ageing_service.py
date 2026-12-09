from datetime import date
from typing import Any, Literal, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.inventory import Inventory
from app.models.product import Product
from app.models.sales_history import SalesHistory
from app.services.reorder_service import build_reorder_context, calculate_reorder_point
from app.services.transfer_recommendation_service import find_configured_lane
from app.services.transfer_service import find_transfer_suggestion

AgeingRecommendation = Literal["transfer", "stop_reordering", "review"]


def classify_ageing_bucket(days_since_last_sale: Optional[int]) -> str:
    """Map days since last sale to the configured ageing bucket."""
    buckets = settings.STOCK_AGEING_BUCKETS
    if days_since_last_sale is None:
        return str(buckets[-1]["name"])

    for bucket in buckets:
        min_days = int(bucket["min_days"])
        max_days = bucket.get("max_days")
        if max_days is None:
            if days_since_last_sale >= min_days:
                return str(bucket["name"])
        elif min_days <= days_since_last_sale <= int(max_days):
            return str(bucket["name"])

    return str(buckets[-1]["name"])


def _find_transfer_target(
    *,
    db: Session,
    source_inv: Inventory,
    same_sku_inventories: list[Inventory],
    context: dict[str, Any],
) -> Optional[str]:
    """
    Return a destination warehouse_id that actively sells the SKU and can
    receive a transfer from source_inv using the existing transfer logic.
    """
    for candidate in same_sku_inventories:
        if candidate.warehouse_id == source_inv.warehouse_id:
            continue

        candidate_demand = float(
            context["demand"].get((source_inv.sku_id, candidate.warehouse_id), 0.0)
            or 0.0
        )
        if candidate_demand <= 0:
            continue

        lane = find_configured_lane(
            from_warehouse=source_inv.warehouse_id,
            to_warehouse=candidate.warehouse_id,
        )
        if lane is not None:
            return candidate.warehouse_id

        calc = calculate_reorder_point(
            db=db,
            inventory=candidate,
            context=context,
        )
        suggestion = find_transfer_suggestion(
            db=db,
            destination=candidate,
            destination_reorder_point=int(calc["reorder_point"]),
            context=context,
        )
        if (
            suggestion is not None
            and suggestion.get("source_warehouse") == source_inv.warehouse_id
        ):
            return candidate.warehouse_id

    return None


def _build_recommendation(
    *,
    db: Session,
    inv: Inventory,
    bucket: str,
    is_dead_stock: bool,
    days_since_last_sale: Optional[int],
    same_sku_inventories: list[Inventory],
    context: dict[str, Any],
) -> tuple[Optional[AgeingRecommendation], Optional[str]]:
    qty = int(inv.quantity_on_hand)
    first_bucket = str(settings.STOCK_AGEING_BUCKETS[0]["name"])
    is_flagged = qty > 0 and (is_dead_stock or bucket != first_bucket)
    if not is_flagged:
        return None, None

    target_wh = _find_transfer_target(
        db=db,
        source_inv=inv,
        same_sku_inventories=same_sku_inventories,
        context=context,
    )
    if target_wh is not None:
        target_demand = float(
            context["demand"].get((inv.sku_id, target_wh), 0.0) or 0.0
        )
        return (
            "transfer",
            f"Warehouse {target_wh} has active demand ({target_demand:.1f}/day); "
            f"transfer stock from {inv.warehouse_id}.",
        )

    if is_dead_stock:
        age_desc = (
            f"No sales in {days_since_last_sale} days"
            if days_since_last_sale is not None
            else "No recorded sales"
        )
        return (
            "stop_reordering",
            f"{age_desc} (threshold {settings.DEAD_STOCK_DAYS_THRESHOLD} days); "
            f"stop reordering and clear {qty} on-hand units.",
        )

    return (
        "review",
        f"Slow-moving stock in {bucket} bucket ({days_since_last_sale} days since last sale); "
        "review pricing or promotion.",
    )


def get_stock_ageing_report(
    *,
    db: Session,
    warehouse_id: Optional[str] = None,
    bucket: Optional[str] = None,
    dead_stock_only: bool = False,
    limit: int = 50,
    offset: int = 0,
    as_of_date: Optional[date] = None,
) -> dict[str, Any]:
    """
    Build the stock ageing and dead-stock report with bucket totals and recommendations.
    """
    today = as_of_date or date.today()
    inventories = db.query(Inventory).all()
    products_by_sku = {p.sku_id: p for p in db.query(Product).all()}

    last_sale_rows = (
        db.query(
            SalesHistory.sku_id,
            SalesHistory.warehouse_id,
            func.max(SalesHistory.sale_date),
        )
        .filter(SalesHistory.quantity_sold > 0)
        .group_by(SalesHistory.sku_id, SalesHistory.warehouse_id)
        .all()
    )
    last_sale_by_pair: dict[tuple[str, str], date] = {
        (sku, wh): max_dt for sku, wh, max_dt in last_sale_rows if max_dt is not None
    }

    context = build_reorder_context(db=db)
    inventory_by_sku: dict[str, list[Inventory]] = context["inventory_by_sku"]

    bucket_names = [str(b["name"]) for b in settings.STOCK_AGEING_BUCKETS]
    if bucket is not None and bucket not in bucket_names:
        raise ValueError(
            f"Invalid ageing bucket {bucket!r}. Must be one of: {', '.join(bucket_names)}"
        )

    matched_items: list[dict[str, Any]] = []
    totals_map: dict[str, dict[str, Any]] = {
        name: {
            "bucket": name,
            "item_count": 0,
            "total_units": 0,
            "total_value": 0.0,
            "missing_cost_count": 0,
        }
        for name in bucket_names
    }
    missing_cost_count = 0
    dead_stock_count = 0

    for inv in inventories:
        if warehouse_id is not None and inv.warehouse_id != warehouse_id:
            continue

        qty = int(inv.quantity_on_hand)
        last_sale_dt = last_sale_by_pair.get((inv.sku_id, inv.warehouse_id))
        days_since = (
            max(0, (today - last_sale_dt).days) if last_sale_dt is not None else None
        )
        item_bucket = classify_ageing_bucket(days_since)
        is_dead = qty > 0 and (
            days_since is None or days_since >= settings.DEAD_STOCK_DAYS_THRESHOLD
        )

        if bucket is not None and item_bucket != bucket:
            continue
        if dead_stock_only and not is_dead:
            continue

        prod = products_by_sku.get(inv.sku_id)
        unit_cost = (
            round(float(prod.unit_cost), 2)
            if prod is not None
            and prod.unit_cost is not None
            and float(prod.unit_cost) > 0
            else None
        )
        stock_value = round(qty * unit_cost, 2) if unit_cost is not None else None

        avg_demand = float(
            context["demand"].get((inv.sku_id, inv.warehouse_id), 0.0) or 0.0
        )
        stock_cover_days = round(qty / avg_demand, 2) if avg_demand > 0 else None

        rec_action, rec_reason = _build_recommendation(
            db=db,
            inv=inv,
            bucket=item_bucket,
            is_dead_stock=is_dead,
            days_since_last_sale=days_since,
            same_sku_inventories=inventory_by_sku.get(inv.sku_id, []),
            context=context,
        )

        b_total = totals_map[item_bucket]
        b_total["item_count"] += 1
        b_total["total_units"] += qty
        if stock_value is not None:
            b_total["total_value"] = round(b_total["total_value"] + stock_value, 2)
        else:
            b_total["missing_cost_count"] += 1
            missing_cost_count += 1

        if is_dead:
            dead_stock_count += 1

        matched_items.append(
            {
                "sku_id": inv.sku_id,
                "product_name": inv.product_name,
                "warehouse_id": inv.warehouse_id,
                "quantity_on_hand": qty,
                "unit_cost": unit_cost,
                "stock_value": stock_value,
                "last_sale_date": last_sale_dt,
                "days_since_last_sale": days_since,
                "stock_cover_days": stock_cover_days,
                "bucket": item_bucket,
                "is_dead_stock": is_dead,
                "recommendation": rec_action,
                "recommendation_reason": rec_reason,
            }
        )

    matched_items.sort(
        key=lambda r: (
            not r["is_dead_stock"],
            -(
                r["days_since_last_sale"]
                if r["days_since_last_sale"] is not None
                else 10**9
            ),
            r["sku_id"],
            r["warehouse_id"],
        )
    )

    total = len(matched_items)
    paginated = matched_items[offset : offset + limit]

    return {
        "items": paginated,
        "total": total,
        "limit": limit,
        "offset": offset,
        "bucket_totals": [totals_map[name] for name in bucket_names],
        "missing_cost_count": missing_cost_count,
        "dead_stock_count": dead_stock_count,
    }
