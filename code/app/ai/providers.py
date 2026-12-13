"""Provider adapters (plan.md Phase 6.2). One call with one key; retries live in llm.py."""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from typing import Protocol


@dataclass
class Completion:
    text: str
    input_tokens: int
    output_tokens: int


class ProviderError(RuntimeError):
    """kind: rate_limit | auth | transient | model | bad_request."""

    def __init__(self, kind: str, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.kind, self.retry_after = kind, retry_after


class Provider(Protocol):
    name: str

    async def complete(self, key: str, model: str, system: str, user: str, images: list[tuple[str, bytes]],
                       max_tokens: int, timeout_s: float) -> Completion: ...


_DURATION = re.compile(r"(\d+(?:\.\d+)?)\s*(ms|h|m|s)")


def parse_retry_after(header: str | None, message: str = "") -> float | None:
    if header:
        try:
            return float(header)
        except ValueError:
            pass
    m = re.search(r"try again in ([0-9hms.]+)|retry(?:Delay)?\W+(?:in\s+)?([0-9hms.]+)", message, re.I)
    if not m:
        return None
    total = 0.0
    for value, unit in _DURATION.findall(m.group(1) or m.group(2)):
        total += float(value) * {"ms": 0.001, "s": 1, "m": 60, "h": 3600}[unit]
    return total or None


class GroqProvider:
    name = "groq"

    async def complete(self, key: str, model: str, system: str, user: str, images: list[tuple[str, bytes]],
                       max_tokens: int, timeout_s: float) -> Completion:
        import groq

        content: object = user
        if images:
            content = [{"type": "text", "text": user}] + [
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(data).decode()}"}}
                for mime, data in images
            ]
        if "json" not in (system + user).lower():  # required by response_format=json_object
            system += "\nAnswer with one JSON object."
        kwargs: dict[str, object] = {}
        if "gpt-oss" in model:
            kwargs["reasoning_effort"] = "low"
        try:
            async with groq.AsyncGroq(api_key=key, max_retries=0, timeout=timeout_s) as client:
                r = await client.chat.completions.create(
                    model=model, temperature=0, max_completion_tokens=max_tokens,
                    response_format={"type": "json_object"},
                    messages=[{"role": "system", "content": system}, {"role": "user", "content": content}],
                    **kwargs,
                )
        except (groq.APITimeoutError, groq.APIConnectionError) as e:
            raise ProviderError("transient", type(e).__name__) from None
        except groq.APIStatusError as e:
            msg = str(e.message)[:300]
            code = e.status_code
            if code == 429:
                raise ProviderError("rate_limit", msg, parse_retry_after(e.response.headers.get("retry-after"), msg)) from None
            if code in (401, 403):
                raise ProviderError("auth", f"HTTP {code}") from None
            if code == 404:
                raise ProviderError("model", msg) from None
            if code >= 500:
                raise ProviderError("transient", f"HTTP {code}") from None
            raise ProviderError("bad_request", msg) from None
        usage = r.usage
        return Completion(r.choices[0].message.content or "", usage.prompt_tokens if usage else 0,
                          usage.completion_tokens if usage else 0)


class GeminiProvider:
    name = "gemini"

    async def complete(self, key: str, model: str, system: str, user: str, images: list[tuple[str, bytes]],
                       max_tokens: int, timeout_s: float) -> Completion:
        import asyncio

        import httpx
        from google import genai
        from google.genai import errors, types

        parts = [types.Part.from_text(text=user)] + [types.Part.from_bytes(data=d, mime_type=m) for m, d in images]
        # 2.5 models can switch thinking off; newer ones cannot, so they get room for it.
        off = model.startswith("gemini-2.5")
        config = types.GenerateContentConfig(
            system_instruction=system, temperature=0, max_output_tokens=max_tokens if off else max_tokens + 4000,
            response_mime_type="application/json",
            thinking_config=types.ThinkingConfig(thinking_budget=0) if off else None,
        )
        try:
            client = genai.Client(api_key=key)
            async with asyncio.timeout(timeout_s):
                r = await client.aio.models.generate_content(model=model, contents=parts, config=config)
        except (TimeoutError, httpx.HTTPError):
            raise ProviderError("transient", "network or timeout") from None
        except errors.APIError as e:
            msg = str(e.message or "")[:300]
            code = int(e.code or 0)
            if code == 429:
                raise ProviderError("rate_limit", msg, parse_retry_after(None, str(e.details))) from None
            if code in (401, 403) or "api key" in msg.lower():
                raise ProviderError("auth", f"HTTP {code}") from None
            if code == 404:
                raise ProviderError("model", msg) from None
            if code >= 500:
                raise ProviderError("transient", f"HTTP {code}") from None
            raise ProviderError("bad_request", msg) from None
        u = r.usage_metadata
        return Completion(r.text or "", (u.prompt_token_count or 0) if u else 0,
                          ((u.candidates_token_count or 0) + (u.thoughts_token_count or 0)) if u else 0)
