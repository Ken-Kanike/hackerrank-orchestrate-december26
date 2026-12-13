"""Allocation solvers (plan.md Phase 2.8).

* ``greedy_fill``: best qualifying pair first; each gets the smallest of the
  scope cap left (shared by all ads in the scope), its ad limit, any shared
  cap from the question, and the budget left.
* ``solve_blocks``: at most one complete signed block; projections floored.
* ``solve_reservations``: full-budget alternatives with signed contribution;
  only the best positive net value is funded.
* ``solve_fixed_options``: enumerate subsets of fixed booking options and
  keep those within budget whose combined (and per-market) rates pass.

All money is Decimal; amounts are floored to cents so no cap is exceeded.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction

from .money import ZERO, floor_money, floor_units, fmt_usd, frac, meets_limit, pct


@dataclass(frozen=True)
class Candidate:
    ad_id: str
    scope_id: str
    scope_cap_usd: Decimal | None  # None = no cap recorded
    ad_cap_usd: Decimal | None
    ad_cap_source: str | None
    capacity_cap_usd: Decimal | None = None  # remaining_capacity x historical cost per outcome
    capacity_source: str | None = None


@dataclass(frozen=True)
class SharedCapSpec:
    ads: frozenset[str]
    amount_usd: Decimal
    source: str


@dataclass(frozen=True)
class Allocation:
    ad_id: str
    scope_id: str
    amount_usd: Decimal
    binding: str  # what limited the amount
    binding_source: str | None = None


@dataclass
class SolveResult:
    mode: str
    budget_usd: Decimal
    allocations: list[Allocation] = field(default_factory=list)
    log: list[str] = field(default_factory=list)
    details: dict[str, object] = field(default_factory=dict)

    @property
    def allocated_usd(self) -> Decimal:
        return sum((a.amount_usd for a in self.allocations), ZERO)

    @property
    def unallocated_usd(self) -> Decimal:
        return self.budget_usd - self.allocated_usd


def greedy_fill(
    ranked: list[Candidate],
    budget_usd: Decimal,
    shared_caps: list[SharedCapSpec] | None = None,
    null_scope_cap_policy: str = "uncapped",
) -> SolveResult:
    res = SolveResult(mode="greedy", budget_usd=budget_usd)
    budget_left = budget_usd
    scope_used: dict[str, Decimal] = {}
    shared_used: dict[int, Decimal] = {}
    shared_caps = shared_caps or []
    for c in ranked:
        label = f"{c.ad_id} @ {c.scope_id}"
        limits: list[tuple[str, Decimal, str | None]] = [("budget", budget_left, None)]
        if c.scope_cap_usd is None:
            if null_scope_cap_policy == "unfunded":
                res.log.append(f"{label}: skipped, scope cap not recorded (policy unfunded)")
                continue
        else:
            limits.append(("scope_cap", c.scope_cap_usd - scope_used.get(c.scope_id, ZERO), c.scope_id))
        if c.ad_cap_usd is not None:
            limits.append(("ad_limit", c.ad_cap_usd, c.ad_cap_source))
        if c.capacity_cap_usd is not None:
            limits.append(("remaining_capacity", c.capacity_cap_usd, c.capacity_source))
        for i, sc in enumerate(shared_caps):
            if c.ad_id in sc.ads:
                limits.append(("shared_cap", sc.amount_usd - shared_used.get(i, ZERO), sc.source))
        name, room, source = min(limits, key=lambda x: x[1])
        if room <= 0:
            why = {"budget": "budget exhausted", "scope_cap": f"scope cap of {c.scope_id} is used up or $0",
                   "ad_limit": f"ad limit {c.ad_cap_source} is $0", "shared_cap": f"shared cap {source} used up",
                   "remaining_capacity": "no remaining capacity"}[name]
            res.log.append(f"{label}: no room ({why})")
            continue
        amount = floor_money(room)
        if amount <= 0:
            res.log.append(f"{label}: no room (less than one cent)")
            continue
        res.allocations.append(Allocation(c.ad_id, c.scope_id, amount, name, source))
        budget_left -= amount
        scope_used[c.scope_id] = scope_used.get(c.scope_id, ZERO) + amount
        for i, sc in enumerate(shared_caps):
            if c.ad_id in sc.ads:
                shared_used[i] = shared_used.get(i, ZERO) + amount
        res.log.append(f"{label}: allocate {fmt_usd(amount)} (bound by {name}{' ' + source if source else ''})")
    return res


@dataclass(frozen=True)
class BlockOption:
    ad_id: str
    scope_id: str
    price_usd: Decimal
    source: str  # limit_id with the signed price
    hist_spend_usd: Decimal
    hist_outcomes: int
    contribution_usd: Decimal | None = None  # finance terms (reservations)
    incentive_usd: Decimal = ZERO
    scope_cap_usd: Decimal | None = None

    @property
    def projected_outcomes(self) -> int:
        return floor_units(self.hist_outcomes, self.hist_spend_usd, self.price_usd)

    @property
    def projected_net_value(self) -> Fraction | None:
        if self.contribution_usd is None:
            return None
        return Fraction(self.projected_outcomes) * (frac(self.contribution_usd) - frac(self.incentive_usd)) - frac(self.price_usd)


def solve_blocks(options: list[BlockOption], budget_usd: Decimal, objective: str) -> SolveResult:
    """Book at most one complete block; choose by projected outcomes (or projected net value)."""
    res = SolveResult(mode="block", budget_usd=budget_usd)
    feasible: list[BlockOption] = []
    for o in options:
        label = f"{o.ad_id} @ {o.scope_id} block {fmt_usd(o.price_usd)} ({o.source})"
        if o.price_usd > budget_usd:
            res.log.append(f"{label}: price above the budget {fmt_usd(budget_usd)}")
            continue
        if o.scope_cap_usd is not None and o.price_usd > o.scope_cap_usd:
            res.log.append(f"{label}: price above the scope cap {fmt_usd(o.scope_cap_usd)}")
            continue
        res.log.append(f"{label}: projects floor({o.price_usd} x {o.hist_outcomes} / {o.hist_spend_usd}) = {o.projected_outcomes}")
        feasible.append(o)
    if not feasible:
        res.log.append("no complete block fits; nothing booked")
        return res
    if objective == "net_value" and all(o.projected_net_value is not None for o in feasible):
        best = max(feasible, key=lambda o: (o.projected_net_value, o.projected_outcomes, -o.price_usd))
    else:
        best = max(feasible, key=lambda o: (o.projected_outcomes, -o.price_usd))
    res.allocations.append(Allocation(best.ad_id, best.scope_id, best.price_usd, "block_price", best.source))
    res.details["chosen_block"] = best
    res.details["blocks"] = feasible
    res.log.append(f"book {best.ad_id} @ {best.scope_id}: {best.projected_outcomes} projected outcomes for {fmt_usd(best.price_usd)}")
    return res


def solve_reservations(options: list[BlockOption], budget_usd: Decimal) -> SolveResult:
    """Full-budget alternatives: fund only the best positive projected net value."""
    res = SolveResult(mode="reservation", budget_usd=budget_usd)
    scored: list[tuple[Fraction, BlockOption]] = []
    for o in options:
        label = f"{o.ad_id} @ {o.scope_id} reservation {fmt_usd(o.price_usd)}"
        if o.contribution_usd is None:
            res.log.append(f"{label}: no signed contribution visible at the cutoff")
            continue
        if o.price_usd > budget_usd:
            res.log.append(f"{label}: price above the budget")
            continue
        net = o.projected_net_value
        assert net is not None
        res.log.append(
            f"{label}: floor({o.price_usd} x {o.hist_outcomes} / {o.hist_spend_usd}) = {o.projected_outcomes} x "
            f"({o.contribution_usd} - {o.incentive_usd}) - {o.price_usd} = {fmt_usd(net)}"
        )
        scored.append((net, o))
    res.details["reservations"] = [o for _, o in scored]
    positive = [(n, o) for n, o in scored if n > 0]
    if not positive:
        res.log.append("no reservation has positive net value; leave the budget unallocated")
        return res
    net, best = max(positive, key=lambda x: (x[0], x[1].projected_outcomes))
    res.allocations.append(Allocation(best.ad_id, best.scope_id, best.price_usd, "reservation_price", best.source))
    res.details["chosen_reservation"] = best
    res.log.append(f"book {best.ad_id} @ {best.scope_id}: net value {fmt_usd(net)}")
    return res


@dataclass(frozen=True)
class OptionLeg:
    ad_id: str
    scope_id: str | None
    market: str
    spend_usd: Decimal
    outcomes: int
    sec_num: int | None
    sec_den: int | None
    cap_usd: Decimal | None  # tightest of scope cap and ad limit for this leg


@dataclass(frozen=True)
class FixedOptionSpec:
    name: str
    legs: tuple[OptionLeg, ...]

    @property
    def price_usd(self) -> Decimal:
        return sum((leg.spend_usd for leg in self.legs), ZERO)


def solve_fixed_options(
    options: list[FixedOptionSpec],
    budget_usd: Decimal,
    operator: str,
    combined_limit_pct: Decimal,
    per_market_limit_pct: Decimal | None = None,
    overlapping: bool = True,
) -> SolveResult:
    """Choose the subset of fixed options with the most projected outcomes that passes every check."""
    res = SolveResult(mode="fixed_options", budget_usd=budget_usd)
    best: tuple[int, Decimal, tuple[FixedOptionSpec, ...]] | None = None
    evaluated = []
    for k in range(1, len(options) + 1):
        for combo in itertools.combinations(options, k):
            names = " + ".join(o.name for o in combo)
            legs = [leg for o in combo for leg in o.legs]
            price = sum((o.price_usd for o in combo), ZERO)
            reasons = []
            if overlapping:
                keys = [(leg.ad_id, leg.market) for leg in legs]
                if len(keys) != len(set(keys)):
                    reasons.append("options overlap the same inventory")
            if price > budget_usd:
                reasons.append(f"costs {fmt_usd(price)} > budget {fmt_usd(budget_usd)}")
            spend_by_leg: dict[tuple[str, str | None], Decimal] = {}
            for leg in legs:
                spend_by_leg[(leg.ad_id, leg.scope_id)] = spend_by_leg.get((leg.ad_id, leg.scope_id), ZERO) + leg.spend_usd
                if leg.scope_id is None:
                    reasons.append(f"{leg.market} {leg.ad_id} has no eligible scope")
                elif leg.cap_usd is not None and spend_by_leg[(leg.ad_id, leg.scope_id)] > leg.cap_usd:
                    reasons.append(f"{leg.market} {leg.ad_id} spend above its cap {fmt_usd(leg.cap_usd)}")
            nums = [leg.sec_num for leg in legs]
            dens = [leg.sec_den for leg in legs]
            combined = None
            if all(n is not None for n in nums) and all(d for d in dens):
                combined = pct(sum(nums), sum(dens))  # type: ignore[arg-type]
                if not meets_limit(combined, operator, combined_limit_pct):
                    reasons.append(f"combined rate {float(combined):.2f}% misses {operator} {combined_limit_pct}%")
            else:
                reasons.append("secondary counts missing")
            if per_market_limit_pct is not None:
                for leg in legs:
                    if leg.sec_num is not None and leg.sec_den:
                        r = pct(leg.sec_num, leg.sec_den)
                        if r is not None and not meets_limit(r, operator, per_market_limit_pct):
                            reasons.append(f"{leg.market} rate {float(r):.2f}% misses {operator} {per_market_limit_pct}%")
            outcomes = sum(leg.outcomes for leg in legs)
            evaluated.append({"options": names, "price_usd": price, "outcomes": outcomes,
                              "combined_rate": combined, "ok": not reasons, "reasons": reasons})
            if reasons:
                res.log.append(f"{names}: rejected ({'; '.join(reasons)})")
                continue
            res.log.append(f"{names}: {outcomes} projected outcomes for {fmt_usd(price)}, combined rate {float(combined):.2f}%")  # type: ignore[arg-type]
            key = (outcomes, -price)
            if best is None or key > (best[0], -best[1]):
                best = (outcomes, price, combo)
    res.details["evaluated"] = evaluated
    if best is None:
        res.log.append("no option set passes; leave the budget unallocated")
        return res
    merged: dict[tuple[str, str], Decimal] = {}
    for o in best[2]:
        for leg in o.legs:
            assert leg.scope_id is not None
            merged[(leg.ad_id, leg.scope_id)] = merged.get((leg.ad_id, leg.scope_id), ZERO) + leg.spend_usd
    for (ad, scope), amt in merged.items():
        res.allocations.append(Allocation(ad, scope, amt, "fixed_option", " + ".join(o.name for o in best[2])))
    res.details["chosen_options"] = [o.name for o in best[2]]
    res.details["projected_outcomes"] = best[0]
    return res
