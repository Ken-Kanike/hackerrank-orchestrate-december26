"""Phase 4: graph validation, concurrency, timeout, traced sample run."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from app.config import get_settings
from app.engine.context import RunContext
from app.engine.graph import Graph, GraphError
from app.engine.node import Node
from app.engine.runner import CaseFailed, run_graph
from app.engine.trace import Trace
from app.workflows.default import build_default_graph

pytestmark = pytest.mark.unit


def _node(name: str, requires: tuple[str, ...], provides: str, delay: float = 0.0, timeout: float = 5.0,
          optional: bool = False, fail: bool = False) -> Node:
    class N(Node):
        async def run(self, ctx: RunContext, **inputs: Any) -> Any:
            await asyncio.sleep(delay)
            if fail:
                raise RuntimeError("boom")
            return (time.perf_counter(), name)

    N.name, N.requires, N.provides, N.timeout_s, N.optional = name, requires, provides, timeout, optional
    return N()


def test_missing_wire_and_cycle() -> None:
    with pytest.raises(GraphError, match="unwired"):
        Graph("g", [_node("a", ("nope",), "x")])
    with pytest.raises(GraphError, match="cycle"):
        Graph("g", [_node("a", ("y",), "x"), _node("b", ("x",), "y")])
    with pytest.raises(GraphError, match="twice"):
        Graph("g", [_node("a", (), "x"), _node("b", (), "x")])


async def test_independent_nodes_overlap(repo) -> None:  # type: ignore[no-untyped-def]
    g = Graph("g", [_node("a", (), "x", delay=0.2), _node("b", (), "y", delay=0.2), _node("c", ("x", "y"), "z")])
    t0 = time.perf_counter()
    await run_graph(g, RunContext("case_01", repo, get_settings(), Trace("case_01")))
    assert time.perf_counter() - t0 < 0.35  # two 0.2 s nodes ran together


async def test_timeout_optional_fallback_and_required_failure(repo) -> None:  # type: ignore[no-untyped-def]
    g = Graph("g", [_node("slow", (), "x", delay=1.0, timeout=0.05, optional=True), _node("c", ("x",), "z")])
    ctx = await run_graph(g, RunContext("case_01", repo, get_settings(), Trace("case_01")))
    assert ctx.degraded and ctx.values["x"] is None
    assert any(r.get("status") == "fallback" for r in ctx.trace.records)
    g2 = Graph("g", [_node("bad", (), "x", fail=True)])
    with pytest.raises(CaseFailed):
        await run_graph(g2, RunContext("case_01", repo, get_settings(), Trace("case_01")))
    g3 = Graph("g", [_node("slow", (), "x", delay=1.0)])
    with pytest.raises(CaseFailed, match="case timeout"):
        await run_graph(g3, RunContext("case_01", repo, get_settings(), Trace("case_01")), timeout_s=0.05)


async def test_default_graph_reproduces_sample(repo) -> None:  # type: ignore[no-untyped-def]
    ctx = await run_graph(build_default_graph(), RunContext("case_01", repo, get_settings(), Trace("case_01")), 60)
    rec = ctx.values["validated"]
    assert sorted((a["ad_variant_id"], a["allocation_usd"]) for a in rec["allocations"]) == [("ad_12", 55), ("ad_13", 110)]
    assert rec["unallocated_budget_usd"] == 15
    assert [r["type"] for r in ctx.trace.records][0] == "case_start"
