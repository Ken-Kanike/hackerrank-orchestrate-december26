"""Request bodies."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class PlanBody(BaseModel):
    llm_mode: Literal["off"] | None = None  # LLM modes arrive in Phase 6
    reviewer: bool = False


class RunBody(BaseModel):
    split: Literal["scored", "sample"] = "scored"
    case_ids: list[str] | None = Field(default=None, max_length=1000)
    llm_mode: Literal["off"] | None = None
    resume_run_id: str | None = Field(default=None, pattern=r"^run_[0-9A-Za-z_]+$")
