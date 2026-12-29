"""Species trait rule declaration, validation and resolver skeleton (S1).

Pins the closed ``species.trait_rules`` contract: malformed declarations fail
at load, catalog references fail closed once the bundle is assembled, and the
resolver selects active rows from total level and persisted species choices
in declaration order.  No combat behavior is wired by this slice.
"""

from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from src.rulesets.bundle import LoadedRulesetBundle, RulesetBundleLoader
from src.rulesets.dnd2024.character.species import (
    SpeciesDeclarationError,
    validate_species_declarations,
)
from src.rulesets.dnd2024.character.species_rules import (
    EFFECT_KINDS,
    SpeciesTraitResolver,
    validate_trait_rules,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def bundle() -> LoadedRulesetBundle:
    return RulesetBundleLoader(ROOT / "templates" / "rulesets").load(
        "dnd2024_srd", "en",
    )


def _species_with_rules(rules: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": "testling",
        "traits": [{
            "id": "trait_a",
            "source_ref": "test:original",
            "automation_level": "guided",
        }],
        "choice_specs": [{
            "id": "lineage",
            "count": 1,
            "option_ids": ["alpha", "beta"],
        }],
        "trait_rules": rules,
    }


def _rule(**overrides: Any) -> dict[str, Any]:
    rule: dict[str, Any] = {
        "id": "rule_one",
        "trait_id": "trait_a",
        "trigger": "passive",
        "effects": [{"kind": "dash"}],
    }
    rule.update(overrides)
    return rule


def _elf_species(
    bundle: LoadedRulesetBundle, rules: list[dict[str, Any]],
) -> dict[str, Any]:
    species = bundle.get("species", "elf")
    assert species is not None
    species["trait_rules"] = rules
    return species


def _with_species(
    bundle: LoadedRulesetBundle, *species_list: dict[str, Any],
) -> LoadedRulesetBundle:
    entities = dict(bundle.entities)
    species_map = dict(entities.get("species", {}))
    for species in species_list:
        species_map[str(species["id"])] = species
    entities["species"] = species_map
    return replace(bundle, entities=entities)


def _elf_resolver(
    bundle: LoadedRulesetBundle, rules: list[dict[str, Any]],
) -> tuple[SpeciesTraitResolver, LoadedRulesetBundle]:
    modified = _with_species(bundle, _elf_species(bundle, rules))
    return SpeciesTraitResolver(modified), modified


def _drow_character(level: int = 1) -> dict[str, Any]:
    return {
        "identity": {"species_ref": "species:elf"},
        "build": {
            "level": level,
            "class_levels": [{"class_ref": "class:fighter", "level": level}],
            "species_choice_answers": {
                "elven_lineage": "drow",
                "lineage_spellcasting_ability": "int",
            },
        },
    }


# ---------------------------------------------------------------------------
# 1. Structural validation: closed fields, ids, choices, effects, uses


def test_existing_bundle_species_validate_without_trait_rules(
    bundle: LoadedRulesetBundle,
) -> None:
    validate_species_declarations(bundle)
    for species in bundle.list("species"):
        assert "trait_rules" not in species or isinstance(species["trait_rules"], list)


def test_a_valid_declaration_passes_and_keeps_existing_fields(
    bundle: LoadedRulesetBundle,
) -> None:
    rules = [
        _rule(trait_id="fey_ancestry"),
        _rule(
            id="beta_speed",
            trait_id="elven_lineage",
            minimum_level=3,
            when_choice={"choice_id": "elven_lineage", "option_id": "wood_elf"},
            trigger="bonus_action",
            effects=[{"kind": "speed_set", "feet": 35}],
            uses={"resource_id": "lineage_uses", "maximum": "proficiency_bonus", "recovery": "long_rest"},
        ),
    ]
    modified = _with_species(bundle, _elf_species(bundle, rules))
    validate_species_declarations(modified)
    validate_trait_rules(_elf_species(bundle, rules))


@pytest.mark.parametrize(
    ("rule", "fragment"),
    [
        (_rule(extra=1), "unknown field: 'extra'"),
        (_rule(trait_id="missing_trait"), "not a declared trait"),
        (
            _rule(when_choice={"choice_id": "missing_choice", "option_id": "alpha"}),
            "unknown choice",
        ),
        (
            _rule(when_choice={"choice_id": "lineage", "option_id": "gamma"}),
            "option is not allowed",
        ),
        (
            _rule(when_choice={"choice_id": "lineage"}),
            "option is not allowed",
        ),
        (_rule(when_choice={"choice_id": "lineage", "option_id": "alpha", "x": 1}), "unknown field"),
        (_rule(id="Bad-Id"), "snake_case"),
        (_rule(minimum_level=0), "minimum_level"),
        (_rule(minimum_level=21), "minimum_level"),
        (_rule(minimum_level=True), "minimum_level"),
        (_rule(trigger="reaction"), "trigger"),
        (_rule(effects=[]), "non-empty array"),
        (_rule(effects=[{"kind": "unknown_kind"}]), "unknown effect kind"),
        (_rule(effects=[{"kind": "dash", "extra": True}]), "unknown field"),
        (_rule(effects=[{"kind": "damage_resistance"}]), "damage_type"),
        (
            _rule(effects=[{"kind": "save_advantage"}]),
            "exactly one of abilities or against_condition",
        ),
        (
            _rule(effects=[{
                "kind": "save_advantage",
                "abilities": ["wis"],
                "against_condition": "charmed",
            }]),
            "exactly one of abilities or against_condition",
        ),
        (
            _rule(effects=[{"kind": "save_advantage", "against_condition": "blinded"}]),
            "against_condition",
        ),
        (
            _rule(effects=[{"kind": "check_advantage", "abilities": ["str"], "purpose": "other"}]),
            "check purpose",
        ),
        (_rule(effects=[{"kind": "speed_set", "feet": 0}]), "feet"),
        (
            _rule(effects=[{"kind": "sense_override", "sense": "tremorsense", "range_ft": 60}]),
            "known sense",
        ),
        (_rule(effects=[{"kind": "temp_hp", "amount": 0}]), "amount"),
        (
            _rule(effects=[{"kind": "grant_flight", "minutes": 10, "speed_from": "fly", "ends_on": ["retire"]}]),
            "speed_from",
        ),
        (
            _rule(effects=[{"kind": "grant_flight", "minutes": 10, "speed_from": "walk", "ends_on": []}]),
            "non-empty array",
        ),
        (
            _rule(effects=[{"kind": "large_form", "minutes": 10, "check_advantage": ["str"], "speed_bonus": -1}]),
            "speed_bonus",
        ),
        (_rule(effects=[{"kind": "hit_rider"}]), "at least one"),
        (
            _rule(effects=[{"kind": "hit_rider", "damage": {"dice": "bad", "type": "cold"}}]),
            "dice formula",
        ),
        (
            _rule(effects=[{"kind": "hit_rider", "condition": {"code": "poisoned", "max_target_size": "mini"}}]),
            "max_target_size",
        ),
        (
            _rule(effects=[{"kind": "hit_rider", "speed_penalty": {"feet": 10, "until": "later"}}]),
            "until",
        ),
        (
            _rule(effects=[{"kind": "hit_rider", "speed_penalty": {"feet": 0, "until": "start_of_your_next_turn"}}]),
            "feet must be a positive integer",
        ),
        (
            _rule(effects=[{"kind": "hit_rider", "speed_penalty": {
                "feet": 10, "until": "start_of_your_next_turn", "condition": "x",
            }}]),
            "unknown field",
        ),
        (
            _rule(effects=[{"kind": "damage_reduction_reaction", "dice": "1d6", "ability": "luck"}]),
            "ability",
        ),
        (
            _rule(trigger="activity", effects=[{"kind": "clockwork_device", "minutes": 10}]),
            "lifetime_minutes",
        ),
        (
            _rule(trigger="activity", effects=[{
                "kind": "clockwork_device", "minutes": 10, "lifetime_minutes": 480,
                "max_devices": 3, "size": "huge",
                "armor_class": 5, "hit_points": 1,
            }]),
            "size must be a known size",
        ),
        (
            _rule(effects=[{
                "kind": "clockwork_device", "minutes": 10, "lifetime_minutes": 480,
                "max_devices": 3, "size": "tiny", "armor_class": 5, "hit_points": 1,
            }]),
            "requires trigger 'activity'",
        ),
        (
            _rule(trigger="activity", effects=[{"kind": "dash"}]),
            "needs a clockwork_device",
        ),
        (
            _rule(effects=[{"kind": "retaliate_damage", "dice": "1d6", "damage_type": ""}]),
            "damage_type",
        ),
        (
            _rule(effects=[{
                "kind": "spell_grant",
                "mode": "ritual",
                "spell_ref": "spell:prestidigitation",
                "ability_from_choice": "lineage_spellcasting_ability",
            }]),
            "mode",
        ),
        (
            _rule(effects=[{
                "kind": "spell_grant",
                "mode": "cantrip",
                "spell_ref": "prestidigitation",
                "ability_from_choice": "lineage_spellcasting_ability",
            }]),
            "spell reference",
        ),
        (
            _rule(effects=[{
                "kind": "spell_grant",
                "mode": "always_prepared",
                "spell_ref": "spell:prestidigitation",
                "ability_from_choice": "lineage_spellcasting_ability",
                "replaceable": "wizard_cantrip_long_rest",
            }]),
            "replaceable requires mode 'cantrip'",
        ),
        (
            _rule(effects=[{"kind": "breath_weapon", "shapes": []}]),
            "non-empty array",
        ),
        (
            _rule(effects=[{"kind": "breath_weapon", "shapes": ["cube"]}]),
            "unknown shape",
        ),
        (_rule(effects=[{"kind": "breath_weapon", "shapes": ["cone_15", "cone_15"]}]), "repeats"),
        (
            _rule(effects=[{"kind": "rest_duration", "rest": "long_rest", "minutes": 240}]),
            "rest must be short or long",
        ),
        (
            _rule(effects=[{"kind": "rest_duration", "rest": [], "minutes": 240}]),
            "rest must be short or long",
        ),
        (
            _rule(effects=[{"kind": "rest_awareness", "x": 1}]),
            "unknown field",
        ),
        (
            _rule(effects=[{"kind": "magic_sleep_immunity", "x": 1}]),
            "unknown field",
        ),
        (
            _rule(effects=[{"kind": "creature_space_passage", "x": 1}]),
            "unknown field",
        ),
        (
            _rule(effects=[{"kind": "creature_obscurement", "x": 1}]),
            "unknown field",
        ),
        (
            _rule(effects=[{"kind": "carrying_capacity", "size_steps": 0}]),
            "size_steps",
        ),
        (
            _rule(effects=[{"kind": "carrying_capacity", "size_steps": -1}]),
            "size_steps",
        ),
        (
            _rule(effects=[{"kind": "carrying_capacity", "size_steps": True}]),
            "size_steps",
        ),
        (
            _rule(effects=[{"kind": "carrying_capacity", "size_steps": "1"}]),
            "size_steps",
        ),
        (
            _rule(effects=[{"kind": "carrying_capacity"}]),
            "size_steps",
        ),
        (
            _rule(effects=[{"kind": "carrying_capacity", "size_steps": 1, "x": 1}]),
            "unknown field",
        ),
        (
            _rule(effects=[{"kind": "rest_duration", "rest": "long", "minutes": 0}]),
            "positive integer",
        ),
        (
            _rule(uses={"resource_id": "uses", "maximum": 0, "recovery": "long_rest"}),
            "maximum",
        ),
        (
            _rule(uses={"resource_id": "uses", "maximum": 1, "recovery": "short_rest"}),
            "recovery",
        ),
        (
            _rule(uses={"resource_id": "Bad-Id", "maximum": 1, "recovery": "long_rest"}),
            "snake_case",
        ),
        (_rule(uses={"resource_id": "uses", "maximum": 1, "recovery": "long_rest", "x": 1}), "unknown field"),
        (
            _rule(
                effects=[{"kind": "dash"}],
                uses={"resource_id": "dash_uses", "maximum": 1, "recovery": "long_rest"},
            ),
            "only allowed on active/triggered rules or spell grants",
        ),
    ],
)
def test_malformed_trait_rules_are_rejected_structurally(
    rule: dict[str, Any], fragment: str,
) -> None:
    with pytest.raises(SpeciesDeclarationError, match=fragment):
        validate_trait_rules(_species_with_rules([rule]))


def test_trait_rules_must_be_an_array_and_ids_are_unique() -> None:
    with pytest.raises(SpeciesDeclarationError, match="trait_rules must be an array"):
        validate_trait_rules({"id": "x", "traits": [], "trait_rules": {}})
    with pytest.raises(SpeciesDeclarationError, match="duplicates trait rule id"):
        validate_trait_rules(_species_with_rules([_rule(), _rule()]))
    # 同一 resource_id 可被多条规则共享（巨人先祖六选项共用一个池），但
    # 共享的定义必须一致；上限或恢复方式不同的重名拒绝加载。
    with pytest.raises(SpeciesDeclarationError, match="different definition"):
        first = _rule(
            id="one",
            trigger="bonus_action",
            uses={"resource_id": "shared", "maximum": 1, "recovery": "long_rest"},
        )
        second = _rule(
            id="two",
            trigger="bonus_action",
            uses={"resource_id": "shared", "maximum": 2, "recovery": "long_rest"},
        )
        validate_trait_rules(_species_with_rules([first, second]))
    shared_first = _rule(
        id="one",
        trigger="bonus_action",
        uses={"resource_id": "shared", "maximum": 1, "recovery": "long_rest"},
    )
    shared_second = _rule(
        id="two",
        trigger="bonus_action",
        uses={"resource_id": "shared", "maximum": 1, "recovery": "long_rest"},
    )
    validate_trait_rules(_species_with_rules([shared_first, shared_second]))


def test_uses_is_allowed_for_spell_grants_but_only_active_rules_otherwise() -> None:
    spell_rule = _rule(
        id="grant_spell",
        trait_id="trait_a",
        trigger="passive",
        effects=[{
            "kind": "spell_grant",
            "mode": "cantrip",
            "spell_ref": "spell:prestidigitation",
            "ability_from_choice": "lineage_spellcasting_ability",
        }],
        uses={"resource_id": "free_casts", "maximum": 1, "recovery": "long_rest"},
    )
    validate_trait_rules(_species_with_rules([spell_rule]))


def test_shared_pool_requires_mutual_exclusion_or_the_same_trait() -> None:
    def species_with_two_traits(rules: list[dict[str, Any]]) -> dict[str, Any]:
        species = _species_with_rules(rules)
        species["traits"].append({
            "id": "trait_b",
            "source_ref": "test:original",
            "automation_level": "guided",
        })
        return species

    shared = {"resource_id": "shared", "maximum": 1, "recovery": "long_rest"}
    unrelated = [
        _rule(id="one", trait_id="trait_a", trigger="bonus_action", uses=shared),
        _rule(id="two", trait_id="trait_b", trigger="bonus_action", uses=shared),
    ]
    with pytest.raises(SpeciesDeclarationError, match="mutually exclusive"):
        validate_trait_rules(species_with_two_traits(unrelated))

    same_trait = [
        _rule(id="one", trait_id="trait_a", trigger="bonus_action", uses=shared),
        _rule(id="two", trait_id="trait_a", trigger="bonus_action", uses=shared),
    ]
    validate_trait_rules(_species_with_rules(same_trait))

    exclusive = [
        _rule(
            id="alpha", trait_id="trait_a", trigger="on_hit",
            when_choice={"choice_id": "lineage", "option_id": "alpha"},
            uses=shared,
        ),
        _rule(
            id="beta", trait_id="trait_a", trigger="on_hit",
            when_choice={"choice_id": "lineage", "option_id": "beta"},
            uses=shared,
        ),
    ]
    validate_trait_rules(_species_with_rules(exclusive))


def test_shared_pool_rejects_ambiguous_simultaneous_on_hit_rules() -> None:
    shared = {"resource_id": "shared", "maximum": 1, "recovery": "long_rest"}
    rules = [
        _rule(
            id="strike_a", trait_id="trait_a", trigger="on_hit",
            effects=[{"kind": "hit_rider", "damage": {"dice": "1d4", "type": "cold"}}],
            uses=shared,
        ),
        _rule(
            id="strike_b", trait_id="trait_a", trigger="on_hit",
            effects=[{"kind": "hit_rider", "damage": {"dice": "1d4", "type": "fire"}}],
            uses=shared,
        ),
    ]
    with pytest.raises(SpeciesDeclarationError, match="simultaneous on-hit"):
        validate_trait_rules(_species_with_rules(rules))


def test_every_registered_effect_kind_accepts_its_closed_shape() -> None:
    rules = [
        _rule(id="resistance", effects=[{"kind": "damage_resistance", "damage_type": "fire"}]),
        _rule(id="save_condition", effects=[{"kind": "save_advantage", "against_condition": "charmed"}]),
        _rule(id="save_abilities", effects=[{"kind": "save_advantage", "abilities": ["dex", "wis"]}]),
        _rule(id="check_adv", effects=[{"kind": "check_advantage", "abilities": ["str"], "purpose": "end_grapple"}]),
        _rule(id="speed", effects=[{"kind": "speed_set", "feet": 35}]),
        _rule(id="sense", effects=[{"kind": "sense_override", "sense": "darkvision", "range_ft": 120}]),
        _rule(id="inspiration", trigger="on_long_rest", effects=[{"kind": "grant_heroic_inspiration"}]),
        _rule(id="dash", trigger="bonus_action", effects=[{"kind": "dash"}]),
        _rule(id="temp_hp", trigger="bonus_action", effects=[{"kind": "temp_hp", "amount": "proficiency_bonus"}]),
        _rule(id="one_hp", trigger="on_reduced_to_0", effects=[{"kind": "drop_to_one_hp"}]),
        _rule(id="flight", trigger="bonus_action", effects=[{
            "kind": "grant_flight", "minutes": 10, "speed_from": "walk",
            "ends_on": ["retire", "incapacitated"],
        }]),
        _rule(id="large", trigger="bonus_action", effects=[{
            "kind": "large_form", "minutes": 10,
            "check_advantage": ["str"], "speed_bonus": 10,
        }]),
        _rule(id="teleport", trigger="bonus_action", effects=[{"kind": "teleport"}]),
        _rule(id="rider", trigger="on_hit", effects=[{
            "kind": "hit_rider",
            "damage": {"dice": "1d4", "type": "cold"},
            "condition": {"code": "poisoned", "max_target_size": "large"},
            "speed_penalty": {"feet": 10, "until": "start_of_your_next_turn"},
        }]),
        _rule(id="reduce", trigger="on_damaged_reaction", effects=[{
            "kind": "damage_reduction_reaction", "dice": "1d12", "ability": "con",
        }]),
        _rule(id="retaliate", trigger="on_damaged_reaction", effects=[{
            "kind": "retaliate_damage", "dice": "1d8", "damage_type": "lightning",
        }]),
        _rule(id="spell", trigger="passive", effects=[{
            "kind": "spell_grant", "mode": "cantrip",
            "spell_ref": "spell:prestidigitation",
            "ability_from_choice": "lineage_spellcasting_ability",
            "replaceable": "wizard_cantrip_long_rest",
        }]),
        _rule(id="breath", trigger="attack_replace", effects=[{
            "kind": "breath_weapon", "shapes": ["cone_15", "line_30"],
        }]),
        _rule(id="luck", trigger="d20_test", effects=[{"kind": "reroll_natural_one"}]),
        _rule(id="rest", trigger="passive", effects=[{
            "kind": "rest_duration", "rest": "long", "minutes": 240,
        }]),
        _rule(id="rest_aware", trigger="passive", effects=[{"kind": "rest_awareness"}]),
        _rule(id="sleep_immune", trigger="passive", effects=[{"kind": "magic_sleep_immunity"}]),
        _rule(id="tremor", trigger="bonus_action", effects=[{
            "kind": "tremorsense", "range_ft": 60, "minutes": 10,
        }]),
        _rule(id="nimbleness", trigger="passive", effects=[{"kind": "creature_space_passage"}]),
        _rule(id="stealthy", trigger="passive", effects=[{"kind": "creature_obscurement"}]),
        _rule(id="clockwork", trigger="activity", effects=[{
            "kind": "clockwork_device", "minutes": 10, "lifetime_minutes": 480,
            "max_devices": 3, "size": "tiny", "armor_class": 5, "hit_points": 1,
        }]),
        _rule(id="carry", trigger="passive", effects=[{
            "kind": "carrying_capacity", "size_steps": 1,
        }]),
    ]
    assert {kind for rule in rules for kind in (e["kind"] for e in rule["effects"])} == EFFECT_KINDS
    validate_trait_rules(_species_with_rules(rules))


# ---------------------------------------------------------------------------
# 2. Catalog semantic validation at the bundle boundary


def test_catalog_backed_effects_pass_full_bundle_validation(
    bundle: LoadedRulesetBundle,
) -> None:
    rules = [
        _rule(id="resistance", trait_id="fey_ancestry", effects=[
            {"kind": "damage_resistance", "damage_type": "poison"},
        ]),
        _rule(id="save_charmed", trait_id="fey_ancestry", effects=[
            {"kind": "save_advantage", "against_condition": "charmed"},
        ]),
        _rule(id="check_grapple", trait_id="trance", effects=[
            {"kind": "check_advantage", "abilities": ["str"], "purpose": "end_grapple"},
        ]),
        _rule(id="speed_wood", trait_id="elven_lineage", when_choice={
            "choice_id": "elven_lineage", "option_id": "wood_elf",
        }, effects=[{"kind": "speed_set", "feet": 35}]),
        _rule(id="sense_drow", trait_id="elven_lineage", when_choice={
            "choice_id": "elven_lineage", "option_id": "drow",
        }, effects=[{"kind": "sense_override", "sense": "darkvision", "range_ft": 120}]),
        _rule(id="inspiration", trait_id="elven_lineage", trigger="on_long_rest", effects=[
            {"kind": "grant_heroic_inspiration"},
        ]),
        _rule(id="rider", trait_id="keen_senses", trigger="on_hit", effects=[{
            "kind": "hit_rider",
            "damage": {"dice": "1d4", "type": "cold"},
            "condition": {"code": "poisoned"},
            "speed_penalty": {"feet": 10, "until": "start_of_your_next_turn"},
        }]),
        _rule(id="spell_cantrip", trait_id="elven_lineage", trigger="passive", effects=[{
            "kind": "spell_grant", "mode": "cantrip",
            "spell_ref": "spell:prestidigitation",
            "ability_from_choice": "lineage_spellcasting_ability",
            "replaceable": "wizard_cantrip_long_rest",
        }], uses={"resource_id": "cantrip_uses", "maximum": 1, "recovery": "long_rest"}),
        _rule(id="spell_prepared", trait_id="elven_lineage", trigger="passive", effects=[{
            "kind": "spell_grant", "mode": "always_prepared",
            "spell_ref": "spell:speak_with_animals",
            "ability_from_choice": "lineage_spellcasting_ability",
        }]),
        _rule(id="resistance_breath", trait_id="elven_lineage", when_choice={
            "choice_id": "elven_lineage", "option_id": "wood_elf",
        }, effects=[{"kind": "damage_resistance", "damage_type": "fire"}]),
        _rule(id="breath", trait_id="elven_lineage", when_choice={
            "choice_id": "elven_lineage", "option_id": "wood_elf",
        }, trigger="attack_replace", effects=[
            {"kind": "breath_weapon", "shapes": ["cone_15", "line_30"]},
        ]),
    ]
    modified = _with_species(bundle, _elf_species(bundle, rules))
    validate_species_declarations(modified)


@pytest.mark.parametrize(
    ("rule", "fragment"),
    [
        (
            _rule(id="bad_damage", trait_id="fey_ancestry", effects=[
                {"kind": "damage_resistance", "damage_type": "sound"},
            ]),
            "unknown damage type",
        ),
        (
            _rule(id="bad_condition", trait_id="keen_senses", trigger="on_hit", effects=[
                {"kind": "hit_rider", "condition": {"code": "sleepy"}},
            ]),
            "unknown condition",
        ),
        (
            _rule(id="bad_retaliate", trait_id="keen_senses", trigger="on_damaged_reaction", effects=[
                {"kind": "retaliate_damage", "dice": "1d8", "damage_type": "sound"},
            ]),
            "unknown damage type",
        ),
        (
            _rule(id="bad_speed_feet", trait_id="keen_senses", trigger="on_hit", effects=[{
                "kind": "hit_rider",
                "speed_penalty": {
                    "feet": -5,
                    "until": "start_of_your_next_turn",
                },
            }]),
            "feet must be a positive integer",
        ),
        (
            _rule(id="unknown_spell", trait_id="elven_lineage", trigger="passive", effects=[{
                "kind": "spell_grant", "mode": "cantrip",
                "spell_ref": "spell:not_a_spell",
                "ability_from_choice": "lineage_spellcasting_ability",
            }]),
            "unknown spell",
        ),
        (
            _rule(id="wrong_cantrip", trait_id="elven_lineage", trigger="passive", effects=[{
                "kind": "spell_grant", "mode": "cantrip",
                "spell_ref": "spell:darkness",
                "ability_from_choice": "lineage_spellcasting_ability",
            }]),
            "non-cantrip as a cantrip",
        ),
        (
            _rule(id="wrong_prepared", trait_id="elven_lineage", trigger="passive", effects=[{
                "kind": "spell_grant", "mode": "always_prepared",
                "spell_ref": "spell:prestidigitation",
                "ability_from_choice": "lineage_spellcasting_ability",
            }]),
            "cantrip as always_prepared",
        ),
        (
            _rule(id="wrong_replace", trait_id="elven_lineage", trigger="passive", effects=[{
                "kind": "spell_grant", "mode": "cantrip",
                "spell_ref": "spell:druidcraft",
                "ability_from_choice": "lineage_spellcasting_ability",
                "replaceable": "wizard_cantrip_long_rest",
            }]),
            "not a Wizard cantrip",
        ),
    ],
)
def test_catalog_references_fail_closed(
    bundle: LoadedRulesetBundle, rule: dict[str, Any], fragment: str,
) -> None:
    modified = _with_species(bundle, _elf_species(bundle, [rule]))
    with pytest.raises(SpeciesDeclarationError, match=fragment):
        validate_species_declarations(modified)


# ---------------------------------------------------------------------------
# 3. Resolver: activation, total level, choice, ordering and traceability


def test_resolver_filters_by_total_level_and_choice_in_declaration_order(
    bundle: LoadedRulesetBundle,
) -> None:
    rules = [
        _rule(id="always", trait_id="fey_ancestry"),
        _rule(
            id="drow_only",
            trait_id="elven_lineage",
            when_choice={"choice_id": "elven_lineage", "option_id": "drow"},
            effects=[{"kind": "sense_override", "sense": "darkvision", "range_ft": 120}],
        ),
        _rule(
            id="wood_only",
            trait_id="elven_lineage",
            when_choice={"choice_id": "elven_lineage", "option_id": "wood_elf"},
            effects=[{"kind": "speed_set", "feet": 35}],
        ),
        _rule(id="level_five", trait_id="trance", minimum_level=5),
        _rule(id="level_six", trait_id="trance", minimum_level=6),
    ]
    resolver, _ = _elf_resolver(bundle, rules)
    character = {
        "identity": {"species_ref": "species:elf"},
        "build": {
            "level": 5,
            "class_levels": [
                {"class_ref": "class:fighter", "level": 3},
                {"class_ref": "class:wizard", "level": 2},
            ],
            "species_choice_answers": {"elven_lineage": "drow"},
        },
    }
    active = resolver.active_rules(character)
    assert [row["rule_id"] for row in active] == ["always", "drow_only", "level_five"]
    assert all(row["source_ref"] == f"species:elf:{row['rule_id']}" for row in active)
    assert all(row["trait_id"] for row in active)
    # Returned rows are copies: mutating one never edits the bundle memo.
    active[0]["effects"].append({"kind": "teleport"})
    assert [row["rule_id"] for row in resolver.active_rules(character)] == [
        "always", "drow_only", "level_five",
    ]


def test_resolver_reads_draft_and_canonical_and_recomputes_level(
    bundle: LoadedRulesetBundle,
) -> None:
    rules = [
        _rule(id="level_one", trait_id="fey_ancestry"),
        _rule(id="level_four", trait_id="trance", minimum_level=4),
    ]
    resolver, _ = _elf_resolver(bundle, rules)
    draft = {
        "species_ref": "species:elf",
        "level": 1,
        "species_choice_answers": {},
    }
    assert [row["rule_id"] for row in resolver.active_rules(draft)] == ["level_one"]

    canonical = _drow_character(level=1)
    assert [row["rule_id"] for row in resolver.active_rules(canonical)] == ["level_one"]
    canonical["build"]["class_levels"][0]["level"] = 4
    assert [row["rule_id"] for row in resolver.active_rules(canonical)] == [
        "level_one", "level_four",
    ]


def test_old_save_without_trait_rules_resolves_as_empty(
    bundle: LoadedRulesetBundle,
) -> None:
    # A pre-S1 bundle has no ``trait_rules`` key at all; reading it through the
    # S1 resolver must yield empty projections instead of failing.
    legacy = bundle.get("species", "elf")
    assert legacy is not None
    legacy = dict(legacy)
    legacy.pop("trait_rules", None)
    resolver = SpeciesTraitResolver(_with_species(bundle, legacy))
    character = _drow_character(level=5)
    assert resolver.active_rules(character) == []
    assert resolver.damage_resistances(character) == []
    assert resolver.resources(character) == []
    assert resolver.effective_sense_rows(character) == [
        {"code": "darkvision", "range_ft": 60, "source": "species:elf"},
    ]


def test_unknown_species_reference_resolves_to_nothing(
    bundle: LoadedRulesetBundle,
) -> None:
    resolver = SpeciesTraitResolver(bundle)
    assert resolver.active_rules({"species_ref": "species:missing"}) == []
    assert resolver.active_rules({}) == []
    assert resolver.active_rules(None) == []


def test_passive_projections_filter_by_ability_purpose_and_choice(
    bundle: LoadedRulesetBundle,
) -> None:
    rules = [
        _rule(id="poison_resist", trait_id="fey_ancestry", effects=[
            {"kind": "damage_resistance", "damage_type": "poison"},
        ]),
        _rule(id="fey_charm", trait_id="fey_ancestry", effects=[
            {"kind": "save_advantage", "against_condition": "charmed"},
        ]),
        _rule(id="gnome_saves", trait_id="fey_ancestry", effects=[
            {"kind": "save_advantage", "abilities": ["int", "wis", "cha"]},
        ]),
        _rule(id="grapple_escape", trait_id="trance", effects=[
            {"kind": "check_advantage", "abilities": ["str"], "purpose": "end_grapple"},
        ]),
        _rule(id="wood_speed", trait_id="elven_lineage", when_choice={
            "choice_id": "elven_lineage", "option_id": "wood_elf",
        }, effects=[{"kind": "speed_set", "feet": 35}]),
    ]
    resolver, _ = _elf_resolver(bundle, rules)
    character = _drow_character(level=1)

    resistances = resolver.damage_resistances(character)
    assert len(resistances) == 1
    assert resistances[0]["damage_type"] == "poison"
    assert resistances[0]["source_ref"] == "species:elf:poison_resist"
    assert resistances[0]["rule_id"] == "poison_resist"
    assert resistances[0]["trait_id"] == "fey_ancestry"

    charmed = resolver.save_advantage_sources(character, "wis", purpose="charmed")
    assert [row["rule_id"] for row in charmed] == ["fey_charm", "gnome_saves"]
    assert all(row["mode"] == "advantage" for row in charmed)
    assert resolver.save_advantage_sources(character, "wis", purpose="frightened") == [
        row for row in charmed if row["rule_id"] == "gnome_saves"
    ]
    assert resolver.save_advantage_sources(character, "str") == []
    assert [
        row["rule_id"]
        for row in resolver.save_advantage_sources(character, "str", purpose="charmed")
    ] == ["fey_charm"]
    assert [
        row["rule_id"]
        for row in resolver.save_advantage_sources(character, "dex", purpose="poisoned")
    ] == []

    checks = resolver.check_advantage_sources(
        character, "str", purpose="end_grapple",
    )
    assert [row["rule_id"] for row in checks] == ["grapple_escape"]
    assert checks[0]["source_ref"] == "species:elf:grapple_escape"
    assert resolver.check_advantage_sources(character, "dex", purpose="end_grapple") == []
    assert resolver.check_advantage_sources(character, "str", purpose="") == []

    # Wood elf speed is not active for a drow; switching the answer flips it.
    assert resolver.speed_modifiers(character) == []
    character["build"]["species_choice_answers"]["elven_lineage"] = "wood_elf"
    speed = resolver.speed_modifiers(character)
    assert len(speed) == 1
    assert speed[0]["feet"] == 35
    assert speed[0]["source_ref"] == "species:elf:wood_speed"


def test_effective_senses_take_max_and_record_the_winning_source(
    bundle: LoadedRulesetBundle,
) -> None:
    rules = [
        _rule(
            id="drow_sense",
            trait_id="elven_lineage",
            when_choice={"choice_id": "elven_lineage", "option_id": "drow"},
            effects=[{"kind": "sense_override", "sense": "darkvision", "range_ft": 120}],
        ),
        _rule(
            id="weaker_sense",
            trait_id="elven_lineage",
            when_choice={"choice_id": "elven_lineage", "option_id": "drow"},
            effects=[{"kind": "sense_override", "sense": "darkvision", "range_ft": 30}],
        ),
        _rule(id="extra_sense", trait_id="keen_senses", effects=[
            {"kind": "sense_override", "sense": "blindsight", "range_ft": 30},
        ]),
    ]
    resolver, _ = _elf_resolver(bundle, rules)
    drow = _drow_character(level=1)
    assert resolver.effective_sense_rows(drow) == [
        {"code": "darkvision", "range_ft": 120, "source": "species:elf:drow_sense"},
        {"code": "blindsight", "range_ft": 30, "source": "species:elf:extra_sense"},
    ]
    # Lower override never downgrades the species base.
    weaker_only_resolver, _ = _elf_resolver(bundle, [rules[1]])
    assert weaker_only_resolver.effective_sense_rows(drow) == [
        {"code": "darkvision", "range_ft": 60, "source": "species:elf"},
    ]
    # Repeating the read yields the same rows (nothing cached or mutated).
    assert resolver.effective_sense_rows(drow) == resolver.effective_sense_rows(drow)


# ---------------------------------------------------------------------------
# 4. Resource and spell-grant declarations (still no mechanics)


def test_resources_resolve_proficiency_bonus_and_keep_recovery_declarations(
    bundle: LoadedRulesetBundle,
) -> None:
    rules = [
        _rule(
            id="pb_pool",
            trait_id="trance",
            trigger="bonus_action",
            uses={
                "resource_id": "pb_pool",
                "maximum": "proficiency_bonus",
                "recovery": "long_rest",
            },
        ),
        _rule(
            id="fixed_pool",
            trait_id="elven_lineage",
            minimum_level=3,
            trigger="bonus_action",
            uses={
                "resource_id": "fixed_pool",
                "maximum": 1,
                "recovery": "short_or_long_rest",
            },
        ),
        _rule(
            id="drow_pool",
            trait_id="elven_lineage",
            when_choice={"choice_id": "elven_lineage", "option_id": "drow"},
            trigger="bonus_action",
            uses={
                "resource_id": "drow_pool",
                "maximum": 2,
                "recovery": "long_rest",
            },
        ),
    ]
    resolver, _ = _elf_resolver(bundle, rules)
    level_five = {
        "identity": {"species_ref": "species:elf"},
        "build": {
            "level": 5,
            "class_levels": [
                {"class_ref": "class:fighter", "level": 3},
                {"class_ref": "class:wizard", "level": 2},
            ],
            "species_choice_answers": {"elven_lineage": "wood_elf"},
        },
    }
    rows = resolver.resources(level_five)
    assert [row["resource_id"] for row in rows] == ["pb_pool", "fixed_pool"]
    pb = rows[0]
    assert pb["maximum"] == 3
    assert pb["recovery"] == "long_rest"
    assert pb["rule_id"] == "pb_pool"
    assert pb["trait_id"] == "trance"
    assert pb["source_ref"] == "species:elf:pb_pool"
    assert rows[1]["maximum"] == 1
    assert rows[1]["recovery"] == "short_or_long_rest"

    level_one = _drow_character(level=1)
    rows = resolver.resources(level_one)
    assert [(row["resource_id"], row["maximum"]) for row in rows] == [
        ("pb_pool", 2), ("drow_pool", 2),
    ]


def test_spell_grants_project_active_rule_metadata_only(
    bundle: LoadedRulesetBundle,
) -> None:
    rules = [
        _rule(
            id="elf_cantrip",
            trait_id="elven_lineage",
            trigger="passive",
            effects=[{
                "kind": "spell_grant",
                "mode": "cantrip",
                "spell_ref": "spell:prestidigitation",
                "ability_from_choice": "lineage_spellcasting_ability",
                "replaceable": "wizard_cantrip_long_rest",
            }],
            uses={"resource_id": "cantrip_free", "maximum": 1, "recovery": "long_rest"},
        ),
        _rule(
            id="level_three_spell",
            trait_id="elven_lineage",
            minimum_level=3,
            trigger="passive",
            effects=[{
                "kind": "spell_grant",
                "mode": "always_prepared",
                "spell_ref": "spell:darkness",
                "ability_from_choice": "lineage_spellcasting_ability",
            }],
            uses={"resource_id": "darkness_free", "maximum": 1, "recovery": "long_rest"},
        ),
    ]
    resolver, _ = _elf_resolver(bundle, rules)
    level_one = _drow_character(level=1)
    rows = resolver.spell_grants(level_one)
    assert len(rows) == 1
    assert rows[0]["spell_ref"] == "spell:prestidigitation"
    assert rows[0]["mode"] == "cantrip"
    assert rows[0]["ability_from_choice"] == "lineage_spellcasting_ability"
    assert rows[0]["replaceable"] == "wizard_cantrip_long_rest"
    assert rows[0]["uses"] == {
        "resource_id": "cantrip_free", "maximum": 1, "recovery": "long_rest",
    }
    assert rows[0]["rule_id"] == "elf_cantrip"
    assert rows[0]["source_ref"] == "species:elf:elf_cantrip"

    level_three = _drow_character(level=3)
    rows = resolver.spell_grants(level_three)
    assert [row["spell_ref"] for row in rows] == [
        "spell:prestidigitation", "spell:darkness",
    ]


# ---------------------------------------------------------------------------
# 5. Boundary guard: the rules module stays free of combat imports


def test_species_rules_module_does_not_import_combat() -> None:
    path = (
        ROOT / "src" / "rulesets" / "dnd2024" / "character" / "species_rules.py"
    )
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.append(node.module or "")
    assert imported, "expected imports to inspect"
    assert all(
        "combat" not in module.split(".")
        for module in imported
    ), imported
    assert "./combat" not in path.read_text(encoding="utf-8")
