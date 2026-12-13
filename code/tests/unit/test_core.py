"""Phase 2: pure core functions (money, cutoff, notes, snapshots, limits, gates, solver, test cost)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from fractions import Fraction

import pytest

from app.core.cutoff import is_visible
from app.core.gates import worst_case_gate
from app.core.limits import current_limit
from app.core.money import floor_units, meets_limit, pct, render_metric, render_number, round2
from app.core.notes import LimitClass, NoteClass, classify_limit_reason, classify_measurement
from app.core.snapshots import CONFIRMED, PENDING, select_outcome
from app.core.solver import (
    BlockOption,
    Candidate,
    SharedCapSpec,
    greedy_fill,
    solve_blocks,
    solve_reservations,
)
from app.core.testcost import test_cost
from app.data.models import AdLimit, OutcomeReport
from app.data.repository import Repository

pytestmark = pytest.mark.unit
D = Decimal


def test_inclusive_limits_exact() -> None:
    assert meets_limit(pct(82, 1025), "<=", D("8"))  # exactly 8%
    assert meets_limit(pct(10, 100), ">=", D("10"))
    assert not meets_limit(pct(101, 1000), "<=", D("10"))
    assert pct(1, 0) is None


def test_floor_after_multiplication() -> None:
    assert floor_units(220, D("1024.2"), 135) == 28
    assert floor_units(160, D("1024.2"), 135) == 21


def test_rendering_half_even_and_no_negative_zero() -> None:
    assert round2(Fraction(41, 8)) == D("5.12")  # 5.125
    assert render_metric(Fraction(6)) == 6.0
    assert render_number(D("140.00")) == 140
    assert render_number(D("-0")) == 0
    assert render_number(D("4.155")) == 4.16


def test_cutoff_inclusive() -> None:
    assert is_visible(date(2026, 5, 26), date(2026, 5, 26))
    assert not is_visible(date(2026, 5, 27), date(2026, 5, 26))


def test_every_note_and_limit_reason_classified(repo: Repository) -> None:
    for o in repo.outcomes.values():
        assert classify_measurement(o.measurement_definition) != NoteClass.UNKNOWN, o.report_id
    for lim in repo.limits.values():
        note = classify_limit_reason(lim.reason)
        assert note.cls != LimitClass.UNKNOWN, lim.limit_id
        if note.cls in (LimitClass.INDIVISIBLE_BLOCK,):
            assert note.block_price_usd is not None, lim.limit_id
        if note.cls == LimitClass.FINANCE_TERMS:
            assert note.contribution_usd is not None, lim.limit_id


def _rep(rid: str, count: int | None, reported: date, note: str | None = None) -> OutcomeReport:
    return OutcomeReport(rid, "delivery_x", "ev", "final", count, reported, None, note)


def test_snapshot_latest_visible_wins_and_zero_stays_zero() -> None:
    as_of = date(2026, 5, 26)
    rows = [_rep("r1", 5, date(2026, 5, 20)), _rep("r2", 0, date(2026, 5, 25)), _rep("r3", 9, date(2026, 5, 27))]
    snap = select_outcome(rows, "delivery_x", "ev", as_of)
    assert snap.status == CONFIRMED and snap.count == 0 and snap.report_id == "r2"
    assert any(r.source_id == "r3" and r.reason == "post_cutoff" for r in snap.rejected)


def test_snapshot_null_is_pending() -> None:
    snap = select_outcome([_rep("r1", None, date(2026, 5, 20))], "delivery_x", "ev", date(2026, 5, 26))
    assert snap.status == PENDING and snap.count is None


def _lim(lid: str, cap: str | None, eff: date, rep: date, reason: str = "Signed placement clearance.") -> AdLimit:
    return AdLimit(lid, "scope_1", "ad_1", D(cap) if cap is not None else None, None, eff, rep, reason)


def test_limit_future_rows_ignored() -> None:
    rows = [_lim("l1", "50", date(2026, 5, 1), date(2026, 5, 1)), _lim("l2", "90", date(2026, 6, 1), date(2026, 5, 2))]
    view = current_limit(rows, "scope_1", "ad_1", date(2026, 5, 26))
    assert view.limit_id == "l1" and view.cap_usd == D("50")
    assert [f.limit_id for f in view.future] == ["l2"]


def test_limit_real_rows_all_resolve(repo: Repository) -> None:
    for (sid, aid), rows in repo.limits_by_scope_ad.items():
        view = current_limit(rows, sid, aid, date(2100, 1, 1))
        if view.current is not None:
            assert view.current.limit_id in repo.limits


def test_worst_case_gate() -> None:
    assert worst_case_gate(1, 1, 100, D("2")).passes  # 2% <= 2%
    assert not worst_case_gate(1, 2, 100, D("2")).passes  # 3%


def test_greedy_shared_scope_cap_and_budget() -> None:
    cands = [
        Candidate("ad_1", "s1", D("60"), None, None),
        Candidate("ad_2", "s1", D("60"), D("40"), "ad-limit_1"),
        Candidate("ad_3", "s2", None, None, None),
    ]
    res = greedy_fill(cands, D("100"), [SharedCapSpec(frozenset({"ad_3"}), D("25"), "q")])
    got = [(a.ad_id, a.amount_usd, a.binding) for a in res.allocations]
    assert got == [("ad_1", D("60"), "scope_cap"), ("ad_3", D("25"), "shared_cap")]
    assert res.unallocated_usd == D("15")


def test_greedy_null_cap_policy_unfunded() -> None:
    res = greedy_fill([Candidate("ad_1", "s1", None, None, None)], D("50"), [], "unfunded")
    assert res.allocations == []


def test_block_and_reservation_math() -> None:
    a = BlockOption("ad_41", "s", D("150"), "l1", D("1453.08"), 108)
    b = BlockOption("ad_42", "s", D("71"), "l2", D("1453.08"), 156)
    res = solve_blocks([a, b], D("160"), "max_confirmed_outcomes")
    assert res.allocations[0].ad_id == "ad_41" and res.unallocated_usd == D("10")
    r1 = BlockOption("ad_101", "s", D("135"), "l", D("1024.2"), 160, D("9.20"), D("0.55"))
    r2 = BlockOption("ad_102", "s", D("135"), "l", D("1024.2"), 220, D("6.30"), D("0.55"))
    assert r1.projected_net_value == Fraction(4665, 100)
    assert solve_reservations([r1, r2], D("135")).allocations[0].ad_id == "ad_101"
    neg = BlockOption("ad_9", "s", D("135"), "l", D("1000"), 10, D("1"), D("0"))
    assert solve_reservations([neg], D("135")).allocations == []


def test_test_cost() -> None:
    tc = test_cost(D("30"), D("180"), D("165"), D("5"))
    assert tc.estimated_cost_usd == D("65") and tc.available_for_test_usd == D("15")
    assert tc.fits_budget is False and tc.shortfall_usd == D("50")
    assert tc.fits_deadline is None
    t2 = test_cost(D("10"), D("100"), D("50"), start=date(2026, 5, 1), delivery_days=7, reporting_days=7,
                   result_needed_by=date(2026, 5, 15))
    assert t2.result_date == date(2026, 5, 15) and t2.fits_deadline is True
