"""Legendary action contract for D&D 2024 monster stat blocks.

``legendary_actions[]`` is a top-level stat-block container, not a kind inside
``actions[]``: legendary actions never spend the action, Bonus Action or
Reaction economy, and their uses reset at the owner's own turn start.  Keeping
them in their own field keeps the ordinary action economy from seeing them.

Validation is shape-only and fails closed.  An attack option may only name
attack profiles that exist on the same stat block; a save option reuses the
shared ``validate_save_action`` implementation instead of carrying a second
copy of the outcome rules; a spellcasting option carries the casting numbers it
prints and a bare spell slug.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from typing import Any, TypeGuard

from .combat.primitives import (
    CombatIntentError,
    validate_statblock_text,
)
from .combat.validation_multiattack import validate_save_action
from .statblock_schema import ABILITY_SCORES

LEGENDARY_ACTIONS_MAX = 12
LEGENDARY_ACTION_COST_MAX = 3
LEGENDARY_ACTION_USES_MAX = 9
LEGENDARY_ATTACK_IDS_MAX = 4
LEGENDARY_TELEPORT_MAX_FT = 120

LEGENDARY_ACTION_KEYS = frozenset({
    "id", "name", "cost", "option_limit", "description", "effect",
})
LEGENDARY_OPTION_LIMITS = frozenset({None, "until_owner_turn_start"})
LEGENDARY_EFFECT_KINDS = frozenset({
    "attack", "save_action", "spellcasting", "not_automated",
})
ATTACK_EFFECT_KEYS = frozenset({"kind", "attack_ids", "displacement"})
SAVE_ACTION_EFFECT_KEYS = frozenset({
    "kind", "ability", "dc", "on_fail", "on_success", "area",
    "max_target_size", "range_ft", "requires_sight",
})
SPELLCASTING_EFFECT_KEYS = frozenset({
    "kind", "spell", "slot_level", "ability", "save_dc", "attack_bonus",
    "requires_components",
    # S0-MM14 C3：Cloaked Flight 先给自己施法再飞半速。`target_scope` 只
    # 接受 self（法术打自己）；`displacement` 复用攻击选项的位移形状。
    "target_scope", "displacement",
})
SPELLCASTING_REQUIRED_KEYS = frozenset({"spell", "ability"})
NOT_AUTOMATED_KEYS = frozenset({"kind"})

_ID_RE = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
_SPELL_ID_RE = re.compile(r"[a-z0-9][a-z0-9_]{0,63}")
_ATTACK_IDS_RE = re.compile(r".+")


def _is_int(value: Any) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_displacement(value: Any, label: str) -> None:
    if not isinstance(value, dict):
        raise CombatIntentError(f"{label} displacement must be an object")
    kind = str(value.get("kind") or "")
    if kind == "move":
        if set(value) != {"kind", "fraction", "provokes"}:
            raise CombatIntentError(f"{label} move displacement has unknown or missing field(s)")
        if value.get("fraction") != "half":
            raise CombatIntentError(f"{label} move displacement fraction must be half")
        if not isinstance(value.get("provokes"), bool):
            raise CombatIntentError(f"{label} move displacement provokes must be a boolean")
        return
    if kind == "teleport":
        if set(value) != {"kind", "up_to_ft"}:
            raise CombatIntentError(f"{label} teleport displacement has unknown or missing field(s)")
        distance = value.get("up_to_ft")
        if not _is_int(distance) or not 1 <= distance <= LEGENDARY_TELEPORT_MAX_FT:
            raise CombatIntentError(f"{label} teleport displacement up_to_ft is invalid")
        return
    raise CombatIntentError(f"{label} displacement kind is not supported")


def _validate_attack_effect(
    effect: dict[str, Any], label: str, attack_ids: Collection[str],
) -> None:
    unknown = sorted(set(effect) - ATTACK_EFFECT_KEYS)
    if unknown:
        raise CombatIntentError(f"{label} attack effect has unknown field(s): {', '.join(unknown)}")
    ids = effect.get("attack_ids")
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= LEGENDARY_ATTACK_IDS_MAX
        or any(not isinstance(item, str) or not _ATTACK_IDS_RE.fullmatch(item) for item in ids)
        or len(set(ids)) != len(ids)
    ):
        raise CombatIntentError(f"{label} attack_ids must list 1 to 4 distinct attack ids")
    for attack_id in ids:
        if attack_id not in attack_ids:
            raise CombatIntentError(
                f"{label} attack id {attack_id!r} does not exist on this enemy"
            )
    displacement = effect.get("displacement")
    if displacement is not None:
        _validate_displacement(displacement, label)


def _validate_save_effect(effect: dict[str, Any], label: str) -> None:
    unknown = sorted(set(effect) - SAVE_ACTION_EFFECT_KEYS)
    if unknown:
        raise CombatIntentError(f"{label} save action effect has unknown field(s): {', '.join(unknown)}")
    validate_save_action(effect, f"{label} legendary save action")


def _validate_spellcasting_effect(effect: dict[str, Any], label: str) -> None:
    unknown = sorted(set(effect) - SPELLCASTING_EFFECT_KEYS)
    if unknown:
        raise CombatIntentError(
            f"{label} spellcasting effect has unknown field(s): {', '.join(unknown)}"
        )
    missing = sorted(SPELLCASTING_REQUIRED_KEYS - set(effect))
    if missing:
        raise CombatIntentError(
            f"{label} spellcasting effect is missing: {', '.join(missing)}"
        )
    spell = effect.get("spell")
    if not isinstance(spell, str) or _SPELL_ID_RE.fullmatch(spell) is None:
        raise CombatIntentError(f"{label} spellcasting spell must be a bare spell slug")
    ability = effect.get("ability")
    if not isinstance(ability, str) or ability not in ABILITY_SCORES:
        raise CombatIntentError(f"{label} spellcasting ability is invalid")
    slot_level = effect.get("slot_level")
    if slot_level is not None and (not _is_int(slot_level) or not 1 <= slot_level <= 9):
        raise CombatIntentError(f"{label} spellcasting slot_level is invalid")
    save_dc = effect.get("save_dc")
    if save_dc is not None and (not _is_int(save_dc) or not 1 <= save_dc <= 30):
        raise CombatIntentError(f"{label} spellcasting save_dc is invalid")
    attack_bonus = effect.get("attack_bonus")
    if attack_bonus is not None and (
        not _is_int(attack_bonus) or not -5 <= attack_bonus <= 20
    ):
        raise CombatIntentError(f"{label} spellcasting attack_bonus is invalid")
    requires = effect.get("requires_components")
    if requires is not None and not isinstance(requires, bool):
        raise CombatIntentError(f"{label} spellcasting requires_components must be a boolean")
    target_scope = effect.get("target_scope")
    if target_scope is not None and target_scope != "self":
        raise CombatIntentError(f"{label} spellcasting target_scope must be self")
    displacement = effect.get("displacement")
    if displacement is not None:
        _validate_displacement(displacement, label)


def validate_legendary_action_effect(
    effect: Any, label: str, attack_ids: Collection[str],
) -> None:
    if not isinstance(effect, dict):
        raise CombatIntentError(f"{label} effect must be an object")
    kind = effect.get("kind")
    if not isinstance(kind, str) or kind not in LEGENDARY_EFFECT_KINDS:
        raise CombatIntentError(f"{label} effect kind is not supported")
    if kind == "attack":
        _validate_attack_effect(effect, label, attack_ids)
        return
    if kind == "save_action":
        _validate_save_effect(effect, label)
        return
    if kind == "spellcasting":
        _validate_spellcasting_effect(effect, label)
        return
    if set(effect) != NOT_AUTOMATED_KEYS:
        raise CombatIntentError(f"{label} not_automated effect must not carry extra fields")


def validate_legendary_actions(
    enemy: dict[str, Any], label: str, attack_ids: Collection[str],
) -> None:
    """Validate a stat block's ``legendary_actions`` and uses pool."""

    if "legendary_actions" not in enemy:
        if "legendary_action_uses" in enemy:
            raise CombatIntentError(
                f"{label} legendary_action_uses requires legendary_actions"
            )
        return
    raw = enemy.get("legendary_actions")
    if not isinstance(raw, list) or not 0 <= len(raw) <= LEGENDARY_ACTIONS_MAX:
        raise CombatIntentError(
            f"{label} legendary_actions must list 0 to {LEGENDARY_ACTIONS_MAX} entries"
        )
    if not raw:
        if "legendary_action_uses" in enemy:
            raise CombatIntentError(
                f"{label} legendary_action_uses requires legendary_actions"
            )
        return
    uses = enemy.get("legendary_action_uses")
    if not _is_int(uses) or not 1 <= uses <= LEGENDARY_ACTION_USES_MAX:
        raise CombatIntentError(
            f"{label} legendary_action_uses must be an integer from 1 to {LEGENDARY_ACTION_USES_MAX}"
        )
    seen: set[str] = set()
    for index, row in enumerate(raw):
        row_label = f"{label} legendary_actions[{index}]"
        if not isinstance(row, dict):
            raise CombatIntentError(f"{row_label} must be an object")
        unknown = sorted(set(row) - LEGENDARY_ACTION_KEYS)
        if unknown:
            raise CombatIntentError(
                f"{row_label} has unknown field(s): {', '.join(unknown)}"
            )
        option_id = row.get("id")
        if (
            not isinstance(option_id, str)
            or _ID_RE.fullmatch(option_id) is None
            or option_id in seen
        ):
            raise CombatIntentError(f"{row_label} id is invalid or duplicated")
        seen.add(option_id)
        validate_statblock_text(row.get("name"), f"{row_label} name")
        validate_statblock_text(row.get("description"), f"{row_label} description")
        cost = row.get("cost")
        if not _is_int(cost) or not 1 <= cost <= LEGENDARY_ACTION_COST_MAX:
            raise CombatIntentError(
                f"{row_label} cost must be an integer from 1 to {LEGENDARY_ACTION_COST_MAX}"
            )
        limit = row.get("option_limit")
        if limit not in LEGENDARY_OPTION_LIMITS:
            raise CombatIntentError(f"{row_label} option_limit is invalid")
        if "effect" not in row:
            raise CombatIntentError(f"{row_label} requires an effect")
        validate_legendary_action_effect(row["effect"], row_label, attack_ids)
