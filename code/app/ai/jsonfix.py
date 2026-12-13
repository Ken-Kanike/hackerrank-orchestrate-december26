"""Strict JSON parse with a light repair (plan.md Phase 6.3)."""

from __future__ import annotations

import json
import re


def parse_json(text: str) -> object:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        cleaned = re.sub(r"^\s*```(?:json)?|```\s*$", "", text.strip(), flags=re.I | re.M)
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start >= 0 and end > start:
            cleaned = cleaned[start : end + 1]
        cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
        return json.loads(cleaned)
