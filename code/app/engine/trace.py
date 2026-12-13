"""Trace records (plan.md Phase 4.4): one NodeRun per node call plus case events."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.logging_setup import mask_secrets


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def stable_hash(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


@dataclass
class NodeRun:
    node: str
    version: str
    kind: str
    status: str  # ok | skipped | fallback | error
    start: str
    end: str
    ms: float
    input_hash: str
    output: Any = None
    error: str | None = None
    model: str | None = None
    tokens: dict[str, int] | None = None


@dataclass
class Trace:
    case_id: str
    records: list[dict[str, Any]] = field(default_factory=list)
    listener: Callable[[dict[str, Any]], None] | None = None  # live view; never changes the written trace

    def event(self, kind: str, **data: Any) -> None:
        rec = {"type": kind, "case_id": self.case_id, "ts": now_iso(), **data}
        self.records.append(rec)
        self.notify(rec)

    def notify(self, rec: dict[str, Any]) -> None:
        if self.listener is not None:
            self.listener(rec)

    def node(self, run: NodeRun) -> None:
        rec = {"type": "node", "case_id": self.case_id, **asdict(run)}
        if rec.get("error"):
            rec["error"] = mask_secrets(rec["error"])
        self.records.append(rec)
        self.notify(rec)

    def to_jsonl(self) -> str:
        return "".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in self.records)

    def write(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.to_jsonl(), encoding="utf-8", newline="\n")
        return path
