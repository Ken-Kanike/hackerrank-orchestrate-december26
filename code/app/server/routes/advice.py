"""Plain-language report, what-if budgets and the artwork verdicts for human review."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.creative.library import load_store
from app.engine.context import RunContext
from app.engine.runner import CaseFailed, run_graph
from app.engine.trace import Trace
from app.report.advisor import build

from ..deps import check_case
from ..errors import ApiError
from ..live import CUSTOM_CASE_ID, CustomCase, RequestEdit, overlay

router = APIRouter()


async def _solve(st: Any, repo: Any, case_id: str) -> dict[str, Any]:
    ctx = RunContext(case_id, repo, st.settings, Trace(case_id), llm=None, llm_mode="off")
    try:
        await run_graph(st.graph, ctx, st.settings.case_timeout_s)
    except CaseFailed as e:
        raise ApiError(422, "case_failed", f"{e.node} could not finish") from None
    return {"report": build(ctx.values["facts"], ctx.values["decision"]), "record": ctx.values["validated"]}


@router.get("/report/{case_id}")
async def report(request: Request, case_id: str) -> dict[str, Any]:
    st = request.app.state
    check_case(st.repo, case_id)
    st.report_limiter.check(request.client.host if request.client else "unknown")
    return (await _solve(st, st.repo, case_id))["report"]


class WhatIf(BaseModel):
    case_id: str = Field(pattern=r"^case_\d+$")
    budget_usd: float = Field(ge=0, le=1_000_000_000)
    secondary_limit_pct: float = Field(ge=0, le=1000)


@router.post("/whatif")
async def what_if(request: Request, body: WhatIf) -> dict[str, Any]:
    """The same rules with another budget or limit. Nothing is saved and no model is called."""
    st = request.app.state
    check_case(st.repo, body.case_id)
    st.plan_limiter.check(request.client.host if request.client else "unknown")
    edit = RequestEdit(budget_usd=round(body.budget_usd, 2), secondary_limit_pct=round(body.secondary_limit_pct, 2))
    repo = overlay(st.repo, CustomCase(base_case_id=body.case_id, request=edit))
    return await _solve(st, repo, CUSTOM_CASE_ID)


@router.get("/verdicts")
async def verdicts(request: Request) -> list[dict[str, Any]]:
    repo = request.app.state.repo
    out = []
    for key, v in sorted(load_store()["rules"].items()):
        ad = repo.ads.get(v.get("ad_id"))
        if ad is None:
            continue
        out.append({"key": key, "ad_id": ad.ad_id, "brand": ad.brand, "rule": v.get("rule"), "complies": v.get("complies"),
                    "evidence": v.get("evidence"),
                    "media": [{"index": i, "video": p.lower().endswith((".mp4", ".webm", ".mov"))}
                              for i, p in enumerate(ad.media_paths)]})
    return out
