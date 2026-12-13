"""The default per-case graph (plan.md section 2.2). AI nodes pass values through when the LLM is off."""

from __future__ import annotations

from app.engine.graph import Graph
from app.nodes.ai import ConstraintMerge, LLMReader, NoteInterpreter, Reviewer, Vision, Writer
from app.nodes.deterministic import (
    AssembleRow,
    CaseFactsNode,
    Comparisons,
    Creative,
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
    nodes = [LoadRequest(), LoadBrief(), RegexReader(), LLMReader(), ConstraintMerge(), FamilyRouter(), NoteInterpreter(), CaseFactsNode(), Vision(), Policy(), Creative(),
             Comparisons(), Evidence(), TemplateWriter(), AssembleRow(), Writer(), Reviewer(), Validator()]
    return Graph("default", nodes)
