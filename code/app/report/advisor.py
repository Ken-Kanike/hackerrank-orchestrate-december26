"""The plan in plain words: where to invest, where not to, why, what could go wrong, what would change it.

Every number comes from the case facts and the decision. With a model, ``narrate`` rewrites the report as a
conversational answer; a narrative that states a number or ID the report does not contain is discarded.
"""

from __future__ import annotations

import json
import math
from typing import Any

from pydantic import BaseModel

from app.ai.numcheck import unsupported
from app.core.money import fmt_usd, render_number

SMALL_OUTCOMES, SMALL_REVIEWS, OLD_DAYS = 10, 30, 30


class Narrative(BaseModel):
    answer: str
    invest: str
    avoid: str
    root_cause: str
    precautions: str
    next_steps: str


PROMPT = (
    "You are a marketing budget advisor. Explain this finished plan to a client with no analytics background, in short, "
    "warm, plain English. Do not change the decision. Use only numbers and IDs present in the JSON, written as they "
    "appear; never compute new ones. If profit is unknown, say so. Return JSON with string fields: answer (the direct "
    "reply to the client's question), invest (where the money goes and why), avoid (what not to fund and why), "
    "root_cause (why the weak ads underperform, as far as the evidence shows; do not guess), precautions (risks and "
    "what to watch), next_steps. Compare ads by profit_per_dollar when present, not by profit per outcome. Never say "
    "a placement is the only one that passes unless the JSON shows every other one failed."
)


def wilson(numerator: int, denominator: int) -> tuple[float, float]:
    """95% interval of a rate, in percent: how far a small sample could be from the truth."""
    z, p, n = 1.96, numerator / denominator, denominator
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return round(100 * max(0.0, centre - half), 1), round(100 * min(1.0, centre + half), 1)


def _words(text: str) -> str:
    return text.replace("_", " ")


def _money(value: float) -> str:
    return ("-" if value < 0 else "") + fmt_usd(round(abs(value), 2))


def _card(row: Any, facts: Any, decision: Any, funded: dict) -> dict:
    req, ad = facts.request, facts.ads.get(row.ad_id)
    scope = next(s for s in facts.scopes if s.scope_id == row.scope_id)
    sec = row.secondary
    spend = float(row.spend_usd)
    cpo = round(spend / row.outcomes, 2) if row.outcomes else None
    value = None if row.value_per_outcome_usd is None else float(row.value_per_outcome_usd) - float(row.incentive_usd)
    amount = float(funded.get(row.key, 0))
    expected = math.floor(amount * row.outcomes / spend) if amount and row.outcomes and spend else None
    age = (req.as_of - row.latest_delivery_date).days
    failed = [g.detail for g in decision.gates.get(row.key, []) if g.passed is not True]
    card = {
        "ad": row.ad_id, "scope": row.scope_id, "place": f"{scope.region or scope.country}, {scope.platform}",
        "copy": (ad.ad_copy or "")[:140] if ad else "", "status": "invest" if amount else "hold",
        "amount_usd": render_number(funded[row.key]) if amount else 0, "spend_usd": round(spend, 2),
        "outcomes": row.outcomes, "cost_per_outcome": cpo,
        "value_per_outcome": None if value is None else round(value, 2),
        "profit_per_outcome": None if value is None or cpo is None else round(value - cpo, 2),
        "profit_per_dollar": None if value is None or not cpo else round((value - cpo) / cpo, 2),
        "expected_outcomes": expected,
        "expected_profit": None if value is None or expected is None else round(expected * value - amount, 2),
        "rate_pct": None if sec.rate is None else round(float(sec.rate), 2), "meets_limit": sec.meets_limit,
        "range_pct": None, "flags": [], "failed": failed,
        "sources": [*row.delivery_ids, *row.outcome_report_ids, *sec.report_ids],
    }
    if sec.numerator is not None and sec.denominator and 0 <= sec.numerator <= sec.denominator:
        low, high = wilson(sec.numerator, sec.denominator)
        card["range_pct"] = [low, high]
        if low <= float(sec.limit) <= high:
            card["flags"].append("too few reviews to be sure which side of the limit this is")
        elif sec.denominator < SMALL_REVIEWS:
            card["flags"].append(f"only {sec.denominator} reviewed")
    if row.outcomes is not None and row.outcomes < SMALL_OUTCOMES:
        card["flags"].append(f"only {row.outcomes} outcomes, so the cost per outcome can swing")
    if row.stale or age > OLD_DAYS:
        card["flags"].append(f"evidence is {age} days old at the cutoff")
    return card


def _flip(row: Any, card: dict, best_cpo: float | None) -> str | None:
    """The smallest change in the evidence that would change this row's treatment."""
    sec, who = row.secondary, f"{card['ad']} in {card['place']}"
    if sec.numerator is None or not sec.denominator or sec.operator[0] not in "<>":
        return None
    limit, den = float(sec.limit), sec.denominator
    ceiling = sec.operator.startswith("<")
    exact = limit * den / 100
    if ceiling:
        bound = math.floor(exact) if sec.operator == "<=" else math.ceil(exact) - 1
        room = bound - sec.numerator
    else:
        bound = math.ceil(exact) if sec.operator == ">=" else math.floor(exact) + 1
        room = sec.numerator - bound
    name = _words(sec.name)
    if card["status"] == "invest" and room >= 0:
        return (f"{who}: the funding survives {room} {'more' if ceiling else 'fewer'} counted case(s) of {name} out of {den}. "
                f"{room + 1} would break the limit.")
    if sec.meets_limit is False and room < 0:
        return (f"{who}: {name} needs {-room} {'fewer' if ceiling else 'more'} counted case(s) out of {den} to pass the "
                f"{render_number(sec.limit)}% limit.")
    if sec.meets_limit and best_cpo and card["cost_per_outcome"] and card["cost_per_outcome"] > best_cpo:
        need = math.floor(card["spend_usd"] / best_cpo) + 1
        return (f"{who}: it would need {need} outcomes on the same spend (it has {row.outcomes}) to beat the best funded "
                f"cost of {_money(best_cpo)}.")
    return None


def build(facts: Any, decision: Any) -> dict:
    req = facts.request
    funded = {(a.ad_id, a.scope_id): a.amount_usd for a in decision.solve.allocations}
    pairs = [(r, _card(r, facts, decision, funded)) for r in facts.eligible_rows]
    cards = [c for _, c in pairs]
    invest = sorted((c for c in cards if c["status"] == "invest"), key=lambda c: -c["amount_usd"])
    hold = [c for c in cards if c["status"] == "hold"]
    total = sum((a for a in funded.values()), start=0)
    best = min((c["cost_per_outcome"] for c in invest if c["cost_per_outcome"]), default=None)
    limit = f"{_words(req.secondary_metric)} {req.secondary_operator} {render_number(req.secondary_limit_pct)}%"

    headline = (f"Invest {fmt_usd(total)} of {fmt_usd(req.budget_usd)} across {len(invest)} placement(s) and keep "
                f"{fmt_usd(decision.unallocated_usd)} back." if invest else
                f"Do not spend yet: keep all {fmt_usd(req.budget_usd)}. No placement has enough proof.")

    def earn(c: dict) -> str:
        if c["cost_per_outcome"] is None:
            return "Cost per outcome is not available."
        text = f"Each outcome has cost {_money(c['cost_per_outcome'])}."
        if c["profit_per_outcome"] is None:
            return text + " The request gives no value per outcome, so profit cannot be stated."
        word = "profit" if c["profit_per_outcome"] >= 0 else "loss"
        text += f" It is worth {_money(c['value_per_outcome'])}, a {word} of {_money(abs(c['profit_per_outcome']))} each."
        if c["expected_profit"] is not None:
            text += f" At the past rate, this spend would bring about {c['expected_outcomes']} outcomes, net {_money(c['expected_profit'])}."
        return text

    where = [f"Put {fmt_usd(c['amount_usd'])} into {c['ad']} in {c['place']} (\"{c['copy']}\"). {earn(c)}" for c in invest]
    avoid = [f"Do not fund {c['ad']} in {c['place']}: " +
             ("; ".join(c["failed"][:2]) if c["failed"] else
              "it passes the checks, but the money does better in the funded placements or their caps are used") + "." for c in hold]
    why = [f"The goal is {_words(req.objective)}, while keeping {limit}."]
    ranked = [c for c in cards if c["profit_per_dollar"] is not None]
    if len(ranked) > 1:
        why.append("Profit per ad dollar: " + ", ".join(
            f"{c['ad']} in {c['place']} {_money(c['profit_per_dollar'])}"
            for c in sorted(ranked, key=lambda c: -c["profit_per_dollar"])[:6]) + ".")
    for r, c in pairs:
        if c["status"] != "hold":
            continue
        if r.secondary.meets_limit is False:
            why.append(f"{c['ad']}: the quality limit is the problem ({_words(r.secondary.name)} at {c['rate_pct']}%).")
        elif r.outcomes is None:
            why.append(f"{c['ad']}: results had not been reported by {req.as_of.isoformat()}, so performance is unknown.")
        elif best and c["cost_per_outcome"] and c["cost_per_outcome"] > best:
            why.append(f"{c['ad']}: it is the pricier route, {_money(c['cost_per_outcome'])} per outcome against {_money(best)}.")
    precautions = [f"{c['ad']} in {c['place']}: {f}." for c in cards for f in c["flags"]]
    precautions += [f"Spend no more than {fmt_usd(c['amount_usd'])} on {c['ad']} in {c['place']}, then check "
                    f"{_words(req.secondary_metric)} again before adding money." for c in invest]
    flips = [f for r, c in pairs if (f := _flip(r, c, best))]
    steps = ["Release the funded amounts only." if invest else "Wait for settled reports before spending."]
    if hold:
        steps.append("Re-run this request when the pending or newer reports are published.")
    if decision.unallocated_usd > 0:
        steps.append(f"Keep {fmt_usd(decision.unallocated_usd)} in reserve, or use it to test a new ad.")

    sections = [("Where to invest", where or ["Nowhere yet."]), ("Where not to invest", avoid or ["Nothing was held back."]),
                ("Why (root cause)", why), ("Risks and precautions", precautions or ["No special warning from the evidence."]),
                ("What would change this plan", flips or ["A new report published before the next decision."]),
                ("Next steps", steps)]
    return {"question": req.question, "as_of": req.as_of.isoformat(), "headline": headline,
            "sections": [{"title": t, "items": i[:12]} for t, i in sections], "cards": cards,
            "note": "Past results do not guarantee future ones. Expected figures assume the historical rate holds."}


async def narrate(llm: Any, report: dict, case_id: str) -> dict:
    """``{"ai": narrative}`` when every number checks out, otherwise ``{"ai_note": reason}``."""
    facts = {k: report[k] for k in ("question", "headline", "sections", "cards")}
    try:
        answer = await llm.ask("writer", PROMPT, json.dumps(facts, ensure_ascii=False), Narrative, case_id=case_id,
                               max_tokens=2500)
    except Exception:  # noqa: BLE001 - the rules report always stands
        return {"ai_note": "The model did not answer, so this is the rules report."}
    text = answer.value.model_dump()
    if unsupported(" ".join(text.values()), facts):
        return {"ai_note": "The model's wording contained a number the evidence does not support, so it was discarded."}
    return {"ai": text, "model": answer.model}
