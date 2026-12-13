"""Usage ledger: one record per real API call or cache hit, with token counts from the API."""

from __future__ import annotations

import contextvars
import json
from datetime import UTC, datetime
from pathlib import Path

run_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("run_id", default=None)

# Set by the live view to see each model call of one case as it happens.
listener_var: contextvars.ContextVar[object | None] = contextvars.ContextVar("llm_listener", default=None)

# USD per million tokens (input, output), list prices. Unlisted models report cost as unknown.
PRICES: dict[str, tuple[float, float]] = {
    "openai/gpt-oss-120b": (0.15, 0.60),
    "openai/gpt-oss-20b": (0.075, 0.30),
    "gemini-2.5-flash": (0.30, 2.50),
}


class UsageLedger:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.records: list[dict] = []

    def add(self, **rec: object) -> None:
        row = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), "run_id": run_id_var.get(), **rec}
        self.records.append(row)
        listener = listener_var.get()
        if callable(listener):
            listener(row)
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(row) + "\n")

    def summary(self, run_id: str | None = None) -> dict:
        rows = [r for r in self.records if run_id is None or r["run_id"] == run_id]
        return summarize(rows)


def summarize(rows: list[dict]) -> dict:
    by_model: dict[str, dict] = {}
    unpriced = False
    for r in rows:
        m = by_model.setdefault(r["model"], {"provider": r["provider"], "calls": 0, "cache_hits": 0, "input_tokens": 0,
                                             "output_tokens": 0, "cost_usd": 0.0})
        if r.get("cached"):
            m["cache_hits"] += 1
            continue
        m["calls"] += 1
        m["input_tokens"] += r.get("input_tokens", 0)
        m["output_tokens"] += r.get("output_tokens", 0)
        price = PRICES.get(r["model"])
        if price is None:
            unpriced = True
        else:
            m["cost_usd"] += (r.get("input_tokens", 0) * price[0] + r.get("output_tokens", 0) * price[1]) / 1e6
    total = {k: sum(m[k] for m in by_model.values()) for k in ("calls", "cache_hits", "input_tokens", "output_tokens")}
    total["cost_usd"] = round(sum(m["cost_usd"] for m in by_model.values()), 6)
    return {**total, "by_model": by_model, "has_unpriced_models": unpriced}
