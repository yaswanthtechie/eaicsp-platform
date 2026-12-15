from datetime import date, datetime
from typing import Optional

import strawberry

from app.graphql.context import require_internal_cost_access


@strawberry.type
class Product:
    sku_id: str
    name: str
    category: str
    pack_size: Optional[str]
    unit_of_measure: Optional[str]
    is_active: bool
    unit_price: float
    abc_class: Optional[str]
    supplier_id: Optional[str]
    created_at: datetime
    _unit_cost: strawberry.Private[float]

    @strawberry.field
    def unit_cost(self, info: strawberry.Info) -> float:
        require_internal_cost_access(info.context["user"])
        return self._unit_cost

    @classmethod
    def from_model(cls, model) -> "Product":
        return cls(
            sku_id=model.sku_id,
            name=model.name,
            category=model.category,
            pack_size=model.pack_size,
            unit_of_measure=model.unit_of_measure,
            is_active=bool(model.is_active),
            unit_price=float(model.unit_price),
            abc_class=model.abc_class,
            supplier_id=model.supplier_id,
            created_at=model.created_at,
            _unit_cost=float(model.unit_cost),
        )


@strawberry.type
class Warehouse:
    warehouse_id: str
    name: str
    city: str
    state: str
    country: str
    pincode: Optional[str]
    warehouse_type: str
    parent_warehouse_id: Optional[str]

    @classmethod
    def from_model(cls, model) -> "Warehouse":
        return cls(
            warehouse_id=model.warehouse_id,
            name=model.name,
            city=model.city,
            state=model.state,
            country=model.country,
            pincode=model.pincode,
            warehouse_type=model.warehouse_type,
            parent_warehouse_id=model.parent_warehouse_id,
        )


@strawberry.type
class StockLevel:
    sku_id: str
    product_name: str
    warehouse_id: str
    category: str
    quantity_on_hand: int
    reserved_quantity: int
    available_quantity: int
    reorder_point: Optional[int]
    lead_time_days: int
    safety_stock: int
    warehouse_type: str
    parent_warehouse_id: Optional[str]
    version: int

    @strawberry.field
    async def product(self, info: strawberry.Info) -> Optional[Product]:
        model = await info.context["product_loader"].load(self.sku_id)
        return Product.from_model(model) if model is not None else None

    @strawberry.field
    async def warehouse(self, info: strawberry.Info) -> Optional[Warehouse]:
        model = await info.context["warehouse_loader"].load(self.warehouse_id)
        return Warehouse.from_model(model) if model is not None else None

    @classmethod
    def from_model(cls, model) -> "StockLevel":
        return cls(
            sku_id=model.sku_id,
            product_name=model.product_name,
            warehouse_id=model.warehouse_id,
            category=model.category,
            quantity_on_hand=int(model.quantity_on_hand),
            reserved_quantity=int(model.reserved_quantity),
            available_quantity=int(model.available_quantity),
            reorder_point=model.reorder_point,
            lead_time_days=int(model.lead_time_days),
            safety_stock=int(model.safety_stock),
            warehouse_type=model.warehouse_type,
            parent_warehouse_id=model.parent_warehouse_id,
            version=int(model.version),
        )


@strawberry.type
class PurchaseOrderVersion:
    po_id: str
    version: int
    quantity: int
    expected_date: Optional[date]
    status: str
    approval_status: str
    changed_by: str
    reason: str
    created_at: datetime
    _unit_cost: strawberry.Private[float]
    _expected_cost: strawberry.Private[float]

    @strawberry.field
    def unit_cost(self, info: strawberry.Info) -> float:
        require_internal_cost_access(info.context["user"])
        return self._unit_cost

    @strawberry.field
    def expected_cost(self, info: strawberry.Info) -> float:
        require_internal_cost_access(info.context["user"])
        return self._expected_cost

    @classmethod
    def from_model(cls, model) -> "PurchaseOrderVersion":
        return cls(
            po_id=model.po_id,
            version=int(model.version),
            quantity=int(model.quantity),
            expected_date=model.expected_date,
            status=model.status,
            approval_status=model.approval_status,
            changed_by=model.changed_by,
            reason=model.reason,
            created_at=model.created_at,
            _unit_cost=float(model.unit_cost),
            _expected_cost=float(model.expected_cost),
        )


@strawberry.type
class PurchaseOrder:
    po_id: str
    sku_id: str
    warehouse_id: str
    supplier_id: str
    quantity: int
    status: str
    approval_status: str
    hold_reason: Optional[str]
    hold_source: Optional[str]
    order_date: Optional[date]
    expected_date: Optional[date]
    received_date: Optional[date]
    created_at: datetime
    _unit_cost: strawberry.Private[float]
    _expected_cost: strawberry.Private[float]

    @strawberry.field
    def unit_cost(self, info: strawberry.Info) -> float:
        require_internal_cost_access(info.context["user"])
        return self._unit_cost

    @strawberry.field
    def expected_cost(self, info: strawberry.Info) -> float:
        require_internal_cost_access(info.context["user"])
        return self._expected_cost

    @strawberry.field
    async def product(self, info: strawberry.Info) -> Optional[Product]:
        model = await info.context["product_loader"].load(self.sku_id)
        return Product.from_model(model) if model is not None else None

    @strawberry.field
    async def warehouse(self, info: strawberry.Info) -> Optional[Warehouse]:
        model = await info.context["warehouse_loader"].load(self.warehouse_id)
        return Warehouse.from_model(model) if model is not None else None

    @strawberry.field
    async def versions(self, info: strawberry.Info) -> list[PurchaseOrderVersion]:
        rows = await info.context["po_versions_loader"].load(self.po_id)
        return [PurchaseOrderVersion.from_model(r) for r in rows]

    @classmethod
    def from_model(cls, model) -> "PurchaseOrder":
        return cls(
            po_id=model.po_id,
            sku_id=model.sku_id,
            warehouse_id=model.warehouse_id,
            supplier_id=model.supplier_id,
            quantity=int(model.quantity),
            status=model.status,
            approval_status=model.approval_status,
            hold_reason=model.hold_reason,
            hold_source=model.hold_source,
            order_date=model.order_date,
            expected_date=model.expected_date,
            received_date=model.received_date,
            created_at=model.created_at,
            _unit_cost=float(model.unit_cost),
            _expected_cost=float(model.expected_cost),
        )


@strawberry.type
class TransferSuggestion:
    sku_id: str
    source_warehouse: str
    destination_warehouse: str
    transfer_quantity: int
    source_excess_quantity: int
    destination_shortage_quantity: int
    recommendation: str
    days_saved_vs_reorder: int


@strawberry.type
class ReorderRecommendation:
    sku_id: str
    product_name: str
    warehouse_id: str
    quantity_on_hand: int
    reorder_point: int
    urgency_score: float
    rolling_avg_demand: float
    abc_tier: str
    adjusted_safety_stock: int
    lead_time_days: int
    lead_time_source: str
    transfer_suggestion: Optional[TransferSuggestion]


@strawberry.type
class StockAgeing:
    sku_id: str
    product_name: str
    warehouse_id: str
    quantity_on_hand: int
    last_sale_date: Optional[date]
    days_since_last_sale: Optional[int]
    stock_cover_days: Optional[float]
    bucket: str
    is_dead_stock: bool
    recommendation: Optional[str]
    recommendation_reason: Optional[str]
    _unit_cost: strawberry.Private[Optional[float]]
    _stock_value: strawberry.Private[Optional[float]]

    @strawberry.field
    def unit_cost(self, info: strawberry.Info) -> Optional[float]:
        require_internal_cost_access(info.context["user"])
        return self._unit_cost

    @strawberry.field
    def stock_value(self, info: strawberry.Info) -> Optional[float]:
        require_internal_cost_access(info.context["user"])
        return self._stock_value


@strawberry.type
class StockLedgerEntry:
    id: int
    sku_id: str
    warehouse_id: str
    change: int
    quantity_before: int
    quantity_after: int
    reason: str
    reference: Optional[str]
    changed_by: str
    timestamp: datetime

    @classmethod
    def from_model(cls, model) -> "StockLedgerEntry":
        return cls(
            id=int(model.id),
            sku_id=model.sku_id,
            warehouse_id=model.warehouse_id,
            change=int(model.change),
            quantity_before=int(model.quantity_before),
            quantity_after=int(model.quantity_after),
            reason=model.reason,
            reference=model.reference,
            changed_by=model.changed_by,
            timestamp=model.timestamp,
        )
