"""Name the arms of a proposed A/B test from the request and the case records.

One element changes; everything else is listed as held fixed. No numbers are
invented: the current cost comes from the delivery and outcome reports.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.core.money import fmt_usd, render_number
from app.core.video import fmt_ts
from app.data.models import Ad
from app.data.normalize import id_sort_key
from app.decision.constraints import ConstraintSheet
from app.decision.facts import CaseFacts
from app.decision.policy import Decision

_DRAFT = re.compile(r"draft creative question is [“\"'](.+?)\??[”\"']", re.I)
# (request wording, element name, words that pick the caption sentence to change)
_ELEMENTS: list[tuple[str, str, str]] = [
    (r"verification (?:message|sentence|instruction|cue)", "verification instruction", r"verif|check|test"),
    (r"delivery[- ]message|delivery cue|delivery line", "delivery message", r"deliver"),
    (r"size cue", "size cue", r"size|fit"),
    (r"audience[- ]message", "audience message", r"team|business|you"),
    (r"workspace prompt|text[- ]only|copy (?:test|experiment)|caption", "caption sentence", r""),
    (r"first[- ]order cue", "first-order cue", r"first"),
    (r"opening|timestamp|playback|first second", "opening shot", r""),
    (r"SKU|product image|cover|still", "image", r""),
]


@dataclass(frozen=True)
class TestDesign:
    arms: list[str]
    varied: list[str]
    held_fixed: list[str]
    decision_rule: str


def _subject(facts: CaseFacts, sheet: ConstraintSheet, decision: Decision) -> Ad | None:
    named = [a for a in sheet.mentioned_ads if a in facts.ads]
    funded = [a.ad_id for a in sorted(decision.solve.allocations, key=lambda a: -a.amount_usd)]
    ran = sorted({r.ad_id for r in facts.eligible_rows}, key=id_sort_key)
    for ad_id in [*funded, *named, *ran, *sorted(facts.ads, key=id_sort_key)]:
        if ad_id in facts.ads and (not named or ad_id in named or ad_id in funded):
            return facts.ads[ad_id]
    return None


def _sentence(ad: Ad, words: str) -> str:
    parts = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", ad.ad_copy or "") if s.strip()]
    if not parts:
        return ""
    if words:
        for s in parts:
            if re.search(words, s, re.I):
                return s
    return parts[1] if len(parts) > 1 else parts[0]


def design_test(facts: CaseFacts, sheet: ConstraintSheet, decision: Decision) -> TestDesign:
    req = facts.request
    ad = _subject(facts, sheet, decision)
    name = ad.ad_id if ad else "the funded ad"
    video = bool(ad and any(p.lower().endswith(".mp4") for p in ad.media_paths))
    draft = _DRAFT.search(req.question)
    element, words = next(((e, w) for pat, e, w in _ELEMENTS if re.search(pat, req.question, re.I)), ("", ""))
    if element == "opening shot" and not video:
        element = ""
    if element == "image" and not (ad and ad.media_paths):
        element = ""
    element = element or ("opening shot" if video else "caption sentence")

    if draft:
        change = draft.group(1).strip().rstrip("?")
        change = re.sub(r"^(?:should|could|would|can|does) ", "", change, flags=re.I)
        varied, test_arm = change, f"{name} testing: {change}"
    elif element == "opening shot":
        later = [s for d in facts.deliveries if ad and d.ad_id == ad.ad_id for s in facts.video.get(d.delivery_id, [])
                 if s.cta_per_100 is not None and s.start_ms > 0]
        best = max(later, key=lambda s: s.cta_per_100, default=None)
        window = f"the {fmt_ts(best.start_ms)}–{fmt_ts(best.end_ms)} scene" if best else "the product demonstration"
        varied, test_arm = "opening shot", f"{name} opening on {window}"
    elif element == "image":
        varied, test_arm = "image", f"{name} with a new approved image"
    else:
        line = _sentence(ad, words) if ad else ""
        varied = element
        test_arm = f"{name} with a rewritten {element}" + (f' (replaces "{line[:90]}")' if line else "")

    visual = "video" if video else "image"
    held = [h for h in (visual, "caption", "call to action", "offer", "audience", "placement", "delivery dates", "spend per arm")
            if not (h == visual and element in ("opening shot", "image")) and not (h == "caption" and element not in
                    ("opening shot", "image"))]
    if element == "opening shot":
        held.insert(0, "rest of the video")
    if draft:
        held = ["offer", "audience", "placement", "delivery dates", "spend per arm", "every other creative element"]
    if sheet.test_prices and sheet.test_prices.test_market_hint:
        held = [f"{sheet.test_prices.test_market_hint} audience" if h == "audience" else h for h in held]

    costs = [r.spend_usd / r.outcomes for r in facts.rows if ad and r.ad_id == ad.ad_id and r.outcomes]
    baseline = f" (current best {fmt_usd(min(costs))})" if costs and req.objective == "cost_per_outcome" else ""
    goal = (f"lowers cost per {req.success_event.replace('_', ' ')}{baseline}" if req.objective == "cost_per_outcome"
            else f"improves {req.objective.replace('_', ' ')} for {req.success_event.replace('_', ' ')}")
    rule = (f"Switch to the test version if it {goal} and {req.secondary_metric.replace('_', ' ')} stays "
            f"{req.secondary_operator} {render_number(req.secondary_limit_pct)}% after both arms settle. Otherwise keep {name}.")
    return TestDesign([f"{name} as it runs now", test_arm], [varied], held, rule)
