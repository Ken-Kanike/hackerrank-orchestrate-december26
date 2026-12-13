"""Node base class (plan.md Phase 4.1).

A node reads named values from the run state (``requires``), returns one
value stored under ``provides``, and is traced by the runner. Kinds: fact,
decision, ai, guard, io.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar, Literal

from .context import RunContext

Kind = Literal["fact", "decision", "ai", "guard", "io"]


class Node(ABC):
    name: ClassVar[str]
    version: ClassVar[str] = "1"
    kind: ClassVar[Kind] = "fact"
    requires: ClassVar[tuple[str, ...]] = ()
    provides: ClassVar[str]
    timeout_s: ClassVar[float] = 30.0
    retries: ClassVar[int] = 0
    optional: ClassVar[bool] = False

    @abstractmethod
    async def run(self, ctx: RunContext, **inputs: Any) -> Any: ...

    def fallback(self, ctx: RunContext, error: Exception, **inputs: Any) -> Any:
        """Value used when an optional node fails; ``None`` by default."""
        return None

    def digest(self, value: Any) -> Any:
        """Compact, JSON-safe summary of the output for the trace."""
        return type(value).__name__
