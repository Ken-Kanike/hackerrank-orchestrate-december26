"""The one command: run the scored set through the API and write ../output.csv (plan.md Phase 5.5).

    python code/main.py                      # in-process server, LLM off
    python code/main.py --base-url http://127.0.0.1:8000 --token-env ADMIN_TOKEN
    python code/main.py --resume run_...     # skip cases finished in an earlier run

The CSV is checked before it is written: exact header, one row per scored
case, JSON cells parse, budgets add up, every cited source exists. On any
failure the command exits non-zero and prints why. Rows are never patched.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from decimal import Decimal
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(CODE_DIR))

import httpx  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.logging_setup import force_utf8_stdio  # noqa: E402
from app.output.contract import validate_csv  # noqa: E402


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--split", default="scored", choices=["scored", "sample"])
    p.add_argument("--base-url", default=None, help="remote server; default runs the app in-process")
    p.add_argument("--token-env", default="ADMIN_TOKEN", help="environment variable holding the bearer token (remote only)")
    p.add_argument("--llm-mode", default=None, choices=["off", "auto", "required"], help="default: LLM_MODE from .env")
    p.add_argument("--reviewer", action="store_true", help="let the LLM reviewer check each plan")
    p.add_argument("--resume", default=None, metavar="RUN_ID")
    p.add_argument("--cases", default=None, help="comma-separated case IDs (partial run; needs --out)")
    p.add_argument("--out", default=None, help="output path (default: <repo>/output.csv for the scored split)")
    return p.parse_args()


async def follow(client: httpx.AsyncClient, run_id: str) -> dict:
    """Follow the SSE stream until the run finishes; fall back to polling if the stream drops."""
    last_print = 0.0
    try:
        async with client.stream("GET", f"/api/runs/{run_id}/events", timeout=None) as resp:
            event = None
            async for line in resp.aiter_lines():
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:") and event in ("case", "finished"):
                    data = json.loads(line[5:].strip())
                    if event == "finished":
                        return data
                    if time.monotonic() - last_print > 1.0:
                        print(f"  {data['done']}/{data['total']} done, {data['failed']} failed", flush=True)
                        last_print = time.monotonic()
    except httpx.HTTPError as e:
        print(f"  event stream dropped ({type(e).__name__}); polling", flush=True)
    while True:
        r = (await client.get(f"/api/runs/{run_id}")).json()
        if r["status"] not in ("queued", "running"):
            return r
        await asyncio.sleep(1.0)


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    out = Path(args.out) if args.out else (settings.output_path if args.split == "scored"
                                          else settings.runs_dir / "sample_output.csv")
    mode = args.llm_mode or settings.llm_mode
    if mode == "auto" and not (settings.keys_for("groq") or settings.keys_for("gemini")):
        print("no API keys configured; running deterministic (llm_mode=off)")
        mode = "off"
    body = {"split": args.split, "llm_mode": mode, "reviewer": args.reviewer, "resume_run_id": args.resume,
            "case_ids": args.cases.split(",") if args.cases else None}
    if args.cases and not args.out:
        print("--cases needs --out so output.csv is not replaced by a partial file", file=sys.stderr)
        return 2
    t0 = time.perf_counter()
    if args.base_url:
        headers = {}
        token = os.environ.get(args.token_env)
        if token:
            headers["Authorization"] = f"Bearer {token}"
        async with httpx.AsyncClient(base_url=args.base_url, headers=headers, timeout=60) as client:
            return await drive(client, body, out, settings, t0)
    from asgi_lifespan import LifespanManager

    from app.server.api import create_app

    app = create_app(settings, local_writes=True)
    async with LifespanManager(app, startup_timeout=60, shutdown_timeout=60) as manager:
        transport = httpx.ASGITransport(app=manager.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://in-process", timeout=60) as client:
            return await drive(client, body, out, settings, t0)


async def drive(client: httpx.AsyncClient, body: dict, out: Path, settings, t0: float) -> int:  # type: ignore[no-untyped-def]
    ready = await client.get("/api/ready")
    if ready.status_code != 200:
        print(f"server not ready: {ready.text}", file=sys.stderr)
        return 2
    r = await client.post("/api/runs", json=body)
    if r.status_code != 202:
        print(f"could not start the run: HTTP {r.status_code} {r.text}", file=sys.stderr)
        return 2
    run_id = r.json()["run_id"]
    print(f"run {run_id} started ({body['split']}, llm_mode={body['llm_mode']})", flush=True)
    final = await follow(client, run_id)
    print(f"run {run_id} {final['status']}: {final['counts']}", flush=True)
    if final["status"] != "done":
        for cid, err in final.get("errors", {}).items():
            print(f"  {cid}: {err}", file=sys.stderr)
        print(f"not writing {out}; resume with --resume {run_id}", file=sys.stderr)
        return 1
    csv_resp = await client.get(f"/api/runs/{run_id}/output.csv")
    if csv_resp.status_code != 200:
        print(f"could not fetch output.csv: HTTP {csv_resp.status_code} {csv_resp.text}", file=sys.stderr)
        return 1
    tmp = out.with_name(out.name + ".check")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_bytes(csv_resp.content)
    meta = (await client.get("/api/cases", params={"split": body["split"], "size": 500})).json()
    expected, budgets = [], {}
    page = 1
    while True:
        items = meta["items"]
        for it in items:
            expected.append(it["case_id"])
            budgets[it["case_id"]] = Decimal(str(it["budget_usd"]))
        if page * meta["size"] >= meta["total"]:
            break
        page += 1
        meta = (await client.get("/api/cases", params={"split": body["split"], "size": 500, "page": page})).json()
    from app.data.repository import Repository

    known = Repository.load(settings.dataset_dir).all_ids
    if body.get("case_ids"):
        expected = [c for c in expected if c in set(body["case_ids"])]
    errors = validate_csv(tmp, expected, budgets, known)
    if errors:
        print(f"output.csv failed the contract check ({len(errors)} problems):", file=sys.stderr)
        for e in errors[:20]:
            print(f"  {e}", file=sys.stderr)
        tmp.unlink(missing_ok=True)
        return 1
    os.replace(tmp, out)
    print(f"wrote {out} ({len(expected)} rows, contract check passed) in {time.perf_counter() - t0:.1f}s")
    return 0


def main() -> int:
    force_utf8_stdio()
    return asyncio.run(run(parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
