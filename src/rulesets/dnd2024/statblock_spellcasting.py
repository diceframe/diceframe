"""Monster spellcasting action contract (MC-S0).

A stat block's ``Spellcasting`` action lives inside ``actions[]`` as
``kind: "spellcasting"``.  It names the casting ability, the printed save DC
and attack bonus (when the print carries them), and the full printed spell
list with each spell's per-day allowance.  Whether a listed spell is
deterministic today is a property of the spell catalog, not of this contract:
the complete list is stored so the GM sees what the monster prints, while
unimplemented spells are projected as ``not_automated``.

Validation here is shape-only and fails closed.  Spell ids must be bare
catalog slugs (``fireball``, never ``spell:fireball``) so the same value works
for content packs, the SRD catalog and module monsters.
"""

from __future__ import annotations

import re
from typing import Any

from .combat.primitives import (
    ACTION_COSTS,
    CombatIntentError,
    validate_statblock_text,
)
from .combat.validation_multiattack import validate_usage_limits
from .statblock_schema import ABILITY_SCORES

SPELLCASTING_ACTION_KEYS = frozenset({
    "id", "name", "kind", "description", "cost", "ability", "save_dc",
    "attack_bonus", "requires_components", "usage_limits", "spells",
})
SPELLCASTING_ENTRY_KEYS = frozenset({"spell", "slot_level", "usage_limits", "target_scope"})
SPELLCASTING_COSTS = frozenset({"action", "bonus_action"})
SPELLCASTING_MAX_SPELLS = 30
SPELL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_]{0,63}$")


def _integer_in_range(value: Any, minimum: int, maximum: int) -> bool:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and minimum <= value <= maximum
    )


def _validate_spell_entry(entry: Any, label: str, seen: set[str]) -> None:
    if not isinstance(entry, dict):
        raise CombatIntentError(f"{label} spell entry must be an object")
    unknown = set(entry) - SPELLCASTING_ENTRY_KEYS
    if unknown:
        raise CombatIntentError(f"{label} spell entry has unknown field(s)")
    spell = entry.get("spell")
    if not isinstance(spell, str) or SPELL_ID_RE.fullmatch(spell) is None:
        raise CombatIntentError(f"{label} spell id is invalid")
    if spell in seen:
        raise CombatIntentError(f"{label} spell id is duplicated")
    seen.add(spell)
    slot_level = entry.get("slot_level")
    if slot_level is not None and not _integer_in_range(slot_level, 1, 9):
        raise CombatIntentError(f"{label} spell slot_level is invalid")
    target_scope = entry.get("target_scope")
    if target_scope is not None and target_scope != "self":
        raise CombatIntentError(f"{label} spell target_scope is invalid")
    limits = entry.get("usage_limits")
    if limits is not None:
        # Per-spell usage in this slice is per-day only.  The action-level
        # allowance reuses the shared save-action validator, which also
        # accepts recharge; a per-spell recharge has no consumer yet.
        if not isinstance(limits, dict) or set(limits) != {"per_day"}:
            raise CombatIntentError(f"{label} spell usage_limits must name per_day")
        count = limits.get("per_day")
        if not _integer_in_range(count, 1, 10):
            raise CombatIntentError(f"{label} spell per_day limit is invalid")


def validate_spellcasting_action(action: dict[str, Any], label: str) -> None:
    """Validate one ``kind: "spellcasting"`` action row (fail closed)."""

    unknown = set(action) - SPELLCASTING_ACTION_KEYS
    if unknown:
        raise CombatIntentError(f"{label} spellcasting action has unknown field(s)")
    for field in ("name", "description"):
        if field in action:
            validate_statblock_text(action[field], f"{label} {field}")
    cost = action.get("cost")
    if cost is not None and (not isinstance(cost, str) or cost not in ACTION_COSTS):
        raise CombatIntentError(f"{label} spellcasting cost is invalid")
    ability = action.get("ability")
    if not isinstance(ability, str) or ability not in ABILITY_SCORES:
        raise CombatIntentError(f"{label} spellcasting ability is invalid")
    save_dc = action.get("save_dc")
    if save_dc is not None and not _integer_in_range(save_dc, 1, 30):
        raise CombatIntentError(f"{label} spellcasting save_dc is invalid")
    attack_bonus = action.get("attack_bonus")
    if attack_bonus is not None and not _integer_in_range(attack_bonus, -5, 20):
        raise CombatIntentError(f"{label} spellcasting attack_bonus is invalid")
    requires_components = action.get("requires_components")
    if requires_components is not None and not isinstance(requires_components, bool):
        raise CombatIntentError(f"{label} spellcasting requires_components must be a boolean")
    validate_usage_limits(action.get("usage_limits"), f"{label} spellcasting")
    spells = action.get("spells")
    if not isinstance(spells, list) or not 1 <= len(spells) <= SPELLCASTING_MAX_SPELLS:
        raise CombatIntentError(
            f"{label} spellcasting must list 1 to {SPELLCASTING_MAX_SPELLS} spells"
        )
    seen: set[str] = set()
    for entry in spells:
        _validate_spell_entry(entry, label, seen)
