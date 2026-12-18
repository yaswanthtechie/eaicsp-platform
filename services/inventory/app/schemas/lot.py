from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class StockLotResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "lot_id": "LOT-202612160001",
                "sku_id": "SKU-000123",
                "warehouse_id": "WH-BLR-01",
                "lot_number": "BATCH-2026-A1",
                "expiry_date": "2027-01-15",
                "quantity_on_hand": 50,
                "quantity_reserved": 10,
                "available_quantity": 40,
                "received_at": "2026-12-16T10:00:00Z",
            }
        },
    )

    lot_id: str = Field(description="Unique internal lot identifier")
    sku_id: str = Field(description="Canonical SKU identifier (e.g. SKU-000123)")
    warehouse_id: str = Field(
        description="Canonical warehouse identifier (e.g. WH-BLR-01)"
    )
    lot_number: str = Field(description="Supplier or warehouse batch/lot number")
    expiry_date: Optional[date] = Field(
        default=None, description="Expiry date in YYYY-MM-DD (null for non-perishables)"
    )
    quantity_on_hand: int = Field(ge=0, description="Physical units in this lot")
    quantity_reserved: int = Field(ge=0, description="Units reserved in this lot")
    available_quantity: int = Field(ge=0, description="Unreserved units in this lot")
    received_at: datetime = Field(description="Timestamp when lot was first received")


class StockLotListResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "items": [
                    {
                        "lot_id": "LOT-202612160001",
                        "sku_id": "SKU-000123",
                        "warehouse_id": "WH-BLR-01",
                        "lot_number": "BATCH-2026-A1",
                        "expiry_date": "2027-01-15",
                        "quantity_on_hand": 50,
                        "quantity_reserved": 10,
                        "available_quantity": 40,
                        "received_at": "2026-12-16T10:00:00Z",
                    }
                ],
                "total": 1,
                "limit": 50,
                "offset": 0,
            }
        },
    )

    items: list[StockLotResponse]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


class NearExpiryLotItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    lot_id: str
    sku_id: str
    warehouse_id: str
    lot_number: str
    expiry_date: date
    days_until_expiry: int
    quantity_on_hand: int = Field(ge=0)
    quantity_reserved: int = Field(ge=0)
    available_quantity: int = Field(ge=0)
    received_at: datetime


class NearExpiryReportResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "days_window": 30,
                "as_of_date": "2026-12-16",
                "items": [
                    {
                        "lot_id": "LOT-202612160001",
                        "sku_id": "SKU-000123",
                        "warehouse_id": "WH-BLR-01",
                        "lot_number": "BATCH-2026-A1",
                        "expiry_date": "2027-01-05",
                        "days_until_expiry": 20,
                        "quantity_on_hand": 45,
                        "quantity_reserved": 5,
                        "available_quantity": 40,
                        "received_at": "2026-12-16T10:00:00Z",
                    }
                ],
                "total": 1,
                "limit": 50,
                "offset": 0,
            }
        },
    )

    days_window: int = Field(ge=1)
    as_of_date: date
    items: list[NearExpiryLotItem]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)
