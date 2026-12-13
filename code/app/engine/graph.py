"""Workflow graph (plan.md Phase 4.2).

Edges follow from names: a node that ``requires`` X depends on the node that
``provides`` X. Build-time validation rejects duplicate providers, missing
inputs and cycles. A node may carry a ``when`` condition over the state; a
skipped node provides ``None``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .node import Node

Condition = Callable[[dict[str, Any]], bool]


class GraphError(ValueError):
    pass


@dataclass
class Graph:
    name: str
    nodes: list[Node]
    inputs: tuple[str, ...] = ("case_id",)
    when: dict[str, Condition] = field(default_factory=dict)
    levels: list[list[Node]] = field(init=False, default_factory=list)

    def __post_init__(self) -> None:
        self.levels = self._validate()

    def _validate(self) -> list[list[Node]]:
        provider: dict[str, Node] = {}
        for n in self.nodes:
            if n.provides in provider or n.provides in self.inputs:
                raise GraphError(f"{n.provides!r} is provided twice")
            provider[n.provides] = n
        deps: dict[str, set[str]] = {}
        for n in self.nodes:
            missing = [r for r in n.requires if r not in provider and r not in self.inputs]
            if missing:
                raise GraphError(f"node {n.name!r} needs unwired input(s) {missing}")
            deps[n.name] = {provider[r].name for r in n.requires if r in provider}
        levels: list[list[Node]] = []
        done: set[str] = set()
        remaining = {n.name: n for n in self.nodes}
        while remaining:
            ready = [n for name, n in remaining.items() if deps[name] <= done]
            if not ready:
                raise GraphError(f"cycle among {sorted(remaining)}")
            levels.append(ready)
            for n in ready:
                done.add(n.name)
                del remaining[n.name]
        return levels

    def to_json(self) -> dict[str, Any]:
        provider = {n.provides: n.name for n in self.nodes}
        return {
            "name": self.name,
            "inputs": list(self.inputs),
            "nodes": [
                {"name": n.name, "kind": n.kind, "version": n.version, "requires": list(n.requires),
                 "provides": n.provides, "optional": n.optional, "conditional": n.name in self.when,
                 "level": next(i for i, lvl in enumerate(self.levels) if n in lvl)}
                for n in self.nodes
            ],
            "edges": [
                {"from": provider[r], "to": n.name, "value": r}
                for n in self.nodes for r in n.requires if r in provider
            ],
        }
