"""Merge the LLM sheet into the regex sheet (plan.md Phase 6.4).

The regex reader wins: the LLM only fills fields the regex left empty. Each
LLM fact must quote the question exactly, every number it states must appear
in that quote, and every ID must exist in the dataset. A fact that fails any
check is dropped and reported.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from typing import Any

from app.ai.schemas import ReaderOutput

from .constraints import (
    ConditionalRule,
    ConstraintSheet,
    CreativeCue,
    IntFact,
    PerAdValue,
    SharedCap,
    TestPrices,
    ValueFact,
)

_NUMBER = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")
_WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
          "nine": 9, "ten": 10}


def numbers_in(text: str) -> set[Decimal]:
    found = {Decimal(n.replace(",", "")) for n in _NUMBER.findall(text)}
    found |= {Decimal(v) for w, v in _WORDS.items() if re.search(rf"\b{w}\b", text, re.I)}
    return found


def _num(value: Any) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise ValueError("not a number")
    try:
        return Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f"not a number: {value!r}") from None


def _checked_quote(item: dict[str, Any], question: str, numbers: list[Decimal], ids: list[str], known: frozenset[str]) -> str:
    quote = item.get("quote")
    if not isinstance(quote, str) or not quote.strip() or quote not in question:
        raise ValueError("quote is not an exact substring of the question")
    missing = [str(n) for n in numbers if n not in numbers_in(quote)]
    if missing:
        raise ValueError(f"numbers not in the quote: {missing}")
    unknown = [i for i in ids if i not in known or i not in question]
    if unknown:
        raise ValueError(f"unknown ids: {unknown}")
    return quote


def _wording(quote: str, number: Decimal, money: bool, words: str) -> None:
    """The number must be used as the right kind of thing: money vs count, next to the field's own words."""
    used_as_money = any(Decimal(m.replace(",", "")) == number for m in re.findall(r"\$\s?(\d+(?:,\d{3})*(?:\.\d+)?)", quote))
    if money != used_as_money:
        raise ValueError(f"{number} is {'not ' if money else ''}a dollar amount in the quote")
    if not re.search(words, quote, re.I):
        raise ValueError("the quote does not say what the field claims")


def merge(base: ConstraintSheet, llm: ReaderOutput | None, question: str, known_ids: frozenset[str]) -> tuple[ConstraintSheet, dict[str, list[str]]]:
    report: dict[str, list[str]] = {"added": [], "rejected": [], "disagreements": []}
    if llm is None:
        return base, report
    sheet = base.model_copy(deep=True)
    sheet.source = "merged"

    def attempt(label: str, build: Callable[[], None]) -> None:
        try:
            build()
        except (ValueError, KeyError, TypeError) as e:
            report["rejected"].append(f"{label}: {e}")
        else:
            report["added"].append(label)

    if (m := llm.min_confirmed_outcomes) is not None:
        if sheet.min_confirmed_outcomes is None:
            def add_min() -> None:
                v = _num(m["value"])
                quote = _checked_quote(m, question, [v], [], known_ids)
                _wording(quote, v, False, r"at least|minimum|no fewer than")
                sheet.min_confirmed_outcomes = IntFact(value=int(v), quote=quote)
            attempt("min_confirmed_outcomes", add_min)
        elif str(m.get("value")) != str(sheet.min_confirmed_outcomes.value):
            report["disagreements"].append(f"min_confirmed_outcomes llm={m.get('value')} regex={sheet.min_confirmed_outcomes.value}")

    for c in llm.shared_caps or []:
        if sheet.shared_caps:
            if str(c.get("amount_usd")) not in {str(x.amount_usd) for x in sheet.shared_caps}:
                report["disagreements"].append(f"shared_cap llm={c.get('amount_usd')}")
            continue

        def add_cap(c: dict[str, Any] = c) -> None:
            amount, ads = _num(c["amount_usd"]), list(c["ads"])
            if len(ads) < 2:
                raise ValueError("a shared cap needs two ads")
            quote = _checked_quote(c, question, [amount], [], known_ids)
            _wording(quote, amount, True, r"share|together|combined")
            sheet.shared_caps.append(SharedCap(ads=ads, amount_usd=amount, quote=quote))
            if any(a not in question or a not in known_ids for a in ads):
                sheet.shared_caps.pop()
                raise ValueError("ads not named in the question")
        attempt("shared_cap", add_cap)

    have = {v.ad_id for v in sheet.per_ad_values}
    for p in llm.per_ad_values or []:
        if p.get("ad_id") in have:
            continue

        def add_value(p: dict[str, Any] = p) -> None:
            v, ad = _num(p["value_usd"]), str(p["ad_id"])
            quote = _checked_quote(p, question, [v], [ad], known_ids)
            _wording(quote, v, True, r"contribut|value|worth|margin")
            sheet.per_ad_values.append(PerAdValue(ad_id=ad, value_usd=v, quote=quote))
        attempt(f"per_ad_value {p.get('ad_id')}", add_value)

    if (i := llm.incentive_usd) is not None and sheet.incentive_usd is None:
        def add_incentive() -> None:
            v = _num(i["value_usd"])
            quote = _checked_quote(i, question, [v], [], known_ids)
            _wording(quote, v, True, r"incentive|rebate|reward|voucher|discount")
            sheet.incentive_usd = ValueFact(value_usd=v, quote=quote)
        attempt("incentive_usd", add_incentive)

    if (t := llm.test_prices) is not None and sheet.test_prices is None and t.get("per_arm_usd") is not None:
        def add_test() -> None:
            per = _num(t["per_arm_usd"])
            fee = None if t.get("setup_fee_usd") is None else _num(t["setup_fee_usd"])
            nums = [per] if fee is None else [per, fee]
            quote = _checked_quote(t, question, nums, [], known_ids)
            _wording(quote, per, True, r"arm")
            sheet.test_prices = TestPrices(per_arm_usd=per, setup_fee_usd=fee, quote=quote)
        attempt("test_prices", add_test)

    if not sheet.required_creative_cues:
        for cue in llm.required_creative_cues or []:
            def add_cue(cue: dict[str, Any] = cue) -> None:
                text = str(cue["cue"])
                sheet.required_creative_cues.append(CreativeCue(cue=text, quote=_checked_quote(cue, question, [], [], known_ids)))
            attempt("required_creative_cue", add_cue)

    if not sheet.conditional_rules:
        for rule in llm.conditional_rules or []:
            def add_rule(rule: dict[str, Any] = rule) -> None:
                ad = rule.get("ad_id")
                sheet.conditional_rules.append(ConditionalRule(
                    condition=str(rule["condition"]), action=str(rule["action"]), ad_id=ad,
                    quote=_checked_quote(rule, question, [], [ad] if ad else [], known_ids)))
            attempt("conditional_rule", add_rule)

    for name, value in (llm.asks or {}).items():
        if value is True and name != "allocation" and hasattr(sheet.asks, name) and not getattr(sheet.asks, name):
            setattr(sheet.asks, name, True)
            report["added"].append(f"asks.{name}")
    return sheet, report
