"""Checks named in plan.md that had no test of their own: P0.6, P1.7, P2.4, P2.13, P7.1."""

from __future__ import annotations

import subprocess
import sys
from datetime import date
from fractions import Fraction
from pathlib import Path

from app.core.snapshots import select_outcome
from app.core.video import best_cta_window, segment_stats
from app.data.models import OutcomeReport
from app.data.repository import Repository
from app.decision.families import route_family

CODE = Path(__file__).resolve().parents[2]


def test_utf8_output_prints_telugu() -> None:
    script = "from app.logging_setup import force_utf8_stdio; force_utf8_stdio(); print('తెలుగు')"
    done = subprocess.run([sys.executable, "-c", script], cwd=CODE, capture_output=True, check=True)
    assert done.stdout.decode("utf-8").strip() == "తెలుగు"


def test_peer_delivery_is_reachable_by_id(repo: Repository) -> None:
    deliveries = [d for s in repo.peer_scopes() for d in repo.deliveries_for_scope(s.scope_id)]
    assert deliveries and all(d.delivery_id in repo.all_ids for d in deliveries)


def test_same_day_outcome_tie_is_deterministic() -> None:
    day = date(2026, 1, 5)
    rows = [OutcomeReport(f"outcome-report_{n}", "d1", "order", "final", n, day, None, None) for n in (2, 1)]
    for order in (rows, rows[::-1]):
        chosen = select_outcome(order, "d1", "order", day)
        assert chosen.count == 2 and [r.reason for r in chosen.rejected] == ["superseded"]


def test_best_video_window_of_sample_case_34(repo: Repository) -> None:
    case = repo.requests["case_34"]
    wanted = repo.segments["video-segment_473"]
    best = best_cta_window(segment_stats(repo.segments_for(wanted.delivery_id), case.as_of))
    assert best and best.segment_report_id == "video-segment_473" and best.cta_per_100 == Fraction(2900, 549)


def test_family_router() -> None:
    assert route_family("Where would the next spend be backed by results?").family == "F1"
    assert route_family("How should we split $50 between two markets?").family == "F13"
    assert route_family("Hello").family == "F_GENERIC"
