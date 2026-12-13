"""Exact arithmetic helpers (plan.md Phase 2.1, analysis.md D20/D21).

Money is ``Decimal``. Rates and limit checks use ``fractions.Fraction`` so a
boundary such as 82/1025 = 8% compares exactly. Floors happen after the
multiplication (135 x 220 / 1024.2 = 28.998 floors to 28).
"""

from __future__ import annotations

import math
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from fractions import Fraction

CENT = Decimal("0.01")
ZERO = Decimal("0")


def frac(x: Decimal | int | Fraction | str) -> Fraction:
    if isinstance(x, Fraction):
        return x
    if isinstance(x, Decimal):
        return Fraction(x)
    if isinstance(x, int):
        return Fraction(x)
    return Fraction(Decimal(x))


def round_money(x: Decimal | Fraction | int) -> Decimal:
    """Round half up to cents."""
    if isinstance(x, Fraction):
        x = Decimal(x.numerator) / Decimal(x.denominator)
    return Decimal(x).quantize(CENT, rounding=ROUND_HALF_UP)


def floor_money(x: Decimal | Fraction | int) -> Decimal:
    """Round down to cents (an allocation never exceeds its cap by rounding)."""
    if isinstance(x, Fraction):
        x = Decimal(x.numerator) / Decimal(x.denominator)
    return Decimal(x).quantize(CENT, rounding=ROUND_DOWN)


def round2(x: Fraction | Decimal | int) -> Decimal:
    """Round a displayed value to 2 decimals, half to even.

    The worked samples render exact x.xx5 values this way (5.125 -> 5.12,
    3.125 -> 3.12 in sample_output.csv), so every rendered number uses it.
    """
    if isinstance(x, Fraction):
        x = Decimal(x.numerator) / Decimal(x.denominator)
    return Decimal(x).quantize(CENT, rounding=ROUND_HALF_EVEN)


def render_number(x: Decimal | Fraction | int | float | None) -> int | float | None:
    """JSON-ready number: ``55`` when whole, else a float with at most 2 decimals.

    Never returns ``-0``, ``NaN`` or ``Infinity``.
    """
    if x is None:
        return None
    if isinstance(x, float):
        if math.isnan(x) or math.isinf(x):
            raise ValueError("non-finite number in output")
        x = Decimal(str(x))
    d = round2(x) if not isinstance(x, int) else Decimal(x)
    if d == d.to_integral_value():
        v = int(d)
        return 0 if v == 0 else v
    f = float(d)
    return 0.0 if f == 0 else f


def render_metric(x: Decimal | Fraction | int | None) -> float | int | None:
    """Metric values keep a float form (``6.0``), as in the worked samples."""
    if x is None:
        return None
    if isinstance(x, int):
        return x
    f = float(round2(x))
    return 0.0 if f == 0 else f


def pct(numerator: int, denominator: int) -> Fraction | None:
    """100 x num / den as an exact fraction. ``None`` when the denominator is 0."""
    if denominator == 0:
        return None
    return Fraction(100 * numerator, denominator)


def meets_limit(rate: Fraction, operator: str, limit: Decimal | int | Fraction) -> bool:
    """Inclusive comparison in exact arithmetic."""
    lim = frac(limit)
    if operator == "<=":
        return rate <= lim
    if operator == ">=":
        return rate >= lim
    raise ValueError(f"unknown operator {operator!r}")


def floor_units(numerator: Decimal | int, denominator: Decimal | int, multiplier: Decimal | int) -> int:
    """floor(multiplier x numerator / denominator), multiplying before dividing."""
    den = frac(denominator)
    if den == 0:
        raise ZeroDivisionError("floor_units with zero denominator")
    return math.floor(frac(multiplier) * frac(numerator) / den)


def fmt_usd(x: Decimal | Fraction | int | None) -> str:
    """Human text for prose: ``$55``, ``$4.15``."""
    if x is None:
        return "n/a"
    n = render_number(x)
    if isinstance(n, int):
        return f"${n:,}"
    return f"${n:,.2f}"


def fmt_pct(x: Fraction | Decimal | None) -> str:
    if x is None:
        return "n/a"
    n = render_number(x)
    return f"{n}%" if isinstance(n, int) else f"{n:.2f}%"
