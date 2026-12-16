from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

AdjustmentReason = Literal["count_variance", "damage", "loss", "found", "other"]


class StockLedgerEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sku_id: str
    warehouse_id: str
    change: int
    quantity_before: int
    quantity_after: int
    reason: str
    reference: Optional[str] = None
    lot_id: Optional[str] = None
    lot_number: Optional[str] = None
    changed_by: str
    timestamp: datetime


class StockLedgerListResponse(BaseModel):
    sku_id: str
    warehouse_id: str
    items: list[StockLedgerEntryResponse]
    total: int
    limit: int
    offset: int


class CycleCountTaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    count_id: str
    sku_id: str
    warehouse_id: str
    abc_class: str
    frequency_days: int
    due_date: date
    status: str
    counted_quantity: Optional[int] = None
    system_quantity_at_count: Optional[int] = None
    counted_by: Optional[str] = None
    counted_at: Optional[datetime] = None


class CycleCountTaskListResponse(BaseModel):
    items: list[CycleCountTaskResponse]
    total: int
    limit: int
    offset: int


class CycleCountSubmitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    counted_quantity: int = Field(ge=0)
    counted_by: Optional[str] = None
    reason: AdjustmentReason = "count_variance"


class StockAdjustmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    adjustment_id: str
    count_id: Optional[str] = None
    sku_id: str
    warehouse_id: str
    system_quantity: int
    counted_quantity: int
    variance: int
    variance_percent: float
    reason: str
    status: str
    requires_approval: bool
    requested_by: str
    approved_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    rejection_reason: Optional[str] = None
    ledger_entry_id: Optional[int] = None
    created_at: datetime


class CycleCountSubmitResponse(BaseModel):
    task: CycleCountTaskResponse
    adjustment: Optional[StockAdjustmentResponse] = None


class StockAdjustmentListResponse(BaseModel):
    items: list[StockAdjustmentResponse]
    total: int
    limit: int
    offset: int


class StockAdjustmentRejectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rejection_reason: Optional[str] = Field(default=None, max_length=255)
