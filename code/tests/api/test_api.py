"""Phase 5: the FastAPI server through httpx ASGITransport with the real lifespan (no mocks)."""

from __future__ import annotations

import asyncio
import json
from decimal import Decimal

import httpx
import pytest
from asgi_lifespan import LifespanManager
from pydantic import SecretStr

from app.config import Settings
from app.server.api import create_app

pytestmark = pytest.mark.api


def _settings(tmp_path, **kw) -> Settings:  # type: ignore[no-untyped-def]
    return Settings(_env_file=None, runs_dir=tmp_path / "runs", traces_dir=tmp_path / "traces", **kw)  # type: ignore[call-arg]


async def _client(app):  # type: ignore[no-untyped-def]
    mgr = LifespanManager(app, startup_timeout=60)
    await mgr.__aenter__()
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=mgr.app), base_url="http://t", timeout=60)
    return mgr, client


async def _wait(client: httpx.AsyncClient, run_id: str) -> dict:
    for _ in range(600):
        r = (await client.get(f"/api/runs/{run_id}")).json()
        if r["status"] not in ("queued", "running"):
            return r
        await asyncio.sleep(0.05)
    raise AssertionError("run did not finish")


@pytest.fixture
async def local(tmp_path):  # type: ignore[no-untyped-def]
    mgr, client = await _client(create_app(_settings(tmp_path), local_writes=True))
    yield client
    await client.aclose()
    await mgr.__aexit__(None, None, None)


async def test_health_ready_meta_workflow(local: httpx.AsyncClient) -> None:
    assert (await local.get("/api/health")).json() == {"status": "ok"}
    assert (await local.get("/api/ready")).json()["status"] == "ready"
    meta = (await local.get("/api/meta")).json()
    assert meta["counts"]["scored_requests" if "scored_requests" in meta["counts"] else next(iter(meta["counts"]))] >= 0
    assert "groq_api_key" not in json.dumps(meta)
    wf = (await local.get("/api/workflow")).json()
    assert {n["name"] for n in wf["nodes"]} >= {"policy", "validator"}
    assert (await local.get("/api/health")).headers["x-request-id"]


async def test_cases_and_errors(local: httpx.AsyncClient) -> None:
    lst = (await local.get("/api/cases", params={"split": "scored", "size": 10})).json()
    assert lst["total"] == 500 and len(lst["items"]) == 10
    case = (await local.get("/api/cases/case_54")).json()
    assert case["request"]["case_id"] == "case_54" and case["scopes"]
    r404 = await local.get("/api/cases/case_999999")
    assert r404.status_code == 404 and r404.json()["code"] == "case_not_found" and r404.json()["request_id"]
    assert (await local.get("/api/cases/DROP TABLE")).status_code == 422
    ev = (await local.get("/api/cases/case_82/evidence")).json()
    assert ev["constraints"]["shared_caps"]


async def test_plan_roundtrip(local: httpx.AsyncClient) -> None:
    assert (await local.get("/api/plans/case_01")).status_code == 404
    plan = (await local.post("/api/plans/case_01")).json()
    assert {a["allocation_usd"] for a in plan["record"]["allocations"]} == {55, 110}
    assert any(r.get("node") == "policy" for r in plan["trace"])
    assert (await local.get("/api/plans/case_01")).json()["record"] == plan["record"]


async def test_media_by_ad_only(local: httpx.AsyncClient) -> None:
    ok = await local.get("/api/media/ad_13/0")
    assert ok.status_code == 200 and len(ok.content) > 0
    assert (await local.get("/api/media/ad_13/99")).status_code == 404
    assert (await local.get("/api/media/..%2F..%2Fcode/0")).status_code == 404


async def test_run_lifecycle_conflict_csv_trace_resume(local: httpx.AsyncClient) -> None:
    ids = ["case_01", "case_02", "case_03", "case_12"]
    r = await local.post("/api/runs", json={"split": "sample", "case_ids": ids})
    assert r.status_code == 202
    run_id = r.json()["run_id"]
    dup = await local.post("/api/runs", json={"split": "sample", "case_ids": ids})
    if dup.status_code == 409:
        assert dup.json()["active_run_id"] == run_id
    final = await _wait(local, run_id)
    assert final["status"] == "done" and final["counts"]["done"] == 4
    csv_bytes = (await local.get(f"/api/runs/{run_id}/output.csv")).content
    assert b"\r\n" not in csv_bytes and csv_bytes.count(b"\n") == 5
    trace = (await local.get(f"/api/runs/{run_id}/traces/case_12")).text
    assert '"type": "case_end"' in trace
    assert (await local.get(f"/api/runs/{run_id}/traces/case_99")).status_code == 404
    assert (await local.get(f"/api/runs/{run_id}/usage")).json()["calls"] == 0
    resumed = await local.post("/api/runs", json={"split": "sample", "case_ids": ids + ["case_04"], "resume_run_id": run_id})
    final2 = await _wait(local, resumed.json()["run_id"])
    assert final2["status"] == "done" and final2["counts"]["done"] == 5
    lines = (await local.get(f"/api/runs/{final2['run_id']}/output.csv")).text.strip().split("\n")
    assert len(lines) == 6 and len({ln.split(",")[0] for ln in lines[1:]}) == 5


async def test_run_rejects_other_split_and_unknown(local: httpx.AsyncClient) -> None:
    r = await local.post("/api/runs", json={"split": "scored", "case_ids": ["case_01", "case_x"]})
    assert r.status_code == 422
    assert (await local.get("/api/runs/run_nope")).status_code == 404


async def test_sse_events(local: httpx.AsyncClient) -> None:
    run_id = (await local.post("/api/runs", json={"split": "sample", "case_ids": ["case_05", "case_06"]})).json()["run_id"]
    events = []
    async with local.stream("GET", f"/api/runs/{run_id}/events") as resp:
        async for line in resp.aiter_lines():
            if line.startswith("event:"):
                events.append(line[6:].strip())
                if events[-1] == "finished":
                    break
    assert events[0] == "status" and events[-1] == "finished"


async def test_auth_required_without_local_writes(tmp_path) -> None:  # type: ignore[no-untyped-def]
    mgr, client = await _client(create_app(_settings(tmp_path, admin_token=SecretStr("t0ken-value-123"))))
    try:
        body = {"split": "sample", "case_ids": ["case_01"]}
        assert (await client.post("/api/runs", json=body)).status_code == 401
        bad = await client.post("/api/runs", json=body, headers={"Authorization": "Bearer wrong"})
        assert bad.status_code == 401 and "t0ken" not in bad.text
        ok = await client.post("/api/runs", json=body, headers={"Authorization": "Bearer t0ken-value-123"})
        assert ok.status_code == 202
        await _wait(client, ok.json()["run_id"])
    finally:
        await client.aclose()
        await mgr.__aexit__(None, None, None)
    mgr2, client2 = await _client(create_app(_settings(tmp_path)))
    try:
        assert (await client2.post("/api/runs", json={"split": "sample"})).status_code == 401
    finally:
        await client2.aclose()
        await mgr2.__aexit__(None, None, None)


async def test_plan_rate_limit(tmp_path) -> None:  # type: ignore[no-untyped-def]
    mgr, client = await _client(create_app(_settings(tmp_path, plan_rate_limit_per_min=2), local_writes=True))
    try:
        codes = [(await client.post("/api/plans/case_01")).status_code for _ in range(3)]
        assert codes == [200, 200, 429]
    finally:
        await client.aclose()
        await mgr.__aexit__(None, None, None)


def test_contract_check_rejects_a_broken_file(tmp_path, repo) -> None:  # type: ignore[no-untyped-def]
    from app.output.contract import HEADER, validate_csv

    bad = tmp_path / "o.csv"
    bad.write_text(",".join(HEADER) + '\ncase_36,[],5,[],[],[],[],x\n', encoding="utf-8", newline="\n")
    errors = validate_csv(bad, ["case_36", "case_37"], {"case_36": Decimal(100)}, repo.all_ids)
    assert any("!= budget" in e for e in errors) and any("case coverage" in e for e in errors)
    bad.write_text("case_id\ncase_36\n", encoding="utf-8")
    assert validate_csv(bad, ["case_36"])[0].startswith("header")
