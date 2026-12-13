"""Metric rows per (ad, scope) (plan.md Phase 2.6, analysis.md section 6.2).

One row per (ad, scope) pair that has deliveries in the case. Spend and
outcomes are pooled across that pair's deliveries; if any part is pending,
the pooled value is pending. Values stay exact (Decimal / Fraction) here;
rounding happens only when the row is rendered.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

from app.data.models import Delivery, OutcomeReport, Request, Scope, SecondaryReport
from app.data.normalize import id_sort_key

from .limits import LimitView
from .money import frac, meets_limit, pct
from .notes import LimitClass
from .snapshots import (
    CONFIRMED,
    PENDING,
    UNAVAILABLE,
    OutcomeSnapshot,
    SecondarySnapshot,
    select_outcome,
    select_secondary,
)

STALE_DAYS = 180


@dataclass
class PrimaryMetric:
    name: str
    value: Fraction | Decimal | int | None
    unit: str
    status: str


@dataclass
class SecondaryMetric:
    name: str
    status: str
    numerator: int | None
    denominator: int | None
    rate: Fraction | None
    operator: str
    limit: Decimal
    meets_limit: bool | None
    window_days: int | None
    report_ids: list[str] = field(default_factory=list)
    settles_on: date | None = None


@dataclass
class MetricRow:
    ad_id: str
    scope_id: str
    eligible: bool
    scope_cap_usd: Decimal | None
    delivery_ids: list[str]
    spend_usd: Decimal
    outcomes: int | None
    outcome_status: str
    outcome_report_ids: list[str]
    outcome_snapshots: list[OutcomeSnapshot]
    secondary: SecondaryMetric
    secondary_snapshots: list[SecondarySnapshot]
    primary: PrimaryMetric
    value_per_outcome_usd: Decimal | None
    value_source: str | None
    incentive_usd: Decimal
    limit: LimitView | None
    stale: bool
    latest_delivery_date: date
    post_cutoff_ids: list[str] = field(default_factory=list)

    @property
    def key(self) -> tuple[str, str]:
        return (self.ad_id, self.scope_id)

    @property
    def confirmed(self) -> bool:
        return self.outcome_status == CONFIRMED and self.secondary.status == CONFIRMED

    @property
    def outcomes_per_dollar(self) -> Fraction | None:
        if self.outcomes is None or self.spend_usd == 0:
            return None
        return Fraction(self.outcomes) / frac(self.spend_usd)


def pool_outcomes(snaps: list[OutcomeSnapshot]) -> tuple[int | None, str]:
    if not snaps:
        return None, UNAVAILABLE
    statuses = {s.status for s in snaps}
    if PENDING in statuses:
        return None, PENDING
    if UNAVAILABLE in statuses:
        return None, UNAVAILABLE
    total = sum(s.count or 0 for s in snaps)
    status = CONFIRMED if statuses == {CONFIRMED} else "partial_window"
    return total, status


def pool_secondary(snaps: list[SecondarySnapshot]) -> tuple[int | None, int | None, str]:
    if not snaps:
        return None, None, UNAVAILABLE
    statuses = {s.status for s in snaps}
    den_known = all(s.denominator is not None for s in snaps)
    den = sum(s.denominator or 0 for s in snaps) if den_known else None
    if PENDING in statuses:
        return None, den, PENDING
    if UNAVAILABLE in statuses:
        return None, den, UNAVAILABLE
    return sum(s.numerator or 0 for s in snaps), den, CONFIRMED


ValueLookup = Callable[[str, LimitView | None], tuple[Decimal | None, str | None]]


def default_value_lookup(request: Request) -> ValueLookup:
    """Value per outcome: request column, else the signed finance terms of the current limit."""

    def lookup(ad_id: str, limit: LimitView | None) -> tuple[Decimal | None, str | None]:
        if request.outcome_value_usd is not None:
            return request.outcome_value_usd, "request.outcome_value_usd"
        if limit and limit.note and limit.note.cls == LimitClass.FINANCE_TERMS and limit.note.contribution_usd:
            return limit.note.contribution_usd, limit.limit_id
        return None, None

    return lookup


def build_metric_rows(
    request: Request,
    scopes: Iterable[Scope],
    deliveries_for_scope: Callable[[str], list[Delivery]],
    outcomes_for: Callable[[str], list[OutcomeReport]],
    secondaries_for: Callable[[str], list[SecondaryReport]],
    limit_for: Callable[[str, str], LimitView],
    value_lookup: ValueLookup | None = None,
    incentive_usd: Decimal | None = None,
    include_ineligible: bool = True,
) -> list[MetricRow]:
    as_of = request.as_of
    value_lookup = value_lookup or default_value_lookup(request)
    incentive = incentive_usd if incentive_usd is not None else (request.incentive_cost_usd or Decimal(0))
    rows: list[MetricRow] = []
    for scope in scopes:
        if not scope.eligible and not include_ineligible:
            continue
        by_ad: dict[str, list[Delivery]] = defaultdict(list)
        for d in deliveries_for_scope(scope.scope_id):
            by_ad[d.ad_id].append(d)
        for ad_id in sorted(by_ad, key=id_sort_key):
            ds = by_ad[ad_id]
            o_snaps = [select_outcome(outcomes_for(d.delivery_id), d.delivery_id, request.success_event, as_of) for d in ds]
            s_snaps = [
                select_secondary(secondaries_for(d.delivery_id), d.delivery_id, request.secondary_metric, as_of)
                for d in ds
            ]
            outcomes, o_status = pool_outcomes(o_snaps)
            num, den, s_status = pool_secondary(s_snaps)
            rate = pct(num, den) if (s_status == CONFIRMED and num is not None and den) else None
            meets = meets_limit(rate, request.secondary_operator, request.secondary_limit_pct) if rate is not None else None
            spend = sum((d.spend_usd for d in ds), Decimal(0))
            limit = limit_for(scope.scope_id, ad_id)
            value, value_src = value_lookup(ad_id, limit)
            primary = compute_primary(request.objective, spend, outcomes, o_status, value, incentive)
            latest = max(d.delivery_date for d in ds)
            post_cutoff = sorted(
                {rj.source_id for s in o_snaps for rj in s.rejected if rj.reason == "post_cutoff"}
                | {rj.source_id for s in s_snaps for rj in s.rejected if rj.reason == "post_cutoff"},
                key=id_sort_key,
            )
            rows.append(
                MetricRow(
                    ad_id=ad_id,
                    scope_id=scope.scope_id,
                    eligible=bool(scope.eligible),
                    scope_cap_usd=scope.max_spend_usd,
                    delivery_ids=[d.delivery_id for d in ds],
                    spend_usd=spend,
                    outcomes=outcomes,
                    outcome_status=o_status,
                    outcome_report_ids=[s.report_id for s in o_snaps if s.report_id],
                    outcome_snapshots=o_snaps,
                    secondary=SecondaryMetric(
                        name=request.secondary_metric,
                        status=s_status,
                        numerator=num,
                        denominator=den,
                        rate=rate,
                        operator=request.secondary_operator,
                        limit=request.secondary_limit_pct,
                        meets_limit=meets,
                        window_days=s_snaps[0].window_days if len(s_snaps) == 1 else None,
                        report_ids=[s.report_id for s in s_snaps if s.report_id],
                        settles_on=max((s.settles_on for s in s_snaps if s.settles_on), default=None),
                    ),
                    secondary_snapshots=s_snaps,
                    primary=primary,
                    value_per_outcome_usd=value,
                    value_source=value_src,
                    incentive_usd=incentive,
                    limit=limit,
                    stale=(as_of - latest) > timedelta(days=STALE_DAYS),
                    latest_delivery_date=latest,
                    post_cutoff_ids=post_cutoff,
                )
            )
    return rows


def compute_primary(
    objective: str,
    spend: Decimal,
    outcomes: int | None,
    outcome_status: str,
    value_per_outcome: Decimal | None,
    incentive: Decimal,
) -> PrimaryMetric:
    if objective == "cost_per_outcome":
        if outcome_status != CONFIRMED or outcomes is None:
            return PrimaryMetric("cost_per_outcome", None, "USD", outcome_status)
        if outcomes == 0:
            return PrimaryMetric("cost_per_outcome", None, "USD", UNAVAILABLE)
        return PrimaryMetric("cost_per_outcome", frac(spend) / outcomes, "USD", CONFIRMED)
    if objective == "max_confirmed_outcomes":
        if outcome_status != CONFIRMED or outcomes is None:
            return PrimaryMetric("max_confirmed_outcomes", None, "count", outcome_status)
        return PrimaryMetric("max_confirmed_outcomes", outcomes, "count", CONFIRMED)
    if objective == "net_value":
        if outcome_status != CONFIRMED or outcomes is None:
            return PrimaryMetric("net_value", None, "USD", outcome_status)
        if value_per_outcome is None:
            return PrimaryMetric("net_value", None, "USD", UNAVAILABLE)
        net = Fraction(outcomes) * (frac(value_per_outcome) - frac(incentive)) - frac(spend)
        return PrimaryMetric("net_value", net, "USD", CONFIRMED)
    raise ValueError(f"unknown objective {objective!r}")


def efficiency(row: MetricRow, objective: str) -> Fraction | None:
    """Higher is better. Per-dollar efficiency decides the fill order (sample case_12)."""
    if row.primary.status != CONFIRMED or row.primary.value is None:
        return None
    if objective == "cost_per_outcome":
        return 1 / frac(row.primary.value) if row.primary.value else None  # type: ignore[arg-type]
    if row.spend_usd == 0:
        return None
    if objective == "max_confirmed_outcomes":
        return Fraction(row.outcomes or 0) / frac(row.spend_usd)
    if objective == "net_value":
        return frac(row.primary.value) / frac(row.spend_usd)  # type: ignore[arg-type]
    raise ValueError(objective)


def rank_key(row: MetricRow, objective: str) -> tuple:
    """Sort key, best first: efficiency desc, outcomes desc, secondary safer first, then IDs."""
    eff = efficiency(row, objective)
    rate = row.secondary.rate if row.secondary.rate is not None else Fraction(0)
    safer = rate if row.secondary.operator == "<=" else -rate
    return (
        -(eff if eff is not None else Fraction(-(10**9))),
        -(row.outcomes or 0),
        safer,
        id_sort_key(row.ad_id),
        id_sort_key(row.scope_id),
    )
