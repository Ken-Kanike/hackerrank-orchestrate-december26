"""Web UI: static files, published results, live WebSocket and sandbox cases."""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.server.api import create_app


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    settings = Settings(runs_dir=tmp_path_factory.mktemp("runs"), llm_mode="off", admin_token="t0ken-for-tests", plan_rate_limit_per_min=10_000)
    with TestClient(create_app(settings)) as c:
        yield c


def solve(client, payload):
    events = []
    with client.websocket_connect("/api/ws/plan") as ws:
        ws.send_json(payload)
        try:
            while True:
                events.append(ws.receive_json())
        except WebSocketDisconnect:
            pass
    return events


def unchanged(client, case_id):
    """The sandbox form submitted without edits."""
    t = client.get(f"/api/sandbox/{case_id}").json()
    return {"base_case_id": case_id, "request": t["request"],
            "scopes": [{k: s[k] for k in ("scope_id", "eligible", "max_spend_usd")} for s in t["scopes"]],
            "deliveries": t["deliveries"] and [{k: d[k] for k in ("delivery_id", "spend_usd", "outcomes", "numerator", "denominator")}
                                               for d in t["deliveries"]], "new_rows": []}


def test_ui_and_published(client):
    page = client.get("/")
    assert page.status_code == 200 and "Allocation" in page.text
    assert "default-src 'self'" in page.headers["content-security-policy"]
    for name in ("app.js", "ui.js", "engine.js", "record.js", "hub.js", "home.js", "files.js", "pages.js", "charts.js", "scene.js", "motion.js", "reveal.js", "styles.css",
                 "vendor/echarts.js", "vendor/lucide.js", "vendor/spline/runtime.js", "vendor/arc.jpg"):
        assert client.get(f"/{name}").status_code == 200
    items = client.get("/api/published").json()["items"]
    assert len(items) == 500
    one = client.get(f"/api/published/{items[0]['case_id']}").json()
    assert one["record"] and one["ads"]
    assert client.get("/api/reports").status_code == 200
    assert client.get("/api/published/case_999999").status_code == 404


def test_live_streams_steps_and_lookups(client):
    events = solve(client, {"case_id": "case_36"})
    kinds = {e["type"] for e in events}
    assert {"node_start", "node", "tool", "decision_log", "case_end", "result"} <= kinds
    assert events[-1]["record"]["case_id"] == "case_36"


def test_sandbox_without_edits_matches_the_real_case(client):
    ids = [c["case_id"] for c in client.get("/api/cases?size=500").json()["items"]][::12]
    differ = []
    for case_id in ids:
        real = solve(client, {"case_id": case_id})[-1]["record"]
        custom = solve(client, {"custom": unchanged(client, case_id)})[-1]
        assert custom["type"] == "result", (case_id, custom)
        if custom["record"]["allocations"] != real["allocations"]:
            differ.append(case_id)
    assert not differ


def test_sandbox_edits_change_the_verdict_only_there(client):
    before = solve(client, {"case_id": "case_36"})[-1]["record"]
    body = unchanged(client, "case_36")
    body["request"]["budget_usd"] = 40
    ad = client.get("/api/sandbox/case_36").json()["ads"][0]
    body["new_rows"] = [{"ad_id": ad, "region": "Test town", "spend_usd": 100, "outcomes": 90, "numerator": 1, "denominator": 100}]
    result = solve(client, {"custom": body})[-1]
    assert result["type"] == "result", result
    rec = result["record"]
    assert sum(a["allocation_usd"] for a in rec["allocations"]) + rec["unallocated_budget_usd"] == 40
    assert solve(client, {"case_id": "case_36"})[-1]["record"] == before


def test_bad_input_and_guards(client):
    assert solve(client, {"case_id": "nope"})[-1]["type"] == "error"
    assert solve(client, {"custom": {"base_case_id": "case_36", "deliveries": [{"delivery_id": "delivery_0"}]}})[-1]["type"] == "error"
    assert "token" in solve(client, {"case_id": "case_36", "llm_mode": "auto"})[-1]["message"]
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/api/ws/plan", headers={"origin": "http://evil.example"}) as ws:
        ws.receive_json()


def test_run_progress_socket(client):
    auth = {"Authorization": "Bearer t0ken-for-tests"}
    assert client.post("/api/runs", json={"split": "sample"}).status_code == 401
    run = client.post("/api/runs", json={"split": "sample"}, headers=auth).json()
    with client.websocket_connect(f"/api/ws/runs/{run['run_id']}") as ws:
        while (event := ws.receive_json())["event"] != "finished":
            pass
    assert event["status"] == "done" and event["counts"]["failed"] == 0


def test_insights_and_campaigns(client):
    data = client.get("/api/insights").json()
    items = client.get("/api/published").json()["items"]
    funded = sum(i["budget_usd"] - i["unallocated_usd"] for i in items)
    assert abs(sum(a["usd"] for a in data["allocations"]) - funded) < 0.01
    assert data["comparisons"] and data["creative"]
    campaigns = client.get("/api/campaigns").json()
    assert len(campaigns) == 30 and all(c["brief"] and c["ads"] and c["cases"] for c in campaigns)


def test_result_carries_what_the_confirmation_needs(client):
    result = solve(client, {"case_id": "case_36"})[-1]
    assert result["budget_usd"] == 125
    assert all(a["scope"]["scope_id"] in result["placements"] for a in result["record"]["allocations"])


def test_keys_check_rejects_bad_input(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with TestClient(create_app(Settings(_env_file=None, runs_dir=tmp_path, cache_dir=tmp_path))) as client:
        for body in ([], {}, {"groq": "x"}):
            assert client.post("/api/keys/check", json=body).status_code == 422


def test_report_whatif_and_verdicts(client) -> None:  # type: ignore[no-untyped-def]
    report = client.get("/api/report/case_36").json()
    assert report["headline"] and len(report["sections"]) == 6 and report["cards"]
    what = client.post("/api/whatif", json={"case_id": "case_36", "budget_usd": 0, "secondary_limit_pct": 5}).json()
    assert what["record"]["allocations"] == []
    assert client.get("/api/verdicts").status_code == 200


def test_security_headers_and_no_secret_files(client) -> None:  # type: ignore[no-untyped-def]
    r = client.get("/api/meta")
    assert r.headers["cache-control"] == "no-store" and r.headers["x-frame-options"] == "DENY"
    assert "t0ken-for-tests" not in r.text
    for path in ("/.env", "/../.env", "/%2e%2e/%2e%2e/.env", "/api/media/..%2f..%2f.env/0"):
        assert client.get(path).status_code in (404, 422), path
