"""Application settings.

Every value can be overridden with an environment variable of the same name
(upper case) or a line in ``code/.env``. Secrets are read only from the
environment and are never logged or returned by the API.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

CODE_DIR = Path(__file__).resolve().parent.parent  # .../code
REPO_ROOT = CODE_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(CODE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        env_ignore_empty=True,
    )

    # Paths
    dataset_dir: Path = Field(default=REPO_ROOT / "dataset")
    output_path: Path = Field(default=REPO_ROOT / "output.csv")
    cache_dir: Path = Field(default=CODE_DIR / ".cache")
    runs_dir: Path = Field(default=CODE_DIR / "runs")
    traces_dir: Path = Field(default=CODE_DIR / "traces")

    # LLM (Phase 6). Off until the AI brain is integrated.
    llm_mode: Literal["off", "auto", "required"] = "off"
    llm_provider: Literal["groq", "gemini", "opencode", "fake"] = "groq"
    groq_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    groq_api_keys: SecretStr | None = None  # comma-separated, rotated on rate limit / rejection
    gemini_api_keys: SecretStr | None = None
    gemini_model: str = "gemini-2.5-flash"
    llm_timeout_s: float = Field(default=60.0, gt=0)
    llm_max_wait_s: float = Field(default=90.0, ge=0)  # longest wait for a rate-limited key
    model_reader: str = "openai/gpt-oss-120b"
    model_writer: str = "openai/gpt-oss-20b"
    model_vision: str = "qwen/qwen3.8-27b"
    model_judge: str = "openai/gpt-oss-120b"
    opencode_enabled: bool = False  # local testing only: route through the OpenCode CLI
    opencode_model: str = "opencode/mimo-v2.6-flash-free"
    opencode_max_calls: int = Field(default=40, ge=0)  # per process, to protect the account quota
    llm_writer: bool = False  # rewrite the template rationale with a model; off saves most tokens
    llm_concurrency: int = Field(default=4, ge=1, le=64)

    # Execution
    case_concurrency: int = Field(default=8, ge=1, le=64)
    case_timeout_s: float = Field(default=600.0, gt=0)  # includes waiting for a rate-limited key

    # Policy for an eligible scope whose max_spend_usd is NULL (plan.md O1).
    null_scope_cap_policy: Literal["uncapped", "unfunded"] = "uncapped"

    # Server security
    admin_token: SecretStr | None = None
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    plan_rate_limit_per_min: int = Field(default=60, ge=1)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, v: object) -> object:
        if v is None or v == "":
            return []
        if isinstance(v, str):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    def keys_for(self, provider: str) -> list[str]:
        """All configured keys for a provider, in order, without duplicates."""
        if provider == "opencode":  # no key: the CLI uses its own login
            return ["cli"] if self.opencode_enabled else []
        raw: list[str] = []
        for v in (getattr(self, f"{provider}_api_keys"), getattr(self, f"{provider}_api_key")):
            if v is not None:
                raw.extend(k.strip() for k in v.get_secret_value().split(",") if k.strip())
        return list(dict.fromkeys(raw))

    def public_dict(self) -> dict[str, object]:
        """Settings safe to expose (no secrets, no absolute local paths)."""
        return {
            "llm_mode": self.llm_mode,
            "llm_provider": self.llm_provider,
            "models": {
                "reader": self.model_reader,
                "writer": self.model_writer,
                "vision": self.model_vision,
                "judge": self.model_judge,
            },
            "case_concurrency": self.case_concurrency,
            "case_timeout_s": self.case_timeout_s,
            "null_scope_cap_policy": self.null_scope_cap_policy,
            "keys_configured": {"groq": len(self.keys_for("groq")), "gemini": len(self.keys_for("gemini"))},
            "admin_token_configured": self.admin_token is not None,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
