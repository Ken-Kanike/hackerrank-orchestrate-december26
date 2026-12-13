"""Node registry (plan.md Phase 4.5): name -> Node class."""

from __future__ import annotations

from .node import Node

_REGISTRY: dict[str, type[Node]] = {}


def register(cls: type[Node]) -> type[Node]:
    if cls.name in _REGISTRY and _REGISTRY[cls.name] is not cls:
        raise ValueError(f"duplicate node name {cls.name!r}")
    _REGISTRY[cls.name] = cls
    return cls


def get(name: str) -> type[Node]:
    return _REGISTRY[name]


def all_nodes() -> dict[str, type[Node]]:
    return dict(_REGISTRY)
