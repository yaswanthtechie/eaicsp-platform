"""Response models of the query API (R16-K5); the contract is
contracts/openapi/anomaly-detection.yaml."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

Severity = Literal["low", "medium", "high"]
IncidentType = Literal["spike", "drop", "shipment_delay"]
IncidentState = Literal["open", "updated", "resolved"]
Scope = Literal["carrier", "lane"]


class Subject(BaseModel):
    """What an incident is about. Sales incidents have sku_id and warehouse_id;
    shipment delay incidents have scope carrier (carrier) or scope lane
    (origin_city and warehouse_id). The parts that do not apply are null."""

    type: IncidentType
    scope: Scope | None = None
    sku_id: str | None = None
    warehouse_id: str | None = None
    carrier: str | None = None
    origin_city: str | None = None


class AnomalyItem(Subject):
    incident_id: str
    day: date
    severity: Severity


class AnomalyPage(BaseModel):
    items: list[AnomalyItem]
    total: int
    limit: int
    offset: int


class IncidentItem(Subject):
    incident_id: str
    state: IncidentState
    severity: Severity
    first_seen: date
    last_seen: date
    anomaly_count: int
    resolved_on: date | None = None
    created_at: datetime
    updated_at: datetime


class IncidentPage(BaseModel):
    items: list[IncidentItem]
    total: int
    limit: int
    offset: int


class IncidentDay(BaseModel):
    day: date
    severity: Severity


class IncidentDetail(IncidentItem):
    anomalies: list[IncidentDay]
