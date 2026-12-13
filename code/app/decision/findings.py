"""Explanations the question is testing for: unusable references, deck credit, future limit windows, unverified rules."""

from __future__ import annotations

from app.core.metrics import STALE_DAYS
from app.core.money import fmt_usd
from app.core.notes import NoteClass, classify_measurement

from .constraints import ConstraintSheet
from .facts import CaseFacts


def findings(facts: CaseFacts, sheet: ConstraintSheet) -> list[tuple[str, str]]:
    """(source_id, sentence) pairs, each grounded in one record."""
    req = facts.request
    out: list[tuple[str, str]] = []
    for ref in facts.references:
        why = []
        if not ref.in_case:
            why.append("it is outside this request's placements")
        elif not ref.scope.eligible:
            why.append("its placement is not bookable for this request")
        if ref.days_before_as_of > STALE_DAYS:
            why.append(f"it is {ref.days_before_as_of} days old")
        if ref.ad.is_peer:
            why.append("it is a peer campaign with its own offer and market")
        if ref.outcome.count is None:
            why.append(f"it has no settled {req.success_event.replace('_', ' ')} count")
        if why:
            out.append((ref.delivery.delivery_id, f"{ref.delivery.delivery_id} is not a benchmark: {', '.join(why)}."))
    seen: set[str] = set()
    for row in facts.rows:
        for did in row.delivery_ids:
            for rep in facts.reports.get(did, []):
                if rep.reported_on <= req.as_of and rep.report_id not in seen and \
                        classify_measurement(rep.measurement_definition) == NoteClass.PLANNING_DECK:
                    seen.add(rep.report_id)
                    out.append((rep.report_id, f"{rep.report_id} is a planning-deck figure, not a settled count; "
                                               "credit follows the delivery reports."))
    for (sid, ad_id), lim in facts.limits.items():
        for row in lim.future:
            if row.reported_on <= req.as_of and row.max_spend_usd and any(r.key == (ad_id, sid) and r.eligible for r in facts.rows):
                out.append((row.limit_id, f"A {fmt_usd(row.max_spend_usd)} limit for {ad_id} starts "
                                          f"{row.effective_on.isoformat()}; it does not apply today."))
    return out[:4]
