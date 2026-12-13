"""Sample regression, derived answers and whole-dataset properties (plan.md Phase 2.12-2.13).

Everything runs through the real regex reader, fact gathering, policy and
builders over the real dataset. No fixture data is hand-written here.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.data.repository import Repository
from app.output.contract import validate_record

pytestmark = pytest.mark.system
D = Decimal

import csv as _csv  # noqa: E402
from pathlib import Path as _Path  # noqa: E402

_SAMPLE_CSV = _Path(__file__).resolve().parents[3] / "dataset" / "sample_output.csv"
with _SAMPLE_CSV.open(encoding="utf-8", newline="") as _fh:
    SAMPLE_IDS = [r["case_id"] for r in _csv.DictReader(_fh)]


def _alloc_set(allocs: list[dict]) -> list[tuple[str, str, Decimal]]:
    return sorted((a["ad_variant_id"], a["scope"]["scope_id"], D(str(a["allocation_usd"]))) for a in allocs)


@pytest.mark.parametrize("case_id", SAMPLE_IDS)
def test_sample_allocations(case_id: str, repo: Repository, solved) -> None:  # type: ignore[no-untyped-def]
    exp = repo.sample_outputs[case_id]
    rec = solved[case_id][4]
    assert _alloc_set(rec["allocations"]) == _alloc_set(exp.allocations)
    assert D(str(rec["unallocated_budget_usd"])) == exp.unallocated_budget_usd


@pytest.mark.parametrize("case_id", SAMPLE_IDS)
def test_sample_metrics(case_id: str, repo: Repository, solved) -> None:  # type: ignore[no-untyped-def]
    exp = {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in repo.sample_outputs[case_id].decision_metrics}
    got = {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in solved[case_id][4]["decision_metrics"]}
    assert set(got) == set(exp)
    for key, e in exp.items():
        g = got[key]
        for side in ("primary", "secondary"):
            ev = None if e[side]["value"] is None else round(float(e[side]["value"]), 2)
            gv = None if g[side]["value"] is None else round(float(g[side]["value"]), 2)
            assert (gv, g[side]["status"]) == (ev, e[side]["status"]), (key, side)
        assert g["secondary"]["meets_limit"] == e["secondary"]["meets_limit"], key


@pytest.mark.parametrize("case_id", SAMPLE_IDS)
def test_sample_comparison_kinds(case_id: str, repo: Repository, solved) -> None:  # type: ignore[no-untyped-def]
    exp = [(c["status"], c["comparison_id"]) for c in repo.sample_outputs[case_id].comparisons]
    got = [(c["status"], c["comparison_id"]) for c in solved[case_id][4]["comparisons"]]
    assert got == exp


DERIVED = {
    # analysis.md derivations, re-computed independently of the samples
    "case_54": ([("ad_41", "scope_336", D("150"))], D("10")),
    "case_59": ([("ad_101", "scope_340", D("135"))], D("0")),
    "case_293": ([("ad_12", "scope_292", D("60")), ("ad_13", "scope_291", D("60"))], D("0")),
    "case_442": ([("ad_12", "scope_294", D("58")), ("ad_13", "scope_293", D("42"))], D("20")),
    "case_429": ([], D("140")),
}


@pytest.mark.parametrize("case_id", sorted(DERIVED))
def test_derived_answers(case_id: str, solved) -> None:  # type: ignore[no-untyped-def]
    allocs, unalloc = DERIVED[case_id]
    rec = solved[case_id][4]
    assert _alloc_set(rec["allocations"]) == sorted(allocs)
    assert D(str(rec["unallocated_budget_usd"])) == unalloc


def test_worst_case_pair(solved) -> None:  # type: ignore[no-untyped-def]
    d642 = solved["case_642"][3]
    d643 = solved["case_643"][3]
    assert any(o.meets_limit for o in d642.overrides.values())
    assert any(not o.meets_limit for o in d643.overrides.values())
    assert ("ad_191", "scope_1464") not in {(a.ad_id, a.scope_id) for a in d643.solve.allocations}


def test_every_record_meets_contract(repo: Repository, solved) -> None:  # type: ignore[no-untyped-def]
    errors = []
    for cid, (req, _s, _f, _d, rec) in solved.items():
        errors += validate_record(rec, req.budget_usd, repo.all_ids)
    assert errors == []


def test_allocation_properties(solved) -> None:  # type: ignore[no-untyped-def]
    for cid, (req, _sheet, facts, decision, _rec) in solved.items():
        assert decision.unallocated_usd >= 0, cid
        eligible = {s.scope_id: s for s in facts.scopes if s.eligible}
        per_scope: dict[str, Decimal] = {}
        for a in decision.solve.allocations:
            assert a.scope_id in eligible, (cid, a)
            assert a.amount_usd > 0, (cid, a)
            per_scope[a.scope_id] = per_scope.get(a.scope_id, D(0)) + a.amount_usd
            lim = facts.limits.get((a.scope_id, a.ad_id))
            if lim and lim.current and lim.cap_usd is not None and decision.mode == "greedy":
                assert a.amount_usd <= lim.cap_usd, (cid, a)
            if decision.mode == "greedy":
                assert decision.passed((a.ad_id, a.scope_id)), (cid, a)
        for sid, total in per_scope.items():
            cap = eligible[sid].max_spend_usd
            if cap is not None:
                assert total <= cap, (cid, sid)


def test_decision_metrics_only_eligible(solved) -> None:  # type: ignore[no-untyped-def]
    for cid, (_req, _s, facts, _d, rec) in solved.items():
        eligible = {s.scope_id for s in facts.scopes if s.eligible}
        assert all(m["scope"]["scope_id"] in eligible for m in rec["decision_metrics"]), cid
