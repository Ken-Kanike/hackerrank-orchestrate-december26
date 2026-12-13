"""Answer schemas. Loose on purpose: every value is verified against the question afterwards."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


class ReaderOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    asks: dict[str, Any] | None = None
    min_confirmed_outcomes: dict[str, Any] | None = None
    shared_caps: list[dict[str, Any]] | None = None
    per_ad_values: list[dict[str, Any]] | None = None
    incentive_usd: dict[str, Any] | None = None
    test_prices: dict[str, Any] | None = None
    required_creative_cues: list[dict[str, Any]] | None = None
    conditional_rules: list[dict[str, Any]] | None = None


class WriterOutput(BaseModel):
    rationale: str


class ReviewerOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ok: bool
    issues: list[dict[str, Any]] = []
    constraint_patch: ReaderOutput | None = None
