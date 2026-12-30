"""S0-MM23: load-time contract for the ``free_attack`` rider graph.

A ``free_attack`` rider grants another attack profile when its attack lands.
An edge to the same profile (or any cycle A -> B -> ... -> A) would let a
custom stat block chain unlimited zero-cost attacks, so the header graph must
be a DAG.  Target existence is checked by ``statblock_validation`` itself;
this module only answers whether following the riders can loop.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .primitives import CombatIntentError


def validate_free_attack_graph(
    attacks: list[dict[str, Any]], label: str,
) -> None:
    """Reject a self-referencing or cyclic ``free_attack`` rider graph."""

    edges: dict[str, list[str]] = {}
    for attack in attacks:
        if not isinstance(attack, Mapping):
            continue
        source = str(attack.get("id") or "")
        if not source:
            continue
        for rider in attack.get("riders") or []:
            if not isinstance(rider, Mapping):
                continue
            if str(rider.get("kind") or "") != "free_attack":
                continue
            target = str(rider.get("attack_id") or "")
            if target:
                edges.setdefault(source, []).append(target)
    state: dict[str, int] = {}

    def visit(node: str) -> None:
        state[node] = 1
        for nxt in edges.get(node, ()):
            mark = state.get(nxt, 0)
            if mark == 1:
                raise CombatIntentError(
                    f"{label} free_attack riders must not form a cycle"
                )
            if mark == 0:
                visit(nxt)
        state[node] = 2

    for node in edges:
        if state.get(node, 0) == 0:
            visit(node)
