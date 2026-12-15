"""Response models of the query API (R16-K5); the contract is
contracts/openapi/anomaly-detection.yaml."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

Severity = Literal["low", "medium", "high"]
IncidentType = Literal["spike", "drop", "shipment_delay", "systemic"]
IncidentState = Literal["open", "updated", "resolved"]
Scope = Literal["carrier", "lane", "warehouse", "category"]
Direction = Literal["spike", "drop"]
Classification = Literal["data_issue", "business_event"]


class Subject(BaseModel):
    """What an incident is about. Sales incidents have sku_id and warehouse_id;
    shipment delay incidents have scope carrier (carrier) or scope lane
    (origin_city and warehouse_id); systemic incidents (R16-K6) have scope
    warehouse (warehouse_id) or category (category) and a direction. The parts
    that do not apply are null."""

    type: IncidentType
    scope: Scope | None = None
    sku_id: str | None = None
    warehouse_id: str | None = None
    carrier: str | None = None
    origin_city: str | None = None
    category: str | None = None
    direction: Direction | None = None


class AnomalyItem(Subject):
    """One stored anomaly day. A SKU anomaly day that a systemic incident covers
    has its id in systemic_incident_id; a day of a systemic incident has
    member_count, classification and reason."""

    incident_id: str
    day: date
    severity: Severity
    systemic_incident_id: str | None = None
    member_count: int | None = None
    classification: Classification | None = None
    reason: str | None = None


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
    classification: Classification | None = None
    member_count: int | None = None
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
    systemic_incident_id: str | None = None
    member_count: int | None = None
    classification: Classification | None = None
    reason: str | None = None


class IncidentDetail(IncidentItem):
    anomalies: list[IncidentDay]
