"""Live LLM smoke test (plan.md 6.10). Runs only with RUN_LIVE=1 and a key; it spends quota."""

from __future__ import annotations

import os

import pytest

from app.ai.llm import LLMClient
from app.config import get_settings
from app.engine.context import RunContext
from app.engine.runner import run_graph
from app.engine.trace import Trace
from app.workflows.default import build_default_graph

pytestmark = [pytest.mark.live,
              pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1" or not get_settings().keys_for("groq"),
                                 reason="set RUN_LIVE=1 with GROQ_API_KEYS to spend quota on a live check")]


@pytest.mark.parametrize("case_id, expected", [("case_01", {55, 110}), ("case_12", None), ("case_23", None)])
async def test_live_case(repo, case_id: str, expected) -> None:  # type: ignore[no-untyped-def]
    settings = get_settings()
    ctx = RunContext(case_id, repo, settings, Trace(case_id), llm=LLMClient(settings), llm_mode="required")
    await run_graph(build_default_graph(), ctx, 600)
    got = sorted(a["allocation_usd"] for a in ctx.values["validated"]["allocations"])
    assert got == sorted(a["allocation_usd"] for a in repo.sample_outputs[case_id].allocations)
