from datetime import UTC, date, datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class GoodsReceiptItemCreate(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    sku_id: str = Field(
        pattern=r"^SKU-\d{6}$",
        description="Canonical Product / SKU ID (e.g. SKU-000123)",
    )
    quantity_received: int = Field(
        gt=0, description="Quantity physically received into warehouse"
    )
    unit_cost: Optional[float] = Field(
        default=None, ge=0, description="Unit cost at receipt"
    )
    lot_number: Optional[str] = Field(
        default=None,
        max_length=64,
        description="Supplier/warehouse lot or batch number (required when product tracks expiry)",
    )
    expiry_date: Optional[date] = Field(
        default=None,
        description="Lot expiry date in YYYY-MM-DD format (required when product tracks expiry; cannot be in the past)",
    )

    @field_validator("lot_number")
    @classmethod
    def validate_lot_number(cls, value: Optional[str]) -> Optional[str]:
        if value is not None:
            stripped = value.strip()
            if not stripped:
                raise ValueError("lot_number cannot be blank")
            return stripped
        return value

    @field_validator("expiry_date")
    @classmethod
    def validate_expiry_not_past(cls, value: Optional[date]) -> Optional[date]:
        if value is not None and value < datetime.now(UTC).date():
            raise ValueError(f"expiry_date {value.isoformat()} cannot be in the past")
        return value


class GoodsReceiptCreate(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    po_id: str = Field(
        pattern=r"^PO-\d{4}-\d{6}$",
        description="Associated canonical Purchase Order ID (e.g. PO-2026-000123)",
    )
    warehouse_id: str = Field(
        pattern=r"^WH-[A-Z]{3}-\d{2}$",
        description="Canonical Destination Warehouse ID (e.g. WH-BLR-01)",
    )
    items: List[GoodsReceiptItemCreate] = Field(
        min_length=1, description="List of received SKU items"
    )
    notes: Optional[str] = Field(
        default=None, description="Optional delivery or inspection notes"
    )


class GoodsReceiptItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    sku_id: str = Field(description="Canonical Product / SKU ID (e.g. SKU-000123)")
    quantity_received: int = Field(gt=0, description="Quantity physically received")
    unit_cost: Optional[float] = Field(default=None, ge=0, description="Unit cost")
    lot_id: Optional[str] = Field(
        default=None, description="Assigned internal stock lot identifier"
    )
    lot_number: Optional[str] = Field(
        default=None, description="Lot / batch number recorded at receipt"
    )
    expiry_date: Optional[date] = Field(
        default=None, description="Lot expiry date (null for non-perishable items)"
    )


class GoodsReceiptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    receipt_id: str = Field(
        description="Canonical Goods Receipt ID (e.g. GR-2026-000077)"
    )
    po_id: str = Field(description="Associated Purchase Order ID")
    supplier_id: str = Field(description="Canonical Supplier ID (e.g. SUP-00045)")
    warehouse_id: str = Field(description="Destination Warehouse ID (e.g. WH-BLR-01)")
    received_by: str = Field(description="User that processed the receipt")
    received_at: datetime = Field(description="Timestamp of receipt")
    status: str = Field(default="received", description="Status of the goods receipt")
    items: List[GoodsReceiptItemResponse] = Field(description="Received line items")
    notes: Optional[str] = Field(default=None, description="Receiver notes")
