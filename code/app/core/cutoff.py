"""Evidence cutoff (plan.md Phase 2.2, analysis.md D1).

A record is visible when ``reported_on <= as_of`` (inclusive). Dropped rows
are returned too, so traces and the evaluator can show the trap was seen.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from typing import TypeVar

T = TypeVar("T")


def is_visible(reported_on: date, as_of: date) -> bool:
    return reported_on <= as_of


def visible(rows: Iterable[T], as_of: date, attr: str = "reported_on") -> tuple[list[T], list[T]]:  # noqa: UP047
    kept: list[T] = []
    dropped: list[T] = []
    for r in rows:
        (kept if getattr(r, attr) <= as_of else dropped).append(r)
    return kept, dropped
