"""Per-case run state (plan.md Phase 4.3)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.config import Settings
from app.data.repository import Repository

from .trace import Trace


@dataclass
class RunContext:
    case_id: str
    repo: Repository
    settings: Settings
    trace: Trace
    values: dict[str, Any] = field(default_factory=dict)
    degraded: bool = False
    llm: Any = None  # app.ai.llm.LLMClient; None keeps the run deterministic
    llm_mode: str = "off"
    reviewer: bool = False
    required_failure: str | None = None
