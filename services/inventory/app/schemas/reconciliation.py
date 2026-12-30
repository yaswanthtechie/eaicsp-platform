from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class LastLedgerEntrySummary(BaseModel):
    id: int
    change: int
    quantity_before: int
    quantity_after: int
    reason: str
    reference: Optional[str] = None
    changed_by: str
    timestamp: Optional[str] = None


class ReconciliationMismatchItem(BaseModel):
    sku_id: str
    warehouse_id: str
    inventory_on_hand: int
    ledger_sum: int
    difference: int
    inventory_reserved: int
    active_reservations_sum: int
    reserved_difference: int
    inventory_missing: bool = False
    review_reason: Optional[str] = None
    last_ledger_entry: Optional[LastLedgerEntrySummary] = None


class StuckOutboxItem(BaseModel):
    id: str
    event_type: str
    aggregate_type: str
    aggregate_id: str
    status: str
    retry_count: int
    created_at: Optional[str] = None
    age_seconds: int


class MissingLedgerItem(BaseModel):
    record_type: str
    record_id: str
    sku_id: str
    warehouse_id: str
    expected_delta: int


class OrphanLedgerItem(BaseModel):
    ledger_id: int
    sku_id: str
    warehouse_id: str
    change: int
    reason: str
    reference: Optional[str] = None
    missing_target: str
    timestamp: Optional[str] = None


class ReconciliationRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    apply: bool = Field(
        default=False,
        description="False for dry run (default); True to write correcting ledger entries and update Inventory.",
    )
    stuck_outbox_seconds: Optional[int] = Field(
        default=None,
        gt=0,
        description="Optional override for stuck outbox threshold in seconds.",
    )


class ReconciliationRunResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "run_id": "REC-A1B2C3D4E5F6",
                "mode": "dry_run",
                "status": "COMPLETED",
                "started_at": "2026-12-17T10:00:00Z",
                "finished_at": "2026-12-17T10:00:00.015000Z",
                "duration_ms": 15.0,
                "skus_checked": 1,
                "mismatch_count": 1,
                "stuck_outbox_count": 0,
                "missing_ledger_count": 0,
                "orphan_ledger_count": 0,
                "repaired_count": 0,
                "triggered_by": "1",
                "within_time_limit": True,
                "mismatches": [
                    {
                        "sku_id": "SKU-000123",
                        "warehouse_id": "WH-BLR-01",
                        "inventory_on_hand": 45,
                        "ledger_sum": 50,
                        "difference": -5,
                        "inventory_reserved": 0,
                        "active_reservations_sum": 0,
                        "reserved_difference": 0,
                        "inventory_missing": False,
                        "last_ledger_entry": {
                            "id": 12,
                            "change": 50,
                            "quantity_before": 0,
                            "quantity_after": 50,
                            "reason": "goods_receipt",
                            "reference": "GR-2026-000001",
                            "changed_by": "1",
                            "timestamp": "2026-12-17T09:50:00Z",
                        },
                    }
                ],
                "stuck_outbox": [],
                "missing_ledger_entries": [],
                "orphan_ledger_entries": [],
            }
        },
    )

    run_id: str
    mode: str
    status: str
    started_at: datetime
    finished_at: Optional[datetime] = None
    duration_ms: Optional[float] = None
    skus_checked: int = Field(ge=0)
    mismatch_count: int = Field(ge=0)
    stuck_outbox_count: int = Field(ge=0)
    missing_ledger_count: int = Field(ge=0)
    orphan_ledger_count: int = Field(ge=0)
    repaired_count: int = Field(ge=0)
    triggered_by: str
    within_time_limit: bool = True
    mismatches: list[ReconciliationMismatchItem] = Field(default_factory=list)
    stuck_outbox: list[StuckOutboxItem] = Field(default_factory=list)
    missing_ledger_entries: list[MissingLedgerItem] = Field(default_factory=list)
    orphan_ledger_entries: list[OrphanLedgerItem] = Field(default_factory=list)
