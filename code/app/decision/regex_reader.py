"""Deterministic question reader (plan.md Phase 4.6 ``regex_reader``).

The scored questions are templated, so precise patterns recover the facts
that exist only in the question: shared caps with publication dates,
per-ad contribution values, minimum sample sizes, audit floors, extra
guardrails, worst-case cohorts, fixed booking options, test prices, result
dates, reference deliveries, required creative cues and conditional notes.

Every extracted fact keeps ``quote``: the exact substring it came from.
Facts dated after ``as_of`` are not applied; they are listed in ``notes``.
Phase 6 adds an LLM reader whose output is merged with this sheet.
"""

from __future__ import annotations

import calendar
import re
from datetime import date
from decimal import Decimal

from app.data.models import Request
from app.data.normalize import id_sort_key

from .constraints import (
    Asks,
    AuditFloor,
    ConditionalRule,
    ConstraintSheet,
    CreativeCue,
    ExtraSecondaryGate,
    FixedOption,
    FixedOptionLeg,
    FixedOptions,
    IntFact,
    PerAdValue,
    Quoted,
    ReferenceDelivery,
    SharedCap,
    TestPrices,
    ValueFact,
    WorstCase,
)

QUOTE_SEP = " | "  # joins several exact quotes for one fact
MONEY = r"\$(\d+(?:,\d{3})*(?:\.\d+)?)"
DATE = r"(\d{4}-\d{2}-\d{2})"
_WORDNUM = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
            "nine": 9, "ten": 10}
_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}


def _num(s: str) -> int:
    s = s.strip().lower()
    return _WORDNUM[s] if s in _WORDNUM else int(s)


def _dec(s: str) -> Decimal:
    return Decimal(s.replace(",", ""))


def _sentence_at(text: str, start: int, end: int) -> str:
    """The full sentence(s) around a match: an exact substring of ``text``."""
    s = max(text.rfind(". ", 0, start), text.rfind("? ", 0, start), text.rfind("! ", 0, start))
    s = 0 if s < 0 else s + 2
    e_candidates = [i for i in (text.find(". ", end), text.find("? ", end)) if i >= 0]
    e = min(e_candidates) + 1 if e_candidates else len(text)
    return text[s:e].strip()


def _month_day(text: str, as_of: date) -> date | None:
    m = re.search(r"\b(" + "|".join(_MONTHS) + r")\s+(\d{1,2})\b", text, re.I)
    if not m:
        return None
    month, day = _MONTHS[m.group(1).lower()], int(m.group(2))
    year = as_of.year if month >= as_of.month - 6 else as_of.year + 1
    try:
        return date(year, month, day)
    except ValueError:
        return None


def read_question(request: Request) -> ConstraintSheet:
    q = request.question
    as_of = request.as_of
    sheet = ConstraintSheet(source="regex")

    # ---------------------------------------------------------- mentions
    sheet.mentioned_ads = sorted(set(re.findall(r"\bad_\d+\b", q)), key=id_sort_key)
    sheet.mentioned_deliveries = sorted(set(re.findall(r"\bdelivery_\d+\b", q)), key=id_sort_key)
    sheet.mentioned_scopes = sorted(set(re.findall(r"\bscope_\d+\b", q)), key=id_sort_key)
    sheet.mentioned_dates = sorted({date.fromisoformat(d) for d in re.findall(DATE, q)})
    m = re.search(r"(?:commit the last|the next|has|with the|split|run one more|reserve the|place today's)\s+" + MONEY, q)
    if m:
        sheet.budget_mentioned_usd = _dec(m.group(1))

    # ---------------------------------------------------------- gates
    m = re.search(r"Require at least (\d+) confirmed outcomes", q)
    if m:
        sheet.min_confirmed_outcomes = IntFact(value=int(m.group(1)), quote=_sentence_at(q, m.start(), m.end()))

    m = re.search(r"The audited rate must be at least (\d+(?:\.\d+)?)%\.\s*(Divide [^.]+\.)", q)
    if m:
        sheet.audit_floor = AuditFloor(floor_pct=_dec(m.group(1)), formula=m.group(2), quote=q[m.start():m.end()])

    for m in re.finditer(r"Require zero ([\w\-]+(?: [\w\-]+)*?) (misroutes|failures|errors|rejections)\b[^.]*\.", q):
        words = [w for w in re.split(r"[\s\-]+", m.group(1).lower()) if w] + [m.group(2).lower().rstrip("s")[:7]]
        sheet.extra_secondary_gates.append(
            ExtraSecondaryGate(metric_keywords=words, operator="==", value=Decimal(0), unit="count",
                               quote=q[m.start():m.end()])
        )

    m_cohort = re.search(
        r"covers a fixed (\d+)-[\w\-]+ cohort: (\d+) have been adjudicated and (\w+) (?:is|are) unresolved", q)
    m_known = re.search(r"records (\w+) (?:misroutes?|failures?) among the (\d+) adjudicated", q)
    m_limit = re.search(r"worst-case rate to be at or below the (\d+(?:\.\d+)?)% limit", q)
    if m_cohort and m_known and m_limit:
        per = 1 if re.search(r"can add at most one", q) else 1
        start = m_cohort.start()
        end = m_limit.end()
        sheet.worst_case = WorstCase(
            known=_num(m_known.group(1)),
            unresolved=_num(m_cohort.group(3)),
            denominator=int(m_cohort.group(1)),
            adjudicated=int(m_cohort.group(2)),
            limit_pct=_dec(m_limit.group(1)),
            max_add_per_unresolved=per,
            quote=q[start:end],
        )

    m = re.search(r"If the latest audit is pending, defer that ad and use the settled eligible alternative[^.]*\.", q)
    if m:
        sheet.defer_pending_audit = Quoted(quote=m.group(0))

    # ---------------------------------------------------------- caps and values
    m = re.search(r"The shared cap covers (ad_\d+) and (ad_\d+) together\.", q)
    if m:
        ads = [m.group(1), m.group(2)]
        dated = [
            (date.fromisoformat(x.group(1)), _dec(x.group(2)), x)
            for x in re.finditer(r"The shared cap published and effective on " + DATE + r" (?:was|is) " + MONEY, q)
        ]
        usable = [d for d in dated if d[0] <= as_of]
        future = [d for d in dated if d[0] > as_of]
        if usable:
            usable.sort(key=lambda d: d[0])
            dt, amount, mm = usable[-1]
            sheet.shared_caps.append(
                SharedCap(
                    ads=ads,
                    amount_usd=amount,
                    published_on=dt,
                    effective_on=dt,
                    superseded=[{"date": d.isoformat(), "amount_usd": str(a)} for d, a, _ in usable[:-1]],
                    quote=q[m.start():mm.end()],
                )
            )
        for d, a, _ in future:
            sheet.notes.append(f"shared cap ${a} dated {d} is after the cutoff; not applied")

    m = re.search(r"signed contribution terms published and effective on " + DATE + r" are ([^.]+)\.", q)
    if m:
        eff = date.fromisoformat(m.group(1))
        body = m.group(2)
        pairs = re.findall(MONEY + r"(?: per qualifying \w+)? for (ad_\d+)", body)
        if eff <= as_of:
            for amount, ad in pairs:
                sheet.per_ad_values.append(PerAdValue(ad_id=ad, value_usd=_dec(amount), effective_on=eff, quote=m.group(0)))
        else:
            sheet.notes.append(f"contribution terms dated {eff} are after the cutoff; not applied")

    # ---------------------------------------------------------- solver modes
    m = re.search(r"Book at most one complete block at its signed amount\.[^.]*\.", q)
    if m:
        sheet.block_mode = Quoted(quote=m.group(0))
    m = re.search(r"The reservations are full-budget alternatives\.[^.]*\.", q)
    if m:
        sheet.reservation_mode = Quoted(quote=m.group(0))
    _read_fixed_options(q, sheet)

    # ---------------------------------------------------------- tests
    tp = TestPrices(quote="")
    tp_quotes: list[str] = []
    m = re.search(r"requires at least " + MONEY + r" of media per arm(?: plus a one-time " + MONEY + r" setup fee)?", q)
    if m:
        tp.per_arm_usd = _dec(m.group(1))
        tp.setup_fee_usd = _dec(m.group(2)) if m.group(2) else None
        tp_quotes.append(_sentence_at(q, m.start(), m.end()))
    m = re.search(r"(?:experiment at|at) " + MONEY + r" of media for each arm", q) or re.search(MONEY + r"-per-arm minimum", q)
    if m and tp.per_arm_usd is None:
        tp.per_arm_usd = _dec(m.group(1))
        tp_quotes.append(_sentence_at(q, m.start(), m.end()))
    m = re.search(r"Assess a separate test slot in ([A-Z][\w\-–’ ]+?) using", q)
    if m:
        tp.test_market_hint = m.group(1).strip()
    m = re.search(
        r"(?:report by|result by|results? deadline|settled result by|by the|review is on|deadline is|readout by)\s+"
        r"((?:" + "|".join(_MONTHS) + r")\s+\d{1,2})", q, re.I)
    if m:
        d = _month_day(m.group(1), as_of)
        if d:
            tp.result_needed_by = d
            tp_quotes.append(_sentence_at(q, m.start(), m.end()))
    if tp.per_arm_usd is not None or tp.result_needed_by is not None:
        tp.quote = QUOTE_SEP.join(dict.fromkeys(tp_quotes))
        sheet.test_prices = tp

    # ---------------------------------------------------------- references and creative
    for m in re.finditer(r"Use (delivery_\d+) as the reference extract", q):
        role = "peer" if re.search(r"Can we use .+? to set an engagement target", q) else "reference"
        sheet.reference_deliveries.append(ReferenceDelivery(delivery_id=m.group(1), role=role, quote=_sentence_at(q, m.start(), m.end())))
    for m in re.finditer(r"Placement approval requires the shipped creative to use ([^.]+)\.", q):
        sheet.required_creative_cues.append(CreativeCue(cue=m.group(1).strip(), quote=m.group(0)))
    for m in re.finditer(r"Recommend a follow-up creative test for (ad_\d+) only if ([^.]+)\.", q):
        sheet.conditional_rules.append(
            ConditionalRule(condition=m.group(2).strip(), action="recommend follow-up creative test", ad_id=m.group(1),
                            quote=m.group(0))
        )

    sheet.asks = _read_asks(q, sheet)
    return sheet


def _read_fixed_options(q: str, sheet: ConstraintSheet) -> None:
    if not re.search(r"fixed booking options", q):
        return
    options: list[FixedOption] = []
    single = re.compile(
        r"([A-Z][\w\-]*(?: [\w\-]+)?): spend " + MONEY + r" on (ad_\d+) in ([A-Z][\w\-]*(?: [A-Z][\w\-]*)*) for (\d+) "
        r"qualifying \w+ from (\d+) \w+ with (\d+) expected \w+\.")
    for m in single.finditer(q):
        options.append(FixedOption(
            name=m.group(1),
            legs=[FixedOptionLeg(ad_id=m.group(3), market=m.group(4), spend_usd=_dec(m.group(2)),
                                 outcomes=int(m.group(5)), secondary_num=int(m.group(7)), secondary_den=int(m.group(6)))],
            quote=m.group(0),
        ))
    bundle = re.search(
        r"([A-Z][\w\-]*(?: [\w\-]+)?): spend " + MONEY + r" on ([A-Z][\w\-]*(?: [A-Z][\w\-]*)*) (ad_\d+) for (\d+) qualifying \w+ "
        r"and " + MONEY + r" on ([A-Z][\w\-]*(?: [A-Z][\w\-]*)*) (ad_\d+) for (\d+)\.\s*The bundle projects (\d+) \w+ from (\d+) "
        r"([A-Z][\w\-]*) \w+ and (\d+) from (\d+) ([A-Z][\w\-]*) \w+\.", q)
    if bundle:
        g = bundle.groups()
        sec = {g[11]: (int(g[9]), int(g[10])), g[14]: (int(g[12]), int(g[13]))}
        legs = []
        for spend, market, ad, outs in ((g[1], g[2], g[3], g[4]), (g[5], g[6], g[7], g[8])):
            num, den = sec.get(market, (None, None))
            legs.append(FixedOptionLeg(ad_id=ad, market=market, spend_usd=_dec(spend), outcomes=int(outs),
                                       secondary_num=num, secondary_den=den))
        options.append(FixedOption(name=g[0], legs=legs, quote=bundle.group(0)))
    if not options:
        return
    comb = re.search(r"Apply the (\d+(?:\.\d+)?)% secondary limit to the rollout using its combined", q)
    per_market = re.search(r"also a (\d+(?:\.\d+)?)% \w+ cap in every funded market", q)
    start = q.find("The signed media plan offers")
    quote_end = max(o.quote and q.find(o.quote) + len(o.quote) for o in options)
    sheet.fixed_options = FixedOptions(
        options=options,
        combined_limit_pct=_dec(comb.group(1)) if comb else None,
        per_market_limit_pct=_dec(per_market.group(1)) if per_market else None,
        overlapping=bool(re.search(r"overlaps both standalone", q)),
        quote=q[start if start >= 0 else 0:quote_end],
    )


def _read_asks(q: str, sheet: ConstraintSheet) -> Asks:
    low = q.lower()
    proposed = bool(re.search(
        r"propose|follow-up (?:a/b )?test|follow-up creative test|follow-up that can isolate|future test|"
        r"justify switching|recommend (?:an? )?(?:a/b |text-only a/b )?test|"
        r"design (?:a|the) (?:test|comparison)|a/b design|draft a controlled test|sketch the two-arm|"
        r"what a/b test|how would you test|specify any rerun|recommend a comparison|test (?:a|the) second variant|"
        r"what to test next|next test|clean comparison|controlled follow-up|controlled next test|follow-up isolate|"
        r"what should a follow-up isolate|run a meaningful|opening-copy test|test of a clearer|recommend a test|"
        r"try an earlier prompt|copy experiment|model-check opening test|what should happen to the test", low))
    analyzed = bool(re.search(
        r"a/b report|completed comparison|completed test|finished test|completed trial|existing experiment|"
        r"existing comparison|finished a/b|readout|assigned-arm|experiment delivery|caption lift|"
        r"credits a single creative edit|opening-line experiment|what did the (?:historical|completed) test|"
        r"receipt pilot|challenger result|what the trial measured|the comparison actually|telugu version|"
        r"credit to the translation|historical test isolate|historical result", low))
    creative = bool(re.search(
        r"timestamp|image detail|line of copy|opening|creative edit|keep visible|visual (?:cue|element)|"
        r"idea from the peer|what should remain in the artwork|caption and button|on-screen wording|"
        r"which cards|what should stay|new still|cue belongs|what to bring into the opening|wording change|"
        r"carry over to a refresh|what must be displayed|what exactly should we keep|testable sentence|sentence about|"
        r"message test|delivery-message|copy (?:test|experiment)|that angle", low))
    return Asks(
        allocation=True,
        creative_recommendation=creative or bool(sheet.required_creative_cues),
        analyzed_comparison=analyzed,
        proposed_test=proposed or sheet.test_prices is not None,
        test_feasibility=sheet.test_prices is not None and sheet.test_prices.per_arm_usd is not None,
        peer_benchmark=bool(re.search(r"set an engagement target|peer|benchmark", low)),
        explain_disagreement=bool(re.search(r"disagree", low)),
        new_creative_brief=bool(re.search(r"brief for one new|new still-image ad|new creative", low)),
    )


def quote_is_valid(sheet: ConstraintSheet, question: str) -> list[str]:
    """Return the fields whose quote is not an exact substring of the question (anti-hallucination check)."""
    bad: list[str] = []

    def check(name: str, obj: object) -> None:
        quote = getattr(obj, "quote", None)
        if quote is not None and quote and quote not in question:
            bad.append(name)

    for name in ("min_confirmed_outcomes", "audit_floor", "worst_case", "block_mode", "reservation_mode",
                 "fixed_options", "defer_pending_audit", "incentive_usd"):
        val = getattr(sheet, name)
        if val is not None:
            check(name, val)
    if sheet.test_prices is not None:
        if any(part not in question for part in sheet.test_prices.quote.split(QUOTE_SEP)):
            bad.append("test_prices")
    for coll in ("shared_caps", "per_ad_values", "extra_secondary_gates", "reference_deliveries",
                 "required_creative_cues", "conditional_rules"):
        for i, item in enumerate(getattr(sheet, coll)):
            check(f"{coll}[{i}]", item)
    return bad


__all__ = ["read_question", "quote_is_valid", "ValueFact"]
