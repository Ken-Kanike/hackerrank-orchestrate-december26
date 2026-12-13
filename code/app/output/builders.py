"""Turn a Decision into one output record (plan.md Phase 2.10).

Every number comes from the facts and the decision; the rationale here is a
deterministic template. Phase 6 may rewrite prose, never numbers.
Creative recommendations stay empty until the Phase 7 creative layer exists.
"""

from __future__ import annotations

import re
from decimal import Decimal

from app.core.ab import ComparisonResult
from app.core.metrics import MetricRow
from app.core.money import fmt_pct, fmt_usd, render_metric, render_number
from app.core.snapshots import CONFIRMED, PENDING
from app.data.normalize import id_sort_key
from app.decision.constraints import ConstraintSheet
from app.decision.creative import placement_rules, recommendations
from app.decision.facts import CaseFacts
from app.decision.findings import findings
from app.decision.policy import Decision
from app.output.testplan import design_test


def _place(facts: CaseFacts, scope_id: str) -> str:
    s = next((x for x in facts.scopes if x.scope_id == scope_id), None)
    if s is None:
        return scope_id
    return s.region or s.country


def build_allocations(decision: Decision) -> list[dict]:
    out = []
    for a in sorted(decision.solve.allocations, key=lambda a: (id_sort_key(a.scope_id), id_sort_key(a.ad_id))):
        out.append({"ad_variant_id": a.ad_id, "scope": {"scope_id": a.scope_id}, "allocation_usd": render_number(a.amount_usd)})
    return out


def _metric_entry(row: MetricRow, decision: Decision) -> dict:
    sec = row.secondary
    ov = decision.overrides.get(row.key)
    if ov is not None:
        sec_d = {"name": sec.name, "value": render_metric(ov.rate), "unit": "percent", "status": ov.status,
                 "operator": sec.operator, "limit": render_number(sec.limit), "meets_limit": ov.meets_limit}
        wc = ov.worst
        if wc is not None:  # unresolved reviews: state both ends, not one number
            sec_d["uncertainty"] = {"best_case": render_metric(wc.best_rate), "worst_case": render_metric(wc.worst_rate),
                                    "unit": "percent", "max_additional_failures": wc.tolerable_additional}
    else:
        sec_d = {"name": sec.name, "value": render_metric(sec.rate), "unit": "percent", "status": sec.status,
                 "operator": sec.operator, "limit": render_number(sec.limit), "meets_limit": sec.meets_limit}
    if sec.numerator is not None:
        sec_d["numerator"] = sec.numerator
    if sec.denominator is not None:
        sec_d["denominator"] = sec.denominator
    p = row.primary
    entry = {
        "ad_variant_id": row.ad_id,
        "scope": {"scope_id": row.scope_id},
        "spend_usd": render_metric(row.spend_usd),
        "qualifying_outcomes": row.outcomes,
        "primary": {"name": p.name, "value": render_metric(p.value), "unit": p.unit, "status": p.status},  # type: ignore[arg-type]
        "secondary": sec_d,
    }
    details = decision.solve.details
    forecasts = [{"name": "projected_outcomes", "value": o.projected_outcomes, "unit": "count", "status": "projected",
                  "price_usd": render_number(o.price_usd)}
                 for o in details.get("blocks") or details.get("reservations") or []
                 if (o.ad_id, o.scope_id) == (row.ad_id, row.scope_id)]
    if forecasts:
        entry["forecasts"] = forecasts
    return entry


def build_decision_metrics(facts: CaseFacts, decision: Decision) -> list[dict]:
    rows = sorted(facts.eligible_rows, key=lambda r: (id_sort_key(r.scope_id), id_sort_key(r.ad_id)))
    return [_metric_entry(r, decision) for r in rows]


def _arm_text(arm, objective: str) -> str:  # type: ignore[no-untyped-def]
    who = f"{arm.arm_id} ({', '.join(arm.ad_ids)}"
    who += f", pooled {len(arm.delivery_ids)} deliveries)" if arm.pooled else ")"
    if arm.outcome_status == CONFIRMED and arm.outcomes is not None:
        prim = f"{fmt_usd(arm.spend_usd)} spend, {arm.outcomes} qualifying outcomes"
        if objective == "cost_per_outcome" and arm.outcomes:
            prim += f" ({fmt_usd(arm.spend_usd / arm.outcomes)} each)"
    else:
        prim = f"{fmt_usd(arm.spend_usd)} spend, qualifying outcomes {arm.outcome_status}"
    if arm.sec_status == CONFIRMED and arm.rate is not None:
        verdict = "meets" if arm.meets_limit else "misses"
        sec = f"{arm.sec_numerator} of {arm.sec_denominator} = {fmt_pct(arm.rate)}, {verdict} the limit"
    else:
        sec = f"secondary {arm.sec_status}"
    return f"{who}: {prim}; {sec}"


def _held_fixed(text: str) -> list[str]:
    parts = [p.strip(" .") for p in text.replace(" and ", ", ").split(",")]
    return [p for p in parts if p] or ["not recorded"]


def build_analyzed(c: ComparisonResult, facts: CaseFacts) -> dict:
    req = facts.request
    arms_txt = "; ".join(_arm_text(a, req.objective) for a in c.arms)
    met = [a.arm_id for a in c.arms if a.meets_limit is True]
    pend = [a.arm_id for a in c.arms if a.outcome_status == PENDING or a.sec_status == PENDING]
    finding = f"{arms_txt}. Arms meeting the {req.secondary_metric} {req.secondary_operator} " \
              f"{render_number(req.secondary_limit_pct)}% limit: {', '.join(met) or 'none'}."
    if pend:
        finding += f" Pending at the cutoff: {', '.join(pend)}."
    if not c.isolation.isolated:
        finding += f" The arms differ in more than one element ({', '.join(c.isolation.catalog_diffs + (['played portion'] if c.isolation.playback_diff else []))}), so the result is not attributable to one change."
    varied = [c.isolation.element] if c.isolation.element else (c.isolation.catalog_diffs or [c.isolation.declared_change])
    return {
        "status": "analyzed",
        "comparison_id": c.comparison_id,
        "arms": [a.arm_id for a in c.arms],
        "varied": [v for v in varied if v] or ["not recorded"],
        "held_fixed": _held_fixed(c.held_fixed_text),
        "finding": finding,
    }


def build_proposed(facts: CaseFacts, sheet: ConstraintSheet, decision: Decision) -> dict | None:
    if not (sheet.asks.proposed_test or sheet.test_prices is not None):
        return None
    plan = design_test(facts, sheet, decision)
    entry: dict = {
        "status": "proposed",
        "comparison_id": None,
        "arms": plan.arms,
        "varied": plan.varied,
        "held_fixed": plan.held_fixed,
        "decision_rule": plan.decision_rule,
    }
    tc = decision.test
    if tc is not None:
        entry["estimated_cost_usd"] = render_number(tc.estimated_cost_usd)
        entry["available_for_test_usd"] = render_number(tc.available_for_test_usd)
        entry["fits_budget"] = tc.fits_budget
        if tc.fits_deadline is not None:
            entry["fits_deadline"] = tc.fits_deadline
    return entry


def build_creative(facts: CaseFacts, sheet: ConstraintSheet, decision: Decision,
                   descriptions: dict[str, dict] | None = None) -> list[dict]:
    funded = [a.ad_id for a in sorted(decision.solve.allocations, key=lambda a: -a.amount_usd)]
    return recommendations(facts, sheet, funded, descriptions)


def build_comparisons(facts: CaseFacts, sheet: ConstraintSheet, decision: Decision) -> list[dict]:
    out = [build_analyzed(c, facts) for c in facts.comparisons if c.visible]
    prop = build_proposed(facts, sheet, decision)
    if prop is not None:
        out.append(prop)
    return out


def build_evidence(facts: CaseFacts, sheet: ConstraintSheet, decision: Decision) -> list[dict]:
    req = facts.request
    refs: list[dict] = []
    seen: set[str] = set()

    def add(sid: str | None, detail: str) -> None:
        if sid and sid not in seen:
            seen.add(sid)
            refs.append({"source_id": sid, "detail": detail})

    add(req.case_id, f"Budget {fmt_usd(req.budget_usd)}, objective {req.objective}, evidence cutoff {req.as_of.isoformat()}, "
        f"{req.secondary_metric} {req.secondary_operator} {render_number(req.secondary_limit_pct)}%.")
    for s in facts.scopes:
        if s.eligible:
            cap = fmt_usd(s.max_spend_usd) if s.max_spend_usd is not None else "not recorded"
            add(s.scope_id, f"Eligible placement in {s.region or s.country}. Spend cap {cap}.")
    for r in sorted(facts.eligible_rows, key=lambda r: (id_sort_key(r.scope_id), id_sort_key(r.ad_id))):
        place = _place(facts, r.scope_id)
        for d in facts.deliveries:
            if d.delivery_id in r.delivery_ids:
                add(d.delivery_id, f"{d.ad_id} ran in {place} on {d.delivery_date.isoformat()} and spent {fmt_usd(d.spend_usd)}.")
        for snap in r.outcome_snapshots:
            if snap.report_id:
                cnt = f"{snap.count} confirmed" if snap.status == CONFIRMED else snap.status
                add(snap.report_id, f"{place} {req.success_event} for {r.ad_id} ({snap.delivery_id}): {cnt}.")
        for snap in r.secondary_snapshots:
            if not snap.report_id:
                continue
            if snap.status == CONFIRMED:
                add(snap.report_id, f"{place} {snap.metric} for {r.ad_id}: {snap.numerator} of {snap.denominator}"
                    f"{f' over {snap.window_days} days' if snap.window_days else ''}.")
            else:
                exp = f" Expected {snap.settles_on.isoformat()}." if snap.settles_on else ""
                add(snap.report_id, f"{place} {snap.metric} for {r.ad_id} is {snap.status}.{exp}")
    for a in decision.solve.allocations:
        if a.binding_source and a.binding_source.startswith("ad-limit"):
            lim = facts.limits.get((a.scope_id, a.ad_id))
            cap = fmt_usd(lim.cap_usd) if lim and lim.cap_usd is not None else "recorded"
            add(a.binding_source, f"Current limit for {a.ad_id} in {_place(facts, a.scope_id)}: {cap} ({a.binding}).")
    for c in facts.comparisons:
        if c.visible:
            add(c.comparison_id, f"Completed comparison of {', '.join(a.arm_id for a in c.arms)} reported {c.reported_on.isoformat()}.")
    for ref in facts.references:
        add(ref.delivery.delivery_id, f"Reference delivery: {ref.ad.ad_id} in {ref.scope.region or ref.scope.country} "
            f"on {ref.delivery.delivery_date.isoformat()}, spend {fmt_usd(ref.delivery.spend_usd)}.")
    for sid, sentence in findings(facts, sheet):
        add(sid, sentence)
    for rec in build_creative(facts, sheet, decision):
        add(rec["source_id"], f"Creative basis for {rec['ad_variant_id']}: {rec['element']}.")
    return refs


def build_rationale(facts: CaseFacts, decision: Decision, sheet: ConstraintSheet | None = None) -> str:
    req = facts.request
    parts: list[str] = []
    allocs = decision.solve.allocations
    if allocs:
        funded = "; ".join(
            f"{a.ad_id} in {_place(facts, a.scope_id)} {fmt_usd(a.amount_usd)} (bound by {a.binding.replace('_', ' ')})"
            for a in allocs
        )
        parts.append(f"Fund {funded}.")
    else:
        parts.append("Fund nothing.")
    if decision.mode == "greedy" and allocs:
        parts.append(f"Placements that pass every gate are funded best {req.objective.replace('_', ' ')} per dollar first.")
    elif decision.mode == "block":
        b = decision.solve.details.get("chosen_block")
        if b is not None:
            parts.append(f"One complete block is booked; it projects {b.projected_outcomes} outcomes, rounded down.")  # type: ignore[attr-defined]
    elif decision.mode == "reservation" and allocs:
        b = decision.solve.details.get("chosen_reservation")
        parts.append(f"The reservation with the best projected net value ({fmt_usd(b.projected_net_value)}) is booked.")  # type: ignore[union-attr]
    elif decision.mode == "fixed_options" and allocs:
        parts.append(f"Chosen options: {', '.join(decision.solve.details.get('chosen_options', []))}, "  # type: ignore[arg-type]
                     f"{decision.solve.details.get('projected_outcomes')} projected outcomes.")
    for key, ov in decision.overrides.items():
        wc = ov.worst
        if wc is not None:
            parts.append(f"Unresolved reviews put {key[0]} between {fmt_pct(wc.best_rate)} (best case) and "
                         f"{fmt_pct(wc.worst_rate)} (worst case); it can tolerate {wc.tolerable_additional} more failure(s) "
                         f"than recorded. A settled report above the {render_number(req.secondary_limit_pct)}% limit "
                         f"would remove the funding.")
    blocked = [r for r in facts.eligible_rows if r.key not in {f.key for f in decision.fundable}]
    for r in blocked[:4]:
        failed = [g for g in decision.gates[r.key] if g.passed is not True]
        if failed:
            parts.append(f"{r.ad_id} in {_place(facts, r.scope_id)} is held back: {failed[0].detail}.")
    if sheet is not None:
        parts += [sentence for _sid, sentence in findings(facts, sheet)]
    funded_ids = {a.ad_id for a in allocs}
    for ad_id in sorted(funded_ids, key=id_sort_key):
        if any(n.startswith(f"{ad_id}:") and "visual check" in n for n in decision.notes):
            parts.append(f"Before booking, check {ad_id} against its signed artwork rule: that visual check has not been run.")
    for ad_id, rule in sorted(placement_rules(facts).items(), key=lambda kv: id_sort_key(kv[0])):
        crop = re.search(r"top (\d+)% of its height", rule)
        if crop and ad_id in funded_ids:
            parts.append(f"Serve {ad_id} only as the cleared top {crop.group(1)}% crop, with its caption and button unchanged.")
    parts.append(f"Leave {fmt_usd(decision.unallocated_usd)} unallocated.")
    return " ".join(parts)


def build_record(facts: CaseFacts, sheet: ConstraintSheet, decision: Decision) -> dict:
    return {
        "case_id": facts.request.case_id,
        "allocations": build_allocations(decision),
        "unallocated_budget_usd": render_number(decision.unallocated_usd),
        "decision_metrics": build_decision_metrics(facts, decision),
        "creative_recommendations": build_creative(facts, sheet, decision),
        "comparisons": build_comparisons(facts, sheet, decision),
        "evidence_refs": build_evidence(facts, sheet, decision),
        "rationale": build_rationale(facts, decision, sheet),
    }


def budget_of(facts: CaseFacts) -> Decimal:
    return facts.request.budget_usd
