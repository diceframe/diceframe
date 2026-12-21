"""Summon declarations: the load-time contract for summon spells and templates.

Everything the catalog needs to reject a malformed ``summon_*`` spell effect
or summon template lives here.  This module is deliberately a leaf: its only
imports are the shared declaration primitives the catalog already depends on,
so the catalog can validate summons without pulling the combat engine (and
the modules that import it) back into the catalog's import cluster.
Derivation and settlement stay in ``summon_templates`` and ``summoning``.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from ..character.primitives import DAMAGE_TYPES
from ..content.contracts import CREATURE_TYPES
from .catalog_errors import CombatCatalogError
from .condition_rules import SAVE_ABILITIES
from .primitives import (
    DICE_RE,
    SAVE_ACTION_AREA_SHAPES,
    SIZE_CODES,
)

#: The two summon sources: a catalogue stat block or a slot-scaled template.
SUMMON_KINDS = frozenset({"statblock", "template"})
#: How the summon's turn joins the order.
SUMMON_INITIATIVE_MODES = frozenset({"own", "linked_same_count", "linked_after"})
#: What ends a summon in v1.
SUMMON_DISMISS_CAUSES = frozenset({"zero_hp", "caster_death", "spell_end"})
#: The nine declaration keys every summon spell is validated through.
SUMMON_DECLARATION_KEYS = (
    "summon_kind", "summon_form_pool", "summon_template", "summon_creature_types",
    "summon_initiative", "summon_can_attack", "summon_dismiss_on",
    "summon_replaces", "summon_shares_resist",
)

#: Keys a template entry must declare, and the only optional one.
TEMPLATE_REQUIRED = frozenset({
    "id", "name", "size", "creature_types", "abilities", "saving_throws",
    "senses", "languages", "resist_damage_types", "immune_damage_types",
    "condition_immunities", "armor_class", "hp", "speeds", "attacks",
    "actions", "traits",
})
TEMPLATE_OPTIONAL = frozenset({"skills"})
#: Linear formula keys; ``hp`` adds ``hit_die``.
LINEAR_KEYS = frozenset({"base", "per_level", "from_level"})
HP_KEYS = LINEAR_KEYS | {"hit_die"}
ATTACK_KEYS = frozenset({
    "id", "name", "kind", "reach_ft", "attack_bonus", "damage",
})
ATTACK_DAMAGE_KEYS = frozenset({
    "dice", "type", "type_by_creature_type", "flat", "plus_slot_level",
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


def _validate_speed_entry(value: Any, label: str) -> None:
    if _is_int(value):
        if not 0 <= value <= 300:
            raise CombatCatalogError(f"{label} speed is out of range")
        return
    if not isinstance(value, Mapping) or set(value) != {"feet", "min_slot_level"}:
        raise CombatCatalogError(f"{label} speed is invalid")
    feet = value.get("feet")
    start = value.get("min_slot_level")
    if not _is_int(feet) or not 0 <= feet <= 300:
        raise CombatCatalogError(f"{label} speed feet is out of range")
    if not _is_int(start) or not 1 <= start <= 20:
        raise CombatCatalogError(f"{label} speed min_slot_level is out of range")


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


def _validate_save_action_declaration(raw: Mapping[str, Any], label: str) -> None:
    keys = {"id", "name", "kind", "ability", "dc", "area", "damage"}
    if set(raw) - keys or not keys - {"area"} <= set(raw):
        raise CombatCatalogError(f"{label} save action fields are invalid")
    if str(raw.get("dc")) != "spell_save_dc":
        raise CombatCatalogError(f"{label} save action dc must be spell_save_dc")
    if str(raw.get("ability")) not in SAVE_ABILITIES:
        raise CombatCatalogError(f"{label} save action ability is invalid")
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
        _validate_speed_entry(value, f"{label} {key}")

    attacks = entry.get("attacks")
    if not isinstance(attacks, list) or len(attacks) > 4:
        raise CombatCatalogError(f"{label} attacks must list 0 to 4 entries")
    attack_ids: set[str] = set()
    for attack in attacks:
        if not isinstance(attack, Mapping) or set(attack) != ATTACK_KEYS:
            raise CombatCatalogError(f"{label} attack fields are invalid")
        attack_id = _require_text(attack.get("id"), f"{label} attack id")
        if attack_id in attack_ids:
            raise CombatCatalogError(f"{label} attack id is duplicated: {attack_id}")
        attack_ids.add(attack_id)
        _require_text(attack.get("name"), f"{label} {attack_id} name")
        if str(attack.get("kind") or "") != "melee":
            raise CombatCatalogError(f"{label} {attack_id} kind must be melee")
        reach = attack.get("reach_ft")
        if not _is_int(reach) or not 5 <= reach <= 120:
            raise CombatCatalogError(f"{label} {attack_id} reach_ft is invalid")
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
            if set(action) != {"id", "name", "kind", "parts"}:
                raise CombatCatalogError(f"{label} {action_id} multiattack fields are invalid")
            save_action_ids.update(
                str(row.get("id"))
                for row in actions
                if isinstance(row, Mapping) and str(row.get("kind") or "") == "save_action"
            )
            _validate_multiattack_parts(
                action.get("parts"), f"{label} {action_id}", attack_ids, save_action_ids,
            )
        else:
            _validate_save_action_declaration(action, f"{label} {action_id}")
            save_action_ids.add(action_id)
    traits = entry.get("traits")
    if traits is not None and (not isinstance(traits, list) or traits):
        # 未实现机制不写进数据：写了就是假承诺（任务书 §2.2）。
        raise CombatCatalogError(f"{label} traits must be an empty list")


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
    if effect.get("summon_replaces") is not True:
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
