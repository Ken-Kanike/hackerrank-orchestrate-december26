"""Regression snapshot of all 500 scored allocations (not an answer key: it flags any change)."""

from __future__ import annotations

import json
from pathlib import Path

from app.creative.library import stored_verdict
from app.decision.creative import placement_rules, played_window
from app.decision.facts import gather
from app.decision.policy import decide
from app.decision.regex_reader import read_question
from app.output.builders import build_allocations

GOLDEN = json.loads((Path(__file__).parent / "golden_allocations.json").read_text(encoding="utf-8"))
REAL_STORE = Path(__file__).resolve().parents[2] / "app" / "creative" / "verdicts.json"


def test_allocations_match_snapshot(repo, monkeypatch):
    from app.creative import library

    monkeypatch.setattr(library, "STORE", REAL_STORE)  # read only
    monkeypatch.setattr(library, "_store", None)
    changed = []
    for case_id, expected in GOLDEN.items():
        request = repo.requests[case_id]
        sheet = read_question(request)
        facts = gather(repo, case_id, sheet)
        verdicts = {}
        for ad_id, rule in placement_rules(facts).items():
            found = stored_verdict(repo.dataset_dir, facts.ads[ad_id], rule, played_window(facts, ad_id))
            if found:
                verdicts[ad_id] = found
        decision = decide(facts, sheet, "uncapped", verdicts)
        if build_allocations(decision) != expected["allocations"]:
            changed.append(case_id)
    assert not changed, f"{len(changed)} allocations changed: {changed[:10]}"
