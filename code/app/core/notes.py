"""Rule-based classifiers for free-text notes (plan.md Phase 2.3).

``classify_measurement`` reads ``outcome_reports.measurement_definition``.
``classify_limit_reason`` reads ``ad_limits.reason`` and parses the numbers
inside it (block price, contribution, test prices). The texts are templated,
so rules cover every note in the shipped dataset; ``UNKNOWN`` is reserved for
unseen text (Phase 6 sends it to the LLM note interpreter).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from pathlib import Path


class NoteClass(StrEnum):
    NONE = "none"  # no note at all
    PENDING_REVIEW = "pending_review"
    FINAL = "final"
    SIGNED_REPLACEMENT = "signed_replacement"
    PILOT_FINAL = "pilot_final"
    PROVISIONAL = "provisional"  # count present but reconciliation still pending
    DEFINITION = "definition"  # restates the qualifying rule; neutral
    DASHBOARD_PLACEHOLDER = "dashboard_placeholder"
    DASHBOARD_EXPORT = "dashboard_export"
    PARTIAL_WINDOW = "partial_window"
    PLANNING_DECK = "planning_deck"
    ENGAGEMENT_ONLY = "engagement_only"
    PEER_DEFINITION = "peer_definition"
    UNKNOWN = "unknown"


# Classes that may never support a decision about qualifying outcomes.
DISTRACTOR_CLASSES = frozenset({
    NoteClass.DASHBOARD_PLACEHOLDER,
    NoteClass.DASHBOARD_EXPORT,
    NoteClass.PLANNING_DECK,
    NoteClass.ENGAGEMENT_ONLY,
})

# Order matters: the first matching rule wins.
_MEASUREMENT_RULES: list[tuple[NoteClass, re.Pattern[str]]] = [
    (NoteClass.PLANNING_DECK, re.compile(r"planning deck", re.I)),
    (NoteClass.DASHBOARD_PLACEHOLDER, re.compile(r"dashboard placeholder", re.I)),
    (NoteClass.DASHBOARD_EXPORT, re.compile(r"operational dashboard export|old dashboard engagement rate", re.I)),
    (NoteClass.PARTIAL_WINDOW, re.compile(r"final day is (?:incomplete|a partial export)", re.I)),
    (NoteClass.ENGAGEMENT_ONLY, re.compile(
        r"paid outbound clicks|all counted interactions|tracked starts of the next step|"
        r"provisional browser-session completions", re.I)),
    (NoteClass.PEER_DEFINITION, re.compile(r"^[^.]{1,40}\bcampaign outcome\.", re.I)),
    (NoteClass.PENDING_REVIEW, re.compile(r"review still open", re.I)),
    (NoteClass.SIGNED_REPLACEMENT, re.compile(
        r"signed review replacing|signed seven-day reconciliation|signed return reconciliation", re.I)),
    (NoteClass.PILOT_FINAL, re.compile(r"final attributed outcome for the randomized placement pilot", re.I)),
    (NoteClass.FINAL, re.compile(r"final unique qualifying outcomes|reconciled unique qualifying", re.I)),
    (NoteClass.PROVISIONAL, re.compile(r"reconciliation pending", re.I)),
    (NoteClass.DEFINITION, re.compile(
        r"^(?:a|an|one|the|first|counts|attributed|eligible)\b[^.]*\.(?:\s|$)", re.I)),
]


# Classes chosen by a model for text no rule recognises (app/ai/note_interpreter.py).
STORE = Path(__file__).with_name("note_classes.json")


def interpreted(kind: str, text: str) -> str | None:
    if not STORE.is_file():
        return None
    return json.loads(STORE.read_text(encoding="utf-8")).get(kind, {}).get(text)


def remember(kind: str, text: str, cls: str) -> None:
    data = json.loads(STORE.read_text(encoding="utf-8")) if STORE.is_file() else {}
    data.setdefault(kind, {})[text] = cls
    STORE.write_text(json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def classify_measurement(text: str | None) -> NoteClass:
    if text is None or not text.strip():
        return NoteClass.NONE
    for cls, pat in _MEASUREMENT_RULES:
        if pat.search(text):
            return cls
    known = interpreted("measurement", text.strip())
    return NoteClass(known) if known else NoteClass.UNKNOWN


# Authority when two snapshots share a date (never happens in the shipped data
# because of the UNIQUE(delivery_id, event, reported_on) key, kept for safety).
AUTHORITY = {
    NoteClass.SIGNED_REPLACEMENT: 5,
    NoteClass.FINAL: 4,
    NoteClass.PILOT_FINAL: 4,
    NoteClass.NONE: 3,
    NoteClass.DEFINITION: 3,
    NoteClass.PROVISIONAL: 2,
    NoteClass.PARTIAL_WINDOW: 1,
    NoteClass.PENDING_REVIEW: 1,
    NoteClass.UNKNOWN: 0,
}


class LimitClass(StrEnum):
    PROVISIONAL = "provisional"  # earlier, preliminary or unsigned; superseded by a later row
    SIGNED_CURRENT = "signed_current"
    NEXT_WINDOW = "next_window"
    NOT_APPROVED = "not_approved"
    HARD_STOP = "hard_stop"
    INDIVISIBLE_BLOCK = "indivisible_block"
    FINANCE_TERMS = "finance_terms"
    CREATIVE_RULE = "creative_rule"
    TEST_TERMS = "test_terms"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class LimitNote:
    cls: LimitClass
    block_price_usd: Decimal | None = None
    contribution_usd: Decimal | None = None
    creative_rule: str | None = None
    cross_check: bool = False  # "Cross-check this unit against the same placement sign-off."
    supersedes_earlier: bool = False
    is_superseded: bool = False
    test_terms: dict[str, object] = field(default_factory=dict)


_MONEY = r"\$(\d+(?:,\d{3})*(?:\.\d+)?)"


def _money(m: re.Match[str] | None, group: int = 1) -> Decimal | None:
    return Decimal(m.group(group).replace(",", "")) if m else None


_LIMIT_RULES: list[tuple[LimitClass, re.Pattern[str]]] = [
    # A signed handoff may say a different render "is not approved"; the handoff itself stands.
    (LimitClass.NOT_APPROVED, re.compile(r"^(?!signed trafficking handoff).*not approved", re.I | re.S)),
    (LimitClass.INDIVISIBLE_BLOCK, re.compile(r"indivisible booking|no partial placement", re.I)),
    (LimitClass.FINANCE_TERMS, re.compile(r"finance terms|contribution is \$", re.I)),
    (LimitClass.NEXT_WINDOW, re.compile(
        r"^(?:next\b|the next\b|motion inventory resumes|both styles are expected after|"
        r"talent clearance for the live booth returns|the live talent placement switches|"
        r"the dealer calendar replaces|the cover slot is withdrawn|next-cycle|next roster refresh)", re.I)),
    (LimitClass.PROVISIONAL, re.compile(
        r"^(?:earlier provisional|provisional|the provisional|preliminary|the preliminary|the first quote|the working draft|"
        r"the unsigned version|the mock-up initially|the earlier pickup brief|the initial|"
        r"the shared caption is enough during temporary)", re.I)),
    (LimitClass.HARD_STOP, re.compile(
        r"creative names the other market|no remaining eligible appointments", re.I)),
    (LimitClass.SIGNED_CURRENT, re.compile(
        r"current signed|signed placement clearance|revised placement clearance|current approved ceiling|placement approval for this|"
        r"approved local backup|updated operations approval|signed northeast rollout|cleared up to|"
        r"available stock supports|dealer can support|signed trafficking handoff|for the next nashik placement",
        re.I)),
    (LimitClass.TEST_TERMS, re.compile(r"both slots attach|standard costs \$", re.I)),
    (LimitClass.CREATIVE_RULE, re.compile(
        r"cross-check this unit|clearance|inventory confirmed|this awareness placement|follow-up only|"
        r"can safely show|must show|accepts exactly one image|swipe inventory is signed|use the silent graphic|"
        r"talent window|consideration page uses|direct-booking flight", re.I)),
]

_CREATIVE_HINT = re.compile(
    r"must|require|requires|only|keep|show|excluded|outside (?:this|the) (?:booking|placement)|cannot use|"
    r"is not the accepted|is not in this booking|send no attached", re.I)


def classify_limit_reason(text: str) -> LimitNote:
    t = text.strip()
    cls = LimitClass.UNKNOWN
    for c, pat in _LIMIT_RULES:
        if pat.search(t):
            cls = c
            break
    if cls == LimitClass.UNKNOWN and (known := interpreted("limit", t)):
        cls = LimitClass(known)
    cross = bool(re.search(r"cross-check this unit against the same placement sign-off", t, re.I))
    supersedes = bool(re.search(r"supersedes it|superseded by|replaces the", t, re.I))
    is_superseded = bool(re.search(r"supersedes it\.?$|superseded by the signed", t, re.I))
    block = None
    contribution = None
    creative = None
    terms: dict[str, object] = {}
    if cls == LimitClass.INDIVISIBLE_BLOCK:
        block = _money(re.search(r"booking for the next flight:\s*" + _MONEY, t, re.I)) or _money(re.search(_MONEY, t))
    if cls == LimitClass.FINANCE_TERMS:
        contribution = _money(re.search(r"contribution(?: is)? " + _MONEY, t, re.I))
        block = _money(re.search(r"full " + _MONEY + r" booking", t, re.I))
    # creative requirements can appear in signed or rule rows
    if cls in (LimitClass.CREATIVE_RULE, LimitClass.SIGNED_CURRENT, LimitClass.HARD_STOP) and _CREATIVE_HINT.search(t):
        creative = t
    arm = re.search(r"media floor is " + _MONEY + r" for each arm", t, re.I)
    if arm:
        terms["per_arm_usd"] = _money(arm)
        fee = re.search(r"setup is " + _MONEY + r" once", t, re.I)
        if fee:
            terms["setup_fee_usd"] = _money(fee)
        if cls == LimitClass.UNKNOWN:
            cls = LimitClass.SIGNED_CURRENT
    if re.search(r"standard costs " + _MONEY + r" total", t, re.I):
        terms["slots_text"] = t
        if cls == LimitClass.UNKNOWN:
            cls = LimitClass.TEST_TERMS
    return LimitNote(
        cls=cls,
        block_price_usd=block,
        contribution_usd=contribution,
        creative_rule=creative,
        cross_check=cross,
        supersedes_earlier=supersedes,
        is_superseded=is_superseded,
        test_terms=terms,
    )
