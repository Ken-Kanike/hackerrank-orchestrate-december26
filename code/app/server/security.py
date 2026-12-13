"""Admin token and a per-IP rate limit (plan.md Phase 5.4)."""

from __future__ import annotations

import hmac
import time
from collections import defaultdict, deque

from fastapi import Request

from .errors import ApiError


def require_admin(request: Request) -> None:
    """Bearer ADMIN_TOKEN for costly writes.

    With no token configured, writes pass only when the app was built with
    ``local_writes=True`` (the in-process client of code/main.py and tests).
    Client addresses are never trusted for this: a proxy can make them loopback.
    """
    token = request.app.state.settings.admin_token
    if token is None:
        if request.app.state.local_writes:
            return
        raise ApiError(401, "unauthorized", "ADMIN_TOKEN is not configured; writes are disabled")
    auth = request.headers.get("authorization", "")
    given = auth[7:] if auth.lower().startswith("bearer ") else ""
    if not given or not hmac.compare_digest(given.encode(), token.get_secret_value().encode()):
        raise ApiError(401, "unauthorized", "missing or invalid bearer token")


class RateLimiter:
    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_minute:
            raise ApiError(429, "rate_limited", f"more than {self.per_minute} requests per minute")
        q.append(now)
