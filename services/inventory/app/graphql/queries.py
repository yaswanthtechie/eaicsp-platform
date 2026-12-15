from typing import Optional

import strawberry
from sqlalchemy.orm import Session

from app.graphql.context import require_graphql_read
from app.graphql.types import (
    Product,
    PurchaseOrder,
    ReorderRecommendation,
    StockAgeing,
    StockLedgerEntry,
    StockLevel,
    TransferSuggestion,
    Warehouse,
)
from app.models.inventory import Inventory as InventoryModel
from app.models.product import Product as ProductModel
from app.models.purchase_order import PurchaseOrder as PurchaseOrderModel
from app.models.warehouse import Warehouse as WarehouseModel
from app.services.reorder_service import get_reorder_plan
from app.services.stock_ageing_service import get_stock_ageing_report
from app.services.stock_ledger_service import get_stock_ledger


def _clamp_pagination(limit: int, offset: int) -> tuple[int, int]:
    return max(1, min(limit, 500)), max(0, offset)


@strawberry.type
class Query:
    @strawberry.field
    def products(
        self,
        info: strawberry.Info,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Product]:
        require_graphql_read(info.context["user"])
        db: Session = info.context["db"]
        lim, off = _clamp_pagination(limit, offset)
        rows = (
            db.query(ProductModel)
            .order_by(ProductModel.sku_id.asc())
            .offset(off)
            .limit(lim)
            .all()
        )
        return [Product.from_model(r) for r in rows]

    @strawberry.field
    def warehouses(
        self,
        info: strawberry.Info,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Warehouse]:
        require_graphql_read(info.context["user"])
        db: Session = info.context["db"]
        lim, off = _clamp_pagination(limit, offset)
        rows = (
            db.query(WarehouseModel)
            .order_by(WarehouseModel.warehouse_id.asc())
            .offset(off)
            .limit(lim)
            .all()
        )
        return [Warehouse.from_model(r) for r in rows]

    @strawberry.field
    def stock_levels(
        self,
        info: strawberry.Info,
        warehouse_id: Optional[str] = None,
        sku_ids: Optional[list[str]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[StockLevel]:
        require_graphql_read(info.context["user"])
        db: Session = info.context["db"]
        lim, off = _clamp_pagination(limit, offset)
        query = db.query(InventoryModel)
        if warehouse_id is not None:
            query = query.filter(InventoryModel.warehouse_id == warehouse_id)
        if sku_ids is not None:
            if not sku_ids:
                return []
            query = query.filter(InventoryModel.sku_id.in_(sku_ids))
        rows = (
            query.order_by(
                InventoryModel.sku_id.asc(), InventoryModel.warehouse_id.asc()
            )
            .offset(off)
            .limit(lim)
            .all()
        )
        return [StockLevel.from_model(r) for r in rows]

    @strawberry.field
    def purchase_orders(
        self,
        info: strawberry.Info,
        status: Optional[str] = None,
        supplier_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[PurchaseOrder]:
        require_graphql_read(info.context["user"])
        db: Session = info.context["db"]
        lim, off = _clamp_pagination(limit, offset)
        query = db.query(PurchaseOrderModel)
        if status is not None:
            query = query.filter(PurchaseOrderModel.status == status)
        if supplier_id is not None:
            query = query.filter(PurchaseOrderModel.supplier_id == supplier_id)
        rows = (
            query.order_by(PurchaseOrderModel.created_at.desc())
            .offset(off)
            .limit(lim)
            .all()
        )
        return [PurchaseOrder.from_model(r) for r in rows]

    @strawberry.field
    def reorder_plan(
        self,
        info: strawberry.Info,
        warehouse_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ReorderRecommendation]:
        require_graphql_read(info.context["user"])
        db: Session = info.context["db"]
        lim, off = _clamp_pagination(limit, offset)
        entries = get_reorder_plan(
            db=db,
            warehouse_id=warehouse_id,
            limit=lim,
            offset=off,
        )
        return [
            ReorderRecommendation(
                sku_id=e["sku_id"],
                product_name=e["product_name"],
                warehouse_id=e["warehouse_id"],
                quantity_on_hand=e["quantity_on_hand"],
                reorder_point=e["reorder_point"],
                urgency_score=e["urgency_score"],
                rolling_avg_demand=e["rolling_avg_demand"],
                abc_tier=e["abc_tier"],
                adjusted_safety_stock=e["adjusted_safety_stock"],
                lead_time_days=e["lead_time_days"],
                lead_time_source=e["lead_time_source"],
                transfer_suggestion=(
                    TransferSuggestion(**e["transfer_suggestion"])
                    if e.get("transfer_suggestion") is not None
                    else None
                ),
            )
            for e in entries
        ]

    @strawberry.field
    def stock_ageing(
        self,
        info: strawberry.Info,
        bucket: Optional[str] = None,
        warehouse_id: Optional[str] = None,
        dead_stock_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> list[StockAgeing]:
        require_graphql_read(info.context["user"])
        db: Session = info.context["db"]
        lim, off = _clamp_pagination(limit, offset)
        report = get_stock_ageing_report(
            db=db,
            warehouse_id=warehouse_id,
            bucket=bucket,
            dead_stock_only=dead_stock_only,
            limit=lim,
            offset=off,
        )
        return [
            StockAgeing(
                sku_id=item["sku_id"],
                product_name=item["product_name"],
                warehouse_id=item["warehouse_id"],
                quantity_on_hand=item["quantity_on_hand"],
                last_sale_date=item["last_sale_date"],
                days_since_last_sale=item["days_since_last_sale"],
                stock_cover_days=item["stock_cover_days"],
                bucket=item["bucket"],
                is_dead_stock=item["is_dead_stock"],
                recommendation=item["recommendation"],
                recommendation_reason=item["recommendation_reason"],
                _unit_cost=item["unit_cost"],
                _stock_value=item["stock_value"],
            )
            for item in report["items"]
        ]

    @strawberry.field
    def stock_ledger(
        self,
        info: strawberry.Info,
        sku_id: str,
        warehouse_id: str,
        limit: int = 50,
        offset: int = 0,
    ) -> list[StockLedgerEntry]:
        require_graphql_read(info.context["user"])
        db: Session = info.context["db"]
        lim, off = _clamp_pagination(limit, offset)
        res = get_stock_ledger(
            db=db,
            sku_id=sku_id,
            warehouse_id=warehouse_id,
            limit=lim,
            offset=off,
        )
        return [StockLedgerEntry.from_model(row) for row in res["items"]]
