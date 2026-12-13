"""Phase 0: settings and secret masking."""

from __future__ import annotations

import json
import logging

import pytest

from app.config import Settings
from app.logging_setup import JsonFormatter, SecretMaskingFilter, mask_secrets

pytestmark = pytest.mark.unit


def test_defaults_and_cors_split(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ORIGINS", "http://a.test, http://b.test")
    monkeypatch.setenv("LLM_MODE", "")
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.cors_origins == ["http://a.test", "http://b.test"]
    assert s.llm_mode == "off"
    assert s.dataset_dir.is_dir()


def test_public_dict_hides_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_abcdefghijklmnopqrstuvwxyz123456")
    monkeypatch.setenv("ADMIN_TOKEN", "super-secret-token-value")
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    dumped = json.dumps(s.public_dict(), default=str)
    assert "gsk_abcdefghijklmnop" not in dumped
    assert "super-secret-token-value" not in dumped


@pytest.mark.parametrize(
    "raw",
    [
        "key gsk_abcdefghijklmnopqrstuvwxyz123456 end",
        "AIzaSyA-abcdefghijklmnopqrstuvwxyz12345",
        "Authorization: Bearer abc.def.ghi-jkl",
        "api_key=sk-abcdefghijklmnopqrstuvwx",
        "token=0123456789abcdef0123",
    ],
)
def test_mask_secrets(raw: str) -> None:
    masked = mask_secrets(raw)
    for secret in ("abcdefghijklmnop", "abc.def.ghi", "0123456789abcdef"):
        assert secret not in masked


def test_logging_filter_masks_records() -> None:
    rec = logging.LogRecord("t", logging.INFO, __file__, 1, "using %s", ("gsk_abcdefghijklmnopqrstuvwxyz123456",), None)
    SecretMaskingFilter().filter(rec)
    out = JsonFormatter().format(rec)
    assert "gsk_abcdefghijklmnop" not in out
    assert json.loads(out)["msg"].startswith("using")
