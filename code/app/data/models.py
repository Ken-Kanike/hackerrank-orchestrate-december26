"""Typed, immutable row models for every input table (plan.md Phase 1)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

Split = Literal["scored", "sample"]


@dataclass(frozen=True, slots=True)
class Request:
    case_id: str
    campaign_id: str
    question: str
    as_of: date
    decision_deadline: date
    budget_usd: Decimal
    objective: str
    success_event: str
    outcome_value_usd: Decimal | None
    incentive_cost_usd: Decimal | None
    secondary_metric: str
    secondary_operator: str
    secondary_limit_pct: Decimal
    split: Split


@dataclass(frozen=True, slots=True)
class Scope:
    scope_id: str
    case_id: str | None
    country: str
    region: str | None
    audience: str
    platform: str
    channel: str
    device: str | None
    os: str | None
    language: str | None
    age_band: str | None
    age_band_norm: str | None
    eligible: bool | None
    max_spend_usd: Decimal | None

    @property
    def is_peer(self) -> bool:
        return self.case_id is None


@dataclass(frozen=True, slots=True)
class Ad:
    ad_id: str
    campaign_id: str
    ad_copy: str | None
    first_line: str | None
    cta: str | None
    cta_norm: str | None
    media_paths: tuple[str, ...]
    ad_source: str
    brand: str

    @property
    def is_peer(self) -> bool:
        return self.ad_source == "peer"


@dataclass(frozen=True, slots=True)
class Delivery:
    delivery_id: str
    scope_id: str
    ad_id: str
    delivery_date: date
    impressions: int
    clicks: int
    interactions: int | None
    video_starts: int | None
    spend_usd: Decimal


@dataclass(frozen=True, slots=True)
class OutcomeReport:
    report_id: str
    delivery_id: str
    event: str
    stage: str
    count: int | None
    reported_on: date
    settles_on: date | None
    measurement_definition: str | None


@dataclass(frozen=True, slots=True)
class SecondaryReport:
    report_id: str
    delivery_id: str
    metric: str
    numerator: int | None
    denominator: int | None
    window_days: int
    reported_on: date
    settles_on: date | None


@dataclass(frozen=True, slots=True)
class AdLimit:
    limit_id: str
    scope_id: str
    ad_id: str
    max_spend_usd: Decimal | None
    remaining_capacity: int | None
    effective_on: date
    reported_on: date
    reason: str


@dataclass(frozen=True, slots=True)
class ABTestRow:
    comparison_id: str
    arm_id: str
    delivery_id: str
    assignment_method: str
    changed_element: str
    held_fixed: str
    reported_on: date


@dataclass(frozen=True, slots=True)
class VideoSegment:
    segment_report_id: str
    delivery_id: str
    segment_start_ms: int
    segment_end_ms: int
    playbacks_at_start: int
    playbacks_at_end: int
    cta_clicks: int | None
    reported_on: date


@dataclass(frozen=True, slots=True)
class Brief:
    campaign_id: str
    slug: str
    title: str
    text: str
    sections: dict[str, str] = field(default_factory=dict)
    # Brief convention: "If the cohort has zero confirmed ... leave the ratio blank."
    zero_outcome_ratio_blank: bool = False


@dataclass(frozen=True, slots=True)
class MediaFile:
    rel_path: str  # relative to the dataset dir, e.g. "media/amul/x.jpg"
    size_bytes: int
    kind: Literal["image", "video", "other"]


@dataclass(frozen=True, slots=True)
class SampleOutputRow:
    case_id: str
    allocations: list
    unallocated_budget_usd: Decimal
    decision_metrics: list
    creative_recommendations: list
    comparisons: list
    evidence_refs: list
    rationale: str
