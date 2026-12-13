"""Creative placement rules and creative recommendations (plan.md Phase 7.2, 7.4).

Rules checkable from the catalog (media count and type) are decided here.
Content rules use a vision verdict when one exists; without it the rule is
reported as unverified and does not block funding.
"""

from __future__ import annotations

import re

from app.core.gates import GateResult
from app.core.money import fmt_pct, fmt_usd
from app.core.notes import LimitClass
from app.core.video import SegmentStat, fmt_ts
from app.data.models import Ad
from app.data.normalize import id_sort_key

from .constraints import ConstraintSheet
from .facts import CaseFacts

_STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "with", "use", "creative", "shipped"}


def _tokens(text: str) -> set[str]:
    return {t.rstrip("s") for t in re.findall(r"[a-z]+", text.lower()) if t not in _STOP and len(t) > 2}


def ad_text(ad: Ad) -> str:
    return " ".join([ad.ad_copy or "", ad.cta or "", *[p.rsplit("/", 1)[-1] for p in ad.media_paths]])


def cue_scores(cue: str, ads: dict[str, Ad], extra_text: dict[str, str]) -> dict[str, float]:
    want = _tokens(cue)
    if not want:
        return {}
    return {a: len(want & _tokens(ad_text(ad) + " " + extra_text.get(a, ""))) / len(want) for a, ad in ads.items()}


# Signed handoffs and cleared renders are creative rules too, although their row also sets a ceiling.
_HANDOFF = re.compile(r"approved package uses the delivered ad|only cleared render", re.I)
_MAX_SECONDS = re.compile(r"maximum (\d+)-second", re.I)


def played_window(facts: CaseFacts, ad_id: str) -> tuple[int, int] | None:
    """(start_ms, end_ms) of the video that actually played for this ad, from the segment reports."""
    stats = [s for d in facts.deliveries if d.ad_id == ad_id for s in facts.video.get(d.delivery_id, [])]
    return (min(s.start_ms for s in stats), max(s.end_ms for s in stats)) if stats else None


def placement_rules(facts: CaseFacts) -> dict[str, str]:
    """ad_id -> signed creative rule text from its current limit."""
    out: dict[str, str] = {}
    for (_sid, ad_id), lim in facts.limits.items():
        if lim.current and lim.note and (lim.note.cls == LimitClass.CREATIVE_RULE or _HANDOFF.search(lim.current.reason)):
            out[ad_id] = lim.current.reason
    return out


def static_verdict(rule: str, ad: Ad, window: tuple[int, int] | None = None) -> bool | None:
    """True/False when the catalog alone decides the rule, else None (needs inspection)."""
    low = rule.lower()
    longest = _MAX_SECONDS.search(rule)
    if longest and window and window[1] - window[0] > 1000 * int(longest.group(1)):
        return False
    if "caption-only" in low or "no attached image or video" in low:
        return not ad.media_paths
    if not ad.media_paths and re.search(r"video|artwork|picture|card must|in the cut", low):
        return False
    if "exactly one image" in low and (len(ad.media_paths) != 1 or ad.media_paths[0].lower().endswith(".mp4")):
        return False
    if "stand-alone tile cannot" in low and len(ad.media_paths) < 2:
        return False
    return None


def creative_gates(facts: CaseFacts, sheet: ConstraintSheet, verdicts: dict[str, dict] | None = None) -> tuple[dict[str, GateResult], list[str]]:
    """Per-ad gate results and notes. ``verdicts``: ad_id -> {"complies", "evidence"} from the vision check."""
    verdicts = verdicts or {}
    gates: dict[str, GateResult] = {}
    notes: list[str] = []
    for ad_id, rule in placement_rules(facts).items():
        ad = facts.ads.get(ad_id)
        if ad is None:
            continue
        ok = static_verdict(rule, ad, played_window(facts, ad_id))
        why = "catalog"
        said = verdicts.get(ad_id, {}).get("complies")
        if ok is None and said:
            # a check that ran but could not confirm the rule does not clear a signed placement
            ok, why = said == "yes", ("visual check: " + verdicts[ad_id].get("evidence", "")[:120]).rstrip(": ")
            if said == "unclear":
                why = "visual check could not confirm it"
        if ok is None:
            notes.append(f"{ad_id}: the signed placement rule needs a visual check that was not run")
        else:
            gates[ad_id] = GateResult(ok, "creative_rule_pass" if ok else "creative_rule_fail",
                                      f"signed placement rule {'met' if ok else 'not met'} ({why})")
    extra = {a: " ".join(v.get("visible_text", [])) for a, v in verdicts.items()}
    for cue in sheet.required_creative_cues:
        scores = cue_scores(cue.cue, facts.ads, extra)
        best = max(scores.values(), default=0.0)
        if best < 0.5:
            notes.append(f"required creative '{cue.cue}' could not be matched to a catalog ad; needs visual review")
            continue
        for ad_id, score in scores.items():
            ok = score == best
            gates[ad_id] = GateResult(ok, "required_creative_pass" if ok else "required_creative_fail",
                                      f"{'matches' if ok else 'does not match'} the required creative '{cue.cue}'")
    return gates, notes


def _later_window(stats: list[SegmentStat]) -> tuple[SegmentStat, SegmentStat] | None:
    """(best later window, opening) when a later window draws more CTA clicks per 100 than the opening."""
    with_cta = [s for s in stats if s.cta_per_100 is not None]
    if len(with_cta) < 2:
        return None
    opening = min(with_cta, key=lambda s: s.start_ms)
    best = max(with_cta, key=lambda s: s.cta_per_100)  # type: ignore[arg-type,return-value]
    return (best, opening) if best is not opening and best.cta_per_100 > opening.cta_per_100 else None  # type: ignore[operator]


def recommendations(facts: CaseFacts, sheet: ConstraintSheet, funded: list[str],
                    descriptions: dict[str, dict] | None = None) -> list[dict]:
    """Recommendations backed by a segment report, a signed rule or a completed A/B test."""
    if not (sheet.asks.creative_recommendation or sheet.asks.new_creative_brief or sheet.required_creative_cues
            or facts.request.budget_usd == 0):
        return []
    descriptions = descriptions or {}
    out: list[dict] = []
    order = funded + sorted((a for a in facts.ads if a not in funded), key=id_sort_key)

    for ad_id in order:  # video: move the strongest later window to the opening
        dids = [d.delivery_id for d in facts.deliveries if d.ad_id == ad_id and d.delivery_id in facts.video]
        hits = [(w, did) for did in dids if (w := _later_window(facts.video[did]))]
        if not hits:
            continue
        (best, opening), _ = max(hits, key=lambda h: h[0][0].cta_per_100)
        scene = descriptions.get(ad_id, {}).get("scene", "")
        ref = f"{fmt_ts(best.start_ms)}–{fmt_ts(best.end_ms)}"
        out.append({
            "ad_variant_id": ad_id, "element": "video opening", "reference": ref,
            "proposed_change": f"Open with the scene shown at {ref}" + (f" ({scene[:100]})" if scene else "") + ".",
            "reason": f"That window drew {float(best.cta_per_100):.2f} CTA clicks per 100 playbacks against "
                      f"{float(opening.cta_per_100):.2f} in the opening. Test it and measure the qualifying outcome.",
            "source_id": best.segment_report_id,
        })
        break

    for cue in sheet.required_creative_cues:
        match = next((a for a, s in cue_scores(cue.cue, facts.ads, {}).items() if a in funded and s >= 0.5), None)
        if match:
            media = facts.ads[match].media_paths
            out.append({
                "ad_variant_id": match, "element": "required creative",
                "proposed_change": f"Keep the {cue.cue} visible.",
                "reference": media[0].rsplit("/", 1)[-1] if media else facts.ads[match].first_line or "",
                "reason": "Placement approval requires it.", "source_id": match,
            })
    for ad_id, rule in placement_rules(facts).items():
        if ad_id in funded:
            sentences = [s for s in re.split(r"(?<=\.)\s+", rule) if re.search(r"\b(keep|show|must|use|start)\b", s, re.I)]
            if sentences:
                limit_id = next(lim.limit_id for (_s, a), lim in facts.limits.items() if a == ad_id and lim.current)
                out.append({"ad_variant_id": ad_id, "element": "placement sign-off", "proposed_change": sentences[-1],
                            "reference": facts.ads[ad_id].first_line or "", "reason": "The signed placement rule requires it.",
                            "source_id": limit_id})

    for c in facts.comparisons:  # a completed test that isolates one change and helped
        if not (c.visible and c.isolation.isolated and len(c.arms) == 2):
            continue
        a, b = c.arms
        if not (a.outcomes and b.outcomes and a.spend_usd and b.spend_usd):
            continue
        win, lose = (a, b) if a.outcomes / a.spend_usd > b.outcomes / b.spend_usd else (b, a)
        ad = facts.ads.get(win.ad_ids[0])
        if ad is None or win.meets_limit is not True:
            continue
        out.append({
            "ad_variant_id": ad.ad_id, "element": c.isolation.element, "proposed_change": f"Keep this {c.isolation.element}.",
            "reference": ad.first_line or ad.cta or "",
            "reason": f"In the completed test it gave {win.outcomes} qualifying outcomes for {fmt_usd(win.spend_usd)} against "
                      f"{lose.outcomes} for {fmt_usd(lose.spend_usd)}, at {fmt_pct(win.rate)} on the limit metric.",
            "source_id": c.comparison_id,
        })
    if sheet.asks.new_creative_brief and (brief := _new_brief(facts, order, descriptions)):
        out.insert(0, brief)
    if not out:
        out = _fallback_advice(facts, order, funded, sheet.asks.proposed_test)
    return out[:4]


def _new_brief(facts: CaseFacts, order: list[str], descriptions: dict[str, dict]) -> dict | None:
    """Brief for a new creative: scene, headline and button taken from the strongest ad (funded first)."""
    for ad_id in order:
        ad = facts.ads.get(ad_id)
        if ad is None or not ad.first_line:
            continue
        rows = [r for r in facts.rows if r.ad_id == ad_id and r.outcomes and r.spend_usd]
        if not rows:
            continue
        best = max(rows, key=lambda r: r.outcomes / r.spend_usd)  # type: ignore[operator]
        seen = descriptions.get(ad_id, {})
        scene = (seen.get("scene") or "").strip().rstrip(".")
        picture = f"Scene: {scene}." if scene else (
            f"Scene: reuse the product view of {ad.media_paths[0].rsplit('/', 1)[-1]}." if ad.media_paths
            else "Scene: show the product named in the headline.")
        button = f' Call to action: "{ad.cta}".' if ad.cta else ""
        return {
            "ad_variant_id": ad_id, "element": "new creative brief", "reference": ad.first_line,
            "proposed_change": f'{picture} Headline: "{ad.first_line}".{button} Test it against {ad_id} before funding it.',
            "reason": f"Built on {ad_id}, which recorded {best.outcomes} qualifying outcomes for {fmt_usd(best.spend_usd)}. "
                      "This is recorded performance, not proof that one element caused it.",
            "source_id": ad_id,
        }
    return None


def _fallback_advice(facts: CaseFacts, order: list[str], funded: list[str], wants_test: bool) -> list[dict]:
    """No proven creative change: say so, and name exactly what to keep, from the test record or the ad copy."""
    for c in facts.comparisons:
        if not (c.visible and len(c.arms) == 2):
            continue
        control, treat = c.arms
        ad = facts.ads.get(control.ad_ids[0])
        if ad is None:
            continue
        if not c.isolation.isolated:
            changed = ", ".join(c.isolation.catalog_diffs + (["played portion"] if c.isolation.playback_diff else []))
            why = f"The completed test changed more than one thing ({changed}), so no single edit can be credited."
            change = "Keep the current version and test one of those changes on its own."
        elif treat.meets_limit is None or treat.outcomes is None:
            why = "The edited version is still unsettled at the cutoff."
            change = "Keep the current version until the edited version settles."
        elif treat.meets_limit is False:
            why = f"The edited version missed the limit at {fmt_pct(treat.rate)}."
            change = "Keep the current version; do not roll out the edit."
        else:
            why = (f"The edit did not beat the current version: {treat.outcomes} qualifying outcomes for "
                   f"{fmt_usd(treat.spend_usd)} against {control.outcomes} for {fmt_usd(control.spend_usd)}.")
            change = "Keep the current version."
        return [{"ad_variant_id": ad.ad_id, "element": c.isolation.element or "tested edit", "proposed_change": change,
                 "reference": ad.first_line or ad.cta or "", "reason": why, "source_id": c.comparison_id}]
    for ad_id in order:
        ad = facts.ads.get(ad_id)
        if ad is None or not ad.first_line:
            continue
        if wants_test:
            sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", ad.ad_copy or "") if s.strip()]
            line = sentences[1] if len(sentences) > 1 else ad.first_line
            return [{"ad_variant_id": ad_id, "element": "primary copy",
                     "proposed_change": "Test one new version of this sentence; keep the image, button and audience unchanged.",
                     "reference": line, "reason": "No completed test has isolated a copy change for this ad yet.",
                     "source_id": ad_id}]
        status = "the funded results come from this version" if ad_id in funded else "no completed test credits a change"
        return [{"ad_variant_id": ad_id, "element": "opening line", "proposed_change": "Keep this opening line unchanged.",
                 "reference": ad.first_line, "reason": f"Keep it because {status}; test any new line separately.",
                 "source_id": ad_id}]
    return []
