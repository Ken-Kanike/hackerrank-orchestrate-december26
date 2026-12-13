"""Deterministic nodes of the default graph (plan.md Phase 4.6).

Each node wraps one Phase 1-2 function; the logic lives in app/core,
app/decision and app/output so it stays testable without the engine.
"""

from __future__ import annotations

from typing import Any

from app.core.money import render_number
from app.decision.facts import gather
from app.decision.families import route_family
from app.decision.policy import decide
from app.decision.regex_reader import quote_is_valid, read_question
from app.engine.context import RunContext
from app.engine.node import Node
from app.engine.registry import register
from app.output import builders
from app.output.contract import validate_record


@register
class LoadRequest(Node):
    name, kind, requires, provides = "load_request", "io", ("case_id",), "request"

    async def run(self, ctx: RunContext, case_id: str) -> Any:  # type: ignore[override]
        return ctx.repo.request(case_id)

    def digest(self, v: Any) -> Any:
        return {"case_id": v.case_id, "campaign_id": v.campaign_id, "as_of": v.as_of.isoformat(),
                "budget_usd": render_number(v.budget_usd), "objective": v.objective}


@register
class LoadBrief(Node):
    name, kind, requires, provides = "load_brief", "io", ("request",), "brief"
    optional = True

    async def run(self, ctx: RunContext, request: Any) -> Any:  # type: ignore[override]
        return ctx.repo.brief_for(request.campaign_id)

    def digest(self, v: Any) -> Any:
        return None if v is None else {"campaign_id": v.campaign_id, "zero_outcome_ratio_blank": v.zero_outcome_ratio_blank}


@register
class RegexReader(Node):
    name, kind, requires, provides = "regex_reader", "decision", ("request",), "regex_sheet"

    async def run(self, ctx: RunContext, request: Any) -> Any:  # type: ignore[override]
        sheet = read_question(request)
        bad = quote_is_valid(sheet, request.question)
        if bad:
            raise ValueError(f"constraint quotes not found in the question: {bad}")
        return sheet

    def digest(self, v: Any) -> Any:
        return v.model_dump(mode="json", exclude_defaults=True)


@register
class FamilyRouter(Node):
    name, kind, requires, provides = "family_router", "decision", ("request",), "family"

    async def run(self, ctx: RunContext, request: Any) -> Any:  # type: ignore[override]
        return route_family(request.question)

    def digest(self, v: Any) -> Any:
        return {"family": v.family, "name": v.name, "matched": v.matched}


@register
class CaseFactsNode(Node):
    name, kind, requires, provides = "case_facts", "fact", ("case_id", "constraints", "note_classes"), "facts"

    async def run(self, ctx: RunContext, case_id: str, constraints: Any, note_classes: Any) -> Any:  # type: ignore[override]
        return gather(ctx.repo, case_id, constraints)

    def digest(self, v: Any) -> Any:
        return {
            "scopes": [s.scope_id for s in v.scopes],
            "eligible": [s.scope_id for s in v.scopes if s.eligible],
            "deliveries": len(v.deliveries),
            "rows": [{"ad": r.ad_id, "scope": r.scope_id, "eligible": r.eligible, "spend": str(r.spend_usd),
                      "outcomes": r.outcomes, "outcome_status": r.outcome_status,
                      "secondary": [r.secondary.numerator, r.secondary.denominator, r.secondary.status],
                      "limit": r.limit.limit_id if r.limit else None, "post_cutoff_ignored": r.post_cutoff_ids}
                     for r in v.rows],
            "comparisons": [c.comparison_id for c in v.comparisons],
            "references": [x.delivery.delivery_id for x in v.references],
        }


@register
class Policy(Node):
    name, kind, requires, provides = "policy", "decision", ("facts", "constraints", "family", "vision"), "decision"

    async def run(self, ctx: RunContext, facts: Any, constraints: Any, family: Any, vision: Any) -> Any:  # type: ignore[override]
        d = decide(facts, constraints, ctx.settings.null_scope_cap_policy, (vision or {}).get("verdicts"))
        ctx.trace.event("decision_log", mode=d.mode, family=family.family, log=d.solve.log, notes=d.notes)
        return d

    def digest(self, v: Any) -> Any:
        return {"mode": v.mode, "allocations": [[a.ad_id, a.scope_id, str(a.amount_usd), a.binding, a.binding_source]
                                                for a in v.solve.allocations],
                "unallocated": str(v.unallocated_usd),
                "gates": {f"{k[0]}@{k[1]}": [g.code for g in gs] for k, gs in v.gates.items()},
                "test": None if v.test is None else {"estimated": str(v.test.estimated_cost_usd),
                                                     "available": str(v.test.available_for_test_usd),
                                                     "fits_budget": v.test.fits_budget}}


@register
class Comparisons(Node):
    name, kind, requires, provides = "comparisons", "decision", ("facts", "constraints", "decision"), "comparisons"

    async def run(self, ctx: RunContext, facts: Any, constraints: Any, decision: Any) -> Any:  # type: ignore[override]
        return builders.build_comparisons(facts, constraints, decision)

    def digest(self, v: Any) -> Any:
        return [[c["status"], c["comparison_id"]] for c in v]


@register
class Evidence(Node):
    name, kind, requires, provides = "evidence", "decision", ("facts", "constraints", "decision"), "evidence_refs"

    async def run(self, ctx: RunContext, facts: Any, constraints: Any, decision: Any) -> Any:  # type: ignore[override]
        return builders.build_evidence(facts, constraints, decision)

    def digest(self, v: Any) -> Any:
        return [e["source_id"] for e in v]


@register
class TemplateWriter(Node):
    name, kind, requires, provides = "template_writer", "decision", ("facts", "decision", "constraints"), "rationale"

    async def run(self, ctx: RunContext, facts: Any, decision: Any, constraints: Any) -> Any:  # type: ignore[override]
        return builders.build_rationale(facts, decision, constraints)

    def digest(self, v: Any) -> Any:
        return v


@register
class Creative(Node):
    name, kind, requires, provides = "creative", "decision", ("facts", "constraints", "decision", "vision"), "creative"

    async def run(self, ctx: RunContext, facts: Any, constraints: Any, decision: Any, vision: Any) -> Any:  # type: ignore[override]
        return builders.build_creative(facts, constraints, decision, (vision or {}).get("descriptions"))

    def digest(self, v: Any) -> Any:
        return [[r["ad_variant_id"], r["element"], r["source_id"]] for r in v]


@register
class AssembleRow(Node):
    name, kind = "assemble_row", "io"
    requires = ("facts", "decision", "comparisons", "evidence_refs", "rationale", "creative")
    provides = "draft"

    async def run(self, ctx: RunContext, facts: Any, decision: Any, comparisons: Any, evidence_refs: Any,  # type: ignore[override]
                  rationale: Any, creative: Any) -> Any:
        return {
            "case_id": facts.request.case_id,
            "allocations": builders.build_allocations(decision),
            "unallocated_budget_usd": render_number(decision.unallocated_usd),
            "decision_metrics": builders.build_decision_metrics(facts, decision),
            "creative_recommendations": creative,
            "comparisons": comparisons,
            "evidence_refs": evidence_refs,
            "rationale": rationale,
        }

    def digest(self, v: Any) -> Any:
        return {"allocations": v["allocations"], "unallocated_budget_usd": v["unallocated_budget_usd"]}


@register
class Validator(Node):
    name, kind, requires, provides = "validator", "guard", ("record", "request"), "validated"

    async def run(self, ctx: RunContext, record: Any, request: Any) -> Any:  # type: ignore[override]
        errors = validate_record(record, request.budget_usd, ctx.repo.all_ids)
        ctx.trace.event("validator_findings", errors=errors)
        if errors:
            raise ValueError("; ".join(errors[:5]))
        return record

    def digest(self, v: Any) -> Any:
        return "valid"
