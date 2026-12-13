"""OpenCode adapter, note interpreter and proposed-test design."""

from __future__ import annotations

import json

import pytest

from app.ai.note_interpreter import interpret
from app.ai.opencode import OpenCodeProvider, parse_events
from app.ai.providers import ProviderError
from app.core import notes


def test_opencode_events_are_read_like_any_completion():
    out = "\n".join(json.dumps(e) for e in [
        {"type": "text", "part": {"text": '{"ok": true}'}},
        {"type": "step_finish", "part": {"tokens": {"input": 10, "output": 3, "reasoning": 2}}},
    ]) + "\nnot json"
    done = parse_events(out)
    assert (done.text, done.input_tokens, done.output_tokens) == ('{"ok": true}', 10, 5)


async def test_opencode_stops_at_its_call_cap():
    with pytest.raises(ProviderError) as e:
        await OpenCodeProvider(max_calls=0).complete("cli", "opencode/x", "s", "u", [], 10, 5)
    assert e.value.kind in ("rate_limit", "auth")  # auth when the CLI is not installed


class _Answer:
    def __init__(self, cls: str) -> None:
        self.cls = cls

    async def ask(self, role, system, user, schema, **kw):
        class A:
            value = schema(note_class=self.cls)

        return A()


async def test_unseen_note_is_classified_stored_and_amount_parsed_by_code(tmp_path, monkeypatch):
    monkeypatch.setattr(notes, "STORE", tmp_path / "note_classes.json")
    text = "Treasury confirms each eligible result is worth $12.50 to the business."
    assert notes.classify_limit_reason(text).cls == notes.LimitClass.UNKNOWN
    assert await interpret(_Answer("finance_terms"), "limit", text) == "finance_terms"
    assert notes.classify_limit_reason(text).cls == notes.LimitClass.FINANCE_TERMS


async def test_answer_outside_the_list_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setattr(notes, "STORE", tmp_path / "note_classes.json")
    assert await interpret(_Answer("spend everything"), "limit", "Some unseen remark.") == "unknown"
    assert not (tmp_path / "note_classes.json").exists()


def test_proposed_tests_name_their_arms(solved):
    records = [value[4] for value in solved.values()]
    proposed = [c for r in records for c in r["comparisons"]
                if c["status"] == "proposed"]
    assert proposed
    for c in proposed:
        assert c["arms"] != ["current version", "test version"] and "ad_" in c["arms"][0]
        assert c["varied"][0] not in c["held_fixed"]
