"""AI nodes (plan.md Phase 6). Each is optional: on failure the deterministic value is kept.

The LLM never sets a number: the reader's facts are verified against the
question, the writer's prose against the plan, and the reviewer can only
patch constraints, after which code re-solves.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.ai.llm import LLMClient, LLMUnavailable
from app.ai.note_interpreter import interpret
from app.ai.numcheck import unsupported
from app.ai.schemas import ReaderOutput, ReviewerOutput, WriterOutput
from app.core.money import render_number
from app.core.notes import LimitClass, NoteClass, classify_limit_reason, classify_measurement
from app.creative.library import (
    check_rule,
    describe,
    remember_description,
    stored_description,
    stored_verdict,
)
from app.decision.creative import placement_rules, played_window, static_verdict
from app.decision.facts import load_case
from app.decision.merge import merge
from app.decision.policy import decide
from app.engine.context import RunContext
from app.engine.node import Node
from app.engine.registry import register
from app.output import builders

PROMPTS = Path(__file__).resolve().parent.parent / "ai" / "prompts"


def prompt(name: str) -> str:
    return (PROMPTS / f"{name}.md").read_text(encoding="utf-8")


def _client(ctx: RunContext) -> LLMClient | None:
    llm = ctx.llm
    return llm if llm is not None and ctx.llm_mode != "off" else None


class _AINode(Node):
    kind = "ai"
    timeout_s = 1500.0

    @property
    def optional(self) -> bool:  # type: ignore[override]
        return True

    def guard(self, ctx: RunContext, error: Exception) -> None:
        if ctx.llm_mode == "required":
            ctx.required_failure = f"{self.name}: {error}"


_NUMBER = re.compile(r"(?<![\w-])\d[\d,]*(?:\.\d+)?")
_DATES = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b(?:January|February|March|April|May|June|July|August|September|October|"
                    r"November|December) \d{1,2}(?:, \d{4})?|\b\d{1,2} (?:January|February|March|April|May|June|July|August|"
                    r"September|October|November|December)(?: \d{4})?")


def unexplained_numbers(request: Any, sheet: Any) -> list[str]:
    """Numbers in the question that neither the request fields nor the regex reader account for."""
    def value(text: str) -> float:
        return float(text.replace(",", ""))

    known = {float(request.budget_usd), float(request.secondary_limit_pct)}
    known |= {value(n) for n in _NUMBER.findall(sheet.model_dump_json(exclude_defaults=True))}
    return [n for n in _NUMBER.findall(_DATES.sub(" ", request.question)) if value(n) not in known]


@register
class LLMReader(_AINode):
    name, requires, provides = "llm_reader", ("request", "regex_sheet"), "llm_sheet"

    async def run(self, ctx: RunContext, request: Any, regex_sheet: Any) -> Any:  # type: ignore[override]
        llm = _client(ctx)
        if llm is None or not unexplained_numbers(request, regex_sheet):
            return None  # the regex reader already accounts for everything numeric
        user = f"Request date (cutoff): {request.as_of.isoformat()}\nRequest:\n{request.question}"
        ans = await llm.ask("reader", prompt("reader"), user, ReaderOutput, case_id=ctx.case_id, max_tokens=3000)
        ctx.trace.event("llm_call", node=self.name, model=ans.model, cached=ans.cached,
                        input_tokens=ans.input_tokens, output_tokens=ans.output_tokens)
        return ans.value

    def fallback(self, ctx: RunContext, error: Exception, **inputs: Any) -> Any:
        self.guard(ctx, error)
        return None

    def digest(self, v: Any) -> Any:
        return None if v is None else v.model_dump(mode="json", exclude_none=True)


@register
class ConstraintMerge(Node):
    name, kind, requires, provides = "constraint_merge", "decision", ("request", "regex_sheet", "llm_sheet"), "constraints"

    async def run(self, ctx: RunContext, request: Any, regex_sheet: Any, llm_sheet: Any) -> Any:  # type: ignore[override]
        sheet, report = merge(regex_sheet, llm_sheet, request.question, ctx.repo.all_ids)
        if any(report.values()):
            ctx.trace.event("constraint_merge", **report)
        return sheet

    def digest(self, v: Any) -> Any:
        return {"source": v.source}


@register
class NoteInterpreter(_AINode):
    """Classify notes no rule recognises, before the case facts are built. No call when all are known."""

    name, requires, provides = "note_interpreter", ("request",), "note_classes"

    async def run(self, ctx: RunContext, request: Any) -> Any:  # type: ignore[override]
        llm = _client(ctx)
        found: dict[str, str] = {}
        for kind, text in unknown_notes(ctx.repo, ctx.case_id):
            if llm is None:
                found[text] = "unknown"
                continue
            found[text] = await interpret(llm, kind, text, ctx.case_id)
        if found:
            ctx.trace.event("notes_interpreted", classes=found)
        return found

    def fallback(self, ctx: RunContext, error: Exception, **inputs: Any) -> Any:
        self.guard(ctx, error)
        ctx.degraded = True
        return {}

    def digest(self, v: Any) -> Any:
        return v


def unknown_notes(repo: Any, case_id: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for scope in load_case(repo, case_id)[2]:
        out += [("limit", lim.reason.strip()) for lim in repo.limits_by_scope.get(scope.scope_id, [])
                if classify_limit_reason(lim.reason).cls == LimitClass.UNKNOWN]
        for d in repo.deliveries_for_scope(scope.scope_id):
            out += [("measurement", r.measurement_definition.strip()) for r in repo.outcomes_for(d.delivery_id)
                    if classify_measurement(r.measurement_definition) == NoteClass.UNKNOWN]
    return list(dict.fromkeys(out))


@register
class Vision(_AINode):
    """Look at creatives only when the case needs it: a content rule to check or creative advice asked."""

    name, requires, provides = "vision", ("facts", "constraints"), "vision"

    async def run(self, ctx: RunContext, facts: Any, constraints: Any) -> Any:  # type: ignore[override]
        llm = _client(ctx)
        root = ctx.repo.dataset_dir
        starts = {a: sorted({s.start_ms for d in facts.deliveries if d.ad_id == a for s in facts.video.get(d.delivery_id, [])})
                  for a in facts.ads}
        verdicts: dict[str, dict] = {}

        def missed(ad_id: str, error: Exception) -> None:
            ctx.degraded = True  # a resumed run will retry this case
            self.guard(ctx, error)
            ctx.trace.event("vision_unavailable", ad_id=ad_id, error=str(error)[:300])

        descriptions: dict[str, dict] = {}
        for ad_id, rule in placement_rules(facts).items():
            ad = facts.ads.get(ad_id)
            window = played_window(facts, ad_id)
            if ad is None or static_verdict(rule, ad, window) is not None:
                continue
            v = stored_verdict(root, ad, rule, window)
            if v is None and llm is not None:
                try:
                    v = await check_rule(llm, root, ad, rule, window, ctx.case_id)
                except LLMUnavailable as e:
                    missed(ad_id, e)
            if v is not None:
                verdicts[ad_id] = {"complies": v["complies"], "evidence": v["evidence"]}
        asks = constraints.asks
        if asks.creative_recommendation or asks.new_creative_brief or constraints.required_creative_cues:
            every = bool(constraints.required_creative_cues or asks.new_creative_brief)
            videos = {d.ad_id for d in facts.deliveries if d.delivery_id in facts.video}
            for ad_id, ad in facts.ads.items():
                if not every and ad_id not in videos:  # a description only changes video-opening advice
                    continue
                found = stored_description(root, ad)
                if found is None and llm is not None:
                    try:
                        d = await describe(llm, root, ad, starts[ad_id], ctx.case_id)
                    except LLMUnavailable as e:
                        missed(ad_id, e)
                        continue
                    if d is not None:
                        found = d.model_dump()
                        if llm.persist:
                            remember_description(root, ad, found)
                if found is not None:
                    descriptions[ad_id] = found
                    if constraints.required_creative_cues:
                        verdicts.setdefault(ad_id, {})["visible_text"] = [*found["visible_text"], found["scene"]]
        return {"verdicts": verdicts, "descriptions": descriptions}

    def fallback(self, ctx: RunContext, error: Exception, **inputs: Any) -> Any:
        self.guard(ctx, error)
        return None

    def digest(self, v: Any) -> Any:
        return None if v is None else {"verdicts": v["verdicts"], "described": sorted(v["descriptions"])}


@register
class Writer(_AINode):
    name, requires, provides = "writer", ("facts", "decision", "draft"), "written"

    async def run(self, ctx: RunContext, facts: Any, decision: Any, draft: Any) -> Any:  # type: ignore[override]
        llm = _client(ctx)
        if llm is None or not ctx.settings.llm_writer:
            return draft
        req = facts.request
        payload = {
            "request": req.question, "budget_usd": render_number(req.budget_usd), "objective": req.objective,
            "secondary": [req.secondary_metric, req.secondary_operator, render_number(req.secondary_limit_pct)],
            "scopes": [{"scope_id": s.scope_id, "place": s.region or s.country, "eligible": s.eligible,
                        "cap_usd": render_number(s.max_spend_usd)} for s in facts.scopes],
            "allocations": draft["allocations"], "unallocated_usd": draft["unallocated_budget_usd"],
            "metrics": draft["decision_metrics"],
            "held_back": [f"{r.ad_id} {r.scope_id}: {g.detail}" for r in facts.eligible_rows
                          for g in decision.gates[r.key] if g.passed is not True],
            "plan_summary": draft["rationale"],
        }
        import json

        ans = await llm.ask("writer", prompt("writer"), json.dumps(payload, ensure_ascii=False), WriterOutput,
                            case_id=ctx.case_id, max_tokens=1200)
        text = ans.value.rationale.strip()  # type: ignore[attr-defined]
        bad = unsupported(text, payload)
        ctx.trace.event("llm_call", node=self.name, model=ans.model, cached=ans.cached, unsupported=bad,
                        input_tokens=ans.input_tokens, output_tokens=ans.output_tokens)
        if bad or not 20 <= len(text) <= 1200:
            return draft  # prose states something the facts do not: keep the template
        return {**draft, "rationale": text}

    def fallback(self, ctx: RunContext, error: Exception, **inputs: Any) -> Any:
        self.guard(ctx, error)
        return inputs["draft"]

    def digest(self, v: Any) -> Any:
        return v["rationale"]


@register
class Reviewer(_AINode):
    name, requires, provides = "reviewer", ("facts", "constraints", "decision", "written"), "record"

    async def run(self, ctx: RunContext, facts: Any, constraints: Any, decision: Any, written: Any) -> Any:  # type: ignore[override]
        llm = _client(ctx)
        if llm is None or not ctx.reviewer:
            return written
        import json

        user = json.dumps({"request": facts.request.question, "constraints": constraints.model_dump(mode="json", exclude_defaults=True),
                           "allocations": written["allocations"], "decision_log": decision.solve.log}, ensure_ascii=False)
        ans = await llm.ask("judge", prompt("reviewer"), user, ReviewerOutput, case_id=ctx.case_id, max_tokens=2000)
        review: Any = ans.value
        sheet, report = merge(constraints, review.constraint_patch, facts.request.question, ctx.repo.all_ids)
        ctx.trace.event("review", model=ans.model, ok=review.ok, issues=review.issues, patch=report)
        if not any(not a.startswith("asks.") for a in report["added"]):
            return written
        again = decide(facts, sheet, ctx.settings.null_scope_cap_policy)  # one bounded re-solve
        funded_creative = builders.build_creative(facts, sheet, again)
        return {**written, "allocations": builders.build_allocations(again),
                "unallocated_budget_usd": render_number(again.unallocated_usd),
                "decision_metrics": builders.build_decision_metrics(facts, again),
                "evidence_refs": builders.build_evidence(facts, sheet, again),
                "comparisons": builders.build_comparisons(facts, sheet, again),
                "creative_recommendations": funded_creative,
                "rationale": builders.build_rationale(facts, again, sheet)}

    def fallback(self, ctx: RunContext, error: Exception, **inputs: Any) -> Any:
        self.guard(ctx, error)
        return inputs["written"]

    def digest(self, v: Any) -> Any:
        return {"allocations": v["allocations"]}
