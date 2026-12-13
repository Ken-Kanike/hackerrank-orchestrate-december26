"""Completed A/B comparisons (plan.md Phase 2.9, analysis.md section 5.10).

* Arm metrics: pool an arm's deliveries (same snapshot rules as the plan).
* Isolation: diff the two arms' catalog rows (copy, opening line, CTA,
  media, copy language) and their played video windows. A single element
  gets credit only when exactly one element differs.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from fractions import Fraction

from app.data.models import ABTestRow, Ad, Delivery, OutcomeReport, SecondaryReport, VideoSegment
from app.data.normalize import id_sort_key

from .metrics import pool_outcomes, pool_secondary
from .money import frac, meets_limit, pct
from .snapshots import CONFIRMED, select_outcome, select_secondary

_TELUGU = re.compile(r"[ఀ-౿]")
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_VIET = re.compile(r"[ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]", re.I)
_SPANISH_WORDS = re.compile(
    r"\b(?:el|la|los|las|tu|tus|con|para|por|una|un|del|que|en|y|es|ábrelo|comparte|enlace|primer|pedido|"
    r"compra|cliente|como|si)\b", re.I)
_ENGLISH_WORDS = re.compile(r"\b(?:the|and|your|with|for|to|of|in|on|at|a|an|is|you|our|now|get)\b", re.I)


def detect_copy_language(text: str | None) -> str | None:
    """Rough script and language detection for ad copy (no external model)."""
    if not text or not text.strip():
        return None
    if _TELUGU.search(text):
        return "te"
    if _DEVANAGARI.search(text):
        return "mr/hi"  # Devanagari script; Marathi and Hindi share it
    if _VIET.search(text):
        return "vi"
    es = len(_SPANISH_WORDS.findall(text)) + len(re.findall(r"[ñ¿¡]", text)) * 2
    en = len(_ENGLISH_WORDS.findall(text))
    if es > en:
        return "es"
    return "en"


@dataclass
class ArmResult:
    arm_id: str
    delivery_ids: list[str]
    ad_ids: list[str]
    scope_ids: list[str]
    spend_usd: Decimal
    outcomes: int | None
    outcome_status: str
    outcome_report_ids: list[str]
    sec_numerator: int | None
    sec_denominator: int | None
    sec_status: str
    sec_report_ids: list[str]
    rate: Fraction | None
    meets_limit: bool | None
    pooled: bool
    pooling_note: str | None
    assignment_method: str
    changed_element: str

    @property
    def cost_per_outcome(self) -> Fraction | None:
        if self.outcome_status != CONFIRMED or not self.outcomes:
            return None
        return frac(self.spend_usd) / self.outcomes


@dataclass
class IsolationResult:
    catalog_diffs: list[str]
    playback_diff: bool
    declared_change: str
    isolated: bool
    element: str | None
    notes: list[str] = field(default_factory=list)


@dataclass
class ComparisonResult:
    comparison_id: str
    reported_on: date
    arms: list[ArmResult]
    isolation: IsolationResult
    held_fixed_text: str
    visible: bool


_POOL_OK = re.compile(r"disjoint subjects|one eligible assignment per subject|multiple deliveries", re.I)
_POOL_BAD = re.compile(r"overlapping subjects|same subjects|duplicate assignment|cannot be pooled|do not pool", re.I)


def arm_results(
    rows: list[ABTestRow],
    deliveries: dict[str, Delivery],
    outcomes_for: Callable[[str], list[OutcomeReport]],
    secondaries_for: Callable[[str], list[SecondaryReport]],
    success_event: str,
    secondary_metric: str,
    operator: str,
    limit: Decimal,
    as_of: date,
) -> list[ArmResult]:
    by_arm: dict[str, list[ABTestRow]] = {}
    for r in rows:
        by_arm.setdefault(r.arm_id, []).append(r)
    out: list[ArmResult] = []
    for arm_id in sorted(by_arm, key=id_sort_key):
        arm_rows = sorted(by_arm[arm_id], key=lambda r: id_sort_key(r.delivery_id))
        ds = [deliveries[r.delivery_id] for r in arm_rows]
        notes = " ".join(r.assignment_method for r in arm_rows)
        pooled = len(ds) > 1
        pooling_note = None
        if pooled:
            if _POOL_BAD.search(notes):
                pooling_note = "assignment notes do not support pooling"
            elif _POOL_OK.search(notes):
                pooling_note = "pooled: roster notes confirm disjoint subjects across the arm's deliveries"
            else:
                pooling_note = "pooled: same ad and arm; no note forbids it"
        o_snaps = [select_outcome(outcomes_for(d.delivery_id), d.delivery_id, success_event, as_of) for d in ds]
        s_snaps = [select_secondary(secondaries_for(d.delivery_id), d.delivery_id, secondary_metric, as_of) for d in ds]
        if pooled and pooling_note and pooling_note.startswith("assignment notes do not"):
            o_snaps, s_snaps = o_snaps[:1], s_snaps[:1]
        outcomes, o_status = pool_outcomes(o_snaps)
        num, den, s_status = pool_secondary(s_snaps)
        rate = pct(num, den) if (s_status == CONFIRMED and num is not None and den) else None
        out.append(
            ArmResult(
                arm_id=arm_id,
                delivery_ids=[d.delivery_id for d in ds],
                ad_ids=sorted({d.ad_id for d in ds}, key=id_sort_key),
                scope_ids=sorted({d.scope_id for d in ds}, key=id_sort_key),
                spend_usd=sum((d.spend_usd for d in ds), Decimal(0)),
                outcomes=outcomes,
                outcome_status=o_status,
                outcome_report_ids=[s.report_id for s in o_snaps if s.report_id],
                sec_numerator=num,
                sec_denominator=den,
                sec_status=s_status,
                sec_report_ids=[s.report_id for s in s_snaps if s.report_id],
                rate=rate,
                meets_limit=meets_limit(rate, operator, limit) if rate is not None else None,
                pooled=pooled,
                pooling_note=pooling_note,
                assignment_method=arm_rows[0].assignment_method,
                changed_element=arm_rows[0].changed_element,
            )
        )
    return out


def _played_window(segments: list[VideoSegment]) -> tuple[int, int] | None:
    if not segments:
        return None
    return (min(s.segment_start_ms for s in segments), max(s.segment_end_ms for s in segments))


def isolation_check(
    ad_a: Ad,
    ad_b: Ad,
    segments_a: list[VideoSegment] | None = None,
    segments_b: list[VideoSegment] | None = None,
    declared_change: str = "",
) -> IsolationResult:
    diffs: list[str] = []
    notes: list[str] = []
    copy_a, copy_b = (ad_a.ad_copy or "").strip(), (ad_b.ad_copy or "").strip()
    if copy_a != copy_b:
        lang_a, lang_b = detect_copy_language(copy_a), detect_copy_language(copy_b)
        if lang_a != lang_b:
            diffs.append("copy language")
            notes.append(f"copy language {lang_a} -> {lang_b}")
        elif copy_b.endswith(copy_a) and copy_b != copy_a:
            diffs.append("opening line")
            notes.append(f"added opening line: {copy_b[: len(copy_b) - len(copy_a)].strip()!r}")
        elif copy_a.endswith(copy_b):
            diffs.append("opening line")
            notes.append(f"removed opening line: {copy_a[: len(copy_a) - len(copy_b)].strip()!r}")
        else:
            diffs.append("copy text")
    if ad_a.cta_norm != ad_b.cta_norm:
        diffs.append("CTA")
        notes.append(f"CTA {ad_a.cta!r} -> {ad_b.cta!r}")
    if ad_a.media_paths != ad_b.media_paths:
        if bool(ad_a.media_paths) != bool(ad_b.media_paths):
            diffs.append("attachment")
            notes.append("one arm has media, the other is text only")
        else:
            diffs.append("media asset")
    playback_diff = False
    wa, wb = _played_window(segments_a or []), _played_window(segments_b or [])
    if wa is not None and wb is not None and wa != wb:
        playback_diff = True
        notes.append(f"played windows differ: {wa[0]}-{wa[1]} ms vs {wb[0]}-{wb[1]} ms")
    if re.search(r"destination", declared_change, re.I) and re.search(r"different .*destination", declared_change, re.I):
        diffs.append("destination")
        notes.append("handoff reports a different destination (not visible in the catalog)")
    all_diffs = diffs + (["played portion"] if playback_diff else [])
    isolated = len(all_diffs) == 1
    return IsolationResult(
        catalog_diffs=diffs,
        playback_diff=playback_diff,
        declared_change=declared_change,
        isolated=isolated,
        element=all_diffs[0] if isolated else None,
        notes=notes,
    )
