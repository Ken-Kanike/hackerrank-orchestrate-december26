"""A visitor's own keys: validated, isolated from the server's keys, never saved."""

from __future__ import annotations

import httpx
import pytest

from app.ai.byok import check_keys, read_keys, user_client
from app.config import Settings

GROQ, GEMINI = "gsk_" + "a" * 40, "AIza" + "b" * 35


def test_read_keys_accepts_either_provider() -> None:
    assert read_keys({"groq": f" {GROQ} ", "gemini": ""}) == {"groq": GROQ}


@pytest.mark.parametrize("raw", [None, [], {}, {"other": GROQ}, {"groq": "short"}, {"groq": "bad key with spaces " * 2}, {"groq": 7}])
def test_read_keys_rejects_and_never_echoes(raw: object) -> None:
    with pytest.raises(ValueError) as e:
        read_keys(raw)
    assert "short" not in str(e.value) and "spaces" not in str(e.value)


def test_user_client_drops_server_keys_and_saves_nothing() -> None:
    server = Settings(_env_file=None, groq_api_keys="server-groq", gemini_api_key="server-gemini")
    client, settings = user_client(server, {"groq": GROQ})
    assert settings.keys_for("groq") == [GROQ] and settings.keys_for("gemini") == []
    assert settings.llm_writer and client.cache.root is None and client.ledger.path is None and not client.persist
    assert server.keys_for("gemini") == ["server-gemini"]


async def test_check_keys_reports_each_provider() -> None:
    def reply(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200 if "groq" in request.url.host else 401)

    result = await check_keys({"groq": GROQ, "gemini": GEMINI}, httpx.MockTransport(reply))
    assert result == {"groq": "ok", "gemini": "rejected"}


async def test_narrative_with_an_invented_number_is_discarded() -> None:
    from types import SimpleNamespace

    from app.report.advisor import Narrative, narrate

    class Model:
        def __init__(self, text: str) -> None:
            self.text = text

        async def ask(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            value = Narrative(**{k: self.text for k in Narrative.model_fields})
            return SimpleNamespace(value=value, model="m")

    report = {"question": "q", "headline": "Invest $5.", "sections": [], "cards": []}
    assert "ai" in await narrate(Model("Put $5 in."), report, "case_1")
    assert "ai" not in await narrate(Model("Expect $999 back."), report, "case_1")
