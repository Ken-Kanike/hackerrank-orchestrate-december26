"""The constraint sheet: question facts the solver must apply (plan.md Phase 6.4).

Every field carries ``quote``, an exact substring of the question that the
fact was read from. Phase 4 fills it with the deterministic regex reader;
Phase 6 adds the LLM reader and merges both, keeping the same contract.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field


class Quoted(BaseModel):
    quote: str


class Asks(BaseModel):
    allocation: bool = True
    creative_recommendation: bool = False
    analyzed_comparison: bool = False
    proposed_test: bool = False
    test_feasibility: bool = False
    peer_benchmark: bool = False
    explain_disagreement: bool = False
    new_creative_brief: bool = False


class SharedCap(Quoted):
    ads: list[str]
    amount_usd: Decimal
    published_on: date | None = None
    effective_on: date | None = None
    superseded: list[dict[str, str]] = Field(default_factory=list)  # earlier values seen in the question


class PerAdValue(Quoted):
    ad_id: str
    value_usd: Decimal
    effective_on: date | None = None


class ValueFact(Quoted):
    value_usd: Decimal


class IntFact(Quoted):
    value: int


class AuditFloor(Quoted):
    floor_pct: Decimal
    formula: str


class ExtraSecondaryGate(Quoted):
    """A second guardrail stated only in the question, e.g. zero live-mode misroutes."""

    metric_keywords: list[str]
    operator: str  # "==", "<=", ">="
    value: Decimal
    unit: str = "count"  # count | percent


class WorstCase(Quoted):
    known: int
    unresolved: int
    denominator: int
    limit_pct: Decimal
    adjudicated: int | None = None
    max_add_per_unresolved: int = 1


class FixedOptionLeg(BaseModel):
    ad_id: str
    market: str
    spend_usd: Decimal
    outcomes: int
    secondary_num: int | None = None
    secondary_den: int | None = None


class FixedOption(Quoted):
    name: str
    legs: list[FixedOptionLeg]

    @property
    def price_usd(self) -> Decimal:
        return sum((leg.spend_usd for leg in self.legs), Decimal(0))


class FixedOptions(Quoted):
    options: list[FixedOption]
    combined_limit_pct: Decimal | None = None
    per_market_limit_pct: Decimal | None = None
    overlapping: bool = True  # "The bundle overlaps both standalone buys"


class TestPrices(Quoted):
    per_arm_usd: Decimal | None = None
    setup_fee_usd: Decimal | None = None
    result_needed_by: date | None = None
    test_market_hint: str | None = None


class ReferenceDelivery(Quoted):
    delivery_id: str
    role: str = "reference"  # reference | peer


class CreativeCue(Quoted):
    cue: str


class ConditionalRule(Quoted):
    condition: str
    action: str
    ad_id: str | None = None


class ConstraintSheet(BaseModel):
    source: str = "regex"  # regex | llm | merged
    family: str | None = None
    asks: Asks = Field(default_factory=Asks)
    budget_mentioned_usd: Decimal | None = None
    shared_caps: list[SharedCap] = Field(default_factory=list)
    per_ad_values: list[PerAdValue] = Field(default_factory=list)
    incentive_usd: ValueFact | None = None
    min_confirmed_outcomes: IntFact | None = None
    block_mode: Quoted | None = None  # "Book at most one complete block ... round down"
    reservation_mode: Quoted | None = None  # "The reservations are full-budget alternatives ..."
    fixed_options: FixedOptions | None = None
    audit_floor: AuditFloor | None = None
    extra_secondary_gates: list[ExtraSecondaryGate] = Field(default_factory=list)
    worst_case: WorstCase | None = None
    test_prices: TestPrices | None = None
    reference_deliveries: list[ReferenceDelivery] = Field(default_factory=list)
    required_creative_cues: list[CreativeCue] = Field(default_factory=list)
    conditional_rules: list[ConditionalRule] = Field(default_factory=list)
    defer_pending_audit: Quoted | None = None
    mentioned_ads: list[str] = Field(default_factory=list)
    mentioned_deliveries: list[str] = Field(default_factory=list)
    mentioned_scopes: list[str] = Field(default_factory=list)
    mentioned_dates: list[date] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
