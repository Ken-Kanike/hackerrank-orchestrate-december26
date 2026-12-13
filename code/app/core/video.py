"""Video segment metrics (plan.md Phase 2.9, analysis.md section 5.11).

Drop-off = playbacks at start - playbacks at end. CTA clicks per 100 starts
= 100 x cta_clicks / playbacks_at_start. Timestamps are measured from the
start of the linked original video.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from app.data.models import VideoSegment


def fmt_ts(ms: int) -> str:
    """``mm:ss`` or ``mm:ss.s`` (sample case_34 uses ``00:07.8``)."""
    total_tenths = round(ms / 100)
    minutes, rem = divmod(total_tenths, 600)
    seconds, tenths = divmod(rem, 10)
    return f"{minutes:02d}:{seconds:02d}" + (f".{tenths}" if tenths else "")


@dataclass(frozen=True)
class SegmentStat:
    segment_report_id: str
    delivery_id: str
    start_ms: int
    end_ms: int
    playbacks_at_start: int
    playbacks_at_end: int
    drop_off: int
    cta_clicks: int | None
    cta_per_100: Fraction | None

    @property
    def window(self) -> str:
        return f"{fmt_ts(self.start_ms)}–{fmt_ts(self.end_ms)}"


def segment_stats(segments: list[VideoSegment], as_of: date) -> list[SegmentStat]:
    out = []
    for s in sorted(segments, key=lambda x: (x.segment_start_ms, x.segment_report_id)):
        if s.reported_on > as_of:
            continue
        per100 = (
            Fraction(100 * s.cta_clicks, s.playbacks_at_start)
            if s.cta_clicks is not None and s.playbacks_at_start
            else None
        )
        out.append(
            SegmentStat(
                segment_report_id=s.segment_report_id,
                delivery_id=s.delivery_id,
                start_ms=s.segment_start_ms,
                end_ms=s.segment_end_ms,
                playbacks_at_start=s.playbacks_at_start,
                playbacks_at_end=s.playbacks_at_end,
                drop_off=s.playbacks_at_start - s.playbacks_at_end,
                cta_clicks=s.cta_clicks,
                cta_per_100=per100,
            )
        )
    return out


def best_cta_window(stats: list[SegmentStat]) -> SegmentStat | None:
    scored = [s for s in stats if s.cta_per_100 is not None]
    if not scored:
        return None
    return max(scored, key=lambda s: (s.cta_per_100, -s.start_ms))


def contiguous(stats: list[SegmentStat]) -> bool:
    return all(a.end_ms == b.start_ms for a, b in zip(stats, stats[1:], strict=False))
