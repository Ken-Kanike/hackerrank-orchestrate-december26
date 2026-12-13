"""Support for the live view: visible data lookups and custom ("sandbox") cases.

Neither changes the pipeline. ``RecordingRepo`` reports each lookup a node
makes; ``overlay`` builds a copy of the repository that holds one custom
request and the user's evidence rows, and the normal graph runs on it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

from app.core.snapshots import select_outcome, select_secondary
from app.data.models import Delivery, OutcomeReport, Scope, SecondaryReport
from app.data.repository import Repository
from app.logging_setup import node_var

CUSTOM_CASE_ID = "case_900001"

_LOOKUPS = {"request": "marketing_requests", "brief_for": "campaign_briefs", "scopes_for_case": "case_scopes",
            "deliveries_for_scope": "delivery_report", "outcomes_for": "outcome_reports",
            "secondaries_for": "secondary_reports", "limits_for": "ad_limits", "segments_for": "video_segment_metrics",
            "ab_rows_for_delivery": "ab_tests"}


class RecordingRepo:
    def __init__(self, repo: Repository, emit: Callable[[dict[str, Any]], None]) -> None:
        self._repo, self._emit = repo, emit

    def __getattr__(self, name: str) -> Any:
        value = getattr(self._repo, name)
        table = _LOOKUPS.get(name)
        if table is None:
            return value

        def call(*args: Any) -> Any:
            out = value(*args)
            rows = len(out) if isinstance(out, list) else int(out is not None)
            self._emit({"type": "tool", "node": node_var.get(), "tool": name, "table": table,
                        "args": [str(a) for a in args], "rows": rows})
            return out

        return call


Num = Field(default=None, ge=0, le=1_000_000_000)


class RequestEdit(BaseModel):
    question: str | None = Field(default=None, min_length=1, max_length=4000)
    as_of: date | None = None
    decision_deadline: date | None = None
    budget_usd: Decimal | None = Num
    objective: str | None = Field(default=None, max_length=60)
    success_event: str | None = Field(default=None, max_length=120)
    outcome_value_usd: Decimal | None = Num
    incentive_cost_usd: Decimal | None = Num
    secondary_metric: str | None = Field(default=None, max_length=120)
    secondary_operator: str | None = Field(default=None, pattern="^(<=|>=|<|>)$")
    secondary_limit_pct: Decimal | None = Field(default=None, ge=0, le=1000)


class ScopeEdit(BaseModel):
    scope_id: str
    eligible: bool | None = None
    max_spend_usd: Decimal | None = Num


class DeliveryEdit(BaseModel):
    delivery_id: str
    include: bool = True
    spend_usd: Decimal | None = Num
    outcomes: int | None = Field(default=None, ge=0, le=1_000_000_000)  # None: pending
    numerator: int | None = Field(default=None, ge=0, le=1_000_000_000)
    denominator: int | None = Field(default=None, ge=0, le=1_000_000_000)


class NewRow(BaseModel):
    ad_id: str
    region: str = Field(min_length=1, max_length=80)
    audience: str | None = Field(default=None, max_length=120)
    platform: str | None = Field(default=None, max_length=60)
    eligible: bool = True
    max_spend_usd: Decimal | None = Num
    spend_usd: Decimal = Field(ge=0, le=1_000_000_000)
    outcomes: int | None = Field(default=None, ge=0, le=1_000_000_000)
    numerator: int | None = Field(default=None, ge=0, le=1_000_000_000)
    denominator: int | None = Field(default=None, ge=0, le=1_000_000_000)


class CustomCase(BaseModel):
    base_case_id: str = Field(pattern=r"^case_\d+$")
    request: RequestEdit = RequestEdit()
    scopes: list[ScopeEdit] = Field(default_factory=list, max_length=200)
    deliveries: list[DeliveryEdit] = Field(default_factory=list, max_length=500)
    new_rows: list[NewRow] = Field(default_factory=list, max_length=30)


def overlay(repo: Repository, custom: CustomCase) -> Repository:
    """Copy of the repository with the custom case added. The shared one is never changed."""
    base = repo.requests.get(custom.base_case_id)
    if base is None:
        raise ValueError(f"unknown base case {custom.base_case_id}")
    nullable = {"outcome_value_usd", "incentive_cost_usd"}
    changes = {k: v for k, v in custom.request.model_dump(exclude_unset=True).items() if v is not None or k in nullable}
    req = replace(base, case_id=CUSTOM_CASE_ID, **changes)
    scopes, deliveries = dict(repo.scopes), dict(repo.deliveries)
    outcomes, secondaries = dict(repo.outcomes), dict(repo.secondaries)
    case_scopes = repo.scopes_for_case(base.case_id)
    for s in case_scopes:
        scopes[s.scope_id] = replace(s, case_id=CUSTOM_CASE_ID)
    own_scopes = {s.scope_id for s in case_scopes}
    for e in custom.scopes:
        if e.scope_id not in own_scopes:
            raise ValueError(f"{e.scope_id} is not a placement of {base.case_id}")
        scopes[e.scope_id] = replace(scopes[e.scope_id], **e.model_dump(exclude_unset=True, exclude={"scope_id"}))

    seq = 900000

    def next_id(prefix: str) -> str:
        nonlocal seq
        seq += 1
        return f"{prefix}_{seq}"

    def put_reports(did: str, outcome: int | None, num: int | None, den: int | None, sent: set[str]) -> None:
        day = req.as_of - timedelta(days=1)
        if "outcomes" in sent:
            old = select_outcome(repo.outcomes_for(did), did, req.success_event, req.as_of).report
            if old is not None:
                if old.count != outcome:
                    outcomes[old.report_id] = replace(old, count=outcome)
            elif outcome is not None:
                rid = next_id("outcome-report")
                outcomes[rid] = OutcomeReport(rid, did, req.success_event, "final", outcome, day, None, None)
        if "numerator" in sent or "denominator" in sent:
            old2 = select_secondary(repo.secondaries_for(did), did, req.secondary_metric, req.as_of).report
            if old2 is not None:
                if (old2.numerator, old2.denominator) != (num, den):
                    secondaries[old2.report_id] = replace(old2, numerator=num, denominator=den)
            elif num is not None or den is not None:
                rid = next_id("secondary-report")
                secondaries[rid] = SecondaryReport(rid, did, req.secondary_metric, num, den, 7, day, None)

    own = {d.delivery_id for s in case_scopes for d in repo.deliveries_for_scope(s.scope_id)}
    for e in custom.deliveries:
        if e.delivery_id not in own:
            raise ValueError(f"{e.delivery_id} is not a delivery of {base.case_id}")
        if not e.include:
            deliveries.pop(e.delivery_id, None)
            continue
        if e.spend_usd is not None:
            deliveries[e.delivery_id] = replace(deliveries[e.delivery_id], spend_usd=e.spend_usd)
        put_reports(e.delivery_id, e.outcomes, e.numerator, e.denominator, e.model_fields_set)

    for row in custom.new_rows:
        ad = repo.ads.get(row.ad_id)
        if ad is None or ad.campaign_id != req.campaign_id:
            raise ValueError(f"ad {row.ad_id} does not belong to {req.campaign_id}")
        like = case_scopes[0]
        sid, did = next_id("scope"), next_id("delivery")
        scopes[sid] = Scope(sid, CUSTOM_CASE_ID, like.country, row.region, row.audience or like.audience,
                            row.platform or like.platform, like.channel, like.device, like.os, like.language,
                            like.age_band, like.age_band_norm, row.eligible, row.max_spend_usd)
        deliveries[did] = Delivery(did, sid, row.ad_id, req.as_of - timedelta(days=2), 0, 0, None, None, row.spend_usd)
        put_reports(did, row.outcomes, row.numerator, row.denominator, {"outcomes", "numerator", "denominator"})

    out = replace(repo, requests={**repo.requests, CUSTOM_CASE_ID: req}, scopes=scopes, deliveries=deliveries,
                  outcomes=outcomes, secondaries=secondaries)
    out._build_indexes()
    return out
