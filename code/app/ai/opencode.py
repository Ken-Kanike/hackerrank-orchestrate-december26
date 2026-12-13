"""OpenCode as a provider for local testing: same request shape as the key-based providers.

Each call runs ``opencode run`` in an empty sandbox with every tool denied, so
the model can only answer. The prompt goes through stdin and images through
temporary files. A call cap protects the account's quota; a quota or balance
refusal counts as a rate limit, so the router moves on to the next model.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .providers import Completion, ProviderError

_MODEL = re.compile(r"^[\w-]+/[\w./-]+$")
_REFUSAL = re.compile(r"usage limit|balance is empty|insufficient|quota|rate limit", re.I)
_MIME = {"image/jpeg": ".jpg", "image/png": ".png"}


def sandbox(model: str) -> Path:
    """An empty working directory outside the repository, with a no-tools agent."""
    root = Path(tempfile.gettempdir()) / "orchestrate-opencode"
    root.mkdir(exist_ok=True)
    config = {
        "$schema": "https://opencode.ai/config.json", "small_model": model, "share": "disabled", "autoupdate": False,
        "agent": {"infer": {"mode": "primary", "permission": {"*": "deny"}, "tools": {"*": False},
                            "prompt": "You are a JSON API. Follow the instructions in the message and reply with one JSON object only."}},
    }
    (root / "opencode.json").write_text(json.dumps(config), encoding="utf-8")
    return root


def executable() -> str | None:
    """The real binary. The Windows ``.cmd`` shim would pass arguments through ``cmd.exe``."""
    found = shutil.which("opencode")
    if found and found.lower().endswith(".cmd"):
        real = Path(found).parent / "node_modules" / "opencode-ai" / "bin" / "opencode.exe"
        if real.is_file():
            return str(real)
    return found


def parse_events(stdout: str) -> Completion:
    text, tokens_in, tokens_out = [], 0, 0
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        part = event.get("part") or {}
        if event.get("type") == "text":
            text.append(part.get("text", ""))
        elif event.get("type") == "step_finish":
            tokens = part.get("tokens") or {}
            tokens_in += int(tokens.get("input", 0))
            tokens_out += int(tokens.get("output", 0)) + int(tokens.get("reasoning", 0))
    return Completion("".join(text), tokens_in, tokens_out)


def _kill(proc: asyncio.subprocess.Process) -> None:
    """End the process we started, with its children (the CLI is a shim around a second binary)."""
    if proc.returncode is not None:
        return
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, check=False)  # noqa: S603, S607
    else:
        proc.kill()


class OpenCodeProvider:
    name = "opencode"

    def __init__(self, max_calls: int = 40) -> None:
        self.max_calls, self.calls = max_calls, 0

    async def complete(self, key: str, model: str, system: str, user: str, images: list[tuple[str, bytes]],
                       max_tokens: int, timeout_s: float) -> Completion:
        exe = executable()
        if exe is None:
            raise ProviderError("auth", "opencode CLI not found")
        if not _MODEL.match(model):
            raise ProviderError("model", "invalid model name")
        if self.calls >= self.max_calls:
            raise ProviderError("rate_limit", f"opencode call cap of {self.max_calls} reached", 86400)
        self.calls += 1
        root = sandbox(model)
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            args = [exe, "run", "--pure", "--agent", "infer", "--title", "infer", "-m", model, "--format", "json",
                    "--print-logs", "--log-level", "ERROR"]
            for n, (mime, data) in enumerate(images):
                path = Path(tmp) / f"image{n}{_MIME.get(mime, '.jpg')}"
                path.write_bytes(data)
                args += ["-f", str(path)]
            # opencode reads its directory from PWD, which would otherwise still point at our repository
            proc = await asyncio.create_subprocess_exec(*args, cwd=root, env={**os.environ, "PWD": str(root)},
                                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            errors: list[str] = []

            async def watch() -> None:  # the CLI retries refusals silently, so stop at the first one
                assert proc.stderr
                while line := await proc.stderr.readline():
                    msg = line.decode("utf-8", "replace")
                    if "AI_APICallError" in msg:
                        errors.append(msg[msg.index("AI_APICallError"):][:300])
                        _kill(proc)

            try:
                async with asyncio.timeout(timeout_s):
                    assert proc.stdin and proc.stdout
                    proc.stdin.write(f"{system}\n\n{user}\n".encode())
                    await proc.stdin.drain()
                    proc.stdin.close()
                    out, _ = await asyncio.gather(proc.stdout.read(), watch())
                    await proc.wait()
            except TimeoutError:
                raise ProviderError("transient", "opencode timed out") from None
            finally:
                _kill(proc)
        if errors:
            if _REFUSAL.search(errors[0]):
                raise ProviderError("rate_limit", errors[0], 3600)
            raise ProviderError("bad_request", errors[0])
        answer = parse_events(out.decode("utf-8", "replace"))
        if not answer.text:
            raise ProviderError("transient", f"opencode returned no text (exit {proc.returncode})")
        return answer
