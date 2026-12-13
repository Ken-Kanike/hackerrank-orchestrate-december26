"""Snapshot selection for outcome and secondary reports (plan.md Phase 2.4).

Rule: keep the rows for the exact event or metric, drop distractor notes,
apply the cutoff, and take the latest visible snapshot. A NULL count or
numerator means ``pending`` (value ``None``). A measured zero stays ``0``.
Every rejected row is returned with a reason code.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from fractions import Fraction

from app.data.models import OutcomeReport, SecondaryReport

from .money import pct
from .notes import AUTHORITY, DISTRACTOR_CLASSES, NoteClass, classify_measurement

CONFIRMED = "confirmed"
PENDING = "pending"
UNAVAILABLE = "unavailable"
PARTIAL_WINDOW = "partial_window"
PROJECTED = "projected"


@dataclass(frozen=True)
class Rejected:
    source_id: str
    reason: str  # post_cutoff | superseded | distractor:<class> | other_event


@dataclass(frozen=True)
class OutcomeSnapshot:
    delivery_id: str
    event: str
    status: str  # confirmed | pending | unavailable | partial_window
    count: int | None
    report: OutcomeReport | None
    note_class: NoteClass
    settles_on: date | None
    rejected: tuple[Rejected, ...] = field(default_factory=tuple)

    @property
    def report_id(self) -> str | None:
        return self.report.report_id if self.report else None


@dataclass(frozen=True)
class SecondarySnapshot:
    delivery_id: str
    metric: str
    status: str
    numerator: int | None
    denominator: int | None
    window_days: int | None
    report: SecondaryReport | None
    settles_on: date | None
    rejected: tuple[Rejected, ...] = field(default_factory=tuple)

    @property
    def report_id(self) -> str | None:
        return self.report.report_id if self.report else None

    @property
    def rate(self) -> Fraction | None:
        if self.status != CONFIRMED or self.numerator is None or self.denominator is None:
            return None
        return pct(self.numerator, self.denominator)


def select_outcome(rows: Iterable[OutcomeReport], delivery_id: str, event: str, as_of: date) -> OutcomeSnapshot:
    rejected: list[Rejected] = []
    candidates: list[tuple[OutcomeReport, NoteClass]] = []
    for r in rows:
        if r.delivery_id != delivery_id or r.event != event:
            continue
        cls = classify_measurement(r.measurement_definition)
        if cls in DISTRACTOR_CLASSES:
            rejected.append(Rejected(r.report_id, f"distractor:{cls.value}"))
            continue
        if r.reported_on > as_of:
            rejected.append(Rejected(r.report_id, "post_cutoff"))
            continue
        candidates.append((r, cls))
    if not candidates:
        return OutcomeSnapshot(delivery_id, event, UNAVAILABLE, None, None, NoteClass.NONE, None, tuple(rejected))
    candidates.sort(key=lambda rc: (rc[0].reported_on, AUTHORITY.get(rc[1], 0), rc[0].report_id))
    chosen, cls = candidates[-1]
    for r, _ in candidates[:-1]:
        rejected.append(Rejected(r.report_id, "superseded"))
    if chosen.count is None:
        status = PENDING
    elif cls == NoteClass.PARTIAL_WINDOW:
        status = PARTIAL_WINDOW
    else:
        status = CONFIRMED
    return OutcomeSnapshot(
        delivery_id=delivery_id,
        event=event,
        status=status,
        count=chosen.count,
        report=chosen,
        note_class=cls,
        settles_on=chosen.settles_on,
        rejected=tuple(rejected),
    )


def select_secondary(rows: Iterable[SecondaryReport], delivery_id: str, metric: str, as_of: date) -> SecondarySnapshot:
    rejected: list[Rejected] = []
    candidates: list[SecondaryReport] = []
    for r in rows:
        if r.delivery_id != delivery_id or r.metric != metric:
            continue
        if r.reported_on > as_of:
            rejected.append(Rejected(r.report_id, "post_cutoff"))
            continue
        candidates.append(r)
    if not candidates:
        return SecondarySnapshot(delivery_id, metric, UNAVAILABLE, None, None, None, None, None, tuple(rejected))
    candidates.sort(key=lambda r: (r.reported_on, r.report_id))
    chosen = candidates[-1]
    for r in candidates[:-1]:
        rejected.append(Rejected(r.report_id, "superseded"))
    if chosen.numerator is None:
        status = PENDING
    elif not chosen.denominator:
        status = UNAVAILABLE  # zero denominator: no usable rate
    else:
        status = CONFIRMED
    return SecondarySnapshot(
        delivery_id=delivery_id,
        metric=metric,
        status=status,
        numerator=chosen.numerator,
        denominator=chosen.denominator,
        window_days=chosen.window_days,
        report=chosen,
        settles_on=chosen.settles_on,
        rejected=tuple(rejected),
    )
