"""Structured JSON logging with secret masking and UTF-8 output.

The Windows console defaults to cp1252, which crashes on Telugu, emoji or
en-dash text (analysis.md D19). ``force_utf8_stdio`` fixes that at startup.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import sys
from datetime import UTC, datetime

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)
case_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("case_id", default=None)
node_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("node", default=None)

_SECRET_PATTERNS = [
    re.compile(r"gsk_[A-Za-z0-9]{8,}"),  # Groq keys
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),  # Google keys
    re.compile(r"(?:sk-|AQ\.)[A-Za-z0-9_\-]{16,}"),  # generic sk- keys and newer Google keys
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}"),
    re.compile(r"(?i)(api[_-]?key|token|secret|password)(\"?\s*[:=]\s*\"?)([^\s\"',}]{6,})"),
]


def mask_secrets(text: str) -> str:
    """Replace anything that looks like a credential with a fixed marker."""
    if not text:
        return text
    out = text
    for pat in _SECRET_PATTERNS[:4]:
        out = pat.sub("[REDACTED]", out)
    out = _SECRET_PATTERNS[4].sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", out)
    return out


def force_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):  # stream already detached or not reconfigurable
                pass


class SecretMaskingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = mask_secrets(record.msg)
        if record.args:
            record.args = tuple(mask_secrets(a) if isinstance(a, str) else a for a in record.args)
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": mask_secrets(record.getMessage()),
        }
        for key, var in (("request_id", request_id_var), ("case_id", case_id_var), ("node", node_var)):
            val = var.get()
            if val:
                payload[key] = val
        extra = getattr(record, "extra_fields", None)
        if isinstance(extra, dict):
            payload.update({k: v for k, v in extra.items() if k not in payload})
        if record.exc_info:
            payload["exc"] = mask_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, default=str)


_configured = False


def setup_logging(level: str = "INFO") -> None:
    global _configured
    force_utf8_stdio()
    if _configured:
        return
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(SecretMaskingFilter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for noisy in ("httpx", "httpcore", "uvicorn.access"):
        logging.getLogger(noisy).setLevel("WARNING")
    _configured = True
