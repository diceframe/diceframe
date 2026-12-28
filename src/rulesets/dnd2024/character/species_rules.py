"""Species trait rule declarations and read-only resolution (SPECIES-TRAITS S1).

``species.trait_rules`` is the single declaration slot for species mechanics
that are not already carried by the older fields (``senses``,
``hp_per_level_bonus``, ``skill_choice``, ``feat_choice``, ``speed``,
``size_options``).  This module owns both halves of that contract:

* load-time validation (``validate_trait_rules`` structurally, then
  ``validate_trait_rule_references`` once the bundle catalogs are available),
* ``SpeciesTraitResolver`` -- the only reader of ``trait_rules`` outside
  validation, resolving active rows from the character's total level and
  persisted species choices.

It must not import ``combat``: character content may not depend on battle
rules (the one-way ``character -> combat`` boundary).  Effect kinds are a
closed registry here; consumers in combat, resting and spells interpret the
resolved rows.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from copy import deepcopy
from typing import Any, TypeGuard

from src.rulesets.bundle import LoadedRulesetBundle

from .clockwork import clockwork_device_problem
from .primitives import ABILITY_IDS, DAMAGE_TYPES, proficiency_bonus, ref_id

__all__ = [
    "EFFECT_KINDS",
    "SENSE_CODES",
    "SPECIES_RETALIATE_RANGE_FT",
    "SPECIES_TELEPORT_RANGE_FT",
    "SPECIES_TRAIT_TRIGGERS",
    "SpeciesDeclarationError",
    "SpeciesTraitResolver",
    "breath_weapon_dice",
    "sense_rows",
    "species_hit_rider_effects",
    "validate_species_trait_rule_references",
    "validate_trait_rules",
]

#: 感官的封闭取值，是 ``combat.obscurement.SENSE_KINDS`` 里物种可声明的
#: 那一部分：``devils_sight`` 只能由特性参数 ``devils_sight_range_ft`` 授予，
#: 物种不能写。这里是内容侧的受理口，那里是战斗侧的消费口；物种数据不许反向
#: 依赖战斗模块，两者的包含关系由测试盯着
#: （``test_the_species_vocabulary_is_the_combat_vocabulary``）。
SENSE_CODES = ("darkvision", "blindsight", "truesight")

#: 激活型（限时）非视觉感官：通过 ``long_effects.detail.senses`` 进入角色视图。
#: 它们不是视觉通道，不参与遮蔽视觉梯，也不解除 Invisible 的攻击修正。
ACTIVE_SENSE_CODES = ("tremorsense",)


def sense_rows(species: Mapping[str, Any], *, source: str) -> list[dict[str, Any]]:
    """The senses a species owns, as declaration rows.

    Same row shape ``combat.check_modes.sense_declarations`` produces, so a
    species sense merges with a feature sense downstream without a second
    vocabulary.  Bad values are dropped rather than raised: this runs while a
    view is being built, and ``validate_species_declarations`` is the gate
    that refuses them before the bundle is ever used.
    """

    senses = species.get("senses")
    if not isinstance(senses, Mapping):
        return []
    rows: list[dict[str, Any]] = []
    for code, range_ft in senses.items():
        if str(code) not in SENSE_CODES:
            continue
        # ``true`` is a flag, not a range: reading it as one invents a
        # one-foot sense.  ``sense_map`` refuses the same shape for the same
        # reason.
        if isinstance(range_ft, bool) or not isinstance(range_ft, int) or range_ft <= 0:
            continue
        rows.append({"code": str(code), "range_ft": range_ft, "source": source})
    return rows

SNAKE_CASE_RE = re.compile(r"^[a-z][a-z0-9_]*$")
DICE_RE = re.compile(r"^[1-9]\d*d(?:4|6|8|10|12|20)(?:\+[1-9]\d*)?$")

#: 触发语义是闭集：名字本身就是规则，不允许按 trait_id 另行解释。
SPECIES_TRAIT_TRIGGERS = frozenset({
    "passive",
    "bonus_action",
    "attack_replace",
    "on_hit",
    "on_damaged_reaction",
    "on_reduced_to_0",
    "on_long_rest",
    "d20_test",
    "activity",
})

TRAIT_RULE_FIELDS = frozenset({
    "id", "trait_id", "minimum_level", "when_choice", "trigger", "effects", "uses",
})
USES_FIELDS = frozenset({"resource_id", "maximum", "recovery"})
WHEN_CHOICE_FIELDS = frozenset({"choice_id", "option_id"})

SAVE_ADVANTAGE_CONDITIONS = frozenset({
    "charmed", "frightened", "poisoned",
})
REST_DURATION_KINDS = frozenset({"short", "long"})
CHECK_ADVANTAGE_PURPOSES = frozenset({"end_grapple"})
USES_RECOVERIES = frozenset({"long_rest", "short_or_long_rest"})
SPELL_GRANT_MODES = frozenset({"cantrip", "always_prepared"})
SPELL_GRANT_ABILITY_CHOICES = frozenset({
    "lineage_spellcasting_ability",
    "legacy_spellcasting_ability",
})
SPELL_GRANT_REPLACEABLES = frozenset({"wizard_cantrip_long_rest"})
TARGET_SIZES = frozenset({
    "tiny", "small", "medium", "large", "huge", "gargantuan",
})
#: 吐息武器形状 -> 结算区域几何；新增形状必须同时登记，消费方 fail closed。
BREATH_WEAPON_SHAPE_AREAS: dict[str, dict[str, Any]] = {
    "cone_15": {"shape": "cone", "size_ft": 15},
    "line_30": {"shape": "line", "length_ft": 30, "width_ft": 5},
}
BREATH_WEAPON_SHAPES = frozenset(BREATH_WEAPON_SHAPE_AREAS)
#: 吐息武器的伤害骰按角色总等级分档（SRD：1/5/11/17 级）。
BREATH_WEAPON_DICE_STEPS: tuple[tuple[int, str], ...] = (
    (17, "4d10"), (11, "3d10"), (5, "2d10"), (1, "1d10"),
)


def breath_weapon_dice(level: int) -> str:
    for minimum, formula in BREATH_WEAPON_DICE_STEPS:
        if level >= minimum:
            return formula
    return "1d10"


FLIGHT_END_REASONS = frozenset({"retire", "incapacitated"})
RIDER_SPEED_UNTIL = "start_of_your_next_turn"
PROFICIENCY_BONUS_TOKEN = "proficiency_bonus"
#: 物种 ``teleport`` 效果的固定上限（尺）：附赠动作传送到 30 尺内未占格。
SPECIES_TELEPORT_RANGE_FT = 30
#: 物种反击伤害（Storm's Thunder）的固定射程（尺）：60 尺内伤害来源。
SPECIES_RETALIATE_RANGE_FT = 60

#: 每种效果自己的键集（不含 ``kind``）；未知键由验证器拒绝。
EFFECT_FIELDS: dict[str, frozenset[str]] = {
    "damage_resistance": frozenset({"damage_type"}),
    "save_advantage": frozenset({"abilities", "against_condition"}),
    "check_advantage": frozenset({"abilities", "purpose", "against_condition"}),
    "speed_set": frozenset({"feet"}),
    "sense_override": frozenset({"sense", "range_ft"}),
    "grant_heroic_inspiration": frozenset(),
    "dash": frozenset(),
    "temp_hp": frozenset({"amount"}),
    "drop_to_one_hp": frozenset(),
    "grant_flight": frozenset({"minutes", "speed_from", "ends_on"}),
    "large_form": frozenset({
        "minutes", "check_advantage", "speed_bonus",
    }),
    "teleport": frozenset(),
    "hit_rider": frozenset({"damage", "condition", "speed_penalty"}),
    "damage_reduction_reaction": frozenset({"dice", "ability"}),
    "retaliate_damage": frozenset({"dice", "damage_type"}),
    "spell_grant": frozenset({
        "mode", "spell_ref", "ability_from_choice", "replaceable",
    }),
    "breath_weapon": frozenset({"shapes"}),
    "reroll_natural_one": frozenset(),
    "rest_duration": frozenset({"rest", "minutes"}),
    "rest_awareness": frozenset(),
    "magic_sleep_immunity": frozenset(),
    "tremorsense": frozenset({"range_ft", "minutes"}),
    "clockwork_device": frozenset({
        "minutes", "lifetime_minutes", "max_devices", "size",
        "armor_class", "hit_points",
    }),
    "creature_space_passage": frozenset(),
    "creature_obscurement": frozenset(),
    "carrying_capacity": frozenset({"size_steps"}),
}
EFFECT_KINDS = frozenset(EFFECT_FIELDS)

_HIT_RIDER_DAMAGE_FIELDS = frozenset({"dice", "type"})


def species_hit_rider_effects(rule: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The ``hit_rider`` effect entries declared by one species trait rule."""

    effects = rule.get("effects")
    return [
        effect for effect in (effects if isinstance(effects, list) else ())
        if isinstance(effect, Mapping) and effect.get("kind") == "hit_rider"
    ]


_HIT_RIDER_CONDITION_FIELDS = frozenset({"code", "max_target_size"})
_HIT_RIDER_SPEED_FIELDS = frozenset({"feet", "until"})


class SpeciesDeclarationError(ValueError):
    """A species entity declares something this ruleset cannot honour."""


def _is_int(value: Any) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_positive_int(value: Any) -> TypeGuard[int]:
    return _is_int(value) and value > 0


def _error(species_id: str, message: str) -> SpeciesDeclarationError:
    return SpeciesDeclarationError(f"species {species_id} {message}")


def _require_snake(value: Any, label: str, species_id: str) -> str:
    if not isinstance(value, str) or not SNAKE_CASE_RE.fullmatch(value):
        raise _error(species_id, f"{label} must be a snake_case id")
    return value


def _reject_unknown(
    raw: Mapping[str, Any], allowed: frozenset[str], label: str, species_id: str,
) -> None:
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise _error(
            species_id, f"{label} has unknown field: {unknown[0]!r}",
        )


def _validate_ability_list(
    value: Any, label: str, species_id: str,
) -> None:
    if not isinstance(value, list) or not value:
        raise _error(species_id, f"{label} must be a non-empty ability array")
    seen: set[str] = set()
    for entry in value:
        if not isinstance(entry, str) or entry not in ABILITY_IDS:
            raise _error(
                species_id, f"{label} contains an unknown ability: {entry!r}",
            )
        if entry in seen:
            raise _error(species_id, f"{label} repeats ability {entry!r}")
        seen.add(entry)


def _validate_dice(value: Any, label: str, species_id: str) -> None:
    if not isinstance(value, str) or not DICE_RE.fullmatch(value):
        raise _error(species_id, f"{label} must be a dice formula")


def _validate_condition_name(
    value: Any, label: str, species_id: str,
) -> None:
    if not isinstance(value, str) or value not in SAVE_ADVANTAGE_CONDITIONS:
        raise _error(
            species_id, f"{label} must be one of {sorted(SAVE_ADVANTAGE_CONDITIONS)}",
        )


def _validate_hit_rider(
    effect: Mapping[str, Any], label: str, species_id: str,
) -> None:
    if not any(key in effect for key in ("damage", "condition", "speed_penalty")):
        raise _error(
            species_id, f"{label} must declare at least one of damage, condition, speed_penalty",
        )
    if "damage" in effect:
        damage = effect["damage"]
        if not isinstance(damage, Mapping):
            raise _error(species_id, f"{label}.damage must be an object")
        _reject_unknown(damage, _HIT_RIDER_DAMAGE_FIELDS, f"{label}.damage", species_id)
        if set(damage) != _HIT_RIDER_DAMAGE_FIELDS:
            raise _error(
                species_id, f"{label}.damage requires dice and type",
            )
        _validate_dice(damage.get("dice"), f"{label}.damage.dice", species_id)
        if not isinstance(damage.get("type"), str) or not damage["type"]:
            raise _error(species_id, f"{label}.damage.type must be a damage type")
    if "condition" in effect:
        condition = effect["condition"]
        if not isinstance(condition, Mapping):
            raise _error(species_id, f"{label}.condition must be an object")
        _reject_unknown(
            condition, _HIT_RIDER_CONDITION_FIELDS, f"{label}.condition", species_id,
        )
        if not isinstance(condition.get("code"), str) or not condition["code"]:
            raise _error(species_id, f"{label}.condition.code must be a condition id")
        size = condition.get("max_target_size")
        if size is not None and (not isinstance(size, str) or size not in TARGET_SIZES):
            raise _error(
                species_id, f"{label}.condition.max_target_size is not a size",
            )
    if "speed_penalty" in effect:
        penalty = effect["speed_penalty"]
        if not isinstance(penalty, Mapping):
            raise _error(species_id, f"{label}.speed_penalty must be an object")
        _reject_unknown(
            penalty, _HIT_RIDER_SPEED_FIELDS, f"{label}.speed_penalty", species_id,
        )
        if set(penalty) != _HIT_RIDER_SPEED_FIELDS:
            raise _error(
                species_id, f"{label}.speed_penalty requires feet and until",
            )
        if not _is_positive_int(penalty.get("feet")):
            raise _error(
                species_id, f"{label}.speed_penalty.feet must be a positive integer",
            )
        if penalty.get("until") != RIDER_SPEED_UNTIL:
            raise _error(
                species_id,
                f"{label}.speed_penalty.until must be {RIDER_SPEED_UNTIL!r}",
            )


def _validate_effect(
    effect: Any, label: str, species_id: str,
) -> None:
    if not isinstance(effect, Mapping):
        raise _error(species_id, f"{label} must be an object")
    kind = effect.get("kind")
    if not isinstance(kind, str) or kind not in EFFECT_KINDS:
        raise _error(species_id, f"{label} declares an unknown effect kind: {kind!r}")
    allowed = EFFECT_FIELDS[kind]
    unknown = sorted(set(effect) - allowed - {"kind"})
    if unknown:
        raise _error(
            species_id, f"{label} has unknown field: {unknown[0]!r}",
        )

    if kind == "damage_resistance":
        if not isinstance(effect.get("damage_type"), str) or not effect["damage_type"]:
            raise _error(species_id, f"{label}.damage_type must be a damage type")
    elif kind == "save_advantage":
        has_abilities = "abilities" in effect
        has_condition = "against_condition" in effect
        if has_abilities == has_condition:
            raise _error(
                species_id,
                f"{label} requires exactly one of abilities or against_condition",
            )
        if has_abilities:
            _validate_ability_list(effect["abilities"], f"{label}.abilities", species_id)
        else:
            _validate_condition_name(
                effect["against_condition"], f"{label}.against_condition", species_id,
            )
    elif kind == "check_advantage":
        _validate_ability_list(effect.get("abilities"), f"{label}.abilities", species_id)
        purpose = effect.get("purpose")
        if not isinstance(purpose, str) or purpose not in CHECK_ADVANTAGE_PURPOSES:
            raise _error(species_id, f"{label}.purpose is not a known check purpose")
        if "against_condition" in effect:
            _validate_condition_name(
                effect["against_condition"], f"{label}.against_condition", species_id,
            )
    elif kind == "speed_set":
        if not _is_positive_int(effect.get("feet")):
            raise _error(species_id, f"{label}.feet must be a positive integer")
    elif kind == "sense_override":
        sense = effect.get("sense")
        if not isinstance(sense, str) or sense not in SENSE_CODES:
            raise _error(species_id, f"{label}.sense is not a known sense")
        if not _is_positive_int(effect.get("range_ft")):
            raise _error(species_id, f"{label}.range_ft must be a positive integer")
    elif kind in {
        "grant_heroic_inspiration", "dash", "drop_to_one_hp", "teleport",
        "reroll_natural_one", "rest_awareness", "magic_sleep_immunity",
        "creature_space_passage", "creature_obscurement",
    }:
        pass
    elif kind == "temp_hp":
        amount = effect.get("amount")
        if amount != PROFICIENCY_BONUS_TOKEN and not _is_positive_int(amount):
            raise _error(
                species_id,
                f"{label}.amount must be a positive integer or {PROFICIENCY_BONUS_TOKEN!r}",
            )
    elif kind == "grant_flight":
        if not _is_positive_int(effect.get("minutes")):
            raise _error(species_id, f"{label}.minutes must be a positive integer")
        if effect.get("speed_from") != "walk":
            raise _error(species_id, f"{label}.speed_from must be 'walk'")
        ends_on = effect.get("ends_on")
        if not isinstance(ends_on, list) or not ends_on:
            raise _error(species_id, f"{label}.ends_on must be a non-empty array")
        seen_ends: set[str] = set()
        for reason in ends_on:
            if not isinstance(reason, str) or reason not in FLIGHT_END_REASONS:
                raise _error(species_id, f"{label}.ends_on has an unknown reason")
            if reason in seen_ends:
                raise _error(species_id, f"{label}.ends_on repeats {reason!r}")
            seen_ends.add(reason)
    elif kind == "large_form":
        if not _is_positive_int(effect.get("minutes")):
            raise _error(species_id, f"{label}.minutes must be a positive integer")
        _validate_ability_list(
            effect.get("check_advantage"), f"{label}.check_advantage", species_id,
        )
        if not _is_positive_int(effect.get("speed_bonus")):
            raise _error(species_id, f"{label}.speed_bonus must be a positive integer")
    elif kind == "hit_rider":
        _validate_hit_rider(effect, label, species_id)
    elif kind == "damage_reduction_reaction":
        _validate_dice(effect.get("dice"), f"{label}.dice", species_id)
        if effect.get("ability") not in ABILITY_IDS:
            raise _error(species_id, f"{label}.ability is not an ability id")
    elif kind == "retaliate_damage":
        _validate_dice(effect.get("dice"), f"{label}.dice", species_id)
        if not isinstance(effect.get("damage_type"), str) or not effect["damage_type"]:
            raise _error(species_id, f"{label}.damage_type must be a damage type")
    elif kind == "spell_grant":
        mode = effect.get("mode")
        if not isinstance(mode, str) or mode not in SPELL_GRANT_MODES:
            raise _error(species_id, f"{label}.mode must be cantrip or always_prepared")
        spell_ref = effect.get("spell_ref")
        if (
            not isinstance(spell_ref, str)
            or not spell_ref.startswith("spell:")
            or len(spell_ref) <= len("spell:")
        ):
            raise _error(species_id, f"{label}.spell_ref must be a spell reference")
        ability_choice = effect.get("ability_from_choice")
        if (
            not isinstance(ability_choice, str)
            or ability_choice not in SPELL_GRANT_ABILITY_CHOICES
        ):
            raise _error(species_id, f"{label}.ability_from_choice is not a spellcasting choice")
        if "replaceable" in effect:
            replaceable = effect["replaceable"]
            if (
                not isinstance(replaceable, str)
                or replaceable not in SPELL_GRANT_REPLACEABLES
            ):
                raise _error(species_id, f"{label}.replaceable is not a known replacement")
            if mode != "cantrip":
                raise _error(species_id, f"{label}.replaceable requires mode 'cantrip'")
    elif kind == "breath_weapon":
        shapes = effect.get("shapes")
        if not isinstance(shapes, list) or not shapes:
            raise _error(species_id, f"{label}.shapes must be a non-empty array")
        seen_shapes: set[str] = set()
        for shape in shapes:
            if not isinstance(shape, str) or shape not in BREATH_WEAPON_SHAPES:
                raise _error(species_id, f"{label}.shapes has an unknown shape: {shape!r}")
            if shape in seen_shapes:
                raise _error(species_id, f"{label}.shapes repeats {shape!r}")
            seen_shapes.add(shape)
    elif kind == "rest_duration":
        rest = effect.get("rest")
        if not isinstance(rest, str) or rest not in REST_DURATION_KINDS:
            raise _error(species_id, f"{label}.rest must be short or long")
        if not _is_positive_int(effect.get("minutes")):
            raise _error(species_id, f"{label}.minutes must be a positive integer")
    elif kind == "tremorsense":
        if not _is_positive_int(effect.get("range_ft")):
            raise _error(species_id, f"{label}.range_ft must be a positive integer")
        if not _is_positive_int(effect.get("minutes")):
            raise _error(species_id, f"{label}.minutes must be a positive integer")
    elif kind == "clockwork_device":
        problem = clockwork_device_problem(effect)
        if problem:
            raise _error(species_id, f"{label}.{problem}")
    elif kind == "carrying_capacity":
        if not _is_positive_int(effect.get("size_steps")):
            raise _error(species_id, f"{label}.size_steps must be a positive integer")


def _when_choice_key(rule: Mapping[str, Any]) -> tuple[str, str]:
    when = rule.get("when_choice")
    if not isinstance(when, Mapping):
        return "", ""
    return str(when.get("choice_id") or ""), str(when.get("option_id") or "")


def _mutually_exclusive_rules(
    first: Mapping[str, Any], second: Mapping[str, Any],
) -> bool:
    first_choice, first_option = _when_choice_key(first)
    second_choice, second_option = _when_choice_key(second)
    return bool(
        first_choice
        and first_choice == second_choice
        and first_option
        and second_option
        and first_option != second_option
    )


def _validate_uses(
    uses: Any, rule: Mapping[str, Any], label: str, species_id: str,
    seen_resource_uses: dict[str, dict[str, Any]],
) -> None:
    if not isinstance(uses, Mapping):
        raise _error(species_id, f"{label}.uses must be an object")
    _reject_unknown(uses, USES_FIELDS, f"{label}.uses", species_id)
    resource_id = _require_snake(
        uses.get("resource_id"), f"{label}.uses.resource_id", species_id,
    )
    maximum = uses.get("maximum")
    if maximum != PROFICIENCY_BONUS_TOKEN and not (
        _is_int(maximum) and 1 <= maximum <= 20
    ):
        raise _error(
            species_id,
            f"{label}.uses.maximum must be 1-20 or {PROFICIENCY_BONUS_TOKEN!r}",
        )
    recovery = uses.get("recovery")
    if not isinstance(recovery, str) or recovery not in USES_RECOVERIES:
        raise _error(species_id, f"{label}.uses.recovery is invalid")
    # 同一个 resource_id 可以出现在多条规则上（例如巨人先祖的六个选项共用
    # 一个熟练加值池）：它们必须声明完全相同的 maximum/recovery，否则同一池
    # 会有两套上限，同步与恢复谁先谁后就成了未定义行为。定义不同的重名拒绝。
    signature = (maximum, recovery)
    record = seen_resource_uses.get(resource_id)
    if record is not None:
        if record["signature"] != signature:
            raise _error(
                species_id,
                f"{label}.uses returns resource_id {resource_id!r} with a different definition",
            )
        for previous in record["rules"]:
            exclusive = _mutually_exclusive_rules(previous, rule)
            previous_trait = str(previous.get("trait_id") or "")
            same_trait = bool(previous_trait) and previous_trait == str(rule.get("trait_id") or "")
            if not (exclusive or same_trait):
                raise _error(
                    species_id,
                    f"{label}.uses shares resource_id {resource_id!r} without "
                    "being mutually exclusive or sharing a trait",
                )
            if (
                not exclusive
                and str(previous.get("trigger") or "") == "on_hit"
                and str(rule.get("trigger") or "") == "on_hit"
            ):
                raise _error(
                    species_id,
                    f"{label}.uses shares resource_id {resource_id!r} with another "
                    "simultaneous on-hit rule",
                )
        record["rules"].append(rule)
    else:
        record = {"signature": signature, "rules": [rule]}
        seen_resource_uses[resource_id] = record
    if rule.get("trigger") == "passive":
        effects = rule.get("effects")
        kinds = {
            str(effect.get("kind")) for effect in effects
            if isinstance(effect, Mapping)
        } if isinstance(effects, list) else set()
        if "spell_grant" not in kinds:
            raise _error(
                species_id,
                f"{label}.uses is only allowed on active/triggered rules or spell grants",
            )


def validate_trait_rules(species: Mapping[str, Any]) -> None:
    """Reject malformed ``species.trait_rules`` declarations (structure only)."""

    species_id = str(species.get("id") or "<unknown>")
    raw_rules = species.get("trait_rules")
    if raw_rules is None:
        return
    if not isinstance(raw_rules, list):
        raise _error(species_id, "trait_rules must be an array")
    trait_ids = {
        str(row.get("id"))
        for row in species.get("traits") or []
        if isinstance(row, Mapping) and row.get("id")
    }
    choice_options: dict[str, set[str]] = {}
    for spec in species.get("choice_specs") or []:
        if not isinstance(spec, Mapping):
            continue
        choice_id = spec.get("id")
        if not isinstance(choice_id, str) or not choice_id:
            continue
        options: set[str] = set()
        for key in ("option_ids", "option_refs"):
            declared = spec.get(key)
            if isinstance(declared, list):
                options.update(str(option) for option in declared if isinstance(option, str))
        choice_options[choice_id] = options

    seen_rule_ids: set[str] = set()
    seen_resource_uses: dict[str, dict[str, Any]] = {}
    for index, rule in enumerate(raw_rules):
        label = f"trait_rules[{index}]"
        if not isinstance(rule, Mapping):
            raise _error(species_id, f"{label} must be an object")
        _reject_unknown(rule, TRAIT_RULE_FIELDS, label, species_id)

        rule_id = _require_snake(rule.get("id"), f"{label}.id", species_id)
        if rule_id in seen_rule_ids:
            raise _error(species_id, f"{label} duplicates trait rule id {rule_id!r}")
        seen_rule_ids.add(rule_id)
        label = f"trait_rules[{rule_id}]"

        trait_id = rule.get("trait_id")
        if not isinstance(trait_id, str) or trait_id not in trait_ids:
            raise _error(species_id, f"{label}.trait_id is not a declared trait: {trait_id!r}")

        minimum_level = rule.get("minimum_level", 1)
        if not _is_int(minimum_level) or not 1 <= minimum_level <= 20:
            raise _error(species_id, f"{label}.minimum_level must be 1-20")

        if "when_choice" in rule and rule["when_choice"] is not None:
            when = rule["when_choice"]
            if not isinstance(when, Mapping):
                raise _error(species_id, f"{label}.when_choice must be an object")
            _reject_unknown(when, WHEN_CHOICE_FIELDS, f"{label}.when_choice", species_id)
            choice_id = when.get("choice_id")
            option_id = when.get("option_id")
            if not isinstance(choice_id, str) or choice_id not in choice_options:
                raise _error(
                    species_id, f"{label}.when_choice names an unknown choice: {choice_id!r}",
                )
            if not isinstance(option_id, str) or option_id not in choice_options[choice_id]:
                raise _error(
                    species_id,
                    f"{label}.when_choice option is not allowed for {choice_id!r}: {option_id!r}",
                )

        trigger = rule.get("trigger")
        if not isinstance(trigger, str) or trigger not in SPECIES_TRAIT_TRIGGERS:
            raise _error(species_id, f"{label}.trigger is not a known trigger: {trigger!r}")

        effects = rule.get("effects")
        if not isinstance(effects, list) or not effects:
            raise _error(species_id, f"{label}.effects must be a non-empty array")
        for effect_index, effect in enumerate(effects):
            _validate_effect(effect, f"{label}.effects[{effect_index}]", species_id)
        effect_kinds = {
            str(effect.get("kind") or "") for effect in effects
            if isinstance(effect, Mapping)
        }
        if "breath_weapon" in effect_kinds and trigger != "attack_replace":
            raise _error(
                species_id, f"{label}.breath_weapon requires trigger 'attack_replace'",
            )
        if "reroll_natural_one" in effect_kinds and trigger != "d20_test":
            raise _error(
                species_id, f"{label}.reroll_natural_one requires trigger 'd20_test'",
            )
        if "clockwork_device" in effect_kinds and trigger != "activity":
            raise _error(species_id, f"{label}.clockwork_device requires trigger 'activity'")
        if trigger == "activity" and "clockwork_device" not in effect_kinds:
            raise _error(species_id, f"{label} with trigger 'activity' needs a clockwork_device")

        if "uses" in rule and rule["uses"] is not None:
            _validate_uses(rule["uses"], rule, label, species_id, seen_resource_uses)


def _catalog_condition_ids(bundle: Any) -> set[str]:
    combat = bundle.get("combat_catalog", "srd_combat_core") or {}
    if not isinstance(combat, Mapping):
        return set()
    ids: set[str] = set()
    for key in ("conditions", "condition_effects"):
        table = combat.get(key)
        if isinstance(table, Mapping):
            ids.update(str(condition_id) for condition_id in table)
    return ids


def _catalog_spells(bundle: Any) -> dict[str, dict[str, Any]]:
    raw = bundle.get("spell_catalog", "srd_spells") or {}
    rows = raw.get("spells") if isinstance(raw, Mapping) else None
    spells: dict[str, dict[str, Any]] = {}
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, Mapping) and isinstance(row.get("id"), str):
                spells[row["id"]] = dict(row)
    return spells


def _validate_effect_references(
    effect: Mapping[str, Any], label: str, species_id: str, *,
    condition_ids: set[str], spells: Mapping[str, dict[str, Any]],
) -> None:
    kind = str(effect.get("kind") or "")
    if kind == "damage_resistance":
        if effect["damage_type"] not in DAMAGE_TYPES:
            raise _error(
                species_id, f"{label} names an unknown damage type: {effect['damage_type']!r}",
            )
    elif kind == "save_advantage":
        condition = effect.get("against_condition")
        if condition is not None and condition not in condition_ids:
            raise _error(
                species_id, f"{label} names an unknown condition: {condition!r}",
            )
    elif kind == "check_advantage":
        condition = effect.get("against_condition")
        if condition is not None and condition not in condition_ids:
            raise _error(
                species_id, f"{label} names an unknown condition: {condition!r}",
            )
    elif kind == "hit_rider":
        damage = effect.get("damage")
        if isinstance(damage, Mapping) and damage["type"] not in DAMAGE_TYPES:
            raise _error(
                species_id, f"{label}.damage names an unknown damage type: {damage['type']!r}",
            )
        condition = effect.get("condition")
        if isinstance(condition, Mapping) and condition["code"] not in condition_ids:
            raise _error(
                species_id,
                f"{label}.condition names an unknown condition: {condition['code']!r}",
            )
    elif kind == "retaliate_damage":
        if effect["damage_type"] not in DAMAGE_TYPES:
            raise _error(
                species_id,
                f"{label} names an unknown damage type: {effect['damage_type']!r}",
            )
    elif kind == "spell_grant":
        spell_ref = str(effect["spell_ref"])
        spell_id = ref_id(spell_ref, "spell")
        spell = spells.get(spell_id)
        if spell is None:
            raise _error(species_id, f"{label} references an unknown spell: {spell_ref!r}")
        level = spell.get("level")
        mode = effect["mode"]
        if mode == "cantrip" and level != 0:
            raise _error(species_id, f"{label} declares a non-cantrip as a cantrip")
        if mode == "always_prepared" and (not _is_int(level) or level <= 0):
            raise _error(species_id, f"{label} declares a cantrip as always_prepared")
        if effect.get("replaceable") is not None:
            class_refs = spell.get("class_refs")
            if not isinstance(class_refs, list) or "class:wizard" not in class_refs:
                raise _error(
                    species_id,
                    f"{label} replaceable spell is not a Wizard cantrip: {spell_ref!r}",
                )


def validate_species_trait_rule_references(bundle: Any) -> None:
    """Fail closed on trait rules whose referenced catalog entries are missing."""

    species_list = bundle.list("species")
    if not any(
        isinstance(species, Mapping) and species.get("trait_rules")
        for species in species_list
    ):
        return
    condition_ids = _catalog_condition_ids(bundle)
    spells = _catalog_spells(bundle)
    for species in species_list:
        if not isinstance(species, Mapping):
            continue
        rules = species.get("trait_rules")
        if not rules:
            continue
        species_id = str(species.get("id") or "<unknown>")
        resistance_types = _resistance_types_by_choice(rules)
        for index, rule in enumerate(rules):
            if not isinstance(rule, Mapping):
                continue
            rule_label = f"trait_rules[{rule.get('id', index)}]"
            for effect_index, effect in enumerate(rule.get("effects") or []):
                if not isinstance(effect, Mapping):
                    continue
                _validate_effect_references(
                    effect,
                    f"{rule_label}.effects[{effect_index}]",
                    species_id,
                    condition_ids=condition_ids,
                    spells=spells,
                )
                if effect.get("kind") != "breath_weapon":
                    continue
                # 吐息伤害类型必须由同一 when_choice 的 damage_resistance 行
                # 绑定：同一条祖先选择同时给出抗性与吐息，不能另写一份类型。
                choice = _when_choice_key(rule)
                if not (choice[0] and choice[1]):
                    raise _error(
                        species_id,
                        f"{rule_label} breath_weapon needs when_choice to bind damage type",
                    )
                bound = resistance_types.get(choice)
                if bound is None or len(bound) != 1:
                    raise _error(
                        species_id,
                        f"{rule_label} breath_weapon needs exactly one damage_resistance "
                        "rule for the same choice",
                    )
                if bound[0] not in DAMAGE_TYPES:
                    raise _error(
                        species_id,
                        f"{rule_label} breath_weapon binds an unknown damage type: "
                        f"{bound[0]!r}",
                    )


def _resistance_types_by_choice(rules: Any) -> dict[tuple[str, str], list[str]]:
    """Damage types each ``(choice, option)`` declares via ``damage_resistance``."""

    result: dict[tuple[str, str], list[str]] = {}
    for rule in rules or ():
        if not isinstance(rule, Mapping):
            continue
        choice = _when_choice_key(rule)
        for effect in rule.get("effects") or []:
            if (
                isinstance(effect, Mapping)
                and effect.get("kind") == "damage_resistance"
            ):
                result.setdefault(choice, []).append(
                    str(effect.get("damage_type") or "")
                )
    return result


def _purpose_conditions(purpose: Any) -> set[str]:
    """Normalize a save purpose into the condition codes it is avoiding/ending."""

    if purpose is None:
        return set()
    if isinstance(purpose, str):
        return {purpose} if purpose else set()
    if isinstance(purpose, Mapping):
        for key in ("condition", "against_condition", "code"):
            value = purpose.get(key)
            if isinstance(value, str) and value:
                return {value}
        return set()
    if isinstance(purpose, (list, tuple, set, frozenset)):
        codes: set[str] = set()
        for item in purpose:
            codes.update(_purpose_conditions(item))
        return codes
    return set()


def species_rest_duration_minutes(
    load_bundle: Any,
    character: Mapping[str, Any] | None,
    rest: str,
    default: int,
) -> int:
    """The runtime default rest length, overridden by an active ``rest_duration``.

    Accepts either a canonical character or a sheet carrying ``ruleset_character``;
    the locale comes from the canonical sheet so the bundle matches derivation.
    """

    canonical: Any = character
    if isinstance(canonical, Mapping):
        nested = canonical.get("ruleset_character")
        if isinstance(nested, Mapping):
            canonical = nested
    if not isinstance(canonical, Mapping):
        return default
    bundle = load_bundle(str(canonical.get("locale") or ""))
    declared = SpeciesTraitResolver(bundle).rest_duration_minutes(canonical, rest)
    return default if declared is None else declared


class SpeciesTraitResolver:
    """Read-only resolution of ``species.trait_rules`` for one bundle.

    Results are computed fresh on every call (never cached on the character),
    so level-up, long rest and re-selection always read current canonical
    state.  Rows preserve declaration order and carry ``rule_id`` and
    ``source_ref = species:<species_id>:<rule_id>`` for event traceability.
    """

    __slots__ = ("bundle",)

    def __init__(self, bundle: LoadedRulesetBundle) -> None:
        self.bundle = bundle

    # -- identity / timing -------------------------------------------------

    @staticmethod
    def _species_ref(character: Mapping[str, Any] | None) -> str:
        if not isinstance(character, Mapping):
            return ""
        identity = character.get("identity")
        if isinstance(identity, Mapping):
            ref = identity.get("species_ref")
            if isinstance(ref, str) and ref:
                return ref
        ref = character.get("species_ref")
        if isinstance(ref, str) and ref:
            return ref
        sources = character.get("sources")
        if isinstance(sources, Mapping):
            ref = sources.get("species_ref")
            if isinstance(ref, str) and ref:
                return ref
        return ""

    def _species(self, character: Mapping[str, Any] | None) -> dict[str, Any] | None:
        species_ref = self._species_ref(character)
        species_id = ref_id(species_ref, "species")
        if not species_id:
            return None
        species = self.bundle.get("species", species_id)
        return species if isinstance(species, dict) else None

    @staticmethod
    def total_level(character: Mapping[str, Any] | None) -> int:
        if not isinstance(character, Mapping):
            return 1
        build = character.get("build")
        if isinstance(build, Mapping):
            class_levels = build.get("class_levels")
            if isinstance(class_levels, list):
                total = 0
                for row in class_levels:
                    if not isinstance(row, Mapping):
                        continue
                    level = row.get("level")
                    if _is_positive_int(level):
                        total += level
                if total > 0:
                    return total
            level = build.get("level")
            if _is_positive_int(level):
                return level
        level = character.get("level")
        if _is_positive_int(level):
            return level
        return 1

    @staticmethod
    def _choice_answers(character: Mapping[str, Any] | None) -> Mapping[str, Any]:
        if not isinstance(character, Mapping):
            return {}
        build = character.get("build")
        if isinstance(build, Mapping):
            answers = build.get("species_choice_answers")
            if isinstance(answers, Mapping):
                return answers
        answers = character.get("species_choice_answers")
        return answers if isinstance(answers, Mapping) else {}

    @classmethod
    def choice_answer(
        cls, character: Mapping[str, Any] | None, choice_id: str,
    ) -> str:
        """One persisted ``species_choice_answers`` entry, or ``""`` when absent."""

        value = cls._choice_answers(character).get(str(choice_id))
        return value if isinstance(value, str) else ""

    # -- active rows -------------------------------------------------------

    def active_rules(self, character: Mapping[str, Any] | None) -> list[dict[str, Any]]:
        """Active rules in declaration order for this character's species."""

        species = self._species(character)
        if species is None:
            return []
        species_id = str(species.get("id") or "")
        rules = species.get("trait_rules")
        if not isinstance(rules, list) or not rules:
            return []
        level = self.total_level(character)
        answers = self._choice_answers(character)
        rows: list[dict[str, Any]] = []
        for raw in rules:
            if not isinstance(raw, Mapping):
                continue
            minimum_level = raw.get("minimum_level", 1)
            if not _is_int(minimum_level) or level < minimum_level:
                continue
            when = raw.get("when_choice")
            if isinstance(when, Mapping):
                choice_id = when.get("choice_id")
                option_id = when.get("option_id")
                if answers.get(str(choice_id)) != option_id:
                    continue
            row = deepcopy(dict(raw))
            rule_id = str(raw.get("id") or "")
            row["rule_id"] = rule_id
            row["source_ref"] = f"species:{species_id}:{rule_id}"
            row["minimum_level"] = minimum_level if _is_int(minimum_level) else 1
            rows.append(row)
        return rows

    @staticmethod
    def _effects(
        rule: Mapping[str, Any], kind: str,
    ) -> list[Mapping[str, Any]]:
        effects = rule.get("effects")
        if not isinstance(effects, list):
            return []
        return [
            effect for effect in effects
            if isinstance(effect, Mapping) and effect.get("kind") == kind
        ]

    @staticmethod
    def _effect_row(
        rule: Mapping[str, Any], effect: Mapping[str, Any],
    ) -> dict[str, Any]:
        row = {
            key: deepcopy(value) for key, value in effect.items() if key != "kind"
        }
        row.update({
            "kind": str(effect.get("kind") or ""),
            "rule_id": str(rule.get("rule_id") or ""),
            "trait_id": str(rule.get("trait_id") or ""),
            "source_ref": str(rule.get("source_ref") or ""),
        })
        return row

    # -- passive projections ----------------------------------------------

    def damage_resistances(
        self, character: Mapping[str, Any] | None,
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for rule in self.active_rules(character):
            for effect in self._effects(rule, "damage_resistance"):
                rows.append(self._effect_row(rule, effect))
        return rows

    def resistance_source(
        self, character: Mapping[str, Any] | None, damage_type: str,
    ) -> str:
        """The winning active ``damage_resistance`` declaration for ``damage_type``."""

        rows = self.damage_resistances(character)
        for row in rows:
            if str(row.get("damage_type") or "") == damage_type:
                return str(row.get("source_ref") or "")
        return ""

    def check_advantage_event_sources(
        self, character: Mapping[str, Any] | None, ability: str, *,
        purpose: str = "",
    ) -> list[dict[str, str]]:
        """``check_advantage`` rows shaped as check event ``advantage_sources``."""

        return [
            {"code": str(row.get("source_ref") or ""), "mode": "advantage"}
            for row in self.check_advantage_sources(
                character, ability, purpose=purpose,
            )
            if row.get("source_ref")
        ]

    def save_advantage_sources(
        self, character: Mapping[str, Any] | None, ability: str, *,
        purpose: Any = "",
    ) -> list[dict[str, Any]]:
        """Advantage sources on a saving throw.

        ``purpose`` names the condition(s) the save is made to avoid or end; an
        ``against_condition`` row only applies when it matches that purpose.
        """

        if ability not in ABILITY_IDS:
            return []
        conditions = _purpose_conditions(purpose)
        rows: list[dict[str, Any]] = []
        for rule in self.active_rules(character):
            for effect in self._effects(rule, "save_advantage"):
                abilities = effect.get("abilities")
                if isinstance(abilities, list):
                    if ability not in abilities:
                        continue
                elif effect.get("against_condition") not in conditions:
                    continue
                row = self._effect_row(rule, effect)
                row["mode"] = "advantage"
                rows.append(row)
        return rows

    def check_advantage_sources(
        self, character: Mapping[str, Any] | None, ability: str, *,
        purpose: str = "", against_condition: str = "",
        now_minutes: int | None = None,
    ) -> list[dict[str, Any]]:
        """Advantage sources on an ability check.

        Two sources live here: static ``check_advantage`` rows with a declared
        purpose (escape checks), and an active long effect whose detail carries
        ``check_advantage`` abilities (Large Form's Strength checks).  The long
        effect is evaluated against the character's projected ``long_effects``;
        combat passes the already-expired-filtered view, while other callers
        may pass ``now_minutes`` to drop entries whose ``expires_at`` passed.
        """

        if ability not in ABILITY_IDS:
            return []
        rows: list[dict[str, Any]] = []
        if purpose:
            for rule in self.active_rules(character):
                for effect in self._effects(rule, "check_advantage"):
                    abilities = effect.get("abilities")
                    if not isinstance(abilities, list) or ability not in abilities:
                        continue
                    if effect.get("purpose") != purpose:
                        continue
                    required = effect.get("against_condition")
                    if required is not None and required != against_condition:
                        continue
                    row = self._effect_row(rule, effect)
                    row["mode"] = "advantage"
                    rows.append(row)
        if isinstance(character, Mapping):
            raw_effects = character.get("long_effects")
            if isinstance(raw_effects, Mapping):
                for effect_id, effect in raw_effects.items():
                    if not isinstance(effect, Mapping):
                        continue
                    if now_minutes is not None:
                        expires = effect.get("expires_at")
                        if (
                            _is_int(expires)
                            and now_minutes >= expires
                        ):
                            continue
                    detail = effect.get("detail")
                    if not isinstance(detail, Mapping):
                        continue
                    abilities = detail.get("check_advantage")
                    if not isinstance(abilities, list) or ability not in abilities:
                        continue
                    source_ref = str(
                        detail.get("source_ref")
                        or effect.get("feature_id")
                        or ""
                    )
                    if not source_ref:
                        continue
                    rows.append({
                        "kind": "check_advantage",
                        "abilities": list(abilities),
                        "rule_id": str(detail.get("rule_id") or ""),
                        "source_ref": source_ref,
                        "effect_id": str(effect_id),
                        "mode": "advantage",
                    })
        return rows

    def speed_modifiers(
        self, character: Mapping[str, Any] | None,
    ) -> list[dict[str, Any]]:
        """Active ``speed_set`` rows; consumers take the max with base speed."""

        rows: list[dict[str, Any]] = []
        for rule in self.active_rules(character):
            for effect in self._effects(rule, "speed_set"):
                rows.append(self._effect_row(rule, effect))
        return rows

    def base_speed(
        self, character: Mapping[str, Any] | None, base_speed: int,
    ) -> int:
        """Effective base Speed: the original value or any active ``speed_set``.

        The maximum is taken *before* feature bonuses and armor penalties are
        added by ``derive_speed``, so a higher species value is never added
        twice.
        """

        best = int(base_speed)
        for row in self.speed_modifiers(character):
            feet = row.get("feet")
            if _is_positive_int(feet) and feet > best:
                best = feet
        return best

    def rest_duration_minutes(
        self, character: Mapping[str, Any] | None, rest: str,
    ) -> int | None:
        """Shortest declared ``rest_duration`` for ``rest``, or ``None``.

        Elven Trance finishes a long rest in 4 hours instead of 8.  Active
        declarations cannot add or stack: the shortest length wins, so the
        answer never depends on rule order.
        """

        if rest not in REST_DURATION_KINDS:
            return None
        shortest: int | None = None
        for rule in self.active_rules(character):
            for effect in self._effects(rule, "rest_duration"):
                if effect.get("rest") != rest:
                    continue
                minutes = effect.get("minutes")
                if not _is_positive_int(minutes):
                    continue
                if shortest is None or minutes < shortest:
                    shortest = minutes
        return shortest

    def _first_effect_source(
        self, character: Mapping[str, Any] | None, kind: str,
    ) -> str:
        """Source ref of the first active rule with an effect of ``kind``."""

        for rule in self.active_rules(character):
            if self._effects(rule, kind):
                return str(rule.get("source_ref") or "")
        return ""

    def carrying_capacity_size_steps(
        self, character: Mapping[str, Any] | None,
    ) -> int:
        """Size steps carrying capacity counts as larger; 0 when none."""

        return sum(
            effect["size_steps"]
            for rule in self.active_rules(character)
            for effect in self._effects(rule, "carrying_capacity")
            if _is_positive_int(effect.get("size_steps"))
        )

    def rest_awareness_source(self, character: Mapping[str, Any] | None) -> str:
        """Source ref of an active ``rest_awareness`` rule, or ``""``.

        Such a character remains conscious while resting, so a long rest does
        not expose them to surprise for being asleep.
        """

        return self._first_effect_source(character, "rest_awareness")

    def magic_sleep_immunity_source(
        self, character: Mapping[str, Any] | None,
    ) -> str:
        """Source ref of an active ``magic_sleep_immunity`` rule, or ``""``.

        Blocks conditions applied by sleep magic (any effect item whose
        condition carries ``meta.magic_sleep: true``), not ordinary
        unconsciousness or non-magical sleep.
        """

        return self._first_effect_source(character, "magic_sleep_immunity")

    def creature_space_passage_source(
        self, character: Mapping[str, Any] | None,
    ) -> str:
        """Source ref of an active ``creature_space_passage`` rule, or ``""``.

        Halfling Nimbleness: the character may move through the space of any
        creature a size larger than them, but still cannot stop there.  The
        common creature-space rule remains the baseline; this only widens the
        larger-creature clause for the declared character.
        """

        return self._first_effect_source(character, "creature_space_passage")

    def creature_obscurement_source(
        self, character: Mapping[str, Any] | None,
    ) -> str:
        """Source ref of an active ``creature_obscurement`` rule, or ``""``.

        Naturally Stealthy: the character may take the Hide action while
        obscured only by a creature at least one size larger than them.  This
        grants Hide eligibility only; it does not change ordinary sight,
        obscurement, cover or attack rules.
        """

        return self._first_effect_source(character, "creature_obscurement")

    def triggered_effect_rows(
        self, character: Mapping[str, Any] | None, trigger: str, kind: str,
    ) -> list[dict[str, Any]]:
        """Effects of one kind on active rules with the given trigger."""

        rows: list[dict[str, Any]] = []
        for rule in self.active_rules(character):
            if rule.get("trigger") != trigger:
                continue
            for effect in self._effects(rule, kind):
                rows.append(self._effect_row(rule, effect))
        return rows

    def effective_sense_rows(
        self, character: Mapping[str, Any] | None, *,
        now_minutes: int | None = None,
    ) -> list[dict[str, Any]]:
        """Species base senses overlaid with ``sense_override`` and live effects.

        Rows keep the ``{code, range_ft, source}`` shape combat consumes; the
        highest range wins per sense code, and ``source`` records the winner
        (``species:<id>`` or ``species:<id>:<rule_id>``).  Timed non-visual
        senses (Stonecunning's Tremorsense) are declared by an active
        ``long_effects`` detail ``senses`` list; combat passes its already
        filtered view, other callers may pass ``now_minutes`` to drop expired
        entries themselves.
        """

        species = self._species(character)
        if species is None:
            return []
        species_id = str(species.get("id") or "")
        base_rows = sense_rows(species, source=f"species:{species_id}")
        order: list[str] = []
        best: dict[str, dict[str, Any]] = {}
        for row in base_rows:
            code = str(row.get("code") or "")
            if not code:
                continue
            order.append(code)
            best[code] = dict(row)
        for rule in self.active_rules(character):
            for effect in self._effects(rule, "sense_override"):
                code = str(effect.get("sense") or "")
                range_ft = effect.get("range_ft")
                if code not in SENSE_CODES or not _is_positive_int(range_ft):
                    continue
                current = best.get(code)
                if current is not None and int(current.get("range_ft", 0)) >= range_ft:
                    continue
                if current is None:
                    order.append(code)
                best[code] = {
                    "code": code,
                    "range_ft": range_ft,
                    "source": str(rule.get("source_ref") or ""),
                }
        raw_effects = (
            character.get("long_effects")
            if isinstance(character, Mapping)
            else None
        )
        if isinstance(raw_effects, Mapping):
            for effect in raw_effects.values():
                if not isinstance(effect, Mapping):
                    continue
                expires = effect.get("expires_at")
                if (
                    now_minutes is not None
                    and _is_int(expires)
                    and now_minutes >= expires
                ):
                    continue
                detail = effect.get("detail")
                if not isinstance(detail, Mapping):
                    continue
                rows = detail.get("senses")
                if not isinstance(rows, list):
                    continue
                source_ref = str(
                    detail.get("source_ref")
                    or effect.get("feature_id")
                    or ""
                )
                for row in rows:
                    if not isinstance(row, Mapping):
                        continue
                    code = str(row.get("code") or "")
                    range_ft = row.get("range_ft")
                    if code not in ACTIVE_SENSE_CODES or not _is_positive_int(range_ft):
                        continue
                    current = best.get(code)
                    if current is not None and int(current.get("range_ft", 0)) >= range_ft:
                        continue
                    if current is None:
                        order.append(code)
                    best[code] = {
                        "code": code,
                        "range_ft": range_ft,
                        "source": source_ref,
                    }
        return [best[code] for code in order]

    # -- resource / capability / spell declarations ------------------------

    def resources(
        self, character: Mapping[str, Any] | None,
    ) -> list[dict[str, Any]]:
        """Species resource pools declared by active rules, with resolved max."""

        level = self.total_level(character)
        rows: list[dict[str, Any]] = []
        seen_resource_ids: set[str] = set()
        for rule in self.active_rules(character):
            uses = rule.get("uses")
            if not isinstance(uses, Mapping):
                continue
            resource_id = str(uses.get("resource_id") or "")
            # 共享池只投影一次：同 resource_id 的多条规则（互斥选项）共享
            # 同一份持久状态，先出现的活动规则提供稳定的来源与上限。
            if resource_id in seen_resource_ids:
                continue
            seen_resource_ids.add(resource_id)
            declared = uses.get("maximum")
            maximum = (
                proficiency_bonus(level)
                if declared == PROFICIENCY_BONUS_TOKEN
                else (declared if _is_int(declared) else 0)
            )
            rows.append({
                "resource_id": resource_id,
                "maximum": maximum,
                "recovery": str(uses.get("recovery") or ""),
                "rule_id": str(rule.get("rule_id") or ""),
                "trait_id": str(rule.get("trait_id") or ""),
                "source_ref": str(rule.get("source_ref") or ""),
            })
        return rows

    def trait_labels(
        self, character: Mapping[str, Any] | None,
    ) -> dict[str, str]:
        """Localized trait labels from the species entity overlay, when present."""

        species = self._species(character)
        if species is None:
            return {}
        raw = species.get("labels")
        if not isinstance(raw, Mapping):
            return {}
        return {
            str(key): str(value)
            for key, value in raw.items()
            if isinstance(key, str) and isinstance(value, str) and value
        }

    def active_rule_effect(
        self, character: Mapping[str, Any] | None, rule_id: str, kind: str,
    ) -> tuple[dict[str, Any] | None, dict[str, Any]]:
        """The active rule named ``rule_id`` and its first effect of ``kind``."""

        wanted = str(rule_id or "")
        for rule in self.active_rules(character):
            if str(rule.get("rule_id") or "") != wanted:
                continue
            effects = self._effects(rule, kind)
            return rule, (deepcopy(dict(effects[0])) if effects else {})
        return None, {}

    def drop_to_one_resource(
        self, character: Mapping[str, Any] | None,
    ) -> str:
        """Resource id of the active ``on_reduced_to_0`` rule that drops to 1 HP."""

        for rule in self.active_rules(character):
            if str(rule.get("trigger") or "") != "on_reduced_to_0":
                continue
            if not self._effects(rule, "drop_to_one_hp"):
                continue
            uses = rule.get("uses")
            if isinstance(uses, Mapping) and uses.get("resource_id"):
                return str(uses["resource_id"])
        return ""

    def breath_weapon_profile(
        self, character: Mapping[str, Any] | None, rule_id: str = "",
    ) -> dict[str, Any] | None:
        """Active ``breath_weapon`` effect with its ancestry-bound type and dice.

        The damage type is not a second declaration: it is read from the active
        ``damage_resistance`` rule carrying the same ``when_choice`` option
        (loading rejects a breath rule without that sibling).  Dice follow the
        character's total level, the same ``1/5/11/17`` steps as the sheet.
        """

        rules = self.active_rules(character)
        wanted = str(rule_id or "")
        resistance_types = _resistance_types_by_choice(rules)
        for rule in rules:
            if wanted and str(rule.get("rule_id") or "") != wanted:
                continue
            effects = self._effects(rule, "breath_weapon")
            if not effects:
                continue
            choice = _when_choice_key(rule)
            bound = resistance_types.get(choice) or []
            if not bound:
                return None
            damage_type = bound[0]
            row = self._effect_row(rule, effects[0])
            row["damage_type"] = damage_type
            row["dice"] = breath_weapon_dice(self.total_level(character))
            uses = rule.get("uses")
            if isinstance(uses, Mapping):
                row["uses"] = deepcopy(dict(uses))
            return row
        return None

    def luck_reroll_source(
        self, character: Mapping[str, Any] | None,
    ) -> str:
        """Source ref of the active ``d20_test`` natural-1 reroll rule, or empty."""

        for rule in self.active_rules(character):
            if str(rule.get("trigger") or "") != "d20_test":
                continue
            if self._effects(rule, "reroll_natural_one"):
                return str(rule.get("source_ref") or "")
        return ""

    def spell_grants(
        self, character: Mapping[str, Any] | None,
    ) -> list[dict[str, Any]]:
        """Declared species spell grants from active rules."""

        rows: list[dict[str, Any]] = []
        for rule in self.active_rules(character):
            uses = rule.get("uses")
            for effect in self._effects(rule, "spell_grant"):
                row = self._effect_row(rule, effect)
                if isinstance(uses, Mapping):
                    row["uses"] = deepcopy(dict(uses))
                rows.append(row)
        return rows
