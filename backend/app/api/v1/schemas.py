"""Request and response contracts for /api/v1/reporting.

Query parameter names mirror the Meta Graph API (``breakdowns``, ``filtering``,
``time_range.since/until``) so v2 can replace the data source without UI changes.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from app.transformers.normalizer import AccountTotal, ClicksSource, MetricKind, Platform, UnifiedCampaignRow
from app.transformers.result_types import CostBasis, ResultFamily

# Identifier parameters follow the security policy's strict alphabet (MANIFESTO S5).
DimensionKey = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,40}$")]
# ``dimension:value``. The value is data (campaign-style text) and is checked by exact
# membership in the dataset, not by the identifier regex, which real values fail.
FilterExpression = Annotated[str, StringConstraints(min_length=3, max_length=560, pattern=r"^[a-z0-9_]{1,40}:.+$")]
TextValue = Annotated[str, StringConstraints(min_length=1, max_length=512)]
FamilyFilter = Literal["purchase", "lead", "traffic", "engagement", "awareness", "video", "messaging", "app", "conversion", "other"]


class SortKey(str, Enum):
    amount_spent = "amount_spent"
    impressions = "impressions"
    reach = "reach"
    results = "results"
    frequency = "frequency"
    cost_per_result = "cost_per_result"
    ctr = "ctr"
    cpc = "cpc"
    link_clicks = "link_clicks"
    link_ctr = "link_ctr"


class SortOrder(str, Enum):
    asc = "asc"
    desc = "desc"


class ReportQuery(BaseModel):
    """Every client argument, validated before any data is touched. Unknown parameters are rejected."""

    model_config = ConfigDict(extra="forbid")

    # Breakdown dimensions, e.g. ["publisher_platform"] or ["age", "gender"]. Empty = campaign level.
    breakdown: list[DimensionKey] = Field(default_factory=list, max_length=2)
    filter: list[FilterExpression] = Field(default_factory=list, max_length=50)
    campaign: list[TextValue] = Field(default_factory=list, max_length=500)
    objective: list[TextValue] = Field(default_factory=list, max_length=20)
    family: list[FamilyFilter] = Field(default_factory=list, max_length=10)
    since: date | None = None
    until: date | None = None
    sort: SortKey = SortKey.amount_spent
    order: SortOrder = SortOrder.desc

    @field_validator("breakdown", mode="before")
    @classmethod
    def _drop_none(cls, value: object) -> object:
        # ``breakdown=none`` is accepted as the explicit campaign-level view.
        if isinstance(value, list):
            return [item for item in value if item != "none"]
        return value

    @model_validator(mode="after")
    def _check_combinations(self) -> ReportQuery:
        if self.since and self.until and self.since > self.until:
            raise ValueError("'since' must be on or before 'until'.")
        if len(set(self.breakdown)) != len(self.breakdown):
            raise ValueError("A breakdown dimension may only be listed once.")
        return self

    def filters(self) -> dict[str, set[str]]:
        parsed: dict[str, set[str]] = {}
        for expression in self.filter:
            key, _, value = expression.partition(":")
            parsed.setdefault(key, set()).add(value)
        return parsed


ReachBasis = Literal["account_total", "single_row", "unavailable"]

# Bumped whenever a response shape changes, so a frontend talking to an older API process
# can say "restart the API" instead of failing on a missing field.
SCHEMA_VERSION = 2


class ResultTotal(BaseModel):
    result_type: str
    family: ResultFamily
    cost_basis: CostBasis
    additive: bool
    # Null when the type is not additive (e.g. people reached) and several rows are selected.
    results: float | None
    cost_per_result: float | None
    amount_spent: float


class FamilyTotal(BaseModel):
    family: ResultFamily
    result_types: list[str]
    cost_basis: CostBasis
    # Null when the family's types count different units (link clicks vs landing page views).
    results: float | None
    cost_per_result: float | None
    amount_spent: float


class Metrics(BaseModel):
    amount_spent: float
    impressions: int
    clicks: int | None
    ctr: float
    cpc: float
    link_clicks: int | None
    link_ctr: float | None
    link_cpc: float | None
    # Reach counts unique people and cannot be summed (MANIFESTO A2). It is reported only
    # when a source row covers exactly this selection; otherwise it is null.
    reach: int | None
    frequency: float | None
    reach_basis: ReachBasis
    results: list[ResultTotal]
    families: list[FamilyTotal]
    primary_family: ResultFamily | None
    extra_metrics: dict[str, float]


class BreakdownTotal(BaseModel):
    values: dict[str, str]
    label: str
    metrics: Metrics


class TimePoint(BaseModel):
    start: str
    end: str
    amount_spent: float
    impressions: int
    clicks: int | None
    ctr: float
    cpc: float
    link_clicks: int | None


class DimensionOut(BaseModel):
    key: str
    label: str
    values: list[str]


class MetricOut(BaseModel):
    key: str
    label: str
    kind: MetricKind


class ResultTypeOut(BaseModel):
    result_type: str
    family: ResultFamily
    cost_basis: CostBasis
    additive: bool


class DatasetInfo(BaseModel):
    schema_version: int = SCHEMA_VERSION
    dataset_id: UUID
    account_name: str | None
    expires_at: datetime
    source_sheet: str | None
    currency: str | None
    clicks_source: ClicksSource
    has_link_clicks: bool
    row_count: int
    campaigns: list[str]
    objectives: list[str]
    platforms: list[Platform]
    dimensions: list[DimensionOut]
    breakdowns: list[str]
    result_types: list[ResultTypeOut]
    families: list[ResultFamily]
    extra_metrics: list[MetricOut]
    reporting_start: str
    reporting_end: str
    account_total: AccountTotal | None
    warnings: list[str]
    # Whether this deployment can print the PDF; the dashboard shows its button only when true.
    # Absent (an older API process) reads as false there, so the button stays hidden.
    export_enabled: bool = True


class ReportResponse(BaseModel):
    schema_version: int = SCHEMA_VERSION
    dataset_id: UUID
    query: ReportQuery
    currency: str | None
    rows: list[UnifiedCampaignRow]
    summary: Metrics
    breakdown_totals: list[BreakdownTotal]
    timeseries: list[TimePoint]
    granularity: Literal["daily", "period"]


class UploadResponse(BaseModel):
    dataset: DatasetInfo
    report: ReportResponse
