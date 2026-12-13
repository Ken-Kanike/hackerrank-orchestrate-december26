"""Deterministic policy: gates, solver mode and the allocation (Tier 2).

``decide`` turns ``CaseFacts`` and a ``ConstraintSheet`` into a ``Decision``.
It never reads the LLM. Phase 7 extends it with family-specific creative
rules; the arithmetic and caps stay here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction

from app.core.gates import (
    GateResult,
    WorstCaseResult,
    audit_floor_gate,
    count_gate,
    eligible_gate,
    min_outcomes_gate,
    primary_confirmed_gate,
    secondary_gate,
    worst_case_gate,
)
from app.core.metrics import MetricRow, rank_key
from app.core.money import ZERO, floor_money, frac
from app.core.notes import LimitClass
from app.core.snapshots import CONFIRMED, PENDING, PROJECTED
from app.core.solver import (
    BlockOption,
    Candidate,
    FixedOptionSpec,
    OptionLeg,
    SharedCapSpec,
    SolveResult,
    greedy_fill,
    solve_blocks,
    solve_fixed_options,
    solve_reservations,
)
from app.core.testcost import TestCost, test_cost

from .constraints import ConstraintSheet
from .creative import creative_gates
from .facts import CaseFacts


@dataclass
class SecondaryOverride:
    status: str
    rate: Fraction
    meets_limit: bool
    basis: str
    worst: WorstCaseResult | None = None


@dataclass
class Decision:
    mode: str
    budget_usd: Decimal
    gates: dict[tuple[str, str], list[GateResult]]
    fundable: list[MetricRow]
    ranked: list[MetricRow]
    solve: SolveResult
    overrides: dict[tuple[str, str], SecondaryOverride] = field(default_factory=dict)
    test: TestCost | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def allocated_usd(self) -> Decimal:
        return self.solve.allocated_usd

    @property
    def unallocated_usd(self) -> Decimal:
        return self.solve.unallocated_usd

    def passed(self, key: tuple[str, str]) -> bool:
        return all(g.passed is True for g in self.gates.get(key, []))


def _extra_gate_results(facts: CaseFacts, row: MetricRow, sheet: ConstraintSheet) -> list[GateResult]:
    out: list[GateResult] = []
    metrics = facts.extra_secondary.get(row.key, {})
    for gate in sheet.extra_secondary_gates:
        match = None
        for name, snap in sorted(metrics.items()):
            tokens = name.lower()
            if all(k in tokens for k in gate.metric_keywords):
                match = (name, snap)
                break
        if match is None:
            out.append(GateResult(None, "extra_gate_no_report", f"no visible report for '{gate.quote}'"))
            continue
        name, snap = match
        num = snap.numerator if snap.status == CONFIRMED else None
        res = count_gate(num, gate.operator, gate.value, f"{name} ({snap.report_id})")
        out.append(res)
    return out


def evaluate_gates(facts: CaseFacts, sheet: ConstraintSheet) -> tuple[dict[tuple[str, str], list[GateResult]], dict[tuple[str, str], SecondaryOverride]]:
    gates: dict[tuple[str, str], list[GateResult]] = {}
    overrides: dict[tuple[str, str], SecondaryOverride] = {}
    for row in facts.rows:
        rs = [eligible_gate(row), primary_confirmed_gate(row)]
        sec = secondary_gate(row)
        wc = sheet.worst_case
        if (
            wc is not None
            and row.secondary.status == PENDING
            and row.secondary.denominator == wc.denominator
        ):
            res = worst_case_gate(wc.known, wc.unresolved, wc.denominator, wc.limit_pct, wc.max_add_per_unresolved)
            overrides[row.key] = SecondaryOverride(PROJECTED, res.worst_rate, res.passes, "question worst case", res)
            sec = GateResult(
                res.passes,
                "worst_case_pass" if res.passes else "worst_case_fail",
                f"worst case ({wc.known} + {wc.unresolved}) / {wc.denominator} = {float(res.worst_rate):.2f}% vs "
                f"{wc.limit_pct}% limit",
            )
        rs.append(sec)
        if sheet.min_confirmed_outcomes is not None:
            rs.append(min_outcomes_gate(row, sheet.min_confirmed_outcomes.value))
        if sheet.audit_floor is not None and row.secondary.operator == ">=":
            rs.append(audit_floor_gate(row.secondary.rate, sheet.audit_floor.floor_pct))
        if sheet.extra_secondary_gates:
            rs.extend(_extra_gate_results(facts, row, sheet))
        gates[row.key] = rs
    return gates, overrides


def _candidate(row: MetricRow) -> Candidate:
    lim = row.limit
    ad_cap = lim.cap_usd if lim and lim.current else None
    cap_units = lim.capacity_units if lim and lim.current else None
    capacity_cap = None
    if cap_units is not None and row.outcomes:
        capacity_cap = floor_money(frac(cap_units) * frac(row.spend_usd) / row.outcomes)
    return Candidate(
        ad_id=row.ad_id,
        scope_id=row.scope_id,
        scope_cap_usd=row.scope_cap_usd,
        ad_cap_usd=ad_cap,
        ad_cap_source=lim.limit_id if lim else None,
        capacity_cap_usd=capacity_cap,
        capacity_source=lim.limit_id if (lim and capacity_cap is not None) else None,
    )


def _block_options(rows: list[MetricRow], incentive: Decimal, want_finance: bool, budget: Decimal) -> list[BlockOption]:
    out = []
    for r in rows:
        lim = r.limit
        if not lim or not lim.current or not lim.note:
            continue
        if want_finance:
            if lim.note.cls != LimitClass.FINANCE_TERMS:
                continue
            price = lim.note.block_price_usd or lim.cap_usd or budget
        else:
            if lim.note.cls != LimitClass.INDIVISIBLE_BLOCK or lim.note.block_price_usd is None:
                continue
            price = lim.note.block_price_usd
        if not r.outcomes or r.spend_usd == 0:
            continue
        out.append(
            BlockOption(
                ad_id=r.ad_id,
                scope_id=r.scope_id,
                price_usd=price,
                source=lim.limit_id or "",
                hist_spend_usd=r.spend_usd,
                hist_outcomes=r.outcomes,
                contribution_usd=r.value_per_outcome_usd if want_finance else r.value_per_outcome_usd,
                incentive_usd=incentive,
                scope_cap_usd=r.scope_cap_usd,
            )
        )
    return out


def _fixed_option_specs(facts: CaseFacts, sheet: ConstraintSheet) -> list[FixedOptionSpec]:
    assert sheet.fixed_options is not None
    eligible_scopes = [s for s in facts.scopes if s.eligible]
    specs = []
    for opt in sheet.fixed_options.options:
        legs = []
        for leg in opt.legs:
            scope = next((s for s in eligible_scopes if (s.region or "").lower() == leg.market.lower()), None)
            cap = None
            if scope is not None:
                caps = [c for c in (scope.max_spend_usd,) if c is not None]
                lim = facts.limits.get((scope.scope_id, leg.ad_id))
                if lim and lim.current and lim.cap_usd is not None:
                    caps.append(lim.cap_usd)
                cap = min(caps) if caps else None
            legs.append(OptionLeg(leg.ad_id, scope.scope_id if scope else None, leg.market, leg.spend_usd,
                                  leg.outcomes, leg.secondary_num, leg.secondary_den, cap))
        specs.append(FixedOptionSpec(opt.name, tuple(legs)))
    return specs


def decide(facts: CaseFacts, sheet: ConstraintSheet, null_scope_cap_policy: str = "uncapped",
           verdicts: dict[str, dict] | None = None) -> Decision:
    req = facts.request
    budget = req.budget_usd
    gates, overrides = evaluate_gates(facts, sheet)
    ad_gates, creative_notes = creative_gates(facts, sheet, verdicts)
    for key, results in gates.items():
        if key[0] in ad_gates:
            results.append(ad_gates[key[0]])
    fundable = [r for r in facts.rows if all(g.passed is True for g in gates[r.key])]
    ranked = sorted(fundable, key=lambda r: rank_key(r, req.objective))
    notes: list[str] = [*sheet.notes, *creative_notes]
    incentive = sheet.incentive_usd.value_usd if sheet.incentive_usd else (req.incentive_cost_usd or ZERO)

    if sheet.fixed_options is not None:
        fo = sheet.fixed_options
        solve = solve_fixed_options(
            _fixed_option_specs(facts, sheet),
            budget,
            req.secondary_operator,
            fo.combined_limit_pct if fo.combined_limit_pct is not None else req.secondary_limit_pct,
            fo.per_market_limit_pct,
            fo.overlapping,
        )
        mode = "fixed_options"
    elif sheet.reservation_mode is not None:
        solve = solve_reservations(_block_options(ranked, incentive, True, budget), budget)
        mode = "reservation"
    elif sheet.block_mode is not None:
        solve = solve_blocks(_block_options(ranked, incentive, False, budget), budget, req.objective)
        mode = "block"
    else:
        shared = [SharedCapSpec(frozenset(sc.ads), sc.amount_usd, f"question shared cap {sc.published_on}") for sc in sheet.shared_caps]
        solve = greedy_fill([_candidate(r) for r in ranked], budget, shared, null_scope_cap_policy)
        mode = "greedy"

    for r in facts.rows:
        if r.key not in {x.key for x in fundable}:
            failed = [g for g in gates[r.key] if g.passed is not True]
            solve.log.append(f"{r.ad_id} @ {r.scope_id}: not fundable ({'; '.join(g.detail for g in failed)})")

    tc = None
    if sheet.test_prices is not None and sheet.test_prices.per_arm_usd is not None:
        tc = test_cost(
            per_arm_usd=sheet.test_prices.per_arm_usd,
            budget_usd=budget,
            rollout_usd=solve.allocated_usd,
            setup_fee_usd=sheet.test_prices.setup_fee_usd or ZERO,
        )
        if sheet.test_prices.result_needed_by is not None:
            notes.append("result date given; delivery and reporting days come from the signed quote (Phase 7)")
    return Decision(mode, budget, gates, fundable, ranked, solve, overrides, tc, notes)
