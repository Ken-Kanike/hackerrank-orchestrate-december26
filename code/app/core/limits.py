"""Ad-level limit selection (plan.md Phase 2.5, analysis.md D6-D10).

For one (scope, ad): drop rows not yet reported or not yet effective at
``as_of`` (kept as ``future``), drop rows marked "not approved" and rows a
visible later row explicitly supersedes, then take the latest remaining row
by ``effective_on`` and ``reported_on``. ``max_spend_usd == 0`` is a hard
stop. No row means no ad-level limit (scope cap and budget still bind).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.data.models import AdLimit

from .notes import LimitClass, LimitNote, classify_limit_reason


@dataclass(frozen=True)
class LimitView:
    scope_id: str
    ad_id: str
    current: AdLimit | None
    note: LimitNote | None
    rejected: tuple[tuple[str, str], ...] = field(default_factory=tuple)  # (limit_id, reason)
    future: tuple[AdLimit, ...] = field(default_factory=tuple)

    @property
    def cap_usd(self) -> Decimal | None:
        return self.current.max_spend_usd if self.current else None

    @property
    def capacity_units(self) -> int | None:
        return self.current.remaining_capacity if self.current else None

    @property
    def hard_stop(self) -> bool:
        if not self.current:
            return False
        if self.current.max_spend_usd is not None and self.current.max_spend_usd == 0:
            return True
        return self.current.remaining_capacity == 0 and self.current.max_spend_usd is None

    @property
    def limit_id(self) -> str | None:
        return self.current.limit_id if self.current else None


def current_limit(rows: Iterable[AdLimit], scope_id: str, ad_id: str, as_of: date) -> LimitView:
    rejected: list[tuple[str, str]] = []
    future: list[AdLimit] = []
    visible: list[tuple[AdLimit, LimitNote]] = []
    for row in rows:
        if row.scope_id != scope_id or row.ad_id != ad_id:
            continue
        if row.reported_on > as_of:
            future.append(row)
            rejected.append((row.limit_id, "not_reported_by_cutoff"))
            continue
        if row.effective_on > as_of:
            future.append(row)
            rejected.append((row.limit_id, "not_effective_by_cutoff"))
            continue
        note = classify_limit_reason(row.reason)
        if note.cls == LimitClass.NOT_APPROVED:
            rejected.append((row.limit_id, "not_approved"))
            continue
        visible.append((row, note))
    visible.sort(key=lambda rn: (rn[0].effective_on, rn[0].reported_on, rn[0].limit_id))
    # A row that says it is superseded loses to any later visible row.
    if len(visible) > 1:
        keep = []
        for i, (row, note) in enumerate(visible):
            if note.is_superseded and i < len(visible) - 1:
                rejected.append((row.limit_id, "superseded"))
            else:
                keep.append((row, note))
        visible = keep
    if not visible:
        return LimitView(scope_id, ad_id, None, None, tuple(rejected), tuple(future))
    for row, _ in visible[:-1]:
        rejected.append((row.limit_id, "replaced_by_later_limit"))
    current, note = visible[-1]
    return LimitView(scope_id, ad_id, current, note, tuple(rejected), tuple(future))
