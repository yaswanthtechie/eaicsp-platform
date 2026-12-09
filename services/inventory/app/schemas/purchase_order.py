from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PurchaseOrderRequest(BaseModel):
    sku_id: str
    warehouse_id: str


class PurchaseOrderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    po_id: str
    sku_id: str
    warehouse_id: str
    supplier_id: str
    quantity: int
    unit_cost: float
    expected_cost: float
    status: str
    approval_status: str
    hold_reason: str | None = None
    hold_source: str | None = None
    expected_date: date | None = None
    version: int = 1
    created_at: datetime


class PurchaseOrderAmendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: Optional[int] = Field(default=None, gt=0)
    expected_date: Optional[date] = None
    reason: str = Field(min_length=1, max_length=255)

    @model_validator(mode="after")
    def require_at_least_one_change(self) -> "PurchaseOrderAmendRequest":
        if self.quantity is None and self.expected_date is None:
            raise ValueError(
                "At least one of quantity or expected_date must be provided"
            )
        return self


class PurchaseOrderCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=255)


class PurchaseOrderVersionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    po_id: str
    version: int
    sku_id: str
    warehouse_id: str
    supplier_id: str
    quantity: int
    unit_cost: float
    expected_cost: float
    expected_date: date | None = None
    status: str
    approval_status: str
    changed_by: str
    reason: str
    created_at: datetime
