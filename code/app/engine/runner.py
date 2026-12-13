"""Graph runner (plan.md Phase 4.3).

Levels run in order; nodes inside one level run concurrently in an
``asyncio.TaskGroup``. Each node call has its own timeout and retries;
optional nodes fall back instead of failing the case. The whole case has
``CASE_TIMEOUT_S``. Errors in required nodes raise ``CaseFailed`` with the
trace so far, and the batch goes on with other cases.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from app.logging_setup import node_var

from .context import RunContext
from .graph import Graph
from .node import Node
from .trace import NodeRun, now_iso, stable_hash


class CaseFailed(RuntimeError):
    def __init__(self, case_id: str, node: str, error: str) -> None:
        super().__init__(f"{case_id}: node {node} failed: {error}")
        self.case_id, self.node, self.error = case_id, node, error


def _input_digest(inputs: dict[str, Any]) -> str:
    return stable_hash({k: (v if isinstance(v, (str, int, float, bool)) or v is None else type(v).__name__ + ":" + str(id(v)))
                        for k, v in inputs.items()})


async def _run_node(node: Node, ctx: RunContext, graph: Graph) -> None:
    inputs = {r: ctx.values.get(r) for r in node.requires}
    start, t0 = now_iso(), time.perf_counter()
    node_var.set(node.name)  # each node runs in its own task, so this does not leak
    ctx.trace.notify({"type": "node_start", "node": node.name, "kind": node.kind, "ts": start,
                      "requires": list(node.requires), "provides": node.provides})
    cond = graph.when.get(node.name)
    if cond is not None and not cond(ctx.values):
        ctx.values[node.provides] = None
        ctx.trace.node(NodeRun(node.name, node.version, node.kind, "skipped", start, now_iso(), 0.0, _input_digest(inputs)))
        return
    last: Exception | None = None
    for attempt in range(node.retries + 1):
        try:
            async with asyncio.timeout(node.timeout_s):
                value = await node.run(ctx, **inputs)
            ctx.values[node.provides] = value
            ctx.trace.node(NodeRun(node.name, node.version, node.kind, "ok", start, now_iso(),
                                   round((time.perf_counter() - t0) * 1000, 3), _input_digest(inputs), node.digest(value)))
            return
        except Exception as e:  # noqa: BLE001 - every failure is traced, then retried, fallen back or raised
            last = e
            if attempt < node.retries:
                await asyncio.sleep(min(2.0, 0.2 * 2**attempt))
    err = f"{type(last).__name__}: {last}"
    ms = round((time.perf_counter() - t0) * 1000, 3)
    if node.optional:
        ctx.values[node.provides] = node.fallback(ctx, last, **inputs)  # type: ignore[arg-type]
        ctx.degraded = True
        ctx.trace.node(NodeRun(node.name, node.version, node.kind, "fallback", start, now_iso(), ms, _input_digest(inputs), error=err))
        return
    ctx.trace.node(NodeRun(node.name, node.version, node.kind, "error", start, now_iso(), ms, _input_digest(inputs), error=err))
    raise CaseFailed(ctx.case_id, node.name, err)


async def run_graph(graph: Graph, ctx: RunContext, timeout_s: float | None = None) -> RunContext:
    ctx.values.setdefault("case_id", ctx.case_id)
    ctx.trace.event("case_start", graph=graph.name)
    t0 = time.perf_counter()
    try:
        async with asyncio.timeout(timeout_s):
            for level in graph.levels:
                try:
                    async with asyncio.TaskGroup() as tg:
                        for node in level:
                            tg.create_task(_run_node(node, ctx, graph))
                except* CaseFailed as eg:
                    raise eg.exceptions[0] from None
    except TimeoutError:
        ctx.trace.event("case_end", status="timeout", ms=round((time.perf_counter() - t0) * 1000, 3))
        raise CaseFailed(ctx.case_id, "case", f"case timeout after {timeout_s}s") from None
    except CaseFailed as e:
        ctx.trace.event("case_end", status="error", node=e.node, error=e.error, ms=round((time.perf_counter() - t0) * 1000, 3))
        raise
    if ctx.required_failure:
        ctx.trace.event("case_end", status="error", error=ctx.required_failure)
        raise CaseFailed(ctx.case_id, "llm", ctx.required_failure)
    ctx.trace.event("case_end", status="degraded" if ctx.degraded else "ok", ms=round((time.perf_counter() - t0) * 1000, 3))
    return ctx
