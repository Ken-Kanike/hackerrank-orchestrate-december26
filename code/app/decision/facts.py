"""Evidence gathering for one case (Tier 1 fact nodes, plan.md section 2.2).

Everything here reads the repository and applies the cutoff; nothing here
decides what to fund.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.core.ab import ComparisonResult, arm_results, isolation_check
from app.core.limits import LimitView, current_limit
from app.core.metrics import MetricRow, build_metric_rows
from app.core.snapshots import OutcomeSnapshot, SecondarySnapshot, select_outcome, select_secondary
from app.core.video import SegmentStat, segment_stats
from app.data.models import Ad, Brief, Delivery, OutcomeReport, Request, Scope
from app.data.normalize import id_sort_key
from app.data.repository import Repository

from .constraints import ConstraintSheet


@dataclass
class ReferenceFacts:
    delivery: Delivery
    scope: Scope
    ad: Ad
    role: str
    in_case: bool
    outcome: OutcomeSnapshot
    secondary: SecondarySnapshot
    other_events: list[tuple[str, int | None, str]]  # (event, count, report_id) visible at cutoff
    days_before_as_of: int


@dataclass
class CaseFacts:
    request: Request
    brief: Brief | None
    scopes: list[Scope]
    deliveries: list[Delivery]
    limits: dict[tuple[str, str], LimitView]
    rows: list[MetricRow]
    comparisons: list[ComparisonResult]
    video: dict[str, list[SegmentStat]]
    references: list[ReferenceFacts]
    ads: dict[str, Ad]
    extra_secondary: dict[tuple[str, str], dict[str, SecondarySnapshot]] = field(default_factory=dict)
    reports: dict[str, list[OutcomeReport]] = field(default_factory=dict)  # raw outcome rows per case delivery

    @property
    def eligible_rows(self) -> list[MetricRow]:
        return [r for r in self.rows if r.eligible]


def load_case(repo: Repository, case_id: str) -> tuple[Request, Brief | None, list[Scope]]:
    req = repo.request(case_id)
    return req, repo.brief_for(req.campaign_id), repo.scopes_for_case(case_id)


def case_deliveries(repo: Repository, scopes: list[Scope]) -> list[Delivery]:
    out: list[Delivery] = []
    for s in scopes:
        out.extend(repo.deliveries_for_scope(s.scope_id))
    return out


def case_limits(repo: Repository, request: Request, scopes: list[Scope], deliveries: list[Delivery]) -> dict[tuple[str, str], LimitView]:
    pairs = {(d.scope_id, d.ad_id) for d in deliveries}
    for s in scopes:
        for lim in repo.limits_by_scope.get(s.scope_id, []):
            pairs.add((lim.scope_id, lim.ad_id))
    return {
        (sid, aid): current_limit(repo.limits_for(sid, aid), sid, aid, request.as_of)
        for sid, aid in sorted(pairs, key=lambda p: (id_sort_key(p[0]), id_sort_key(p[1])))
    }


def value_lookup_for(request: Request, sheet: ConstraintSheet | None):  # type: ignore[no-untyped-def]
    """Value per outcome: request column, then per-ad values from the question, then signed finance terms."""
    per_ad = {v.ad_id: v for v in (sheet.per_ad_values if sheet else [])}

    def lookup(ad_id: str, limit: LimitView | None):  # type: ignore[no-untyped-def]
        if request.outcome_value_usd is not None:
            return request.outcome_value_usd, "request.outcome_value_usd"
        if ad_id in per_ad:
            return per_ad[ad_id].value_usd, "question"
        if limit and limit.note and limit.note.contribution_usd is not None:
            return limit.note.contribution_usd, limit.limit_id
        return None, None

    return lookup


def gather(repo: Repository, case_id: str, sheet: ConstraintSheet | None = None) -> CaseFacts:
    req, brief, scopes = load_case(repo, case_id)
    deliveries = case_deliveries(repo, scopes)
    limits = case_limits(repo, req, scopes, deliveries)
    incentive = sheet.incentive_usd.value_usd if sheet and sheet.incentive_usd else None
    rows = build_metric_rows(
        req,
        scopes,
        repo.deliveries_for_scope,
        repo.outcomes_for,
        repo.secondaries_for,
        lambda sid, aid: limits.get((sid, aid)) or current_limit([], sid, aid, req.as_of),
        value_lookup=value_lookup_for(req, sheet),
        incentive_usd=incentive,
    )
    case_delivery_ids = {d.delivery_id for d in deliveries}
    comps: list[ComparisonResult] = []
    comp_ids = sorted({r.comparison_id for d in deliveries for r in repo.ab_rows_for_delivery(d.delivery_id)}, key=id_sort_key)
    for cid in comp_ids:
        rows_ab = repo.ab_by_comparison[cid]
        if not all(r.delivery_id in case_delivery_ids for r in rows_ab):
            continue
        arms = arm_results(
            rows_ab, repo.deliveries, repo.outcomes_for, repo.secondaries_for, req.success_event,
            req.secondary_metric, req.secondary_operator, req.secondary_limit_pct, req.as_of,
        )
        iso = None
        if len(arms) == 2:
            ad_a, ad_b = repo.ads[arms[0].ad_ids[0]], repo.ads[arms[1].ad_ids[0]]
            seg_a = [s for d in arms[0].delivery_ids for s in repo.segments_for(d) if s.reported_on <= req.as_of]
            seg_b = [s for d in arms[1].delivery_ids for s in repo.segments_for(d) if s.reported_on <= req.as_of]
            iso = isolation_check(ad_a, ad_b, seg_a, seg_b, declared_change=rows_ab[-1].changed_element)
        reported = max(r.reported_on for r in rows_ab)
        if iso is not None:
            comps.append(ComparisonResult(cid, reported, arms, iso, rows_ab[0].held_fixed, reported <= req.as_of))
    video = {
        d.delivery_id: segment_stats(repo.segments_for(d.delivery_id), req.as_of)
        for d in deliveries
        if repo.segments_for(d.delivery_id)
    }
    references: list[ReferenceFacts] = []
    for ref in sheet.reference_deliveries if sheet else []:
        d = repo.deliveries.get(ref.delivery_id)
        if d is None:
            continue
        scope = repo.scopes[d.scope_id]
        outs = [o for o in repo.outcomes_for(d.delivery_id) if o.reported_on <= req.as_of]
        latest_by_event: dict[str, tuple[int | None, str]] = {}
        for o in outs:
            latest_by_event[o.event] = (o.count, o.report_id)
        references.append(
            ReferenceFacts(
                delivery=d,
                scope=scope,
                ad=repo.ads[d.ad_id],
                role=ref.role,
                in_case=d.delivery_id in case_delivery_ids,
                outcome=select_outcome(repo.outcomes_for(d.delivery_id), d.delivery_id, req.success_event, req.as_of),
                secondary=select_secondary(repo.secondaries_for(d.delivery_id), d.delivery_id, req.secondary_metric, req.as_of),
                other_events=[(e, c, rid) for e, (c, rid) in sorted(latest_by_event.items())],
                days_before_as_of=(req.as_of - d.delivery_date).days,
            )
        )
    extra: dict[tuple[str, str], dict[str, SecondarySnapshot]] = {}
    if sheet and sheet.extra_secondary_gates:
        for row in rows:
            metrics: dict[str, SecondarySnapshot] = {}
            for did in row.delivery_ids:
                for rep in repo.secondaries_for(did):
                    if rep.metric != req.secondary_metric and rep.metric not in metrics:
                        metrics[rep.metric] = select_secondary(repo.secondaries_for(did), did, rep.metric, req.as_of)
            extra[row.key] = metrics
    ads = {a: repo.ads[a] for a in sorted({d.ad_id for d in deliveries}, key=id_sort_key)}
    reports = {d.delivery_id: repo.outcomes_for(d.delivery_id) for d in deliveries}
    return CaseFacts(req, brief, scopes, deliveries, limits, rows, comps, video, references, ads, extra, reports)
