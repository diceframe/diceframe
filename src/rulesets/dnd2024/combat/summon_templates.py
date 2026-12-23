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

#: English wording for each condition duration a derived save action may name.
RIDER_DURATION_PHRASES = {
    "attacker_next_turn_start": "until the start of the attacker's next turn",
    "attacker_next_turn_end": "until the end of the attacker's next turn",
    "target_turn_start": "until the start of the target's next turn",
    "target_turn_end": "until the end of the target's next turn",
    "until_stand": "until the target stands up",
    "combat": "until the combat ends",
}


def _visible_in_form(entry: Mapping[str, Any], form_id: str) -> bool:
    """Whether one template entry exists in the chosen form."""

    tag = entry.get("forms")
    return tag is None or form_id in tag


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


def _resolve_speeds(
    template: Mapping[str, Any], slot_level: int, form_id: str,
) -> dict[str, int]:
    speeds: dict[str, int] = {}
    for key, value in (template.get("speeds") or {}).items():
        if isinstance(value, Mapping):
            if (
                slot_level >= int(value.get("min_slot_level", 1))
                and _visible_in_form(value, form_id)
            ):
                speeds[key] = int(value["feet"])
        else:
            speeds[key] = int(value)
    return speeds


def _derive_attacks(
    template: Mapping[str, Any], *, slot_level: int, caster: Mapping[str, Any],
    creature_type: str, resist_type: str, label: str, form_id: str,
) -> list[dict[str, Any]]:
    bonus = int(caster["spell_attack_bonus"])
    attacks: list[dict[str, Any]] = []
    for raw in template.get("attacks") or []:
        if not _visible_in_form(raw, form_id):
            continue
        kind = str(raw["kind"])
        distance_key = "reach_ft" if kind == "melee" else "range_ft"
        distance = int(raw[distance_key])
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
        if kind == "melee":
            prefix = f"Melee Attack Roll: +{bonus}, reach {distance} ft. "
        else:
            prefix = f"Ranged Attack Roll: +{bonus}, range {distance} ft. "
        description = prefix + " ".join(
            f"{item['dice']} {item['type']} damage." for item in parts
        )
        attack: dict[str, Any] = {
            "id": str(raw["id"]), "name": str(raw["name"]),
            "description": description, "attack_bonus": bonus,
            "damage": parts, "range": distance, "long_range": distance,
        }
        if raw.get("riders"):
            attack["riders"] = deepcopy(raw["riders"])
        attacks.append(attack)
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


def _condition_save_action(
    raw: Mapping[str, Any], *, action_id: str, ability: str, dc: int, label: str,
) -> dict[str, Any]:
    condition = raw["condition"]
    code = str(condition["condition"])
    duration = str(condition["duration"])
    action: dict[str, Any] = {
        "id": action_id, "name": str(raw["name"]), "kind": "save_action",
        "ability": ability, "dc": dc,
        "on_fail": [{"condition": code, "duration": duration}],
    }
    if "cost" in raw:
        action["cost"] = str(raw["cost"])
    if "range_ft" in raw:
        action["range_ft"] = int(raw["range_ft"])
    if "requires_sight" in raw:
        action["requires_sight"] = bool(raw["requires_sight"])
    phrase = RIDER_DURATION_PHRASES.get(duration)
    if phrase is None:
        raise CombatCatalogError(f"{label} {action_id} condition duration is invalid")
    contact = ""
    if "range_ft" in raw:
        contact = f", one creature within {int(raw['range_ft'])} ft"
    action["description"] = (
        f"{ability.upper()} Saving Throw: DC {dc}{contact}. "
        f"Failure: The target has the {code.replace('_', ' ').title()} condition {phrase}."
    )
    return action


def _derive_actions(
    template: Mapping[str, Any], *, slot_level: int, caster: Mapping[str, Any],
    resist_type: str, label: str, attack_ids: set[str], form_id: str,
) -> list[dict[str, Any]]:
    attacks_by_id = {
        str(item["id"]): item for item in template.get("attacks") or []
        if _visible_in_form(item, form_id)
    }
    actions_by_id = {
        str(item["id"]): item for item in template.get("actions") or []
        if _visible_in_form(item, form_id)
    }
    derived: list[dict[str, Any]] = []
    for raw in template.get("actions") or []:
        if not _visible_in_form(raw, form_id):
            continue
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
        if raw.get("condition") is not None and raw.get("damage") is None:
            derived.append(_condition_save_action(
                raw, action_id=action_id, ability=ability, dc=dc, label=label,
            ))
            continue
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
    creature_type: str, resist_type: str = "", form_id: str = "",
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
    forms = template.get("forms")
    if forms:
        declared = {str(item["id"]): item for item in forms}
        if not form_id:
            raise CombatCatalogError(f"{label} needs a form")
        if form_id not in declared:
            raise CombatCatalogError(f"{label} does not declare form {form_id!r}")
        display_name = str(declared[form_id]["name"])
    else:
        if form_id:
            raise CombatCatalogError(f"{label} has no forms")
        display_name = str(template["name"])
    armor_class = _linear_value(template["armor_class"], slot_level, f"{label} armor_class")
    hp = _linear_value(template["hp"], slot_level, f"{label} hp")
    if armor_class < 1 or hp < 1:
        raise CombatCatalogError(f"{label} derived armor class or hit points is not positive")
    speeds = _resolve_speeds(template, slot_level, form_id)
    attacks = _derive_attacks(
        template, slot_level=slot_level, caster=caster,
        creature_type=str(creature_type), resist_type=str(resist_type or ""), label=label,
        form_id=form_id,
    )
    actions = _derive_actions(
        template, slot_level=slot_level, caster=caster,
        resist_type=str(resist_type or ""), label=label,
        attack_ids={str(item["id"]) for item in attacks},
        form_id=form_id,
    )
    senses = deepcopy(template.get("senses") or {})
    return {
        "name": display_name,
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
        "ability_rules": deepcopy(template.get("ability_rules") or []),
        "counterspell_dc": 0,
    }
