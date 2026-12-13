"""Artwork rule checks and the logic added around them."""

from __future__ import annotations

from app.creative.library import Check, Requirement, consensus, judge, rule_text
from app.decision.creative import static_verdict
from app.decision.facts import gather
from app.decision.regex_reader import read_question
from app.nodes.ai import unexplained_numbers


def _check(*answers: tuple[str, str]) -> Check:
    return Check(requirements=[Requirement(text="r", surface=s, met=m) for s, m in answers])


def test_judge_fails_on_any_missed_requirement_and_ignores_other_surfaces():
    assert judge(_check(("artwork", "yes"), ("button", "no")))[0] == "no"
    assert judge(_check(("artwork", "yes"), ("other", "no")))[0] == "yes"
    assert judge(_check(("artwork", "unclear")))[0] == "unclear"
    assert judge(_check())[0] == "unclear"


def test_consensus_needs_every_checker_for_yes_but_one_uncontested_no_blocks():
    def said(*values: str) -> str:
        return consensus([{"complies": v, "evidence": v} for v in values])[0]

    assert said("yes", "yes") == "yes"
    assert said("no", "unclear") == "no"
    assert said("no", "yes") == "unclear"
    assert said("yes", "unclear") == "unclear"


def test_rule_text_drops_boilerplate():
    note = ("Signed trafficking handoff for both trial variants in this placement. Show the setup dialog. "
            "Check the media as served.")
    assert rule_text(note) == "Show the setup dialog."


def test_slot_length_is_decided_from_the_played_window(repo):
    ad = repo.ads["ad_193"]
    rule = "The publisher has sold a maximum 4-second video slot."
    assert static_verdict(rule, ad, (0, 10005)) is False
    assert static_verdict(rule, ad, (0, 3900)) is None


def test_signed_handoff_notes_are_treated_as_artwork_rules(repo):
    from app.decision.creative import placement_rules

    assert placement_rules(gather(repo, "case_268")).keys() >= {"ad_202", "ad_203"}


def test_reader_is_only_needed_for_unexplained_numbers(repo):
    need = [c for c, r in repo.requests.items() if unexplained_numbers(r, read_question(r))]
    assert len(need) < 20
