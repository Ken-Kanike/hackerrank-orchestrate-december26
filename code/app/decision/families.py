"""Question family router (plan.md Phase 4.6 ``family_router``, analysis.md section 7).

Scored questions are templated. Specific rule signatures are tried first
(they can appear anywhere in the text), then opening phrases. A question
that matches nothing gets ``F_GENERIC``. Family names are for routing and
reporting only; the solver mode comes from the constraint sheet.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class FamilyMatch:
    family: str
    name: str
    matched: str  # the phrase that matched


# (family, name, pattern). Order = priority.
SIGNATURES: list[tuple[str, str, re.Pattern[str]]] = [
    ("F21", "worst-case rate", re.compile(r"worst-case rate", re.I)),
    ("F20", "fixed options and bundles", re.compile(r"fixed booking options", re.I)),
    ("F19", "net value with per-ad contribution", re.compile(r"signed contribution terms published and effective on", re.I)),
    ("F18", "net value reservations", re.compile(r"reservations are full-budget alternatives", re.I)),
    ("F17", "indivisible blocks", re.compile(r"Book at most one complete block", re.I)),
    ("F16", "audit floor", re.compile(r"The audited rate must be at least", re.I)),
    ("F12", "shared cap", re.compile(r"The shared cap covers", re.I)),
    ("F14", "test slot after rollout", re.compile(r"Assess a separate test slot|of media per arm", re.I)),
    ("F1", "core allocation (breakdown)", re.compile(r"^Where would the next spend be backed", re.I)),
    ("F2", "minimum sample", re.compile(r"^Can we commit the last \$", re.I)),
    ("F3", "past report benchmark", re.compile(r"^A past campaign report looks stronger", re.I)),
    ("F4", "core allocation (creative)", re.compile(r"^Which creative earns the next \$", re.I)),
    ("F5", "limit timing", re.compile(r"^Which additional spend can we actually use", re.I)),
    ("F6", "deck credit", re.compile(r"^The latest performance deck credits", re.I)),
    ("F7", "single-edit credit", re.compile(r"^The account team credits a single creative edit", re.I)),
    ("F8", "placement review", re.compile(r"^Which existing ad can we fund under the placement review", re.I)),
    ("F9", "disappointing launch", re.compile(r"^The client asks whether to revise the next creative", re.I)),
    ("F10", "peer target", re.compile(r"^Can we use .+? to set an engagement target", re.I)),
    ("F11", "A/B with pending arm", re.compile(r"^Review the A/B report for", re.I)),
    ("F13", "two-market split", re.compile(r"^How should we split \$", re.I)),
    ("F15", "funnel vs final", re.compile(r"^The client asks why .+ and the final result disagree", re.I)),
    ("F22", "language credit", re.compile(r"Telugu|Marathi|Spanish version|credit to the translation", re.I)),
    ("F23", "creative inspection", re.compile(
        r"cite the specific timestamp, image detail, or line of copy|actual (?:footage|clip|art|shoe still|product image|"
        r"delivered message|peer creative)|what is actually visible|playback window|the portion (?:that actually ran|"
        r"viewers saw)|served (?:cut|playback)|visual (?:cue|element)|delivered (?:safety artwork|opening)|"
        r"brief for one new|artwork|signed placement note|current placement note|signed production note|"
        r"production rule|address visible", re.I)),
]


def route_family(question: str) -> FamilyMatch:
    text = question.strip()
    for fam, name, pat in SIGNATURES:
        m = pat.search(text)
        if m:
            return FamilyMatch(fam, name, m.group(0))
    return FamilyMatch("F_GENERIC", "generic", "")
