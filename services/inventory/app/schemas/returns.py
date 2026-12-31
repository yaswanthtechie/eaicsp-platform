from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

ReturnSource = Literal["customer", "store", "receiving_damage"]


class ReturnCreateRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        json_schema_extra={
            "example": {
                "sku_id": "SKU-000123",
                "warehouse_id": "WH-BLR-01",
                "quantity": 10,
                "source": "customer",
                "reason": "Damaged packaging on delivery",
                "po_id": "PO-2026-000123",
            }
        },
    )

    sku_id: str = Field(
        pattern=r"^SKU-\d{6}$",
        description="Canonical Product / SKU ID (e.g. SKU-000123)",
    )
    warehouse_id: str = Field(
        pattern=r"^WH-[A-Z]{3}-\d{2}$",
        description="Canonical Warehouse ID (e.g. WH-BLR-01)",
    )
    quantity: int = Field(gt=0, description="Returned quantity placed into quarantine")
    source: ReturnSource = Field(
        description="Source of return (customer, store, or receiving_damage)",
    )
    reason: str = Field(
        min_length=1,
        max_length=255,
        description="Reason for return",
    )
    po_id: Optional[str] = Field(
        default=None,
        pattern=r"^PO-\d{4}-\d{6}$",
        description="Optional original Purchase Order ID",
    )


class ReturnDispositionRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "restock_quantity": 6,
                "scrap_quantity": 2,
                "return_to_supplier_quantity": 2,
                "po_id": "PO-2026-000123",
                "notes": "6 units intact, 2 crushed, 2 returned to supplier",
            }
        },
    )

    restock_quantity: int = Field(default=0, ge=0)
    scrap_quantity: int = Field(default=0, ge=0)
    return_to_supplier_quantity: int = Field(default=0, ge=0)
    po_id: Optional[str] = Field(
        default=None,
        pattern=r"^PO-\d{4}-\d{6}$",
        description="Purchase Order ID (required when return_to_supplier_quantity > 0)",
    )
    lot_number: Optional[str] = Field(
        default=None,
        description="Lot number (required when restocking an expiry-tracked SKU)",
    )
    expiry_date: Optional[date] = Field(
        default=None,
        description="Lot expiry date in YYYY-MM-DD format (required when restocking an expiry-tracked SKU)",
    )
    notes: Optional[str] = Field(default=None, max_length=1000)


class ReturnResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "return_id": "RET-A1B2C3D4E5F6",
                "sku_id": "SKU-000123",
                "warehouse_id": "WH-BLR-01",
                "quantity": 10,
                "source": "customer",
                "reason": "Damaged packaging on delivery",
                "po_id": "PO-2026-000123",
                "supplier_id": "SUP-00045",
                "status": "QUARANTINED",
                "restocked_quantity": 0,
                "scrapped_quantity": 0,
                "returned_to_supplier_quantity": 0,
                "disposition_po_id": None,
                "disposition_supplier_id": None,
                "disposition_notes": None,
                "received_by": "1",
                "received_at": "2026-12-18T11:30:00Z",
                "inspected_by": None,
                "inspected_at": None,
            }
        },
    )

    return_id: str
    sku_id: str
    warehouse_id: str
    quantity: int
    source: str
    reason: str
    po_id: Optional[str] = None
    supplier_id: Optional[str] = None
    status: Literal["QUARANTINED", "DISPOSED"]
    restocked_quantity: int = 0
    scrapped_quantity: int = 0
    returned_to_supplier_quantity: int = 0
    disposition_po_id: Optional[str] = None
    disposition_supplier_id: Optional[str] = None
    disposition_notes: Optional[str] = None
    received_by: str
    received_at: datetime
    inspected_by: Optional[str] = None
    inspected_at: Optional[datetime] = None


class ReturnListResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "items": [
                    {
                        "return_id": "RET-A1B2C3D4E5F6",
                        "sku_id": "SKU-000123",
                        "warehouse_id": "WH-BLR-01",
                        "quantity": 10,
                        "source": "customer",
                        "reason": "Damaged packaging on delivery",
                        "po_id": "PO-2026-000123",
                        "supplier_id": "SUP-00045",
                        "status": "QUARANTINED",
                        "restocked_quantity": 0,
                        "scrapped_quantity": 0,
                        "returned_to_supplier_quantity": 0,
                        "disposition_po_id": None,
                        "disposition_supplier_id": None,
                        "disposition_notes": None,
                        "received_by": "1",
                        "received_at": "2026-12-18T11:30:00Z",
                        "inspected_by": None,
                        "inspected_at": None,
                    }
                ],
                "total": 1,
                "limit": 50,
                "offset": 0,
            }
        },
    )

    items: list[ReturnResponse]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)
