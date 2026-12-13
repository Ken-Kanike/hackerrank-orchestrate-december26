"""Bring your own key: a model client built from a visitor's keys, for one run only.

Keys arrive inside a request, live only in that client's memory and are dropped with it.
They are never written to disk, logged, cached or returned, and the server's own keys are
not used for the run. Nothing the run learns is saved (no disk cache, ledger or verdicts).
"""

from __future__ import annotations

import re
from typing import Any

import httpx
from pydantic import SecretStr

from app.config import Settings

from .cache import Cache
from .llm import LLMClient
from .usage import UsageLedger

PROVIDERS = ("groq", "gemini")
_KEY = re.compile(r"[A-Za-z0-9_\-.]{20,200}")
_CHECK = {"groq": ("https://api.groq.com/openai/v1/models", "Authorization", "Bearer "),
          "gemini": ("https://generativelanguage.googleapis.com/v1beta/models", "x-goog-api-key", "")}


def read_keys(raw: Any) -> dict[str, str]:
    """``{"groq": key, "gemini": key}``, at least one. Error messages never echo a value."""
    if not isinstance(raw, dict):
        raise ValueError("keys must be an object with groq and/or gemini")
    out = {}
    for name in PROVIDERS:
        value = raw.get(name)
        if not value:
            continue
        if not isinstance(value, str) or not _KEY.fullmatch(value.strip()):
            raise ValueError(f"the {name} key does not look like an API key")
        out[name] = value.strip()
    if not out:
        raise ValueError("add a Groq or Gemini API key")
    return out


def user_client(settings: Settings, keys: dict[str, str]) -> tuple[LLMClient, Settings]:
    """A private client and the settings for its run. The writer is on, so every run calls the model."""
    own = settings.model_copy(update={
        **{f"{p}_api_key": None for p in PROVIDERS},
        **{f"{p}_api_keys": SecretStr(keys[p]) if p in keys else None for p in PROVIDERS},
        "llm_provider": "groq" if "groq" in keys else "gemini",
        "llm_writer": True, "opencode_enabled": False, "llm_max_wait_s": 15.0,
    })
    client = LLMClient(own, cache=Cache(None), ledger=UsageLedger(None))
    client.persist = False
    return client, own


async def check_keys(keys: dict[str, str], transport: httpx.AsyncBaseTransport | None = None) -> dict[str, str]:
    """``ok`` | ``rejected`` | ``unreachable`` per key, by listing models (spends no tokens)."""
    result = {}
    async with httpx.AsyncClient(timeout=10, transport=transport) as http:
        for name, key in keys.items():
            url, header, prefix = _CHECK[name]
            try:
                status = (await http.get(url, headers={header: prefix + key})).status_code
            except httpx.HTTPError:
                result[name] = "unreachable"
                continue
            result[name] = "ok" if status == 200 else "rejected" if status in (400, 401, 403) else "unreachable"
    return result
