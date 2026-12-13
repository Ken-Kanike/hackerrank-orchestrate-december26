"""The default per-case graph (plan.md section 2.2), deterministic version."""

from __future__ import annotations

from app.engine.graph import Graph
from app.nodes.deterministic import (
    AssembleRow,
    CaseFactsNode,
    Comparisons,
    Evidence,
    FamilyRouter,
    LoadBrief,
    LoadRequest,
    Policy,
    RegexReader,
    TemplateWriter,
    Validator,
)


def build_default_graph() -> Graph:
    nodes = [LoadRequest(), LoadBrief(), RegexReader(), FamilyRouter(), CaseFactsNode(), Policy(),
             Comparisons(), Evidence(), TemplateWriter(), AssembleRow(), Validator()]
    return Graph("default", nodes)
