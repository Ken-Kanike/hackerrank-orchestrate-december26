"""Phase 6: key rotation, fallback chain, JSON repair, merge checks and number checks.

The provider here is a scripted stand-in that raises the same ProviderError
kinds the real adapters raise; it exists only to force failures that cannot
be produced on demand. Real calls are covered by the live tests.
"""

from __future__ import annotations

import json

import pytest

from app.ai.cache import Cache
from app.ai.jsonfix import parse_json
from app.ai.keys import KeyPool, NoKeyAvailable
from app.ai.llm import LLMClient, LLMUnavailable
from app.ai.numcheck import unsupported
from app.ai.providers import Completion, ProviderError, parse_retry_after
from app.ai.schemas import ReaderOutput, WriterOutput
from app.ai.usage import UsageLedger
from app.config import Settings
from app.decision.constraints import ConstraintSheet
from app.decision.merge import merge

pytestmark = pytest.mark.unit


def test_key_pool_rotates_cools_and_retires() -> None:
    now = [0.0]
    pool = KeyPool("groq", ["a", "b", "c"], clock=lambda: now[0])
    assert [pool.acquire()[1] for _ in range(4)] == ["a", "b", "c", "a"]
    pool.cooldown(1, 30)
    pool.retire(2)
    assert [pool.acquire()[1] for _ in range(2)] == ["a", "a"]
    pool.cooldown(0, 10)
    with pytest.raises(NoKeyAvailable) as e:
        pool.acquire()
    assert e.value.wait_s == 10
    now[0] = 11
    assert pool.acquire()[1] == "a"
    assert pool.status() == {"total": 3, "retired": 1, "cooling": 1, "ready": 1}


class Scripted:
    def __init__(self, name: str, script: dict[str, object]) -> None:
        self.name, self.script, self.calls = name, script, []

    async def complete(self, key, model, system, user, images, max_tokens, timeout_s):  # type: ignore[no-untyped-def]
        self.calls.append((key, model))
        out = self.script.get(key, '{"rationale": "ok"}')
        if isinstance(out, Exception):
            raise out
        if isinstance(out, list):
            out = out.pop(0)
        return Completion(str(out), 10, 5)


def _client(tmp_path, script, gemini_script=None, keys="k1,k2,k3"):  # type: ignore[no-untyped-def]
    s = Settings(_env_file=None, groq_api_keys=keys, gemini_api_keys="g1", cache_dir=tmp_path)  # type: ignore[call-arg]
    groq, gemini = Scripted("groq", script), Scripted("gemini", gemini_script or {})
    ledger = UsageLedger(tmp_path / "usage.jsonl")
    return LLMClient(s, {"groq": groq, "gemini": gemini}, Cache(tmp_path / "c"), ledger), groq, gemini, ledger


async def test_rotation_on_rate_limit_and_auth(tmp_path) -> None:  # type: ignore[no-untyped-def]
    client, groq, _g, ledger = _client(tmp_path, {"k1": ProviderError("rate_limit", "429", 3600),
                                                  "k2": ProviderError("auth", "401")})
    ans = await client.ask("writer", "s", "u", WriterOutput, case_id="case_01")
    assert [c[0] for c in groq.calls] == ["k1", "k2", "k3"] and ans.provider == "groq"
    assert client.status()["groq"] == {"total": 3, "retired": 1, "cooling": 1, "ready": 1}
    again = await client.ask("writer", "s", "u", WriterOutput)
    assert again.cached and len(groq.calls) == 3
    summary = ledger.summary()
    assert summary["calls"] == 1 and summary["cache_hits"] == 1 and summary["input_tokens"] == 10
    assert "k3" not in (tmp_path / "usage.jsonl").read_text()


async def test_falls_back_to_gemini_then_gives_up(tmp_path) -> None:  # type: ignore[no-untyped-def]
    dead = {k: ProviderError("auth", "401") for k in ("k1", "k2", "k3")}
    client, _groq, gemini, _ = _client(tmp_path, dict(dead))
    assert (await client.ask("writer", "s", "u", WriterOutput)).provider == "gemini" and gemini.calls
    client2, *_ = _client(tmp_path / "b", dict(dead), {"g1": ProviderError("auth", "401")})
    with pytest.raises(LLMUnavailable):
        await client2.ask("writer", "s", "u2", WriterOutput)


async def test_bad_json_retries_once(tmp_path) -> None:  # type: ignore[no-untyped-def]
    client, groq, _g, _ = _client(tmp_path, {"k1": "not json", "k2": '```json\n{"rationale": "fine",}\n```'})
    ans = await client.ask("writer", "s", "u", WriterOutput)
    assert ans.value.rationale == "fine" and len(groq.calls) == 2  # type: ignore[attr-defined]


async def test_no_keys_is_unavailable(tmp_path) -> None:  # type: ignore[no-untyped-def]
    s = Settings(_env_file=None, cache_dir=tmp_path)  # type: ignore[call-arg]
    with pytest.raises(LLMUnavailable, match="no API key"):
        await LLMClient(s).ask("writer", "s", "u", WriterOutput)


def test_retry_after_and_jsonfix() -> None:
    assert parse_retry_after("12") == 12
    assert parse_retry_after(None, "Please try again in 1m2.5s.") == 62.5
    assert parse_retry_after(None, "no hint") is None
    assert parse_json('x {"a": [1,],} y') == {"a": [1]}
    with pytest.raises(json.JSONDecodeError):
        parse_json("nothing")


def test_merge_rejects_invented_values() -> None:
    q = "Require care. ad_1 and ad_2 share a $90 ceiling. Keep ad_1."
    known = frozenset({"ad_1", "ad_2"})
    llm = ReaderOutput(
        min_confirmed_outcomes={"value": 25, "quote": "Require care."},
        shared_caps=[{"ads": ["ad_1", "ad_2"], "amount_usd": 90, "quote": "ad_1 and ad_2 share a $90 ceiling."}],
        per_ad_values=[{"ad_id": "ad_9", "value_usd": 90, "quote": "share a $90 ceiling"}],
        incentive_usd={"value_usd": 90, "quote": "a $90 limit that is not there"},
    )
    sheet, report = merge(ConstraintSheet(), llm, q, known)
    assert report["added"] == ["shared_cap"] and len(report["rejected"]) == 3
    assert sheet.min_confirmed_outcomes is None and not sheet.per_ad_values


@pytest.mark.parametrize("question, field", [
    ("Divide the remaining $137 between them.", {"min_confirmed_outcomes": {"value": 137, "quote": "$137"}}),
    ("We can commit $125 today.", {"incentive_usd": {"value_usd": 125, "quote": "$125"}}),
    ("Test against the $25-per-arm minimum.", {"min_confirmed_outcomes": {"value": 25, "quote": "against the $25-per-arm minimum"}}),
])
def test_merge_rejects_misread_field(question: str, field: dict) -> None:
    """Real misreadings seen in the first live run."""
    sheet, report = merge(ConstraintSheet(), ReaderOutput(**field), question, frozenset())
    assert not report["added"] and len(report["rejected"]) == 1


def test_number_check() -> None:
    facts = {"allocations": [{"ad_variant_id": "ad_12", "allocation_usd": 55}], "rate": 8.156}
    assert unsupported("Fund ad_12 with $55; rate 8.16%.", facts) == []
    assert unsupported("Fund ad_13 with $60.", facts) == ["60", "ad_13"]


def test_vision_payload_fits_the_model_limit(repo) -> None:  # type: ignore[no-untyped-def]
    from app.creative.frames import MAX_IMAGES, ad_images

    ad = max(repo.ads.values(), key=lambda a: len(a.media_paths))
    images, labels = ad_images(repo.dataset_dir, ad.media_paths, [])
    assert len(ad.media_paths) > MAX_IMAGES and len(images) == len(labels) <= MAX_IMAGES
    assert all(p.rsplit("/", 1)[-1] in " ".join(labels) for p in ad.media_paths)  # no card dropped
