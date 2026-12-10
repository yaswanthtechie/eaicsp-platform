"""Pydantic schemas for contracts/openapi/analytics-kpis.yaml (contract_version v1)."""

from typing import Literal

from pydantic import BaseModel, Field

RateStatus = Literal["on_target", "warning", "critical", "no_data"]


class FiltersApplied(BaseModel):
    warehouse_id: str | None = None
    category: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    window_days: int = Field(default=30, ge=1, le=365)


class FillRateKpi(BaseModel):
    current_rate: float | None = Field(default=None, ge=0.0, le=100.0)
    target_rate: float = Field(default=95.0, ge=0.0, le=100.0)
    total_lines_ordered: int = Field(ge=0)
    lines_fulfilled: int = Field(ge=0)
    status: RateStatus
    trend: Literal["up", "down", "stable"]
    change_percentage: float | None = None


class WarehouseStockout(BaseModel):
    warehouse_id: str = Field(pattern=r"^WH-[A-Z]{3}-\d{2}$")
    stockout_count: int = Field(ge=0)
    at_risk_count: int | None = None
    total_skus: int = Field(ge=0)


class StockoutsKpi(BaseModel):
    total_stockouts: int = Field(ge=0)
    critical_skus: int | None = None
    at_risk_skus: int | None = None
    status: Literal["normal", "warning", "critical"]
    trend: Literal["improving", "worsening", "stable"]
    by_warehouse: list[WarehouseStockout] = Field(default_factory=list)


class POByStatus(BaseModel):
    draft: int | None = None
    approved: int = Field(ge=0)
    acknowledged: int = Field(ge=0)
    in_transit: int = Field(ge=0)


class OpenPurchaseOrdersKpi(BaseModel):
    total_open_orders: int = Field(ge=0)
    total_value_usd: float | None = None
    pending_approval: int | None = None
    by_status: POByStatus


class OnTimeDeliveryKpi(BaseModel):
    current_rate: float | None = Field(default=None, ge=0.0, le=100.0)
    target_rate: float = Field(default=95.0, ge=0.0, le=100.0)
    total_shipments: int = Field(ge=0)
    delivered_on_time: int = Field(ge=0)
    delayed: int = Field(ge=0)
    status: RateStatus
    trend: Literal["up", "down", "stable"]
    change_percentage: float | None = None


class KpisPayload(BaseModel):
    fill_rate: FillRateKpi
    stockouts: StockoutsKpi
    open_purchase_orders: OpenPurchaseOrdersKpi
    on_time_delivery: OnTimeDeliveryKpi


class KpiDashboardResponse(BaseModel):
    contract_version: Literal["v1"] = "v1"
    generated_at: str
    cached: bool
    cache_ttl_seconds: int | None = None
    filters_applied: FiltersApplied
    kpis: KpisPayload


# ---------------------------------------------------------------------------
# contracts/openapi/analytics-client-kpis.yaml (#370)
# ---------------------------------------------------------------------------


class ClientLoadStatus(BaseModel):
    run_id: str
    load_date: str
    loaded_at: str
    trusted: bool
    reason: str | None = None


class StockCoverItem(BaseModel):
    sku_id: str = Field(pattern=r"^SKU-\d{6}$")
    warehouse_id: str = Field(pattern=r"^WH-[A-Z]{3}-\d{2}$")
    days: float = Field(ge=0)


class StockCoverKpi(BaseModel):
    threshold_days: Literal[7] = 7
    snapshot_date: str | None = None
    count_under_threshold: int = Field(default=0, ge=0)
    items: list[StockCoverItem] = Field(default_factory=list)


class SupplierOnTimeKpi(BaseModel):
    this_month: str | None = None
    this_month_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    last_month: str | None = None
    last_month_pct: float | None = Field(default=None, ge=0.0, le=100.0)


class UnitsSoldKpi(BaseModel):
    period_end: str | None = None
    last_7_days: int | None = Field(default=None, ge=0)
    previous_7_days: int | None = Field(default=None, ge=0)


class ClientKpis(BaseModel):
    stock_cover: StockCoverKpi = Field(default_factory=StockCoverKpi)
    supplier_on_time: SupplierOnTimeKpi = Field(default_factory=SupplierOnTimeKpi)
    units_sold: UnitsSoldKpi = Field(default_factory=UnitsSoldKpi)


class ClientKpiResponse(BaseModel):
    contract_version: Literal["v1"] = "v1"
    generated_at: str
    load: ClientLoadStatus | None = None
    kpis: ClientKpis = Field(default_factory=ClientKpis)
