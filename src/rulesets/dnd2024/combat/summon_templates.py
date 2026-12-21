"""Summon templates: catalog validation and per-slot stat block derivation.

A summon template is the declarative half of a ``summon_kind: "template"``
spell.  It answers every number the conjured creature needs as a linear
function of the spell slot (armor class, hit points, damage bonuses) plus the
stat block facts that do not scale (abilities, senses, immunities, action
shapes).  Derivation happens once, at cast time, and writes concrete numbers
into the event and the record; replay never recomputes a stat block from a
caster's sheet that may have changed since.

This module is pure: it reads a template dict and the caster's three spell
numbers, and returns a stat block dict in the same shape the combat engine
normalizes for enemies.  It never reads intent keys or combat state.  The
declarative half (catalog validation) lives in ``summon_declarations`` and
is re-exported here for the callers that already import this module.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from .catalog_errors import CombatCatalogError
from .primitives import DICE_RE, CombatIntentError
from .statblock import movement_budget
from .summon_declarations import (
    SUMMON_RESIST_TYPE,
    _is_int,
    template_needs_resist_type,
    validate_template,
    validate_template_catalog,
)
from .validation_multiattack import validate_multiattack_action, validate_save_action

__all__ = [
    "derive_template_statblock",
    "template_needs_resist_type",
    "validate_template",
    "validate_template_catalog",
]


def _linear_value(spec: Mapping[str, Any], slot_level: int, label: str) -> int:
    base = int(spec["base"])
    per_level = int(spec["per_level"])
    # `from_level` is the first slot level that receives an increment; the
    # base value is the value at the slot level right before it (so steed's
    # `from_level: 1` means "every slot increments", and dragon's
    # `from_level: 6` puts its printed 5th-level value at the base).
    start = int(spec.get("from_level", 1))
    if slot_level < start - 1:
        raise CombatCatalogError(
            f"{label} needs a spell slot of level {start - 1} or higher"
        )
    return base + per_level * (slot_level - start + 1)


def _resolve_damage_type(
    raw_type: str, resist_type: str, template: Mapping[str, Any], label: str,
) -> str:
    if raw_type == SUMMON_RESIST_TYPE:
        if resist_type not in (template.get("resist_damage_types") or []):
            raise CombatCatalogError(
                f"{label} resist_type must be one of the template's resistances"
            )
        return resist_type
    return raw_type


def _resolve_speeds(template: Mapping[str, Any], slot_level: int) -> dict[str, int]:
    speeds: dict[str, int] = {}
    for key, value in (template.get("speeds") or {}).items():
        if isinstance(value, Mapping):
            if slot_level >= int(value.get("min_slot_level", 1)):
                speeds[key] = int(value["feet"])
        else:
            speeds[key] = int(value)
    return speeds


def _derive_attacks(
    template: Mapping[str, Any], *, slot_level: int, caster: Mapping[str, Any],
    creature_type: str, resist_type: str, label: str,
) -> list[dict[str, Any]]:
    bonus = int(caster["spell_attack_bonus"])
    attacks: list[dict[str, Any]] = []
    for raw in template.get("attacks") or []:
        reach = int(raw["reach_ft"])
        parts: list[dict[str, str]] = []
        for part in raw["damage"]:
            dice = str(part["dice"])
            total = int(part.get("flat", 0) or 0) + int(part.get("plus_slot_level", 0) or 0) * slot_level
            formula = f"{dice}+{total}" if total else dice
            if "+" in dice or "-" in dice or DICE_RE.fullmatch(formula) is None:
                raise CombatCatalogError(f"{label} derived damage formula is invalid: {formula}")
            declared_type = part.get("type")
            if declared_type is None:
                declared_type = str((part.get("type_by_creature_type") or {})[creature_type])
            damage_type = _resolve_damage_type(str(declared_type), resist_type, template, label)
            parts.append({"dice": formula, "type": damage_type})
        description = (
            f"Melee Attack Roll: +{bonus}, reach {reach} ft. "
            + " ".join(f"{item['dice']} {item['type']} damage." for item in parts)
        )
        attacks.append({
            "id": str(raw["id"]), "name": str(raw["name"]),
            "description": description, "attack_bonus": bonus,
            "damage": parts, "range": reach, "long_range": reach,
        })
    return attacks


def _part_count(raw: Any, slot_level: int, label: str) -> int:
    if isinstance(raw, Mapping):
        count = int(slot_level) // 2
        if count < 1:
            raise CombatCatalogError(
                f"{label} needs a spell slot high enough for at least one attack"
            )
        return count
    return int(raw)


def _derive_actions(
    template: Mapping[str, Any], *, slot_level: int, caster: Mapping[str, Any],
    resist_type: str, label: str, attack_ids: set[str],
) -> list[dict[str, Any]]:
    attacks_by_id = {str(item["id"]): item for item in template.get("attacks") or []}
    actions_by_id = {str(item["id"]): item for item in template.get("actions") or []}
    derived: list[dict[str, Any]] = []
    for raw in template.get("actions") or []:
        action_id = str(raw["id"])
        if str(raw["kind"]) == "multiattack":
            combo: list[dict[str, Any]] = []
            phrases: list[str] = []
            for part in raw["parts"]:
                count = _part_count(part["count"], slot_level, f"{label} {action_id}")
                if "attack_id" in part:
                    target = attacks_by_id[str(part["attack_id"])]
                    combo.append({"attack_id": str(part["attack_id"]), "count": count})
                    phrases.append(f"{count} {target['name']}")
                else:
                    target = actions_by_id[str(part["action_id"])]
                    combo.append({"action_id": str(part["action_id"]), "count": count})
                    phrases.append(
                        f"{target['name']}" if count == 1 else f"{count} uses of {target['name']}"
                    )
            derived.append({
                "id": action_id, "name": str(raw["name"]), "kind": "multiattack",
                "combo": combo, "description": "Makes " + " and ".join(phrases) + ".",
            })
            continue
        ability = str(raw["ability"])
        dc = int(caster["spell_save_dc"])
        damage = raw["damage"]
        dice = str(damage["dice"])
        damage_type = _resolve_damage_type(
            str(damage["type"]), resist_type, template, label,
        )
        area = raw.get("area") or {}
        area_text = ""
        if area:
            area_text = f", {int(area['size_ft'])}-foot {area['shape']}"
        description = (
            f"{ability.upper()} Saving Throw: DC {dc}{area_text}. "
            f"Failure: {dice} {damage_type} damage. Success: Half damage."
        )
        # `area` stays in the template and the description; the derived action
        # omits the key because `validate_multiattack_action` refuses an area
        # save action as a Multiattack part (A7: one target cannot deliver an
        # area).  Multiattack therefore resolves the breath against its one
        # chosen target, which is the same simplification GAP-40 records.
        derived.append({
            "id": action_id, "name": str(raw["name"]), "kind": "save_action",
            "ability": ability, "dc": dc,
            "on_fail": [{"damage": [{"dice": dice, "type": damage_type}]}],
            "on_success": [{
                "damage": [{"dice": dice, "type": damage_type, "half": True}],
            }],
            "description": description,
        })
    save_actions = {
        str(item["id"]).lower(): item for item in derived
        if str(item["kind"]) == "save_action"
    }
    for action in derived:
        try:
            if str(action["kind"]) == "multiattack":
                validate_multiattack_action(
                    action, f"{label} {action['id']}", attack_ids, save_actions,
                )
            else:
                validate_save_action(action, f"{label} {action['id']}")
        except CombatIntentError as exc:
            raise CombatCatalogError(str(exc)) from None
    return derived


def derive_template_statblock(
    template: Mapping[str, Any], *, slot_level: int, caster: Mapping[str, Any],
    creature_type: str, resist_type: str = "",
) -> dict[str, Any]:
    """One template + one slot level + one caster -> a concrete stat block."""

    label = f"summon template {template.get('id') or '?'}"
    if str(creature_type) not in (template.get("creature_types") or []):
        raise CombatCatalogError(f"{label} cannot be summoned as {creature_type}")
    if _is_int(slot_level) is False or int(slot_level) < 1:
        raise CombatCatalogError(f"{label} needs a positive spell slot level")
    slot_level = int(slot_level)
    for key in ("spell_attack_bonus", "spell_save_dc", "proficiency_bonus"):
        value = caster.get(key)
        if not _is_int(value) or value <= 0:
            raise CombatCatalogError(f"{label} needs a positive caster {key}")
    armor_class = _linear_value(template["armor_class"], slot_level, f"{label} armor_class")
    hp = _linear_value(template["hp"], slot_level, f"{label} hp")
    if armor_class < 1 or hp < 1:
        raise CombatCatalogError(f"{label} derived armor class or hit points is not positive")
    speeds = _resolve_speeds(template, slot_level)
    attacks = _derive_attacks(
        template, slot_level=slot_level, caster=caster,
        creature_type=str(creature_type), resist_type=str(resist_type or ""), label=label,
    )
    actions = _derive_actions(
        template, slot_level=slot_level, caster=caster,
        resist_type=str(resist_type or ""), label=label,
        attack_ids={str(item["id"]) for item in attacks},
    )
    senses = deepcopy(template.get("senses") or {})
    return {
        "name": str(template["name"]),
        "size": str(template["size"]),
        "creature_type": str(creature_type),
        "subtype": "",
        "armor_class": armor_class,
        "hp": hp,
        "max_hp": hp,
        "hit_dice": f"{slot_level}d{int(template['hp']['hit_die'])}",
        "speeds": speeds,
        "speed": movement_budget(speeds),
        "abilities": deepcopy(template["abilities"]),
        "saving_throws": deepcopy(template.get("saving_throws") or {}),
        "skills": deepcopy(template.get("skills") or {}),
        "passive_perception": int(senses.get("passive_perception", 0) or 0),
        "senses": senses,
        "languages": list(template.get("languages") or []),
        "resist_damage_types": list(template.get("resist_damage_types") or []),
        "immune_damage_types": list(template.get("immune_damage_types") or []),
        "vulnerable_damage_types": [],
        "condition_immunities": list(template.get("condition_immunities") or []),
        "cr": "",
        "xp": 0,
        "proficiency_bonus": int(caster["proficiency_bonus"]),
        "attacks": attacks,
        "actions": actions,
        "traits": [],
        "counterspell_dc": 0,
    }
