"""Summon declarations: the load-time contract for summon spells and templates.

Everything the catalog needs to reject a malformed ``summon_*`` spell effect
or summon template lives here.  This module is deliberately a leaf: its only
imports are the shared declaration primitives the catalog already depends on,
so the catalog can validate summons without pulling the combat engine (and
the modules that import it) back into the catalog's import cluster.
Derivation and settlement stay in ``summon_templates`` and ``summoning``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from ..character.primitives import DAMAGE_TYPES
from ..statblock_schema import CREATURE_TYPES
from .catalog_errors import CombatCatalogError
from .condition_rules import SAVE_ABILITIES
from .primitives import (
    ACTION_COSTS,
    DICE_RE,
    RIDER_DURATIONS,
    SAVE_ACTION_AREA_SHAPES,
    SIZE_CODES,
)

#: The three summon sources: a catalogue stat block, a slot-scaled template, or
#: the remains of a defeated humanoid on the battlefield.
SUMMON_KINDS = frozenset({"statblock", "template", "remains"})
#: How the summon's turn joins the order.
SUMMON_INITIATIVE_MODES = frozenset({"own", "linked_same_count", "linked_after"})
#: What ends a summon in v1.
SUMMON_DISMISS_CAUSES = frozenset({"zero_hp", "caster_death", "spell_end"})
#: The declaration keys every summon spell is validated through.
SUMMON_DECLARATION_KEYS = (
    "summon_kind", "summon_form_pool", "summon_template", "summon_creature_types",
    "summon_initiative", "summon_can_attack", "summon_dismiss_on",
    "summon_replaces", "summon_shares_resist",
    # S0-SUMMON S4: remains summons (animate_dead / create_undead).
    "summon_remains_forms", "summon_counts", "summon_control", "summon_night_only",
)
#: The only action cost a summon command may charge in v1.
SUMMON_COMMAND_COSTS = frozenset({"bonus_action"})
#: The declared remains kinds a `summon_remains_forms` entry may name.
REMAINS_FORM_KEYS = frozenset({"id", "name", "statblock", "remains_kind"})
REMAINS_FORM_KINDS = frozenset({"corpse", "bones"})
SUMMON_COUNT_KEYS = frozenset({"animate", "reassert"})
SUMMON_COUNT_BUCKET_KEYS = frozenset({"base", "per_slot"})
SUMMON_CONTROL_KEYS = frozenset({"cost", "range_ft", "hours"})

#: Keys a template entry must declare, and the only optional ones.
TEMPLATE_REQUIRED = frozenset({
    "id", "name", "size", "creature_types", "abilities", "saving_throws",
    "senses", "languages", "resist_damage_types", "immune_damage_types",
    "condition_immunities", "armor_class", "hp", "speeds", "attacks",
    "actions", "traits",
})
TEMPLATE_OPTIONAL = frozenset({"skills", "forms", "ability_rules"})
#: A template may declare 2-6 selectable forms; entries tag which form sees them.
MIN_TEMPLATE_FORMS = 2
MAX_TEMPLATE_FORMS = 6
FORM_ID_RE = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
#: A condition code a template attack rider or save-action outcome names.
CONDITION_CODE_RE = re.compile(r"[a-z][a-z0-9_]{0,39}")
#: Linear formula keys; ``hp`` adds ``hit_die``.
LINEAR_KEYS = frozenset({"base", "per_level", "from_level"})
HP_KEYS = LINEAR_KEYS | {"hit_die"}
ATTACK_KEYS = frozenset({
    "id", "name", "kind", "attack_bonus", "damage",
})
#: The distance field each attack kind requires (and the only one it accepts).
ATTACK_RANGE_KEYS = {"melee": "reach_ft", "ranged": "range_ft"}
ATTACK_RANGE_LIMITS = {"melee": (5, 120), "ranged": (5, 300)}
ATTACK_OPTIONAL_KEYS = frozenset({"forms", "riders"})
ATTACK_DAMAGE_KEYS = frozenset({
    "dice", "type", "type_by_creature_type", "flat", "plus_slot_level",
})
MAX_RIDERS = 3
RIDER_KEYS = frozenset({"kind", "condition", "duration"})
SAVE_ACTION_REQUIRED = frozenset({"id", "name", "kind", "ability", "dc"})
SAVE_ACTION_OPTIONAL = frozenset({
    "forms", "cost", "range_ft", "requires_sight", "area", "damage", "condition",
})
ACTION_KINDS = frozenset({"multiattack", "save_action"})
#: The four speed keys a template may declare.  ``walk`` is always a plain
#: number; the others may be gated behind a minimum slot level.
SPEED_KEYS = frozenset({"walk", "fly", "swim", "climb", "burrow"})
#: Sentinel damage type that the cast-time ``resist_type`` choice fills in.
SUMMON_RESIST_TYPE = "summon_resist_type"
#: The largest per-level increment the engine accepts.  A typo in a multiplier
#: would otherwise create a creature with hundreds of hit points at high slots.
MAX_PER_LEVEL = 100


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _require_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CombatCatalogError(f"{label} must be a non-empty string")
    return value


def _validate_linear(raw: Any, label: str, *, keys: frozenset[str], minimum: int) -> None:
    if not isinstance(raw, Mapping) or set(raw) - keys:
        raise CombatCatalogError(f"{label} linear formula is invalid")
    for key in ("base", "per_level"):
        value = raw.get(key)
        if not _is_int(value) or value < 0:
            raise CombatCatalogError(f"{label} {key} must be a non-negative integer")
    if raw["per_level"] > MAX_PER_LEVEL or raw["base"] > 10000:
        raise CombatCatalogError(f"{label} linear formula grows too fast")
    start = raw.get("from_level", 1)
    if not _is_int(start) or start < minimum:
        raise CombatCatalogError(f"{label} from_level must be an integer >= {minimum}")


def _validate_forms_tag(raw: Any, label: str, form_ids: set[str]) -> None:
    """A ``forms`` tag on an entry: non-empty, unique, all declared ids."""

    if not form_ids:
        raise CombatCatalogError(f"{label} forms tag needs a template forms list")
    if (
        not isinstance(raw, list) or not raw
        or any(not isinstance(item, str) for item in raw)
        or len(set(raw)) != len(raw)
    ):
        raise CombatCatalogError(f"{label} forms tag is invalid")
    for item in raw:
        if item not in form_ids:
            raise CombatCatalogError(f"{label} forms tag names an unknown form: {item}")


def _validate_speed_entry(value: Any, label: str, form_ids: set[str]) -> None:
    if _is_int(value):
        if not 0 <= value <= 300:
            raise CombatCatalogError(f"{label} speed is out of range")
        return
    if (
        not isinstance(value, Mapping)
        or set(value) - {"feet", "min_slot_level", "forms"}
        or "feet" not in value
    ):
        raise CombatCatalogError(f"{label} speed is invalid")
    feet = value.get("feet")
    if not _is_int(feet) or not 0 <= feet <= 300:
        raise CombatCatalogError(f"{label} speed feet is out of range")
    if "min_slot_level" in value:
        start = value.get("min_slot_level")
        if not _is_int(start) or not 1 <= start <= 20:
            raise CombatCatalogError(f"{label} speed min_slot_level is out of range")
    if "forms" in value:
        _validate_forms_tag(value["forms"], label, form_ids)


def _valid_condition_code(value: Any) -> bool:
    return isinstance(value, str) and CONDITION_CODE_RE.fullmatch(value) is not None


def _validate_attack_riders(raw: Any, label: str) -> None:
    if not isinstance(raw, list) or len(raw) > MAX_RIDERS:
        raise CombatCatalogError(f"{label} riders must list 0 to 3 entries")
    for rider in raw:
        if not isinstance(rider, Mapping) or set(rider) != RIDER_KEYS:
            raise CombatCatalogError(f"{label} rider fields are invalid")
        if str(rider.get("kind") or "") != "condition":
            raise CombatCatalogError(f"{label} rider kind must be condition")
        if not _valid_condition_code(rider.get("condition")):
            raise CombatCatalogError(f"{label} rider condition is invalid")
        if str(rider.get("duration") or "") not in RIDER_DURATIONS:
            raise CombatCatalogError(f"{label} rider duration is invalid")


def _validate_action_condition(raw: Any, label: str) -> None:
    if not isinstance(raw, Mapping) or set(raw) != {"condition", "duration"}:
        raise CombatCatalogError(f"{label} save action condition is invalid")
    if not _valid_condition_code(raw.get("condition")):
        raise CombatCatalogError(f"{label} save action condition code is invalid")
    if str(raw.get("duration") or "") not in RIDER_DURATIONS:
        raise CombatCatalogError(f"{label} save action condition duration is invalid")


def _validate_attack_damage(raw: Any, label: str, creature_types: list[str]) -> None:
    if not isinstance(raw, Mapping) or set(raw) - ATTACK_DAMAGE_KEYS:
        raise CombatCatalogError(f"{label} attack damage is invalid")
    dice = raw.get("dice")
    if not isinstance(dice, str) or DICE_RE.fullmatch(dice) is None:
        raise CombatCatalogError(f"{label} attack damage dice is invalid")
    if "+" in dice or "-" in dice:
        # 加值由 `flat` / `plus_slot_level` 声明；把常数写进骰面会让派生把
        # 同一个加值叠加两次。
        raise CombatCatalogError(f"{label} attack damage dice must be bare dice")
    damage_type = raw.get("type")
    by_type = raw.get("type_by_creature_type")
    if (damage_type is None) == (by_type is None):
        raise CombatCatalogError(
            f"{label} attack damage needs exactly one of type or type_by_creature_type"
        )
    if damage_type is not None:
        if not isinstance(damage_type, str) or damage_type not in DAMAGE_TYPES:
            raise CombatCatalogError(f"{label} attack damage type is invalid")
    else:
        if not isinstance(by_type, Mapping) or not by_type:
            raise CombatCatalogError(f"{label} attack damage type map is invalid")
        if set(by_type) - set(creature_types):
            raise CombatCatalogError(
                f"{label} attack damage type map has an undeclared creature type"
            )
        for key, value in by_type.items():
            if not isinstance(value, str) or value not in DAMAGE_TYPES:
                raise CombatCatalogError(f"{label} attack damage type is invalid")
    for key in ("flat", "plus_slot_level"):
        value = raw.get(key)
        if value is None:
            continue
        if not _is_int(value) or not 0 <= value <= 20:
            raise CombatCatalogError(f"{label} attack damage {key} is invalid")


def _validate_multiattack_parts(
    parts: Any, label: str, attack_ids: set[str], save_action_ids: set[str],
) -> None:
    if not isinstance(parts, list) or not 1 <= len(parts) <= 4:
        raise CombatCatalogError(f"{label} multiattack must list 1 to 4 parts")
    for part in parts:
        if not isinstance(part, Mapping) or set(part) not in (
            {"attack_id", "count"}, {"action_id", "count"},
        ):
            raise CombatCatalogError(f"{label} multiattack part is invalid")
        count = part.get("count")
        if isinstance(count, Mapping):
            if set(count) != {"half_slot_level"} or count["half_slot_level"] is not True:
                raise CombatCatalogError(f"{label} multiattack count is invalid")
        elif not _is_int(count) or not 1 <= count <= 6:
            raise CombatCatalogError(f"{label} multiattack count is invalid")
        if "attack_id" in part:
            if str(part["attack_id"]) not in attack_ids:
                raise CombatCatalogError(
                    f"{label} multiattack names an attack the template does not have"
                )
        elif str(part["action_id"]) not in save_action_ids:
            raise CombatCatalogError(
                f"{label} multiattack names a save action the template does not have"
            )


def _validate_save_action_declaration(
    raw: Mapping[str, Any], label: str, form_ids: set[str],
) -> None:
    if (
        set(raw) - SAVE_ACTION_REQUIRED - SAVE_ACTION_OPTIONAL
        or not SAVE_ACTION_REQUIRED <= set(raw)
    ):
        raise CombatCatalogError(f"{label} save action fields are invalid")
    if str(raw.get("dc")) != "spell_save_dc":
        raise CombatCatalogError(f"{label} save action dc must be spell_save_dc")
    if str(raw.get("ability")) not in SAVE_ABILITIES:
        raise CombatCatalogError(f"{label} save action ability is invalid")
    if "forms" in raw:
        _validate_forms_tag(raw["forms"], label, form_ids)
    if "cost" in raw and str(raw.get("cost") or "") not in ACTION_COSTS:
        raise CombatCatalogError(f"{label} save action cost is invalid")
    if "range_ft" in raw and (
        not _is_int(raw.get("range_ft")) or not 5 <= int(raw["range_ft"]) <= 120
    ):
        raise CombatCatalogError(f"{label} save action range_ft is invalid")
    if "requires_sight" in raw and not isinstance(raw.get("requires_sight"), bool):
        raise CombatCatalogError(f"{label} save action requires_sight is invalid")
    area = raw.get("area")
    if area is not None:
        if not isinstance(area, Mapping) or set(area) - {
            "shape", "size_ft", "width_ft", "height_ft",
        }:
            raise CombatCatalogError(f"{label} save action area is invalid")
        if area.get("shape") not in SAVE_ACTION_AREA_SHAPES:
            raise CombatCatalogError(f"{label} save action area shape is unknown")
        size = area.get("size_ft")
        if not _is_int(size) or not 5 <= size <= 600:
            raise CombatCatalogError(f"{label} save action area size is invalid")
        for key, low, high in (("width_ft", 5, 60), ("height_ft", 5, 200)):
            value = area.get(key)
            if value is not None and (not _is_int(value) or not low <= value <= high):
                raise CombatCatalogError(f"{label} save action area {key} is invalid")
    damage = raw.get("damage")
    condition = raw.get("condition")
    if (damage is None) == (condition is None):
        raise CombatCatalogError(
            f"{label} save action needs exactly one of damage or condition"
        )
    if condition is not None:
        if "area" in raw:
            raise CombatCatalogError(f"{label} save action condition cannot declare area")
        _validate_action_condition(condition, label)
        return
    if not isinstance(damage, Mapping) or set(damage) != {
        "dice", "type", "half_on_success",
    }:
        raise CombatCatalogError(f"{label} save action damage is invalid")
    dice = damage.get("dice")
    if not isinstance(dice, str) or DICE_RE.fullmatch(dice) is None or "+" in dice:
        raise CombatCatalogError(f"{label} save action damage dice is invalid")
    damage_type = damage.get("type")
    if damage_type != SUMMON_RESIST_TYPE and damage_type not in DAMAGE_TYPES:
        raise CombatCatalogError(f"{label} save action damage type is invalid")
    if damage.get("half_on_success") is not True:
        raise CombatCatalogError(
            f"{label} save action needs half_on_success to be true"
        )


def template_needs_resist_type(template: Mapping[str, Any]) -> bool:
    """Whether any declared damage part is filled in by the cast-time choice."""

    for action in template.get("actions") or []:
        if not isinstance(action, Mapping):
            continue
        kind = str(action.get("kind") or "")
        if kind == "save_action":
            damage = action.get("damage") or {}
            if damage.get("type") == SUMMON_RESIST_TYPE:
                return True
    return False


def _validate_form_visibility(
    attacks: list[Any], actions: list[Any], form_ids: set[str], label: str,
) -> None:
    """Each visible form's multiattack may only reference entries it can see."""

    if not form_ids:
        return
    attack_forms = {
        str(item["id"]): (set(item["forms"]) if "forms" in item else form_ids)
        for item in attacks
    }
    action_forms = {
        str(item["id"]): (set(item["forms"]) if "forms" in item else form_ids)
        for item in actions
    }
    for action in actions:
        if str(action.get("kind") or "") != "multiattack":
            continue
        action_id = str(action["id"])
        visible = set(action["forms"]) if "forms" in action else form_ids
        for form_id in sorted(visible):
            for part in action.get("parts") or []:
                if "attack_id" in part:
                    target_id = str(part["attack_id"])
                    target_visible = attack_forms.get(target_id, set())
                else:
                    target_id = str(part["action_id"])
                    target_visible = action_forms.get(target_id, set())
                if form_id not in target_visible:
                    raise CombatCatalogError(
                        f"{label} {action_id} multiattack references {target_id} "
                        f"outside form {form_id}"
                    )


def _validate_remains_forms(raw: Any, label: str) -> None:
    """The forms a remains summon may raise: 1-4 rows with a remains_kind."""

    if not isinstance(raw, list) or not 1 <= len(raw) <= 4:
        raise CombatCatalogError(f"{label} remains forms must list 1 to 4 choices")
    seen: set[str] = set()
    seen_kinds: set[str] = set()
    for item in raw:
        if not isinstance(item, Mapping) or set(item) != REMAINS_FORM_KEYS:
            raise CombatCatalogError(f"{label} remains form fields are invalid")
        form_id = item.get("id")
        if (
            not isinstance(form_id, str)
            or FORM_ID_RE.fullmatch(form_id) is None
            or form_id.endswith(("_ref", "_refs"))
        ):
            raise CombatCatalogError(f"{label} remains form id is invalid")
        if form_id in seen:
            raise CombatCatalogError(f"{label} remains form id is duplicated: {form_id}")
        seen.add(form_id)
        remains_kind = item.get("remains_kind")
        if remains_kind not in REMAINS_FORM_KINDS:
            raise CombatCatalogError(
                f"{label} remains form remains_kind must be corpse or bones"
            )
        if remains_kind in seen_kinds:
            raise CombatCatalogError(
                f"{label} remains form remains_kind is duplicated: {remains_kind}"
            )
        seen_kinds.add(remains_kind)
        _require_text(item.get("name"), f"{label} remains form {form_id} name")
        _require_text(item.get("statblock"), f"{label} remains form {form_id} statblock")


def _validate_summon_counts(raw: Any, label: str) -> None:
    """`{animate: {base, per_slot}, reassert: {base, per_slot}}`."""

    if not isinstance(raw, Mapping) or set(raw) != SUMMON_COUNT_KEYS:
        raise CombatCatalogError(f"{label} summon counts must name animate and reassert")
    for bucket in sorted(SUMMON_COUNT_KEYS):
        entry = raw.get(bucket)
        if not isinstance(entry, Mapping) or set(entry) != SUMMON_COUNT_BUCKET_KEYS:
            raise CombatCatalogError(f"{label} summon count {bucket} fields are invalid")
        base = entry.get("base")
        if not _is_int(base) or not 1 <= base <= 20:
            raise CombatCatalogError(f"{label} summon count {bucket} base is invalid")
        per_slot = entry.get("per_slot")
        if not _is_int(per_slot) or not 0 <= per_slot <= 20:
            raise CombatCatalogError(f"{label} summon count {bucket} per_slot is invalid")


def _validate_summon_control(raw: Any, label: str) -> None:
    """`{cost, range_ft, hours}` for the bonus-action command + 24h control."""

    if not isinstance(raw, Mapping) or set(raw) != SUMMON_CONTROL_KEYS:
        raise CombatCatalogError(f"{label} summon control fields are invalid")
    if str(raw.get("cost") or "") not in SUMMON_COMMAND_COSTS:
        raise CombatCatalogError(f"{label} summon control cost is invalid")
    range_ft = raw.get("range_ft")
    if not _is_int(range_ft) or not 5 <= range_ft <= 600:
        raise CombatCatalogError(f"{label} summon control range_ft is invalid")
    hours = raw.get("hours")
    if not _is_int(hours) or not 1 <= hours <= 24:
        raise CombatCatalogError(f"{label} summon control hours is invalid")


def validate_template(entry: Any, label: str = "summon template") -> None:
    """Reject anything the derivation or the engine could not honour."""

    if not isinstance(entry, Mapping):
        raise CombatCatalogError(f"{label} must be an object")
    if set(entry) - TEMPLATE_REQUIRED - TEMPLATE_OPTIONAL:
        field = sorted(set(entry) - TEMPLATE_REQUIRED - TEMPLATE_OPTIONAL)[0]
        raise CombatCatalogError(f"{label} has unknown field: {field}")
    absent = sorted((TEMPLATE_REQUIRED - set(entry)) - {"actions", "traits"})
    if absent:
        raise CombatCatalogError(f"{label} is missing field: {absent[0]}")
    for key in ("id", "name"):
        _require_text(entry.get(key), f"{label} {key}")
    if any(str(key).endswith(("_ref", "_refs")) for key in entry):
        # Bundle reference validation rewrites keys ending in `_ref` / `_refs`
        # as entity references; a template field must never look like one.
        raise CombatCatalogError(f"{label} field names must not look like references")
    form_ids: set[str] = set()
    if "forms" in entry:
        forms = entry.get("forms")
        if (
            not isinstance(forms, list)
            or not MIN_TEMPLATE_FORMS <= len(forms) <= MAX_TEMPLATE_FORMS
        ):
            raise CombatCatalogError(f"{label} forms must list 2 to 6 choices")
        for form in forms:
            if not isinstance(form, Mapping) or set(form) != {"id", "name"}:
                raise CombatCatalogError(f"{label} form fields are invalid")
            form_id = form.get("id")
            if (
                not isinstance(form_id, str)
                or FORM_ID_RE.fullmatch(form_id) is None
                or form_id.endswith(("_ref", "_refs"))
            ):
                raise CombatCatalogError(f"{label} form id is invalid")
            if form_id in form_ids:
                raise CombatCatalogError(f"{label} form id is duplicated: {form_id}")
            _require_text(form.get("name"), f"{label} form {form_id} name")
            form_ids.add(form_id)
    if str(entry.get("size") or "") not in SIZE_CODES:
        raise CombatCatalogError(f"{label} size is invalid")
    creature_types = entry.get("creature_types")
    if (
        not isinstance(creature_types, list) or not creature_types
        or any(not isinstance(item, str) or item not in CREATURE_TYPES for item in creature_types)
        or len(set(creature_types)) != len(creature_types)
    ):
        raise CombatCatalogError(f"{label} creature_types is invalid")
    abilities = entry.get("abilities")
    if not isinstance(abilities, Mapping) or set(abilities) != set(SAVE_ABILITIES):
        raise CombatCatalogError(f"{label} abilities must name all six scores")
    for score, value in abilities.items():
        if not _is_int(value) or not 1 <= value <= 30:
            raise CombatCatalogError(f"{label} ability {score} is invalid")
    throws = entry.get("saving_throws")
    if not isinstance(throws, Mapping) or set(throws) - set(SAVE_ABILITIES) or any(
        not _is_int(value) or not -10 <= value <= 20 for value in throws.values()
    ):
        raise CombatCatalogError(f"{label} saving_throws is invalid")
    skills = entry.get("skills")
    if skills is not None and (
        not isinstance(skills, Mapping)
        or any(not _is_int(value) or not -10 <= value <= 40 for value in skills.values())
    ):
        raise CombatCatalogError(f"{label} skills is invalid")
    senses = entry.get("senses")
    if not isinstance(senses, Mapping) or any(
        not _is_int(value) or not 0 <= value <= 1000 for value in senses.values()
    ):
        raise CombatCatalogError(f"{label} senses is invalid")
    languages = entry.get("languages")
    if not isinstance(languages, list) or any(
        not isinstance(item, str) or not item for item in languages
    ):
        raise CombatCatalogError(f"{label} languages is invalid")
    for key in ("resist_damage_types", "immune_damage_types"):
        value = entry.get(key)
        if not isinstance(value, list) or any(
            not isinstance(item, str) or item not in DAMAGE_TYPES for item in value
        ) or len(set(value)) != len(value):
            raise CombatCatalogError(f"{label} {key} is invalid")
    immunities = entry.get("condition_immunities")
    if not isinstance(immunities, list) or any(
        not isinstance(item, str) or not item for item in immunities
    ) or len(set(immunities)) != len(immunities):
        raise CombatCatalogError(f"{label} condition_immunities is invalid")
    _validate_linear(entry.get("armor_class"), f"{label} armor_class", keys=LINEAR_KEYS, minimum=1)
    _validate_linear(entry.get("hp"), f"{label} hp", keys=HP_KEYS, minimum=1)
    hit_die = entry["hp"].get("hit_die")
    if not _is_int(hit_die) or hit_die not in {4, 6, 8, 10, 12, 20}:
        raise CombatCatalogError(f"{label} hp hit_die is invalid")
    speeds = entry.get("speeds")
    if not isinstance(speeds, Mapping) or "walk" not in speeds or set(speeds) - SPEED_KEYS:
        raise CombatCatalogError(f"{label} speeds is invalid")
    if not _is_int(speeds["walk"]):
        raise CombatCatalogError(f"{label} walk speed must be a plain number")
    for key, value in speeds.items():
        _validate_speed_entry(value, f"{label} {key}", form_ids)

    attacks = entry.get("attacks")
    if not isinstance(attacks, list) or len(attacks) > 4:
        raise CombatCatalogError(f"{label} attacks must list 0 to 4 entries")
    attack_ids: set[str] = set()
    for attack in attacks:
        if not isinstance(attack, Mapping):
            raise CombatCatalogError(f"{label} attack fields are invalid")
        attack_id = _require_text(attack.get("id"), f"{label} attack id")
        if attack_id in attack_ids:
            raise CombatCatalogError(f"{label} attack id is duplicated: {attack_id}")
        attack_ids.add(attack_id)
        _require_text(attack.get("name"), f"{label} {attack_id} name")
        kind = str(attack.get("kind") or "")
        if kind not in ATTACK_RANGE_KEYS:
            raise CombatCatalogError(
                f"{label} {attack_id} kind must be melee or ranged"
            )
        distance_key = ATTACK_RANGE_KEYS[kind]
        if set(attack) - ATTACK_KEYS - {distance_key} - ATTACK_OPTIONAL_KEYS:
            raise CombatCatalogError(f"{label} {attack_id} fields are invalid")
        low, high = ATTACK_RANGE_LIMITS[kind]
        distance = attack.get(distance_key)
        if not _is_int(distance) or not low <= distance <= high:
            raise CombatCatalogError(f"{label} {attack_id} {distance_key} is invalid")
        if "forms" in attack:
            _validate_forms_tag(attack["forms"], f"{label} {attack_id}", form_ids)
        if "riders" in attack:
            _validate_attack_riders(attack["riders"], f"{label} {attack_id}")
        if str(attack.get("attack_bonus") or "") != "spell_attack":
            raise CombatCatalogError(f"{label} {attack_id} attack_bonus must be spell_attack")
        damage = attack.get("damage")
        if not isinstance(damage, list) or not 1 <= len(damage) <= 2:
            raise CombatCatalogError(f"{label} {attack_id} damage must list 1 or 2 parts")
        for part in damage:
            _validate_attack_damage(part, f"{label} {attack_id}", creature_types)

    actions = entry.get("actions")
    if actions is None:
        actions = []
    if not isinstance(actions, list) or len(actions) > 8:
        raise CombatCatalogError(f"{label} actions must list 0 to 8 entries")
    action_ids: set[str] = set()
    save_action_ids: set[str] = set()
    for action in actions:
        if not isinstance(action, Mapping):
            raise CombatCatalogError(f"{label} action must be an object")
        action_id = _require_text(action.get("id"), f"{label} action id")
        if action_id in action_ids or action_id in attack_ids:
            raise CombatCatalogError(f"{label} action id is duplicated: {action_id}")
        action_ids.add(action_id)
        _require_text(action.get("name"), f"{label} {action_id} name")
        kind = str(action.get("kind") or "")
        if kind not in ACTION_KINDS:
            raise CombatCatalogError(f"{label} {action_id} action kind is not supported")
        if kind == "multiattack":
            multiattack_keys = {"id", "name", "kind", "parts"}
            if (
                not multiattack_keys <= set(action)
                or set(action) - multiattack_keys - {"forms"}
            ):
                raise CombatCatalogError(f"{label} {action_id} multiattack fields are invalid")
            if "forms" in action:
                _validate_forms_tag(action["forms"], f"{label} {action_id}", form_ids)
            save_action_ids.update(
                str(row.get("id"))
                for row in actions
                if isinstance(row, Mapping) and str(row.get("kind") or "") == "save_action"
            )
            _validate_multiattack_parts(
                action.get("parts"), f"{label} {action_id}", attack_ids, save_action_ids,
            )
        else:
            _validate_save_action_declaration(action, f"{label} {action_id}", form_ids)
            save_action_ids.add(action_id)
    _validate_form_visibility(attacks, actions, form_ids, label)
    traits = entry.get("traits")
    if traits is not None and (not isinstance(traits, list) or traits):
        # 未实现机制不写进数据：写了就是假承诺（任务书 §2.2）。
        raise CombatCatalogError(f"{label} traits must be an empty list")
    if "ability_rules" in entry:
        # Templates can carry the same passive ability_rules contract as
        # stat blocks; validate them through the shared ability schema at load
        # time using a lazy import to keep this module a catalog leaf.
        from ..abilities.errors import AbilityRuleError
        from ..abilities.schema import validate_ability_rules
        from .effect_items import validate_effect_item
        from .primitives import validate_statblock_text

        try:
            validate_ability_rules(
                dict(entry),
                validate_effect=validate_effect_item,
                validate_text=validate_statblock_text,
                damage_types=DAMAGE_TYPES,
                label=label,
            )
        except AbilityRuleError as exc:
            raise CombatCatalogError(str(exc)) from None


def validate_template_catalog(bundle: Any) -> dict[str, dict[str, Any]]:
    """Every template in the bundle's summon template catalogs, keyed by id."""

    templates: dict[str, dict[str, Any]] = {}
    for payload in bundle.list("summon_template_catalog"):
        for entry in payload.get("entries") or []:
            raw_id = str((entry or {}).get("id") or "") if isinstance(entry, Mapping) else ""
            validate_template(entry, f"summon template {raw_id or '?'}")
            if raw_id in templates:
                raise CombatCatalogError(f"summon template id is duplicated: {raw_id}")
            templates[raw_id] = deepcopy(dict(entry))
    return templates


def _form_pool_error(spell_id: str, message: str) -> CombatCatalogError:
    return CombatCatalogError(f"combat spell summon {message}: {spell_id}")


def validate_summon_declaration(
    effect: Mapping[str, Any], spell_id: str,
    templates: Mapping[str, Mapping[str, Any]] | None = None,
) -> None:
    """Validate the ``summon_*`` declaration; a no-op for other spells.

    ``SPELL_MODE_SHAPES`` already owns which keys a mode may carry; this checks
    the values and the pairings the settlement relies on.  ``templates`` is
    the bundle's summon template catalogue (so a template reference can be
    resolved at load time).
    """

    if not isinstance(effect, Mapping) or "summon_kind" not in effect:
        return
    kind = effect.get("summon_kind")
    if kind not in SUMMON_KINDS:
        raise _form_pool_error(spell_id, "kind is invalid")
    template: Mapping[str, Any] | None = None
    if kind == "statblock":
        if "summon_template" in effect:
            raise _form_pool_error(spell_id, "statblock kind cannot declare a template")
        pool = effect.get("summon_form_pool")
        if not isinstance(pool, Mapping) or set(pool) != {"creature_type", "cr"}:
            raise _form_pool_error(spell_id, "form pool must declare creature_type and cr")
        for key in ("creature_type", "cr"):
            value = pool.get(key)
            if not isinstance(value, str) or not value.strip():
                raise _form_pool_error(spell_id, f"form pool {key} is invalid")
        if pool["creature_type"] not in CREATURE_TYPES:
            raise _form_pool_error(spell_id, "form pool creature_type is invalid")
    elif kind == "remains":
        if "summon_template" in effect:
            raise _form_pool_error(spell_id, "remains kind cannot declare a template")
        if "summon_form_pool" in effect:
            raise _form_pool_error(spell_id, "remains kind cannot declare a form pool")
        if "summon_remains_forms" not in effect:
            raise _form_pool_error(spell_id, "remains kind needs summon_remains_forms")
        _validate_remains_forms(effect.get("summon_remains_forms"), f"combat spell summon {spell_id}")
        if "summon_counts" not in effect:
            raise _form_pool_error(spell_id, "remains kind needs summon_counts")
        _validate_summon_counts(effect.get("summon_counts"), f"combat spell summon {spell_id}")
        if "summon_control" not in effect:
            raise _form_pool_error(spell_id, "remains kind needs summon_control")
        _validate_summon_control(effect.get("summon_control"), f"combat spell summon {spell_id}")
    else:
        if "summon_form_pool" in effect:
            raise _form_pool_error(spell_id, "template kind cannot declare a form pool")
        template_id = effect.get("summon_template")
        if not isinstance(template_id, str) or not template_id:
            raise _form_pool_error(spell_id, "template kind needs a template id")
        catalogue = templates or {}
        found = catalogue.get(template_id)
        if not isinstance(found, Mapping):
            raise _form_pool_error(spell_id, f"template is not in the catalog: {template_id}")
        template = found
    if kind != "remains":
        for key in ("summon_remains_forms", "summon_counts", "summon_control"):
            if key in effect:
                raise _form_pool_error(spell_id, f"{key} is only valid for a remains summon")
    if "summon_night_only" in effect and not isinstance(effect.get("summon_night_only"), bool):
        raise _form_pool_error(spell_id, "night_only must be a boolean")

    declared_types = effect.get("summon_creature_types")
    if (
        not isinstance(declared_types, list) or not declared_types
        or any(not isinstance(item, str) or item not in CREATURE_TYPES for item in declared_types)
        or len(set(declared_types)) != len(declared_types)
    ):
        raise _form_pool_error(spell_id, "creature types are invalid")
    if template is not None and not set(declared_types) <= set(template.get("creature_types") or []):
        raise _form_pool_error(
            spell_id, "creature types are not covered by the template",
        )
    if effect.get("summon_initiative") not in SUMMON_INITIATIVE_MODES:
        raise _form_pool_error(spell_id, "initiative mode is invalid")
    if "summon_can_attack" in effect and not isinstance(effect["summon_can_attack"], bool):
        raise _form_pool_error(spell_id, "can_attack must be a boolean")
    dismiss_on = effect.get("summon_dismiss_on")
    if (
        not isinstance(dismiss_on, list) or not dismiss_on
        or any(not isinstance(item, str) or item not in SUMMON_DISMISS_CAUSES for item in dismiss_on)
        or len(set(dismiss_on)) != len(dismiss_on)
    ):
        raise _form_pool_error(spell_id, "dismiss causes are invalid")
    if "spell_end" in dismiss_on and effect.get("concentration") is not True:
        raise _form_pool_error(
            spell_id, "dismiss on spell_end requires concentration",
        )
    if kind == "remains":
        if effect.get("summon_replaces") is not False:
            raise _form_pool_error(
                spell_id, "a remains summon requires summon_replaces to be false",
            )
    elif effect.get("summon_replaces") is not True:
        raise _form_pool_error(
            spell_id, "multiple summons per caster are not supported yet",
        )
    shares = effect.get("summon_shares_resist", False)
    if not isinstance(shares, bool):
        raise _form_pool_error(spell_id, "shares_resist must be a boolean")
    resist_choice = effect.get("resist_choice")
    if shares:
        if template is None:
            raise _form_pool_error(spell_id, "shared resistance needs a template")
        if (
            not isinstance(resist_choice, list) or not resist_choice
            or any(not isinstance(item, str) or item not in DAMAGE_TYPES for item in resist_choice)
            or len(set(resist_choice)) != len(resist_choice)
        ):
            raise _form_pool_error(spell_id, "shared resistance needs a resist_choice")
        if set(resist_choice) != set(template.get("resist_damage_types") or []):
            raise _form_pool_error(
                spell_id, "resist_choice does not match the template resistances",
            )
    elif "resist_choice" in effect:
        raise _form_pool_error(spell_id, "resist_choice is not valid without shared resistance")
    if template is not None:
        if template_needs_resist_type(template) and not shares:
            raise _form_pool_error(
                spell_id, "a template with summon_resist_type needs shared resistance",
            )
    if effect.get("range_kind") != "feet":
        raise _form_pool_error(spell_id, "range kind must be feet")
    reach = effect.get("range")
    if isinstance(reach, bool) or not isinstance(reach, int) or reach <= 0:
        raise _form_pool_error(spell_id, "range must be a positive integer")
    if effect.get("target_scope") != "self":
        raise _form_pool_error(spell_id, "target scope must be self")
    count = effect.get("target_count")
    if isinstance(count, bool) or count != 1:
        raise _form_pool_error(spell_id, "target count must be 1")
