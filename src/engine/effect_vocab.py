"""Neutral effect operation vocabulary (ADR-0019 §3.6).

Single source of truth for the closed set of effect ``op`` names shared by
ruleset bundles (``src.rulesets.bundle``) and sandboxed mechanics envelopes
(``src.plugin_host.mechanics``).  The vocabulary is ruleset-neutral; which
operations a bound runtime actually executes is declared by that runtime's
enabled subset matrix, never by narrowing this set for legacy bundle loading.

``EFFECT_OPS`` is the canonical name.  ``bundle.ALLOWED_EFFECT_OPS`` is kept as
an alias so existing callers and tests do not change behaviour.

Owner hints classify each op for the mechanics enable matrix:

- ``neutral``: parameter shape is not bound to one ruleset's concepts.
- ``dnd2024``: the op's parameters mirror dnd2024 combat/character concepts
  (``force_save``, ``make_attack``, ``set_concentration``, ``grant_action``,
  ``grant_reaction``); another runtime may interpret it differently or leave it
  disabled.  The hint never rejects the op in bundle validation.
"""

from __future__ import annotations

from collections.abc import Mapping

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

#: Ops whose parameter semantics mirror dnd2024 runtime concepts.
DND2024_BOUND_EFFECT_OPS = frozenset({
    "force_save",
    "make_attack",
    "set_concentration",
    "grant_action",
    "grant_reaction",
})

#: Ops not bound to one ruleset's shape.
NEUTRAL_EFFECT_OPS = EFFECT_OPS - DND2024_BOUND_EFFECT_OPS

#: Owner hint per op (``neutral`` or ``dnd2024``); only an enable-matrix input.
EFFECT_OP_OWNER_HINTS: Mapping[str, str] = {
    op: ("dnd2024" if op in DND2024_BOUND_EFFECT_OPS else "neutral")
    for op in sorted(EFFECT_OPS)
}


def is_effect_op(op: object) -> bool:
    """Return whether ``op`` is a member of the closed effect vocabulary."""

    return isinstance(op, str) and op in EFFECT_OPS


def effect_op_owner_hint(op: str) -> str:
    """Return the owner hint for a known op; unknown ops fail closed."""

    if op not in EFFECT_OPS:
        raise ValueError(f"unknown effect op: {op!r}")
    return EFFECT_OP_OWNER_HINTS[op]


__all__ = [
    "DND2024_BOUND_EFFECT_OPS",
    "EFFECT_OP_OWNER_HINTS",
    "EFFECT_OPS",
    "NEUTRAL_EFFECT_OPS",
    "effect_op_owner_hint",
    "is_effect_op",
]
