"""batch runs, progress events, outputs, usage."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse, Response
from sse_starlette.sse import EventSourceResponse

from app.runs.manager import RunConflict, RunNotFound

from ..deps import CASE_RE
from ..errors import ApiError
from ..schemas import RunBody
from ..security import require_admin

router = APIRouter()


def _run(request: Request, run_id: str):  # type: ignore[no-untyped-def]
    try:
        return request.app.state.manager.get(run_id)
    except RunNotFound:
        raise ApiError(404, "run_not_found", f"unknown run {run_id}") from None


@router.post("/runs", status_code=202, dependencies=[Depends(require_admin)])
async def start_run(request: Request, body: RunBody) -> dict[str, Any]:
    repo = request.app.state.repo
    if body.case_ids:
        bad = [c for c in body.case_ids if not CASE_RE.match(c) or c not in repo.requests]
        wrong = [c for c in body.case_ids if c in repo.requests and repo.requests[c].split != body.split]
        if bad or wrong:
            raise ApiError(422, "invalid_case_ids", "unknown case IDs or IDs from another split",
                           unknown=bad[:20], other_split=wrong[:20])
    mode = body.llm_mode or "off"
    if mode != "off" and not request.app.state.llm.has_keys:
        raise ApiError(503, "no_llm_keys", "set GROQ_API_KEYS or GEMINI_API_KEYS in code/.env")
    try:
        run = await request.app.state.manager.start(body.split, body.case_ids, mode, body.resume_run_id, body.reviewer)
    except RunConflict as e:
        raise ApiError(409, "run_active", str(e), active_run_id=e.active_run_id) from None
    except RunNotFound as e:
        raise ApiError(404, "run_not_found", f"cannot resume unknown run {e.args[0]}") from None
    return run.summary()


@router.get("/runs")
async def list_runs(request: Request) -> list[dict[str, Any]]:
    return [r.summary() for r in request.app.state.manager.runs.values()]


@router.get("/runs/{run_id}")
async def get_run(request: Request, run_id: str) -> dict[str, Any]:
    return _run(request, run_id).summary()


@router.post("/runs/{run_id}/cancel", dependencies=[Depends(require_admin)])
async def cancel_run(request: Request, run_id: str) -> dict[str, Any]:
    run = _run(request, run_id)
    await request.app.state.manager.cancel(run.run_id)
    return run.summary()


@router.get("/runs/{run_id}/events")
async def run_events(request: Request, run_id: str) -> EventSourceResponse:
    run = _run(request, run_id)
    mgr = request.app.state.manager
    q = mgr.subscribe(run)

    async def stream():  # type: ignore[no-untyped-def]
        try:
            yield {"event": "status", "data": json.dumps(run.summary())}
            if not run.active:
                yield {"event": "finished", "data": json.dumps(run.summary())}
                return
            while True:
                if await request.is_disconnected():
                    return
                ev = await q.get()
                yield {"event": ev["event"], "data": json.dumps(ev, default=str)}
                if ev["event"] == "finished":
                    return
        finally:
            mgr.unsubscribe(run, q)

    return EventSourceResponse(stream(), ping=15)


@router.get("/runs/{run_id}/output.csv")
async def run_csv(request: Request, run_id: str) -> Response:
    run = _run(request, run_id)
    try:
        text = request.app.state.manager.csv_text(run.run_id)
    except RuntimeError as e:
        raise ApiError(409, "run_not_finished", str(e)) from None
    return Response(text.encode("utf-8"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{run.run_id}_output.csv"'})


@router.get("/runs/{run_id}/traces/{case_id}")
async def run_trace(request: Request, run_id: str, case_id: str) -> PlainTextResponse:
    run = _run(request, run_id)
    if not CASE_RE.match(case_id):
        raise ApiError(422, "invalid_case_id", "case_id must look like case_<number>")
    text = request.app.state.manager.trace_text(run.run_id, case_id)
    if text is None:
        raise ApiError(404, "trace_not_found", f"no trace for {case_id} in {run_id}")
    return PlainTextResponse(text, media_type="application/x-ndjson; charset=utf-8")


@router.get("/runs/{run_id}/usage")
async def run_usage(request: Request, run_id: str) -> dict[str, Any]:
    run = _run(request, run_id)
    return {"run_id": run.run_id, "llm_mode": run.llm_mode, **request.app.state.llm.ledger.summary(run.run_id)}
