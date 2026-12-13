"""Proposed-test cost and timing (plan.md Phase 2.9, problem_statement.md).

estimated = per-arm media x 2 arms + one-time fees. The estimate is compared
with the budget left after the rollout; it is never subtracted from
``unallocated_budget_usd``. ``fits_deadline`` is reported only when the
request gives a date for the result.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from .money import ZERO


@dataclass(frozen=True)
class TestCost:
    estimated_cost_usd: Decimal
    available_for_test_usd: Decimal
    fits_budget: bool
    per_arm_affordable_usd: Decimal
    shortfall_usd: Decimal
    fits_deadline: bool | None = None
    result_date: date | None = None


def test_cost(
    per_arm_usd: Decimal,
    budget_usd: Decimal,
    rollout_usd: Decimal,
    setup_fee_usd: Decimal = ZERO,
    arms: int = 2,
    start: date | None = None,
    delivery_days: int | None = None,
    reporting_days: int | None = None,
    result_needed_by: date | None = None,
) -> TestCost:
    estimated = per_arm_usd * arms + setup_fee_usd
    available = budget_usd - rollout_usd
    fits_deadline = None
    result_date = None
    if result_needed_by is not None and start is not None and delivery_days is not None and reporting_days is not None:
        # The start date is day zero; add full delivery days, then full review days.
        result_date = start + timedelta(days=delivery_days + reporting_days)
        fits_deadline = result_date <= result_needed_by
    per_arm_affordable = max(ZERO, (available - setup_fee_usd) / arms) if arms else ZERO
    return TestCost(
        estimated_cost_usd=estimated,
        available_for_test_usd=available,
        fits_budget=estimated <= available,
        per_arm_affordable_usd=per_arm_affordable.quantize(Decimal("0.01")),
        shortfall_usd=max(ZERO, estimated - available),
        fits_deadline=fits_deadline,
        result_date=result_date,
    )


test_cost.__test__ = False  # type: ignore[attr-defined]  # not a pytest test
TestCost.__test__ = False  # type: ignore[attr-defined]
