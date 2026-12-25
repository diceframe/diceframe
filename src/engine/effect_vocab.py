"""Neutral effect operation vocabulary (ADR-0019 §3.6).

Single source of truth for the closed set of effect ``op`` names shared by
ruleset bundles (``src.rulesets.bundle``) and sandboxed mechanics envelopes
(``src.plugin_host.mechanics``).  The vocabulary is ruleset-neutral; which
operations a bound runtime actually executes is declared by that runtime's
enabled subset matrix, never by narrowing this set for legacy bundle loading.

``EFFECT_OPS`` is the canonical name.  ``bundle.ALLOWED_EFFECT_OPS`` is kept as
an alias so existing callers and tests do not change behaviour.

Scopes classify each op for the mechanics enable matrix:

- ``neutral``: parameter shape is not bound to one ruleset's concepts.
- ``ruleset``: parameter shape depends on the owning ruleset runtime's
  combat/action concepts (``force_save``, ``make_attack``,
  ``set_concentration``, ``grant_action``, ``grant_reaction``); each runtime
  decides whether to enable or leave it disabled.  The scope never rejects the
  op in bundle validation.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

EFFECT_OPS = frozenset({
    "grant_proficiency",
    "grant_language",
    "grant_item",
    "modify_ability",
    "modify_derived_stat",
    "add_resource",
    "consume_resource",
    "restore_resource",
    "apply_condition",
    "remove_condition",
    "deal_damage",
    "heal",
    "force_save",
    "make_attack",
    "set_concentration",
    "grant_action",
    "grant_reaction",
})

#: Ops whose parameter semantics are defined by the owning ruleset runtime.
RULESET_BOUND_EFFECT_OPS = frozenset({
    "force_save",
    "make_attack",
    "set_concentration",
    "grant_action",
    "grant_reaction",
})

#: Ops not bound to one ruleset's shape.
NEUTRAL_EFFECT_OPS = EFFECT_OPS - RULESET_BOUND_EFFECT_OPS

#: Scope per op (``neutral`` or ``ruleset``); only an enable-matrix input.
EFFECT_OP_SCOPES: Mapping[str, str] = MappingProxyType({
    op: ("ruleset" if op in RULESET_BOUND_EFFECT_OPS else "neutral")
    for op in sorted(EFFECT_OPS)
})


def is_effect_op(op: object) -> bool:
    """Return whether ``op`` is a member of the closed effect vocabulary."""

    return isinstance(op, str) and op in EFFECT_OPS


def effect_op_scope(op: str) -> str:
    """Return the scope for a known op; unknown ops fail closed."""

    if op not in EFFECT_OPS:
        raise ValueError(f"unknown effect op: {op!r}")
    return EFFECT_OP_SCOPES[op]


__all__ = [
    "EFFECT_OPS",
    "EFFECT_OP_SCOPES",
    "NEUTRAL_EFFECT_OPS",
    "RULESET_BOUND_EFFECT_OPS",
    "effect_op_scope",
    "is_effect_op",
]
