"""Model routing: key rotation, provider fallback, retries, cache, schema check, usage.

Order for a role: the role's Groq model, the other Groq model, then Gemini.
A rate limit moves to the next key; a rejected key is retired; an unknown
model or bad request moves to the next model. When every step fails the
caller gets ``LLMUnavailable`` and uses the deterministic path.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from dataclasses import dataclass
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.config import Settings

from .cache import Cache
from .jsonfix import parse_json
from .keys import KeyPool, NoKeyAvailable
from .opencode import OpenCodeProvider
from .providers import GeminiProvider, GroqProvider, Provider, ProviderError
from .usage import UsageLedger

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

GROQ_FALLBACKS = ("openai/gpt-oss-120b", "openai/gpt-oss-20b")
GEMINI_FALLBACKS = ("gemini-3-flash-preview", "gemini-3.1-flash-lite")


class LLMUnavailable(RuntimeError):
    pass


@dataclass
class LLMAnswer:
    value: BaseModel
    model: str
    provider: str
    input_tokens: int
    output_tokens: int
    cached: bool


class LLMClient:
    def __init__(self, settings: Settings, providers: dict[str, Provider] | None = None,
                 cache: Cache | None = None, ledger: UsageLedger | None = None) -> None:
        self.settings = settings
        self.providers = providers or {"groq": GroqProvider(), "gemini": GeminiProvider(),
                                       "opencode": OpenCodeProvider(settings.opencode_max_calls)}
        self.pools = {name: KeyPool(name, settings.keys_for(name)) for name in self.providers}
        self.cache = cache if cache is not None else Cache(settings.cache_dir / "llm")
        self.ledger = ledger if ledger is not None else UsageLedger(settings.cache_dir / "usage.jsonl")
        self._sem = asyncio.Semaphore(settings.llm_concurrency)
        self.errors: list[str] = []  # last provider errors, for readiness and reports
        self.persist = True  # False for a visitor's own keys: nothing from that run is saved

    @property
    def has_keys(self) -> bool:
        return any(len(p) for p in self.pools.values())

    def chain(self, role: str) -> list[tuple[str, str]]:
        s = self.settings
        primary = getattr(s, f"model_{role}")
        if role == "vision":
            groq = [primary]
        else:
            groq = list(dict.fromkeys([primary, *GROQ_FALLBACKS]))
        steps = [("groq", m) for m in groq]
        gemini = [("gemini", m) for m in dict.fromkeys([s.gemini_model, *GEMINI_FALLBACKS])]
        # Vision goes to Gemini first: it reads artwork better and Groq's vision quota is small.
        ordered = gemini + steps if s.llm_provider == "gemini" or role == "vision" else steps + gemini
        local = [("opencode", s.opencode_model)]
        ordered = local + ordered if s.llm_provider == "opencode" else ordered + local
        return [(p, m) for p, m in ordered if p in self.pools and len(self.pools[p])]

    async def ask(self, role: str, system: str, user: str, schema: type[T], *, case_id: str = "", version: str = "1",
                  images: list[tuple[str, bytes]] | None = None, max_tokens: int = 2000,
                  only: tuple[str, str] | None = None) -> LLMAnswer:
        """``only`` pins one (provider, model), for second opinions."""
        images = images or []
        if only:
            chain = [only] if len(self.pools.get(only[0], ())) else []
        else:
            chain = self.chain(role)
        if not chain:
            raise LLMUnavailable("no API key configured")
        key = Cache.key(role, version, only[1] if only else getattr(self.settings, f"model_{role}"), system, user,
                        [hashlib.sha256(d).hexdigest() for _, d in images])
        hit = self.cache.get(key)
        if hit is not None:
            try:
                value = schema.model_validate(hit["value"])
            except ValidationError:
                pass
            else:
                self.ledger.add(case_id=case_id, role=role, provider=hit["provider"], model=hit["model"], cached=True,
                                input_tokens=0, output_tokens=0)
                return LLMAnswer(value, hit["model"], hit["provider"], 0, 0, True)
        last = "no model in the chain answered"
        for provider, model in chain:
            try:
                answer = await self._try_model(provider, model, role, system, user, schema, images, max_tokens, case_id)
            except (ProviderError, NoKeyAvailable, ValueError) as e:
                last = f"{provider}/{model}: {e}"
                self.errors = [*self.errors[-19:], last]
                log.warning("llm step failed: %s", last)
                continue
            self.cache.put(key, {"value": answer.value.model_dump(mode="json"), "model": model, "provider": provider})
            return answer
        raise LLMUnavailable(last)

    async def _try_model(self, provider: str, model: str, role: str, system: str, user: str, schema: type[T],
                         images: list[tuple[str, bytes]], max_tokens: int, case_id: str) -> LLMAnswer:
        pool = self.pools[provider]
        prompt, transient, invalid = user, 0, 0
        for _ in range(2 * len(pool) + 4):
            try:
                index, api_key = pool.acquire(model)
            except NoKeyAvailable as e:
                if e.wait_s is None or e.wait_s > self.settings.llm_max_wait_s:
                    raise
                await asyncio.sleep(e.wait_s + 0.5)
                continue
            try:
                async with self._sem:
                    res = await self.providers[provider].complete(api_key, model, system, prompt, images, max_tokens,
                                                                  self.settings.llm_timeout_s)
            except ProviderError as e:
                if e.kind == "rate_limit":
                    pool.cooldown(index, e.retry_after, model)
                    log.info("%s key #%d rate limited; rotating", provider, index + 1)
                elif e.kind == "auth":
                    pool.retire(index)
                    log.warning("%s key #%d rejected; retired", provider, index + 1)
                elif e.kind == "transient" and transient < 2:
                    transient += 1
                    await asyncio.sleep(0.5 * 2**transient)
                else:
                    raise
                continue
            self.ledger.add(case_id=case_id, role=role, provider=provider, model=model, cached=False, key_index=index + 1,
                            input_tokens=res.input_tokens, output_tokens=res.output_tokens)
            try:
                value = schema.model_validate(parse_json(res.text))
            except (ValueError, ValidationError) as e:
                invalid += 1
                if invalid > 1:
                    raise ValueError(f"invalid answer twice: {str(e)[:200]}") from None
                prompt = f"{user}\n\nYour last answer failed validation: {str(e)[:500]}\nReturn corrected JSON only."
                continue
            return LLMAnswer(value, model, provider, res.input_tokens, res.output_tokens, False)
        raise ProviderError("rate_limit", f"{provider}/{model}: still rate limited after {2 * len(pool) + 4} attempts")

    def status(self) -> dict:
        return {name: pool.status() for name, pool in self.pools.items()}
