"""Funding gates (plan.md Phase 2.7).

Each gate returns ``GateResult(passed, code, detail)``; ``passed`` is
``None`` when the evidence cannot decide (for example a pending report).
A pair is fundable only when every gate returns ``True``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from .metrics import MetricRow
from .money import fmt_pct, frac, meets_limit, pct, render_number
from .snapshots import CONFIRMED, PENDING


@dataclass(frozen=True)
class GateResult:
    passed: bool | None
    code: str
    detail: str


def eligible_gate(row: MetricRow) -> GateResult:
    if row.eligible:
        return GateResult(True, "eligible", f"{row.scope_id} is eligible for this request")
    return GateResult(False, "ineligible_scope", f"{row.scope_id} is not bookable for this request")


def primary_confirmed_gate(row: MetricRow) -> GateResult:
    if row.outcome_status == CONFIRMED and row.primary.status == CONFIRMED:
        return GateResult(True, "primary_confirmed", "primary metric settled by the cutoff")
    if row.outcome_status == PENDING:
        return GateResult(None, "primary_pending", "qualifying outcome count still pending at the cutoff")
    if row.outcomes == 0:
        return GateResult(False, "zero_outcomes", "zero confirmed outcomes; the ratio is undefined")
    return GateResult(False, f"primary_{row.primary.status}", "no usable primary value at the cutoff")


def secondary_gate(row: MetricRow) -> GateResult:
    s = row.secondary
    if s.status == PENDING:
        return GateResult(None, "secondary_pending", f"{s.name} still pending at the cutoff")
    if s.status != CONFIRMED or s.rate is None:
        return GateResult(False, "secondary_unavailable", f"no visible {s.name} report at the cutoff")
    if s.meets_limit:
        return GateResult(True, "secondary_pass", f"{s.name} {fmt_pct(s.rate)} {s.operator} {render_number(s.limit)}%")
    return GateResult(False, "secondary_fail", f"{s.name} {fmt_pct(s.rate)} misses {s.operator} {render_number(s.limit)}%")


def min_outcomes_gate(row: MetricRow, minimum: int) -> GateResult:
    if row.outcomes is None:
        return GateResult(None, "min_outcomes_unknown", f"needs at least {minimum} confirmed outcomes")
    if row.outcomes >= minimum:
        return GateResult(True, "min_outcomes_pass", f"{row.outcomes} confirmed outcomes >= {minimum}")
    return GateResult(False, "min_outcomes_fail", f"{row.outcomes} confirmed outcomes < required {minimum}")


def audit_floor_gate(rate: Fraction | None, floor_pct: Decimal) -> GateResult:
    if rate is None:
        return GateResult(None, "audit_pending", f"audited rate not settled; floor {render_number(floor_pct)}%")
    if rate >= frac(floor_pct):
        return GateResult(True, "audit_pass", f"audited rate {fmt_pct(rate)} >= {render_number(floor_pct)}%")
    return GateResult(False, "audit_fail", f"audited rate {fmt_pct(rate)} < {render_number(floor_pct)}%")


def count_gate(numerator: int | None, operator: str, value: Decimal, label: str) -> GateResult:
    """A gate on a raw count from another report (e.g. 'zero live-mode misroutes')."""
    if numerator is None:
        return GateResult(None, "extra_gate_pending", f"{label} still pending")
    ok = {"==": numerator == value, "<=": numerator <= value, ">=": numerator >= value}[operator]
    return GateResult(ok, "extra_gate_pass" if ok else "extra_gate_fail", f"{label}: {numerator} (needs {operator} {render_number(value)})")


def rate_gate(numerator: int | None, denominator: int | None, operator: str, limit: Decimal, label: str) -> GateResult:
    if numerator is None or not denominator:
        return GateResult(None, "extra_gate_pending", f"{label} still pending")
    rate = pct(numerator, denominator)
    assert rate is not None
    ok = meets_limit(rate, operator, limit)
    return GateResult(ok, "extra_gate_pass" if ok else "extra_gate_fail", f"{label}: {fmt_pct(rate)} (needs {operator} {render_number(limit)}%)")


@dataclass(frozen=True)
class WorstCaseResult:
    best_rate: Fraction
    worst_rate: Fraction
    passes: bool
    tolerable_additional: int  # most additional failures that still meet the limit


def worst_case_gate(known: int, unresolved: int, denominator: int, limit_pct: Decimal, per_unresolved: int = 1) -> WorstCaseResult:
    best = Fraction(100 * known, denominator)
    worst = Fraction(100 * (known + unresolved * per_unresolved), denominator)
    lim = frac(limit_pct)
    max_failures = math.floor(lim * denominator / 100)  # largest count whose rate still meets the limit
    return WorstCaseResult(best, worst, worst <= lim, max(0, max_failures - known))
