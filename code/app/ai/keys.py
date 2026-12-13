"""API key pool: rotate to the next key when one is rate limited, exhausted or rejected.

A rate-limited key cools down for the server's ``retry-after`` (default 60 s), for
that model only: provider quotas are counted per model.
A rejected key (401/403, invalid, expired) is retired for the process. Keys are
never logged; only their index is.
"""

from __future__ import annotations

import time
from collections.abc import Callable


class NoKeyAvailable(RuntimeError):
    def __init__(self, provider: str, wait_s: float | None) -> None:
        msg = f"{provider}: no usable API key" + (f" (next free in {wait_s:.0f}s)" if wait_s is not None else "")
        super().__init__(msg)
        self.wait_s = wait_s  # None = every key retired or none configured


class KeyPool:
    def __init__(self, provider: str, keys: list[str], clock: Callable[[], float] = time.monotonic) -> None:
        self.provider, self._keys, self._clock = provider, list(keys), clock
        self._cool: dict[tuple[int, str], float] = {}
        self._dead: set[int] = set()
        self._pos = 0

    def __len__(self) -> int:
        return len(self._keys)

    def acquire(self, model: str = "") -> tuple[int, str]:
        """Next usable key, round robin, skipping cooling and retired ones."""
        now = self._clock()
        for step in range(len(self._keys)):
            i = (self._pos + step) % len(self._keys)
            if i in self._dead or self._cool.get((i, model), 0.0) > now:
                continue
            self._pos = (i + 1) % len(self._keys)
            return i, self._keys[i]
        live = [t - now for (i, m), t in self._cool.items() if m == model and i not in self._dead]
        raise NoKeyAvailable(self.provider, max(0.0, min(live)) if live else None)

    def cooldown(self, index: int, seconds: float | None, model: str = "") -> None:
        self._cool[index, model] = self._clock() + max(1.0, seconds if seconds is not None else 60.0)

    def retire(self, index: int) -> None:
        self._dead.add(index)

    def status(self) -> dict[str, int]:
        now = self._clock()
        cooling = len({i for (i, _m), t in self._cool.items() if t > now and i not in self._dead})
        return {"total": len(self._keys), "retired": len(self._dead), "cooling": cooling,
                "ready": len(self._keys) - len(self._dead) - cooling}
