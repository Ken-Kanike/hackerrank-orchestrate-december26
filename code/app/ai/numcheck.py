"""Prose check: every number and ID in LLM text must come from the facts given to it."""

from __future__ import annotations

import json
import re
from decimal import ROUND_HALF_EVEN, Decimal

_ID = re.compile(r"\b[a-z]+(?:-[a-z]+)?_\d+\b")
_NUM = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")


def _numbers(text: str) -> list[Decimal]:
    return [Decimal(n.replace(",", "")) for n in _NUM.findall(_ID.sub(" ", text))]


def unsupported(prose: str, facts: object) -> list[str]:
    """Numbers or IDs in ``prose`` that the facts do not support (rounding to 0-2 decimals allowed)."""
    source = json.dumps(facts, default=str, ensure_ascii=False)
    allowed: set[Decimal] = set()
    for n in _numbers(source):
        allowed.add(n)
        for q in ("1", "0.1", "0.01"):
            allowed.add(n.quantize(Decimal(q), rounding=ROUND_HALF_EVEN))
    bad = [str(n) for n in _numbers(prose) if n not in allowed]
    ids = set(_ID.findall(source))
    bad += [i for i in _ID.findall(prose) if i not in ids]
    return bad
