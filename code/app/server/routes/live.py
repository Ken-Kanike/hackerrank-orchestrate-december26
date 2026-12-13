"""Web UI data: published results, evaluation reports, sandbox options and the live WebSockets."""

from __future__ import annotations

import asyncio
import csv
import json
import re
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.ai.byok import check_keys, read_keys, user_client
from app.ai.usage import listener_var
from app.config import CODE_DIR
from app.core.money import render_number
from app.core.snapshots import select_outcome, select_secondary
from app.decision.families import route_family
from app.engine.context import RunContext
from app.engine.runner import CaseFailed, run_graph
from app.engine.trace import Trace
from app.logging_setup import case_id_var, mask_secrets
from app.report.advisor import build as build_report
from app.report.advisor import narrate
from app.runs.manager import RunNotFound

from ..deps import check_case
from ..errors import ApiError
from ..live import CUSTOM_CASE_ID, CustomCase, RecordingRepo, overlay
from ..security import require_admin

router = APIRouter()
_JSON_COLS = ("allocations", "decision_metrics", "creative_recommendations", "comparisons", "evidence_refs")
_VERDICT = re.compile(r"^\| (case_\d+) \| (PASS|WARN|FAIL) \| (.*) \|$")


def _verdicts() -> dict[str, dict[str, str]]:
    path = CODE_DIR / "evaluation" / "evaluation.md"
    if not path.is_file():
        return {}
    found = (_VERDICT.match(line) for line in path.read_text(encoding="utf-8").splitlines())
    return {m[1]: {"verdict": m[2], "findings": "" if m[3] == "-" else m[3]} for m in found if m}


def _published(st: Any) -> dict[str, dict[str, Any]]:
    """Rows of output.csv, parsed once per file change."""
    path = st.settings.output_path
    if not path.is_file():
        return {}
    stamp = path.stat().st_mtime_ns
    cached = getattr(st, "published", None)
    if cached and cached[0] == stamp:
        return cached[1]
    rows: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            rec: dict[str, Any] = {"case_id": r["case_id"], "rationale": r["rationale"],
                                   "unallocated_budget_usd": float(r["unallocated_budget_usd"] or 0)}
            for col in _JSON_COLS:
                rec[col] = json.loads(r[f"{col}_json"] or "[]")
            rows[r["case_id"]] = rec
    st.published = (stamp, rows)
    return rows


@router.get("/published")
async def published(request: Request) -> dict[str, Any]:
    st = request.app.state
    verdicts, items = _verdicts(), []
    for cid, rec in _published(st).items():
        r = st.repo.requests.get(cid)
        if r is None:
            continue
        brief = st.repo.brief_for(r.campaign_id)
        items.append({
            "case_id": cid, "campaign_id": r.campaign_id, "brand": brief.slug if brief else r.campaign_id,
            "family": route_family(r.question).name, "objective": r.objective, "question": r.question,
            "budget_usd": float(r.budget_usd), "unallocated_usd": rec["unallocated_budget_usd"],
            "funded": len(rec["allocations"]), "comparisons": len(rec["comparisons"]),
            "creative": len(rec["creative_recommendations"]), "verdict": verdicts.get(cid, {}).get("verdict"),
        })
    return {"items": items}


@router.get("/published/{case_id}")
async def published_case(request: Request, case_id: str) -> dict[str, Any]:
    st = request.app.state
    check_case(st.repo, case_id)
    path = st.settings.traces_dir / f"{case_id}.jsonl"
    trace = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x] if path.is_file() else []
    ads = {a["ad_variant_id"] for key in ("allocations", "decision_metrics", "creative_recommendations")
           for a in _published(st).get(case_id, {}).get(key, []) if a.get("ad_variant_id")}
    ads |= {d.ad_id for s in st.repo.scopes_for_case(case_id) for d in st.repo.deliveries_for_scope(s.scope_id)}
    return {"record": _published(st).get(case_id), "verdict": _verdicts().get(case_id), "trace": trace,
            "ads": {a: _ad(st.repo.ads[a]) for a in sorted(ads) if a in st.repo.ads}}


def _ad(ad: Any) -> dict[str, Any]:
    return {"ad_id": ad.ad_id, "brand": ad.brand, "copy": ad.ad_copy, "cta": ad.cta,
            "media": [{"index": i, "video": p.lower().endswith((".mp4", ".webm", ".mov"))}
                      for i, p in enumerate(ad.media_paths)]}


@router.get("/insights")
async def insights(request: Request) -> dict[str, Any]:
    """Flat rows behind the analytics and experiment screens, all from output.csv."""
    st = request.app.state
    allocations, comparisons, creative = [], [], []
    for cid, rec in _published(st).items():
        r = st.repo.requests.get(cid)
        if r is None:
            continue
        brief = st.repo.brief_for(r.campaign_id)
        base = {"case_id": cid, "brand": brief.slug if brief else r.campaign_id, "objective": r.objective}
        for a in rec["allocations"]:
            s = st.repo.scopes.get(a["scope"].get("scope_id"))
            allocations.append({**base, "ad": a["ad_variant_id"], "usd": a["allocation_usd"],
                                "country": s.country if s else None, "platform": s.platform if s else None,
                                "channel": s.channel if s else None})
        comparisons += [{**base, **c} for c in rec["comparisons"]]
        creative += [{**base, **c} for c in rec["creative_recommendations"]]
    return {"allocations": allocations, "comparisons": comparisons, "creative": creative}


@router.get("/campaigns")
async def campaigns(request: Request) -> list[dict[str, Any]]:
    """The retrieval side: each client's brief and creatives."""
    repo = request.app.state.repo
    cases: dict[str, list[str]] = {}
    for cid in repo.case_ids("scored"):
        cases.setdefault(repo.request(cid).campaign_id, []).append(cid)
    out = []
    for campaign_id, ids in sorted(cases.items()):
        brief = repo.brief_for(campaign_id)
        out.append({"campaign_id": campaign_id, "brand": brief.slug if brief else campaign_id,
                    "title": brief.title if brief else campaign_id, "brief": brief.text if brief else "",
                    "cases": ids, "ads": [{**_ad(a), "peer": a.is_peer} for a in repo.ads_by_campaign.get(campaign_id, [])]})
    return out


@router.get("/reports")
async def reports() -> dict[str, str | None]:
    base = CODE_DIR / "evaluation"
    return {name: (base / f"{name}.md").read_text(encoding="utf-8") if (base / f"{name}.md").is_file() else None
            for name in ("evaluation", "usage_report")}


@router.get("/sandbox/{case_id}")
async def sandbox_template(request: Request, case_id: str) -> dict[str, Any]:
    """Editable view of one case: the latest visible report behind each delivery."""
    repo = request.app.state.repo
    check_case(repo, case_id)
    r = repo.request(case_id)
    scopes, deliveries = repo.scopes_for_case(case_id), []
    for s in scopes:
        for d in repo.deliveries_for_scope(s.scope_id):
            o = select_outcome(repo.outcomes_for(d.delivery_id), d.delivery_id, r.success_event, r.as_of)
            x = select_secondary(repo.secondaries_for(d.delivery_id), d.delivery_id, r.secondary_metric, r.as_of)
            deliveries.append({"delivery_id": d.delivery_id, "scope_id": d.scope_id, "ad_id": d.ad_id,
                               "spend_usd": float(d.spend_usd), "outcomes": o.count,
                               "numerator": x.numerator, "denominator": x.denominator})
    ads = [a.ad_id for a in repo.ads_by_campaign.get(r.campaign_id, []) if not a.is_peer]
    num = lambda v: None if v is None else float(v)  # noqa: E731
    return {
        "request": {"question": r.question, "as_of": r.as_of.isoformat(),
                    "decision_deadline": r.decision_deadline.isoformat(), "budget_usd": num(r.budget_usd),
                    "objective": r.objective, "success_event": r.success_event,
                    "outcome_value_usd": num(r.outcome_value_usd), "incentive_cost_usd": num(r.incentive_cost_usd),
                    "secondary_metric": r.secondary_metric, "secondary_operator": r.secondary_operator,
                    "secondary_limit_pct": num(r.secondary_limit_pct)},
        "objectives": sorted({q.objective for q in repo.requests.values()}),
        "scopes": [{"scope_id": s.scope_id, "label": s.region or s.country, "audience": s.audience,
                    "platform": s.platform, "eligible": s.eligible,
                    "max_spend_usd": None if s.max_spend_usd is None else render_number(s.max_spend_usd)}
                   for s in scopes],
        "deliveries": deliveries, "ads": ads,
    }


@router.post("/keys/check")
async def keys_check(request: Request) -> dict[str, str]:
    """Is a visitor's key accepted by its provider? The key is used once and not kept."""
    st = request.app.state
    st.plan_limiter.check(request.client.host if request.client else "unknown")
    try:
        keys = read_keys(await request.json())
    except ValueError as e:
        raise ApiError(422, "invalid_key", str(e) if "key" in str(e) else "send a JSON object") from None
    return await check_keys(keys)


# ---------------------------------------------------------------- WebSockets
def _origin_ok(ws: WebSocket) -> bool:
    origin = ws.headers.get("origin")
    if not origin:  # not a browser
        return True
    return urlsplit(origin).netloc == ws.headers.get("host") or origin in ws.app.state.settings.cors_origins


class _AsRequest:
    """What ``require_admin`` needs, built from the token sent in the first message (never in the URL)."""

    def __init__(self, ws: WebSocket, token: str) -> None:
        self.app, self.headers = ws.app, {"authorization": f"Bearer {token}"} if token else {}


@router.websocket("/ws/plan")
async def ws_plan(ws: WebSocket) -> None:
    """One case, solved live. First message: {case_id | custom, llm_mode, reviewer, token | keys}."""
    if not _origin_ok(ws):
        await ws.close(code=1008)
        return
    await ws.accept()
    st = ws.app.state
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
    emit = queue.put_nowait
    try:
        body = await asyncio.wait_for(ws.receive_json(), timeout=15)
        if not isinstance(body, dict):
            raise ApiError(422, "invalid_request", "send one JSON object")
        st.plan_limiter.check(ws.client.host if ws.client else "unknown")
        mode = body.get("llm_mode") or "off"
        if mode not in ("off", "auto", "required"):
            raise ApiError(422, "invalid_request", "llm_mode must be off, auto or required")
        llm, settings = st.llm, st.settings
        own_keys = mode != "off" and body.get("keys") is not None
        if own_keys:  # the visitor pays with their own key, so no admin token is needed
            llm, settings = user_client(st.settings, read_keys(body.get("keys")))
        elif mode != "off":
            require_admin(_AsRequest(ws, str(body.get("token") or "")))  # type: ignore[arg-type]
            if not st.llm.has_keys:
                raise ApiError(503, "no_llm_keys", "set GROQ_API_KEYS or GEMINI_API_KEYS in code/.env")
        if body.get("custom"):
            custom = CustomCase.model_validate(body["custom"])
            repo, case_id = await asyncio.to_thread(overlay, st.repo, custom), CUSTOM_CASE_ID
        else:
            repo, case_id = st.repo, str(body.get("case_id") or "")
            check_case(repo, case_id)
        trace = Trace(case_id, listener=emit)
        ctx = RunContext(case_id, RecordingRepo(repo, emit), settings, trace, llm=llm,  # type: ignore[arg-type]
                         llm_mode=mode, reviewer=bool(body.get("reviewer")))

        async def solve() -> None:
            case_id_var.set(case_id)
            listener_var.set(lambda row: emit({"type": "llm", **row}))
            try:
                await run_graph(st.graph, ctx, st.settings.case_timeout_s)
                report = build_report(ctx.values["facts"], ctx.values["decision"])
                if mode != "off":
                    report.update(await narrate(llm, report, case_id))
                emit({"type": "result", "report": report, "record": ctx.values["validated"], "degraded": ctx.degraded,
                      "ads": {a: _ad(repo.ads[a]) for a in ctx.values["facts"].ads},
                      "budget_usd": float(ctx.values["request"].budget_usd),
                      "placements": {s.scope_id: {"eligible": s.eligible, "cap": None if s.max_spend_usd is None
                                                  else float(s.max_spend_usd)} for s in ctx.values["facts"].scopes}})
                if own_keys and llm.errors:  # tell the key owner why a model step fell back
                    emit({"type": "key_status", "errors": [mask_secrets(x)[:300] for x in llm.errors[-3:]]})
            except CaseFailed as e:
                emit({"type": "error", "message": mask_secrets(f"{e.node}: {e.error}")})
            finally:
                queue.put_nowait(None)

        task = asyncio.create_task(solve())
        try:
            while (event := await queue.get()) is not None:
                await ws.send_text(json.dumps(event, default=str, ensure_ascii=False))
        finally:
            task.cancel()
    except WebSocketDisconnect:
        return
    except (ApiError, ValidationError, ValueError, TimeoutError) as e:
        message = e.message if isinstance(e, ApiError) else str(e)[:400] or "no request received"
        await ws.send_json({"type": "error", "message": mask_secrets(message)})
    await ws.close()


@router.websocket("/ws/runs/{run_id}")
async def ws_run(ws: WebSocket, run_id: str) -> None:
    """Batch progress: the same events as the SSE stream."""
    if not _origin_ok(ws):
        await ws.close(code=1008)
        return
    await ws.accept()
    mgr = ws.app.state.manager
    try:
        run = mgr.get(run_id)
    except RunNotFound:
        await ws.send_json({"event": "error", "message": f"unknown run {run_id}"})
        await ws.close()
        return
    q = mgr.subscribe(run)
    try:
        await ws.send_json({"event": "status", **run.summary()})
        while run.active or not q.empty():
            try:
                ev = await asyncio.wait_for(q.get(), timeout=10)
            except TimeoutError:
                ev = {"event": "status", **run.summary()}
            await ws.send_text(json.dumps(ev, default=str))
        await ws.send_json({"event": "finished", **run.summary()})
        await ws.close()
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        mgr.unsubscribe(run, q)
