"""Batch runs: concurrency, checkpoints, resume, progress events, cancel (plan.md Phase 5.3).

Each finished case appends one JSON line to ``runs/<run_id>/results.jsonl``
and writes its trace to ``runs/<run_id>/traces/<case_id>.jsonl`` (and, for a
scored run, to ``code/traces/``). A resumed run copies finished cases from
the earlier run and processes only the rest. One active run at a time.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.ai.llm import LLMClient
from app.ai.usage import run_id_var
from app.config import Settings
from app.data.repository import Repository
from app.engine.context import RunContext
from app.engine.graph import Graph
from app.engine.runner import CaseFailed, run_graph
from app.engine.trace import Trace
from app.logging_setup import case_id_var
from app.output.csv_writer import render_csv

log = logging.getLogger(__name__)


class RunConflict(RuntimeError):
    def __init__(self, active_run_id: str) -> None:
        super().__init__(f"run {active_run_id} is still active")
        self.active_run_id = active_run_id


class RunNotFound(KeyError):
    pass


def _git_sha() -> str | None:
    from app.server.routes.meta import _git_sha as read_sha

    return read_sha()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def manifest(settings: Any, run: Any) -> dict[str, Any]:
    """What produced a run: input hashes, verdict store hash and safe settings."""
    def digest(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    data = settings.dataset_dir
    inputs = {p.name: digest(p) for p in sorted(data.glob("*")) if p.suffix in (".sqlite", ".csv")}
    store = Path(__file__).resolve().parents[1] / "creative" / "verdicts.json"
    return {"run_id": run.run_id, "inputs": inputs, "verdicts_sha256": digest(store) if store.is_file() else None,
            "git_sha": _git_sha(), "settings": settings.public_dict()}


@dataclass
class Run:
    run_id: str
    split: str
    case_ids: list[str]
    llm_mode: str
    dir: Path
    resumed_from: str | None = None
    reviewer: bool = False
    status: str = "queued"  # queued | running | done | cancelled | failed
    created_at: str = field(default_factory=_now)
    finished_at: str | None = None
    results: dict[str, dict[str, Any]] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    degraded: set[str] = field(default_factory=set)
    running: set[str] = field(default_factory=set)
    cancel_requested: bool = False
    subscribers: list[asyncio.Queue[dict[str, Any]]] = field(default_factory=list)
    task: asyncio.Task[None] | None = None

    def summary(self) -> dict[str, Any]:
        done = len(self.results)
        return {
            "run_id": self.run_id, "split": self.split, "status": self.status, "llm_mode": self.llm_mode,
            "resumed_from": self.resumed_from, "created_at": self.created_at, "finished_at": self.finished_at,
            "total": len(self.case_ids),
            "counts": {"done": done, "failed": len(self.errors), "running": len(self.running),
                       "degraded": len(self.degraded),
                       "queued": len(self.case_ids) - done - len(self.errors) - len(self.running)},
            "errors": dict(list(self.errors.items())[:20]),
        }

    @property
    def active(self) -> bool:
        return self.status in ("queued", "running")


class RunManager:
    def __init__(self, repo: Repository, graph: Graph, settings: Settings, llm: LLMClient | None = None) -> None:
        self.repo, self.graph, self.settings, self.llm = repo, graph, settings, llm
        self.runs: dict[str, Run] = {}
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ queries
    def get(self, run_id: str) -> Run:
        if run_id not in self.runs:
            raise RunNotFound(run_id)
        return self.runs[run_id]

    def active_run(self) -> Run | None:
        return next((r for r in self.runs.values() if r.active), None)

    # ------------------------------------------------------------------ single case
    async def solve_case(self, case_id: str, trace_dir: Path | None = None, llm_mode: str = "off",
                         reviewer: bool = False) -> tuple[dict[str, Any] | None, Trace, str | None, bool]:
        token = case_id_var.set(case_id)
        trace = Trace(case_id)
        try:
            ctx = RunContext(case_id, self.repo, self.settings, trace, llm=self.llm, llm_mode=llm_mode, reviewer=reviewer)
            await run_graph(self.graph, ctx, self.settings.case_timeout_s)
            record, error, degraded = ctx.values["validated"], None, ctx.degraded
        except CaseFailed as e:
            record, error, degraded = None, f"{e.node}: {e.error}", True
        finally:
            case_id_var.reset(token)
        if trace_dir is not None:
            trace.write(trace_dir / f"{case_id}.jsonl")
        return record, trace, error, degraded

    # ------------------------------------------------------------------ batch
    async def start(self, split: str, case_ids: list[str] | None, llm_mode: str, resume_run_id: str | None = None,
                    reviewer: bool = False) -> Run:
        async with self._lock:
            active = self.active_run()
            if active is not None:
                raise RunConflict(active.run_id)
            all_ids = list(self.repo.case_ids(split))  # type: ignore[arg-type]
            ids = all_ids if not case_ids else [c for c in all_ids if c in set(case_ids)]
            run_id = f"run_{datetime.now(UTC):%Y%m%dT%H%M%S}_{secrets.token_hex(3)}"
            run = Run(run_id, split, ids, llm_mode, self.settings.runs_dir / run_id, resumed_from=resume_run_id, reviewer=reviewer)
            run.dir.mkdir(parents=True, exist_ok=True)
            if resume_run_id:
                self._import_results(run, resume_run_id)
            (run.dir / "manifest.json").write_text(json.dumps(manifest(self.settings, run), indent=2), encoding="utf-8")
            (run.dir / "run.json").write_text(json.dumps({k: v for k, v in run.summary().items() if k != "counts"}, indent=2),
                                              encoding="utf-8")
            self.runs[run_id] = run
            run.task = asyncio.create_task(self._execute(run), name=run_id)
            return run

    def _import_results(self, run: Run, old_id: str) -> None:
        old = self.settings.runs_dir / old_id / "results.jsonl"
        if not old.is_file():
            raise RunNotFound(old_id)
        wanted = set(run.case_ids)
        with (run.dir / "results.jsonl").open("a", encoding="utf-8", newline="\n") as out:
            for line in old.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                item = json.loads(line)
                cid = item["case_id"]
                if cid in wanted and cid not in run.results and item.get("record") is not None and not item.get("degraded"):
                    run.results[cid] = item["record"]
                    out.write(json.dumps(item, ensure_ascii=False) + "\n")
                    trace = self.settings.runs_dir / old_id / "traces" / f"{cid}.jsonl"
                    if trace.is_file():
                        (run.dir / "traces").mkdir(exist_ok=True)
                        (run.dir / "traces" / f"{cid}.jsonl").write_bytes(trace.read_bytes())

    async def _execute(self, run: Run) -> None:
        run.status = "running"
        run_id_var.set(run.run_id)
        self._publish(run, {"event": "started", **run.summary()})
        sem = asyncio.Semaphore(self.settings.case_concurrency)
        todo = [c for c in run.case_ids if c not in run.results]
        results_path = run.dir / "results.jsonl"
        trace_dir = run.dir / "traces"
        write_lock = asyncio.Lock()

        async def one(cid: str) -> None:
            async with sem:
                if run.cancel_requested:
                    return
                run.running.add(cid)
                record, _trace, error, degraded = await self.solve_case(cid, trace_dir, run.llm_mode, run.reviewer)
                run.running.discard(cid)
                async with write_lock:
                    with results_path.open("a", encoding="utf-8", newline="\n") as fh:
                        fh.write(json.dumps({"case_id": cid, "record": record, "error": error, "degraded": degraded},
                                            ensure_ascii=False) + "\n")
                if record is not None:
                    run.results[cid] = record
                else:
                    run.errors[cid] = error or "unknown error"
                if degraded:
                    run.degraded.add(cid)
                self._publish(run, {"event": "case", "case_id": cid, "ok": record is not None, "error": error,
                                    "done": len(run.results), "failed": len(run.errors), "total": len(run.case_ids)})

        try:
            await asyncio.gather(*(one(c) for c in todo))
            if run.cancel_requested:
                run.status = "cancelled"
            else:
                run.status = "done" if not run.errors else "failed"
            if run.status == "done" and run.split == "scored":
                self._export_traces(run)
        except asyncio.CancelledError:
            run.status = "cancelled"
            raise
        except Exception as e:  # noqa: BLE001 - a crash in the batch loop ends the run, never the server
            log.exception("run %s crashed", run.run_id)
            run.status = "failed"
            run.errors["__run__"] = f"{type(e).__name__}: {e}"
        finally:
            run.finished_at = _now()
            self._record_outcome(run)
            self._publish(run, {"event": "finished", **run.summary()})

    def _record_outcome(self, run: Run) -> None:
        """Final state in run.json, and the hash of the CSV a finished run renders in manifest.json."""
        (run.dir / "run.json").write_text(json.dumps({k: v for k, v in run.summary().items() if k != "counts"}, indent=2),
                                          encoding="utf-8")
        if run.status == "done":
            path = run.dir / "manifest.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["output_sha256"] = hashlib.sha256(self.csv_text(run.run_id).encode()).hexdigest()
            path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _export_traces(self, run: Run) -> None:
        """Scored traces for code.zip: code/traces/<case_id>.jsonl, from the run that made output.csv."""
        dst = self.settings.traces_dir
        dst.mkdir(parents=True, exist_ok=True)
        for cid in run.case_ids:
            src = run.dir / "traces" / f"{cid}.jsonl"
            if src.is_file():
                (dst / f"{cid}.jsonl").write_bytes(src.read_bytes())

    async def cancel(self, run_id: str) -> Run:
        run = self.get(run_id)
        run.cancel_requested = True
        return run

    async def shutdown(self) -> None:
        for run in self.runs.values():
            if run.active and run.task is not None:
                run.cancel_requested = True
                run.task.cancel()
                try:
                    await run.task
                except (asyncio.CancelledError, Exception):  # noqa: BLE001
                    pass

    # ------------------------------------------------------------------ outputs
    def csv_text(self, run_id: str) -> str:
        run = self.get(run_id)
        if run.status != "done":
            raise RuntimeError(f"run {run_id} is {run.status}; output.csv is only built from a finished run with no failures")
        return render_csv(run.results[c] for c in run.case_ids)

    def trace_text(self, run_id: str, case_id: str) -> str | None:
        path = self.get(run_id).dir / "traces" / f"{case_id}.jsonl"
        return path.read_text(encoding="utf-8") if path.is_file() else None

    # ------------------------------------------------------------------ events
    def subscribe(self, run: Run) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=10_000)
        run.subscribers.append(q)
        return q

    def unsubscribe(self, run: Run, q: asyncio.Queue[dict[str, Any]]) -> None:
        if q in run.subscribers:
            run.subscribers.remove(q)

    def _publish(self, run: Run, event: dict[str, Any]) -> None:
        for q in list(run.subscribers):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                run.subscribers.remove(q)  # slow client; it can reconnect and read the status
