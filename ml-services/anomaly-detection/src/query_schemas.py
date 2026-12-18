"""Response models of the query API (R16-K5); the contract is
contracts/openapi/anomaly-detection.yaml."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import config

Severity = Literal["low", "medium", "high"]
IncidentType = Literal["spike", "drop", "shipment_delay", "systemic", "shrinkage"]
IncidentState = Literal["open", "updated", "resolved"]
Scope = Literal["carrier", "lane", "warehouse", "category"]
Direction = Literal["spike", "drop"]
Classification = Literal["data_issue", "business_event"]


class Subject(BaseModel):
    """What an incident is about. Sales incidents have sku_id and warehouse_id;
    shipment delay incidents have scope carrier (carrier) or scope lane
    (origin_city and warehouse_id); systemic incidents (R16-K6) have scope
    warehouse (warehouse_id) or category (category) and a direction; shrinkage
    incidents (R16-K9) have sku_id and warehouse_id. The parts that do not
    apply are null."""

    type: IncidentType
    scope: Scope | None = None
    sku_id: str | None = None
    warehouse_id: str | None = None
    carrier: str | None = None
    origin_city: str | None = None
    category: str | None = None
    direction: Direction | None = None


class ShrinkageNumbers(BaseModel):
    """The numbers of a shrinkage day (R16-K9); null on every other type. For an
    incident they are those of its latest day. gap is the units that
    disappeared (expected - actual on-hand) and gap_pct its share of the
    expected on-hand (0 to 1)."""

    gap: int | None = None
    gap_pct: float | None = None
    expected_on_hand: int | None = None
    actual_on_hand: int | None = None


class AnomalyItem(Subject, ShrinkageNumbers):
    """One stored anomaly day. A SKU anomaly day that a systemic incident covers
    has its id in systemic_incident_id; a day of a systemic incident has
    member_count, classification and reason."""

    anomaly_id: str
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


class IncidentItem(Subject, ShrinkageNumbers):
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


class IncidentDay(ShrinkageNumbers):
    anomaly_id: str
    day: date
    severity: Severity
    systemic_incident_id: str | None = None
    member_count: int | None = None
    classification: Classification | None = None
    reason: str | None = None


class IncidentDetail(IncidentItem):
    anomalies: list[IncidentDay]


# ---------------------------------------------------------------------
# feedback labels (R16-K7)
# ---------------------------------------------------------------------

FeedbackLabel = Literal["true_issue", "expected", "false_alarm"]
Detector = Literal["sales", "shipment_delay", "systemic", "shrinkage"]


class FeedbackRequest(BaseModel):
    """A planner's label for one anomaly."""

    model_config = ConfigDict(extra="forbid")

    label: FeedbackLabel
    note: str | None = Field(default=None, max_length=config.FEEDBACK_NOTE_MAX_LENGTH)
    labelled_by: str = Field(
        min_length=1, max_length=config.FEEDBACK_LABELLED_BY_MAX_LENGTH
    )

    @field_validator("note", "labelled_by")
    @classmethod
    def _text(cls, value):
        if value is None:
            return None

        # Postgres cannot store a NUL character.
        if "\x00" in value:
            raise ValueError("must not contain a NUL character")

        return value.strip()

    @field_validator("labelled_by")
    @classmethod
    def _not_blank(cls, value):
        if not value:
            raise ValueError("must not be blank")

        return value

    @field_validator("note")
    @classmethod
    def _empty_note_is_none(cls, value):
        return value or None


class FeedbackVersion(BaseModel):
    label: FeedbackLabel
    note: str | None = None
    labelled_by: str
    revision: int
    labelled_at: datetime


class FeedbackSaved(BaseModel):
    anomaly_id: str
    changed: bool
    current: FeedbackVersion


class FeedbackDetail(BaseModel):
    anomaly_id: str
    current: FeedbackVersion | None
    history: list[FeedbackVersion]


class LabelCounts(BaseModel):
    true_issue: int
    expected: int
    false_alarm: int


class FeedbackSummaryItem(BaseModel):
    detector: Detector
    product_class: str | None = None
    counts: LabelCounts
    total: int
    precision: float | None = None


class FeedbackSummary(BaseModel):
    class_column: str
    items: list[FeedbackSummaryItem]
