"""cases, evidence, plans."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request

from app.core.cutoff import is_visible
from app.core.money import render_number
from app.decision.facts import gather
from app.decision.families import route_family
from app.decision.regex_reader import read_question
from app.nodes.deterministic import CaseFactsNode

from ..deps import check_case
from ..errors import ApiError
from ..schemas import PlanBody
from ..security import require_admin

router = APIRouter()


def _req_dict(r: Any) -> dict[str, Any]:
    return {"case_id": r.case_id, "campaign_id": r.campaign_id, "split": r.split, "question": r.question,
            "as_of": r.as_of.isoformat(), "decision_deadline": r.decision_deadline.isoformat(),
            "budget_usd": render_number(r.budget_usd), "objective": r.objective, "success_event": r.success_event,
            "outcome_value_usd": render_number(r.outcome_value_usd), "incentive_cost_usd": render_number(r.incentive_cost_usd),
            "secondary_metric": r.secondary_metric, "secondary_operator": r.secondary_operator,
            "secondary_limit_pct": render_number(r.secondary_limit_pct)}


@router.get("/cases")
async def list_cases(request: Request, split: str = Query("scored", pattern="^(scored|sample)$"),
                     family: str | None = Query(None, max_length=20), campaign: str | None = Query(None, max_length=40),
                     page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=500)) -> dict[str, Any]:
    repo = request.app.state.repo
    items = []
    for cid in repo.case_ids(split):
        r = repo.request(cid)
        fam = route_family(r.question)
        if family and fam.family != family:
            continue
        if campaign and r.campaign_id != campaign:
            continue
        items.append({"case_id": cid, "campaign_id": r.campaign_id, "family": fam.family, "objective": r.objective,
                      "budget_usd": render_number(r.budget_usd), "as_of": r.as_of.isoformat()})
    start = (page - 1) * size
    return {"total": len(items), "page": page, "size": size, "items": items[start:start + size]}


@router.get("/cases/{case_id}")
async def get_case(request: Request, case_id: str) -> dict[str, Any]:
    repo = request.app.state.repo
    check_case(repo, case_id)
    r = repo.request(case_id)
    scopes = repo.scopes_for_case(case_id)
    deliveries = [d for s in scopes for d in repo.deliveries_for_scope(s.scope_id)]
    brief = repo.brief_for(r.campaign_id)
    return {
        "request": _req_dict(r),
        "brief": None if brief is None else {"campaign_id": brief.campaign_id, "slug": brief.slug, "title": brief.title,
                                              "text": brief.text},
        "scopes": [{"scope_id": s.scope_id, "country": s.country, "region": s.region, "audience": s.audience,
                    "platform": s.platform, "channel": s.channel, "language": s.language, "age_band": s.age_band_norm,
                    "eligible": s.eligible, "max_spend_usd": render_number(s.max_spend_usd)} for s in scopes],
        "deliveries": [{"delivery_id": d.delivery_id, "scope_id": d.scope_id, "ad_id": d.ad_id,
                        "delivery_date": d.delivery_date.isoformat(), "impressions": d.impressions, "clicks": d.clicks,
                        "spend_usd": render_number(d.spend_usd),
                        "outcome_reports": [{"report_id": o.report_id, "event": o.event, "count": o.count,
                                             "reported_on": o.reported_on.isoformat(),
                                             "visible_at_cutoff": is_visible(o.reported_on, r.as_of),
                                             "note": o.measurement_definition} for o in repo.outcomes_for(d.delivery_id)],
                        "secondary_reports": [{"report_id": x.report_id, "metric": x.metric, "numerator": x.numerator,
                                               "denominator": x.denominator, "reported_on": x.reported_on.isoformat(),
                                               "visible_at_cutoff": is_visible(x.reported_on, r.as_of)}
                                              for x in repo.secondaries_for(d.delivery_id)]}
                       for d in deliveries],
    }


@router.get("/cases/{case_id}/evidence")
async def evidence(request: Request, case_id: str) -> dict[str, Any]:
    repo = request.app.state.repo
    check_case(repo, case_id)
    r = repo.request(case_id)
    sheet = read_question(r)
    facts = gather(repo, case_id, sheet)
    return {"case_id": case_id, "family": route_family(r.question).__dict__,
            "constraints": sheet.model_dump(mode="json", exclude_defaults=True),
            "metrics": CaseFactsNode().digest(facts)}


@router.post("/plans/{case_id}")
async def make_plan(request: Request, case_id: str, body: PlanBody | None = None) -> dict[str, Any]:
    st = request.app.state
    st.plan_limiter.check(request.client.host if request.client else "unknown")
    check_case(st.repo, case_id)
    body = body or PlanBody()
    mode = body.llm_mode or "off"
    if mode != "off":
        require_admin(request)  # LLM calls spend quota
        if not st.llm.has_keys:
            raise ApiError(503, "no_llm_keys", "set GROQ_API_KEYS or GEMINI_API_KEYS in code/.env")
    record, trace, error, degraded = await st.manager.solve_case(case_id, llm_mode=mode, reviewer=body.reviewer)
    if record is None:
        raise ApiError(500, "case_failed", error or "case failed", trace=trace.records)
    st.plans[case_id] = {"record": record, "degraded": degraded, "trace": trace.records}
    return st.plans[case_id]


@router.get("/plans/{case_id}")
async def last_plan(request: Request, case_id: str) -> dict[str, Any]:
    st = request.app.state
    check_case(st.repo, case_id)
    if case_id not in st.plans:
        raise ApiError(404, "plan_not_found", f"no plan for {case_id} yet; POST /api/plans/{case_id}")
    return st.plans[case_id]

