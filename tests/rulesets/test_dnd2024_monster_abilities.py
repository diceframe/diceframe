"""MONSTER-ABILITIES S0: ``ability_rules`` schema, modifier values, passive facts."""

from __future__ import annotations

import copy
import random

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.abilities.effects import validate_rule_enabled
from src.rulesets.dnd2024.abilities.errors import AbilityRuleError
from src.rulesets.dnd2024.abilities.resolver import passive_facts, rule_display_rows
from src.rulesets.dnd2024.abilities.schema import validate_ability_rules
from src.rulesets.dnd2024.character.primitives import DAMAGE_TYPES
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.effect_items import validate_effect_item
from src.rulesets.dnd2024.combat.primitives import (
    CombatIntentError,
    validate_statblock_text,
)
from src.rulesets.dnd2024.content.catalog import catalog_from_sources
from src.rulesets.dnd2024.content.contracts import (
    CatalogContractError,
    validate_monster_profile,
)
from src.rulesets.dnd2024.content.encounter import expand_encounter_enemies
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


def _check(record: dict) -> None:
    validate_ability_rules(
        record,
        validate_effect=validate_effect_item,
        validate_text=validate_statblock_text,
        damage_types=DAMAGE_TYPES,
        label="enemy test",
    )


def _passive(effects: list, **extra) -> dict:
    return {
        "id": "rule_one",
        "name": "Rule One",
        "text": "A custom passive ability.",
        "trigger": "passive",
        "effects": effects,
        **extra,
    }


def _reject(record: dict, needle: str) -> None:
    with pytest.raises((AbilityRuleError, CombatIntentError)) as caught:
        _check(record)
    assert needle in str(caught.value)


def test_absent_or_empty_rules_are_valid() -> None:
    _check({"traits": []})
    _check({"ability_rules": []})


def test_custom_passive_rule_with_static_modifier_passes() -> None:
    _check({"ability_rules": [_passive([{"modifier": {
        "resistance": ["cold"],
        "resistance_except": ["force"],
        "immune_conditions": ["charmed"],
        "speed": {"fly": 60},
        "sense": {"darkvision": 120},
        "armor_class": 2,
    }}])]})


@pytest.mark.parametrize(("record", "needle"), [
    ({"ability_rules": "nope"}, "ability_rules must list"),
    ({"ability_rules": [{"id": "x"}]}, ".name is required"),
    ({"ability_rules": [{"id": "x", "name": "X", "text": "T", "trigger": "passive", "effects": [], "extra": 1}]}, "unknown field"),
    ({"ability_rules": [_passive([{"modifier": {"armor_class": 1}}, {"modifier": {"armor_class": 1}}], id="Bad")]}, ".id is invalid"),
    ({"ability_rules": [_passive([{"modifier": {"armor_class": 1}}]), _passive([{"modifier": {"armor_class": 1}}])]}, ".id is duplicated"),
    ({"ability_rules": [_passive([])]}, "effects must list 1 to 8"),
    ({"ability_rules": [_passive([{"modifier": {"armor_class": 1}}] * 9)]}, "effects must list 1 to 8"),
    ({"ability_rules": [{"id": "x", "name": "X", "text": "T", "trigger": "on_cast", "effects": [{"modifier": {"armor_class": 1}}]}]}, ".trigger is not supported"),
    ({"ability_rules": [{"id": "x", "name": "X", "text": "T", "trigger": "on_reduced_to_0", "effects": [{"damage": {"dice": "1d6", "type": "fire"}}]}]}, "damage is not enabled for trigger on_reduced_to_0"),
    ({"ability_rules": [_passive([{"damage": {"dice": "1d6", "type": "fire"}}])]}, "damage is not enabled"),
    ({"ability_rules": [_passive([{"modifier": {"roll": {"mode": "advantage"}}}])]}, "modifier.roll requires when.roll"),
    ({"ability_rules": [_passive([{"modifier": {"armor_class": 1}}], targets="self")]}, ".targets is not allowed on passive rules"),
    ({"ability_rules": [_passive([{"modifier": {"armor_class": 1}}], uses={"per_turn": True})]}, ".uses is not allowed on passive rules"),
    ({"ability_rules": [_passive([{"modifier": {"armor_class": 1}}], uses={"per_day": 1})]}, "uses has unknown field: per_day"),
    ({"ability_rules": [_passive([{"modifier": {"armor_class": 1}}], uses={"recharge": {"from": 5, "to": 3}})]}, "recharge.from must not exceed"),
    ({"ability_rules": [_passive([{"modifier": {"armor_class": 1}}], uses={"per_turn": False})]}, "per_turn must be true"),
    ({"ability_rules": [{"id": "x", "text": "T", "trigger": "passive", "effects": [{"modifier": {"armor_class": 1}}]}]}, ".name is required"),
    ({"ability_rules": [{"id": "x", "name": "X", "trigger": "passive", "effects": [{"modifier": {"armor_class": 1}}]}]}, ".text is required"),
    ({"ability_rules": [{"id": "x", "name": "X", "text": " ", "trigger": "passive", "effects": [{"modifier": {"armor_class": 1}}]}]}, "must not be empty"),
    ({"ability_rules": [{"id": "x", "trait_id": "legendary_resistance", "trigger": "passive", "effects": [{"modifier": {"armor_class": 1}}]}]}, "trait_id is not migratable"),
    ({"ability_rules": [{"id": "x", "trait_id": "flyby", "trigger": "passive", "effects": [{"modifier": {"armor_class": 1}}]}]}, "must be declared in traits"),
])
def test_schema_rejections(record: dict, needle: str) -> None:
    _reject(record, needle)


def test_migrated_trait_id_rules() -> None:
    traits = [{"id": "pack_tactics", "name": "Pack Tactics", "text": "Allies help."}]
    _check({"traits": traits, "ability_rules": [{
        "id": "declared_pack_tactics", "trait_id": "pack_tactics",
        "trigger": "passive", "effects": [{"modifier": {"armor_class": 1}}],
    }]})
    with pytest.raises(AbilityRuleError) as caught:
        _check({"traits": traits, "ability_rules": [{
            "id": "declared_pack_tactics", "trait_id": "pack_tactics",
            "name": "Pack Tactics", "trigger": "passive",
            "effects": [{"modifier": {"armor_class": 1}}],
        }]})
    assert "must not accompany trait_id" in str(caught.value)


@pytest.mark.parametrize(("when", "needle"), [
    ({}, "when must be a non-empty object"),
    ({"roll": "attack"}, "attack roll requires roll, requires and optional attack_kind"),
    ({"roll": "attack", "requires": []}, "requires must be a non-empty list"),
    ({"roll": "attack", "requires": ["flanked"]}, "requires has unknown condition"),
    ({"roll": "attack", "requires": ["bloodied"], "attack_kind": "spell"}, "attack_kind is invalid"),
    ({"roll": "save"}, "save roll requires against or requires"),
    ({"roll": "save", "against": "weapon"}, "against is invalid"),
    ({"roll": "save", "against": []}, "against is invalid"),
    ({"roll": "save", "requires": ["ally_within_5ft"]}, "unknown condition: ally_within_5ft"),
    ({"roll": "save", "requires": []}, "requires must be a non-empty list"),
    ({"roll": "save", "requires": ["ally_within_5ft", "ally_within_5ft"]}, "repeats an entry"),
    ({"roll": "save", "requires": ["flanked"]}, "requires has unknown condition"),
    ({"roll": "save", "against": "spell", "extra": 1}, "unknown field(s)"),
    ({"roll": "skill"}, "roll is invalid"),
    ({"roll": "attack", "requires": ["ally_within_5ft"], "against": "spell"}, "attack roll requires roll, requires and optional attack_kind"),
])
def test_passive_when_shapes(when: dict, needle: str) -> None:
    _reject({"ability_rules": [_passive(
        [{"modifier": {"roll": {"mode": "advantage"}}}], when=when,
    )]}, needle)


def test_s1_enabled_passive_when_shapes_pass() -> None:
    _check({"ability_rules": [
        _passive(
            [{"modifier": {"roll": {"mode": "advantage"}}}],
            id="pack_leader",
            when={"roll": "attack", "requires": ["ally_within_5ft"]},
        ),
        _passive(
            [{"modifier": {"roll": {"mode": "advantage"}}}],
            id="warded_save",
            when={"roll": "save", "against": "spell"},
        ),
        _passive(
            [{"modifier": {"roll": {"mode": "advantage"}}}],
            id="bloodied_fury",
            when={"roll": "attack", "requires": ["bloodied"]},
        ),
        _passive(
            [{"modifier": {"roll": {"mode": "advantage"}}}],
            id="bloodied_frenzy_save",
            when={"roll": "save", "requires": ["bloodied"]},
        ),
        _passive(
            [{"modifier": {"roll": {"mode": "advantage"}}}],
            id="warded_bloodied_save",
            when={"roll": "save", "against": "spell", "requires": ["bloodied"]},
        ),
        _passive(
            [{"modifier": {"opportunity_attacks": "none"}}],
            id="flyer",
        ),
    ]})


def test_bloodied_requires_is_evaluated_per_roll_and_fails_closed() -> None:
    from src.rulesets.dnd2024.abilities import evaluator

    def rule(when: dict) -> dict:
        return {
            "id": "bloodied", "name": "Bloodied", "text": "When bloodied.",
            "trigger": "passive", "when": when,
            "effects": [{"modifier": {"roll": {"mode": "advantage"}}}],
        }

    attack = rule({"roll": "attack", "requires": ["bloodied"]})
    save = rule({"roll": "save", "requires": ["bloodied"]})
    both = rule({
        "roll": "save", "against": "spell", "requires": ["bloodied"],
    })

    assert evaluator.match(attack, {
        "roll": "attack", "requires": {"bloodied": True},
    })
    assert not evaluator.match(attack, {
        "roll": "attack", "requires": {"bloodied": False},
    })
    # Missing fact must be false, never guessed from a missing key.
    assert not evaluator.match(attack, {"roll": "attack", "requires": {}})
    assert not evaluator.match(attack, {"roll": "attack"})

    assert evaluator.match(save, {
        "roll": "save", "requires": {"bloodied": True},
    })
    assert not evaluator.match(save, {
        "roll": "save", "requires": {"bloodied": False},
    })
    assert not evaluator.match(save, {"roll": "save", "against_spell": True})

    assert evaluator.match(both, {
        "roll": "save", "against_spell": True,
        "requires": {"bloodied": True},
    })
    assert not evaluator.match(both, {
        "roll": "save", "against_spell": False,
        "requires": {"bloodied": True},
    })


@pytest.mark.parametrize(("rule", "needle"), [
    # Conditional passive rule is a roll modifier only; static facts would be
    # silently ignored by passive_facts.
    (_passive([{"modifier": {"armor_class": 2}}], when={"roll": "save", "against": "spell"}), "modifier.armor_class is not allowed with when"),
    (_passive([{"modifier": {"roll": {"mode": "advantage"}, "resistance": ["fire"]}}], when={"roll": "attack", "requires": ["ally_within_5ft"]}), "modifier.resistance is not allowed with when"),
    (_passive([{"modifier": {"roll": {"mode": "advantage"}, "opportunity_attacks": "none"}}], when={"roll": "save", "against": "spell"}), "modifier.opportunity_attacks is not allowed with when"),
    (_passive([{"modifier": {"roll": {"mode": "advantage"}}}]), "modifier.roll requires when.roll"),
    (_passive([{"modifier": {"opportunity_attacks": "disadvantage"}}]), "opportunity_attacks must be 'none'"),
    (_passive([{"modifier": {"opportunity_attacks": True}}]), "opportunity_attacks must be 'none'"),
    ({"id": "revive_rule", "name": "Revive", "text": "Comes back.", "trigger": "revive", "effects": [{"heal": {"dice": "1d6"}}]}, "trigger is not supported"),
])
def test_s1_schema_rejections(rule: dict, needle: str) -> None:
    _reject({"ability_rules": [rule]}, needle)


def test_s1_enabled_on_hit_and_on_damaged_shapes_pass() -> None:
    _check({"ability_rules": [
        {
            "id": "venom_fang", "name": "Venom Fang", "text": "The bite poisons.",
            "trigger": "on_hit", "when": {"attack_kind": "melee"},
            "uses": {"per_turn": True},
            "effects": [
                {"gate": {"save": {"ability": "con", "dc": 12}}, "damage": {"dice": "1d6", "type": "poison", "half_on_success": True}},
                {"condition": {"code": "poisoned", "escape_dc": 13, "escape_checks": ["con"]}},
                {"remove_condition": ["poisoned", "frightened"]},
            ],
        },
        {
            "id": "spiteful_retort", "name": "Spiteful Retort", "text": "Strikes back.",
            "trigger": "on_damaged",
            "when": {"damage_type_in": ["fire", "cold"], "melee_only": True, "source_within_ft": 10},
            "targets": "source",
            "uses": {"recharge": {"from": 5, "to": 6}},
            "effects": [
                {"heal": {"dice": "1d4"}},
                {"temp_hp": {"flat": 3}},
                {"push": {"feet": 10, "size_at_most": "large"}},
                {"condition": {"code": "prone"}},
                {"condition": {"code": "prone"}},
                {"gate": {"size_at_most": "medium", "creature_types": ["goblinoid"]}, "condition": {"code": "prone"}, "lifetime": {"rounds": 2, "ends_on": "turn_start"}},
            ],
        },
    ]})


@pytest.mark.parametrize(("rule", "needle"), [
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_hit", "effects": [{"modifier": {"armor_class": 1}}]}, "modifier is not enabled for trigger on_hit"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_damaged", "effects": [{"modifier": {"armor_class": 1}}]}, "modifier is not enabled for trigger on_damaged"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_hit", "effects": [{"extra_damage": {"dice": "1d6"}}]}, "extra_damage is not enabled for trigger on_hit"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_hit", "effects": [{"grant": {"resource": "x", "amount": 1}}]}, "grant is not enabled"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_damaged", "effects": [{"teleport": {"feet": 30}}]}, "teleport is not enabled"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_damaged", "effects": [{"zone": {"obscurement": "heavily_obscured"}}]}, "zone is not enabled"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_hit", "effects": [{"mark": {"kind": "hunters_mark"}}]}, "mark is not enabled"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_hit", "effects": [{"dispel": {}}]}, "dispel is not enabled"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_hit", "effects": [{"end_concentration": {}}]}, "end_concentration is not enabled"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_hit", "effects": [{"form": {"creature_type": "beast"}}]}, "form is not enabled"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_hit", "effects": [{"condition": {"code": "poisoned", "escape_dc": "spell"}}]}, "escape_dc 'spell' is not available"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_hit", "effects": [{"gate": {"save": {"ability": "con", "dc": "spell"}}, "damage": {"dice": "1d6", "type": "fire"}}]}, "gate.save.dc must be an integer"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_hit", "effects": [{"gate": {"save": {"ability": "con", "dc": True}}, "damage": {"dice": "1d6", "type": "fire"}}]}, "gate.save.dc must be an integer"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_hit", "effects": [{"gate": {"save": {"ability": "con", "dc": 12.5}}, "damage": {"dice": "1d6", "type": "fire"}}]}, "gate.save.dc must be an integer"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_hit", "effects": [{"gate": {"save": "con"}, "damage": {"dice": "1d6", "type": "fire"}}]}, "gate.save must be an object"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_hit", "effects": [{"gate": {"creature_types": []}, "damage": {"dice": "1d6", "type": "fire"}}]}, "gate.creature_types must be a non-empty list of strings"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_hit", "effects": [{"gate": {"creature_types": ["goblinoid", ""]}, "damage": {"dice": "1d6", "type": "fire"}}]}, "gate.creature_types must be a non-empty list of strings"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_hit", "effects": [{"gate": {"size_at_most": 3}, "damage": {"dice": "1d6", "type": "fire"}}]}, "gate.size_at_most must be a string"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_damaged", "effects": [{"temp_hp": {"flat": -1}}]}, "temp_hp.flat must be a non-negative integer"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_damaged", "effects": [{"temp_hp": {"flat": True}}]}, "temp_hp.flat must be a non-negative integer"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_damaged", "effects": [{"push": {"feet": 10, "size_at_most": 2}}]}, "push.size_at_most must be a string"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_hit", "effects": [{"damage": "1d6"}]}, "damage must be an object"),
])
def test_s1_triggered_shape_rejections(rule: dict, needle: str) -> None:
    _reject({"ability_rules": [rule]}, needle)


def test_rule_enabled_table_defensive_checks() -> None:
    """Direct table checks for shapes the generic item validator lets through."""

    def _reject(rule: dict, needle: str) -> None:
        with pytest.raises(AbilityRuleError) as caught:
            validate_rule_enabled(rule, "L")
        assert needle in str(caught.value)

    _reject(
        {"trigger": "passive", "when": {"roll": "save", "against": "spell"},
         "effects": [{"modifier": {}}]},
        "modifier.roll is required with when",
    )
    _reject(
        {"trigger": "on_hit", "effects": [{"remove_condition": []}]},
        "remove_condition must be a non-empty list of strings",
    )
    _reject(
        {"trigger": "on_damaged", "effects": [{"remove_condition": [1]}]},
        "remove_condition must be a non-empty list of strings",
    )
    _reject(
        {"trigger": "on_hit", "when": {"damage_type_in": ["fire"]},
         "effects": [{"damage": {"dice": "1d6", "type": "fire"}}]},
        "when has field not enabled: damage_type_in",
    )
    _reject(
        {"trigger": "on_damaged", "when": {"attack_kind": "melee"},
         "effects": [{"heal": {"dice": "1d4"}}]},
        "when has field not enabled: attack_kind",
    )
    _reject(
        {"trigger": "on_death", "when": {"anything": 1},
         "effects": [{"heal": {"dice": "1d4"}}]},
        "when is not enabled for trigger on_death",
    )


def test_when_shapes_for_future_triggers_are_closed() -> None:
    base = {"id": "x", "name": "X", "text": "T", "effects": [{"damage": {"dice": "1d6", "type": "fire"}}]}
    # Shape errors are reachable now; valid rows are rejected by the S0 table.
    _reject({"ability_rules": [{**base, "trigger": "on_hit", "when": {"attack_kind": "thrown"}}]}, "attack_kind is invalid")
    _reject({"ability_rules": [{**base, "trigger": "on_hit", "when": {"nope": 1}}]}, "unknown field")
    _reject({"ability_rules": [{**base, "trigger": "on_damaged", "when": {"damage_type_in": ["fire", "fire"]}}]}, "repeats fire")
    _reject({"ability_rules": [{**base, "trigger": "on_damaged", "when": {"source_within_ft": 4}}]}, "source_within_ft")
    _reject({"ability_rules": [{**base, "trigger": "on_damaged", "when": {"melee_only": "yes"}}]}, "melee_only must be a boolean")
    _reject({"ability_rules": [{**base, "trigger": "on_reduced_to_0", "when": {"damage_type_not": ["smite"]}}]}, "unknown damage type")
    _reject({"ability_rules": [{**base, "trigger": "on_death", "when": {"anything": 1}}]}, "when is not allowed")
    _reject({"ability_rules": [{**base, "trigger": "on_death", "targets": {"within_ft": 3}}]}, "within_ft must be an integer in 5..30")
    _reject({"ability_rules": [{**base, "trigger": "on_hit", "targets": {"within_ft": 5}}]}, "targets is invalid")
    _reject({"ability_rules": [{**base, "trigger": "on_hit", "when": None}]}, "when must be a non-empty object")


def test_effect_item_modifier_static_values() -> None:
    valid = [
        {"modifier": {"resistance": ["fire", "cold"]}},
        {"modifier": {"resistance_except": ["force"]}},
        {"modifier": {"immune_conditions": ["poisoned", "charmed"]}},
        {"modifier": {"speed": {"walk": 30, "fly": 60, "climb": 30, "swim": 20, "burrow": 10}}},
        {"modifier": {"sense": {"darkvision": 60, "blindsight": 30, "tremorsense": 10, "truesight": 120}}},
        {"modifier": {"armor_class": -5}},
        {"modifier": {"armor_class": 10}},
        {"modifier": {"armor_class": 2, "resistance": ["fire"]}},
        {"modifier": {"roll": {"mode": "advantage"}}},
        {"modifier": {"roll": {"mode": "disadvantage"}}},
        {"modifier": {"opportunity_attacks": "none"}},
    ]
    for item in valid:
        validate_effect_item(item, "test")

    invalid = [
        {"modifier": {"resistance": "fire"}},
        {"modifier": {"resistance": []}},
        {"modifier": {"resistance": ["fire", "fire"]}},
        {"modifier": {"resistance": ["holy"]}},
        {"modifier": {"resistance_except": ["fire"] * 11}},
        {"modifier": {"immune_conditions": []}},
        {"modifier": {"immune_conditions": ["Bad Code"]}},
        {"modifier": {"immune_conditions": ["poisoned", "poisoned"]}},
        {"modifier": {"speed": {"hover": 30}}},
        {"modifier": {"speed": {"fly": 0}}},
        {"modifier": {"speed": {"fly": 121}}},
        {"modifier": {"speed": {"fly": True}}},
        {"modifier": {"speed": {}}},
        {"modifier": {"sense": {"echolocation": 60}}},
        {"modifier": {"sense": {"darkvision": 4}}},
        {"modifier": {"armor_class": 0}},
        {"modifier": {"armor_class": 11}},
        {"modifier": {"armor_class": -6}},
        {"modifier": {"armor_class": True}},
        {"modifier": {"armor_class": "2"}},
        {"modifier": {"roll": "advantage"}},
        {"modifier": {"roll": {}}},
        {"modifier": {"roll": {"mode": "normal"}}},
        {"modifier": {"roll": {"mode": "advantage", "bonus": 1}}},
        {"modifier": {"roll": {"mode": True}}},
        {"modifier": {"opportunity_attacks": "disadvantage"}},
        {"modifier": {"opportunity_attacks": True}},
        {"modifier": {"opportunity_attacks": ["none"]}},
    ]
    for item in invalid:
        with pytest.raises(CombatIntentError):
            validate_effect_item(item, "test")


def _s0_monster() -> dict:
    return {
        "profile_id": "ember_warden",
        "name": "Ember Warden",
        "creature_type": "elemental",
        "size": "medium",
        "cr": "1",
        "xp": 200,
        "hp": 20,
        "armor_class": 14,
        "speeds": {"walk": 30},
        "abilities": {"str": 12, "dex": 14, "con": 14, "int": 8, "wis": 10, "cha": 10},
        "senses": {"darkvision": 60},
        "resist_damage_types": ["fire"],
        "condition_immunities": ["poisoned"],
        "attacks": [{
            "id": "slam-0", "name": "Slam", "attack_bonus": 4,
            "range": 5, "long_range": 5,
            "damage": [{"dice": "1d4+2", "type": "bludgeoning"}],
        }],
        "ability_rules": [{
            "id": "warded_hide",
            "name": "Warded Hide",
            "text": "The warden is protected by searing wards.",
            "trigger": "passive",
            "effects": [{"modifier": {
                "armor_class": 2,
                "speed": {"fly": 60},
                "sense": {"darkvision": 120},
                "resistance": ["cold"],
                "resistance_except": ["force"],
                "immune_conditions": ["charmed"],
            }}],
        }],
    }


def test_passive_rules_flow_through_content_and_combat() -> None:
    profile = _s0_monster()
    validated = validate_monster_profile(profile)
    assert validated["ability_rules"] == profile["ability_rules"]
    catalog = catalog_from_sources([
        ("module:ember-module", {"monster": {profile["profile_id"]: validated}}),
    ])
    enemy = expand_encounter_enemies(
        catalog, [{"ref": "monster:ember_warden"}],
        default_source="module:ember-module",
    )[0]
    assert enemy["ability_rules"] == profile["ability_rules"]

    runtime = Dnd2024Runtime()
    engine = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    instance = GameInstance(
        game_key=("test", "monster-abilities-s0", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"]
        if item["id"] == "relentless_vanguard"
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Arden"},
    )
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])

    started = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy], "mode": "sandbox",
        "player_positions": {"gm": 30},
    }, random.Random(7))
    assert started["ok"] is True, started
    assert engine.apply_batch(instance, started["event_batch"])["applied"] is True
    combat = ruleset_runtime.state(instance)["combat"]

    # The stored enemy keeps the raw stat-block facts: passive rules are a
    # derived projection, never written back onto the base fields.
    stored = combat["enemies"]["ember_warden"]
    assert stored["armor_class"] == 14
    assert stored["speeds"] == {"walk": 30}
    assert stored["senses"] == {"darkvision": 60}
    assert stored["resist_damage_types"] == ["fire"]
    assert stored["condition_immunities"] == ["poisoned"]
    assert stored["ability_rules"][0]["id"] == "warded_hide"

    view = engine._actor_view(instance, combat, "enemy:ember_warden")
    assert view["armor_class"] == 16
    assert view["speeds"]["fly"] == 60
    assert view["speed"] == 60
    assert view["senses"]["darkvision"] == 120
    assert view["resist_damage_types"] == ["fire", "cold"]
    assert view["resist_all_except"] == ["force"]
    assert view["condition_immunities"] == ["poisoned", "charmed"]
    assert view["custom_traits"] == [{
        "id": "warded_hide",
        "name": "Warded Hide",
        "text": "The warden is protected by searing wards.",
    }]
    assert view["ability_rules"][0]["id"] == "warded_hide"

    assert engine._resist_damage(view, 10, "fire") == (5, "statblock:resist")
    assert engine._resist_damage(view, 10, "cold") == (5, "statblock:resist")
    assert engine._resist_damage(view, 10, "acid") == (5, "statblock:resist")
    assert engine._resist_damage(view, 10, "force") == (10, "")

    events = [
        {"type": "condition.applied", "target_id": "enemy:ember_warden",
         "condition": "charmed", "source_actor_id": "player:gm"},
        {"type": "condition.applied", "target_id": "enemy:ember_warden",
         "condition": "poisoned", "source_actor_id": "player:gm"},
        {"type": "condition.applied", "target_id": "enemy:ember_warden",
         "condition": "prone", "source_actor_id": "player:gm"},
    ]
    filtered = engine._statblock_immunity_events(combat, events)
    assert [event.get("type") for event in filtered] == [
        "condition.blocked", "condition.blocked", "condition.applied",
    ]
    assert filtered[0]["condition"] == "charmed"
    assert filtered[1]["condition"] == "poisoned"

    # Derived facts are recomputed per call: dropping the rules restores base.
    stored["ability_rules"] = []
    plain = engine._actor_view(instance, combat, "enemy:ember_warden")
    assert plain["armor_class"] == 14
    assert plain["speed"] == 30
    assert plain["senses"] == {"darkvision": 60}
    assert plain["resist_damage_types"] == ["fire"]
    assert plain["condition_immunities"] == ["poisoned"]
    assert plain["custom_traits"] == []


def test_invalid_content_rule_is_rejected_with_row_location() -> None:
    bad_trigger = _s0_monster()
    bad_trigger["ability_rules"][0]["trigger"] = "on_cast"
    with pytest.raises(CatalogContractError) as caught:
        validate_monster_profile(bad_trigger)
    assert "ability_rules[0].trigger" in str(caught.value)

    bad_modifier = _s0_monster()
    bad_modifier["ability_rules"][0]["effects"][0]["modifier"]["armor_class"] = 0
    with pytest.raises(CatalogContractError) as caught:
        validate_monster_profile(bad_modifier)
    assert "ability_rules[0].effects[0]" in str(caught.value)
    assert "modifier.armor_class" in str(caught.value)


def test_resolver_helpers_ignore_non_passive_rules() -> None:
    record = {"ability_rules": [
        {"id": "a", "name": "A", "text": "A.", "trigger": "passive",
         "effects": [{"modifier": {"armor_class": 1}}]},
        {"id": "b", "name": "B", "text": "B.", "trigger": "on_hit",
         "effects": [{"modifier": {"armor_class": 5}}]},
    ]}
    assert passive_facts(record)["armor_class_bonus"] == 1
    assert [row["id"] for row in rule_display_rows(record)] == ["a", "b"]


def test_custom_trait_display_rows_localize_with_safe_fallback() -> None:
    from src.rulesets.dnd2024.combat.statblock_view import statblock_actor_view

    record = {"ability_rules": [
        {"id": "a", "name": "A", "text": "A.", "trigger": "passive",
         "effects": [{"modifier": {"armor_class": 1}}]},
        {"id": "t", "trait_id": "flyby", "trigger": "passive",
         "effects": [{"modifier": {"armor_class": 1}}]},
    ]}
    assert rule_display_rows(record) == [{"id": "a", "name": "A", "text": "A."}]

    def localize(rule: dict) -> dict:
        if rule.get("id") != "a":
            return {}
        # Blank and non-string values must not erase the content fallback.
        return {"name": "   ", "text": "本地化规则"}

    rows = rule_display_rows(record, localize=localize)
    assert rows == [{"id": "a", "name": "A", "text": "本地化规则"}]
    assert rule_display_rows(record, localize=lambda _rule: {"name": 5}) == [
        {"id": "a", "name": "A", "text": "A."},
    ]

    view = statblock_actor_view(
        "enemy:x", kind="enemy", side="enemy",
        entry={
            "hp": 10, "max_hp": 10, "abilities": {},
            "ability_rules": record["ability_rules"],
        },
        localize_rule=localize,
    )
    assert view["custom_traits"] == [{
        "id": "a", "name": "A", "text": "本地化规则",
    }]


def test_summoned_form_keeps_ability_rules() -> None:
    from src.rulesets.dnd2024.combat.statblock_view import statblock_actor_view
    from src.rulesets.dnd2024.combat.summoning import derive_form_statblock

    entry = _s0_monster()
    derived = derive_form_statblock(entry, creature_type="elemental", caster={})
    assert derived["ability_rules"] == entry["ability_rules"]
    view = statblock_actor_view(
        "summon:ember_warden", kind="summon", side="party", entry=derived,
    )
    assert view["armor_class"] == derived["armor_class"] + 2
    assert view["speed"] == 60
    assert view["custom_traits"][0]["id"] == "warded_hide"


def test_summoned_template_carries_and_validates_ability_rules() -> None:
    from src.rulesets.dnd2024.combat.catalog_errors import CombatCatalogError
    from src.rulesets.dnd2024.combat.statblock_view import statblock_actor_view
    from src.rulesets.dnd2024.combat.summon_declarations import validate_template
    from src.rulesets.dnd2024.combat.summon_templates import (
        derive_template_statblock,
    )

    bundle = Dnd2024Runtime().load_bundle("en")
    template = next(
        copy.deepcopy(entry)
        for payload in bundle.list("summon_template_catalog")
        for entry in payload.get("entries") or []
        if entry.get("id") == "otherworldly_steed"
    )
    template["ability_rules"] = _s0_monster()["ability_rules"]
    validate_template(template, "test template")
    caster = {
        "spell_attack_bonus": 5, "spell_save_dc": 13, "proficiency_bonus": 2,
    }
    derived = derive_template_statblock(
        template, slot_level=3, caster=caster,
        creature_type=str(template["creature_types"][0]),
    )
    assert derived["ability_rules"] == template["ability_rules"]
    view = statblock_actor_view(
        "summon:otherworldly_steed", kind="summon", side="party", entry=derived,
    )
    assert view["armor_class"] == derived["armor_class"] + 2
    assert view["custom_traits"][0]["id"] == "warded_hide"

    bad = copy.deepcopy(template)
    bad["ability_rules"][0]["trigger"] = "on_cast"
    with pytest.raises(CombatCatalogError) as caught:
        validate_template(bad, "bad template")
    assert "ability_rules[0].trigger" in str(caught.value)


def test_modifier_condition_ids_allow_dynamic_module_conditions() -> None:
    # Condition ids are not a global closed set: module catalogs may register
    # extra conditions, so the shared modifier validator checks canonical
    # shape only (same policy as statblock condition_immunities).
    validate_effect_item(
        {"modifier": {"immune_conditions": ["charmed", "module_surge"]}},
        "test",
    )
    with pytest.raises(CombatIntentError):
        validate_effect_item(
            {"modifier": {"immune_conditions": ["Bad Code"]}}, "test",
        )


# ---------------------------------------------------------------------------
# S2: on_reduced_to_0 / on_death / on_turn_start validation (closed shapes)
# ---------------------------------------------------------------------------


def test_s2_enabled_trigger_shapes_pass() -> None:
    _check({"ability_rules": [
        {
            "id": "undying", "name": "Undying", "text": "Refuses to fall.",
            "trigger": "on_reduced_to_0",
            "when": {"damage_type_not": ["radiant"], "not_from_critical": True},
            "effects": [{
                "gate": {"save": {"ability": "con", "dc": 10}},
                "revive": {},
            }],
        },
        {
            "id": "undying_dynamic", "name": "Undying Dynamic",
            "text": "Harder the harder the blow.",
            "trigger": "on_reduced_to_0",
            "uses": {"recharge": {"from": 5, "to": 6}},
            "effects": [{
                "gate": {"save": {
                    "ability": "con",
                    "dc": {"base": 5, "plus_damage_taken": True},
                }},
                "revive": {},
            }],
        },
        {
            "id": "death_burst", "name": "Death Burst", "text": "Explodes.",
            "trigger": "on_death", "targets": {"within_ft": 5},
            "effects": [
                {"gate": {"save": {"ability": "dex", "dc": 11}},
                 "damage": {"dice": "2d6", "type": "fire", "half_on_success": True}},
                {"heal": {"dice": "1d4"}},
                {"temp_hp": {"flat": 3}},
                {"condition": {"code": "poisoned"}},
                {"remove_condition": ["prone"]},
                {"push": {"feet": 10, "size_at_most": "large"}},
                {"gate": {"size_at_most": "medium", "creature_types": ["goblinoid"]},
                 "condition": {"code": "frightened"},
                 "lifetime": {"rounds": 2, "ends_on": "turn_start"}},
            ],
        },
        {
            "id": "regen", "name": "Regeneration", "text": "Heals each turn.",
            "trigger": "on_turn_start",
            "effects": [
                {"heal": {"dice": "1d6"}},
                {"temp_hp": {"dice": "1d4"}},
                {"condition": {"code": "poisoned"}},
                {"remove_condition": ["prone"]},
            ],
        },
    ]})


@pytest.mark.parametrize(("rule", "needle"), [
    # on_reduced_to_0: exactly one item, empty revive{}, gate only save.
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_reduced_to_0",
      "effects": [{"revive": {}}, {"revive": {}}]},
     "must list exactly 1 entry"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_reduced_to_0",
      "effects": [{"heal": {"dice": "1d4"}}]},
     "heal is not enabled for trigger on_reduced_to_0"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_reduced_to_0",
      "effects": [{"revive": {"hp": 1}}]},
     "revive"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_reduced_to_0",
      "effects": [{"revive": {"stabilized_only": True}}]},
     "revive"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_reduced_to_0",
      "effects": [{"revive": {}, "damage": {"dice": "1d4", "type": "fire"}}]},
     "damage is not enabled for trigger on_reduced_to_0"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_reduced_to_0",
      "effects": [{"revive": {}, "gate": {"size_at_most": "small"}}]},
     "gate has field not enabled: size_at_most"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_reduced_to_0",
      "effects": [{"revive": {}, "gate": {"save": {"ability": "con", "dc": 11}}}],
      "targets": {"within_ft": 5}},
     "targets is invalid for on_reduced_to_0"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_reduced_to_0",
      "effects": [{"gate": {"save": {"ability": "con", "dc": 11}}, "revive": {}}],
      "when": {"damage_type_in": ["fire"]}},
     "when has unknown field(s): damage_type_in"),
    # Dynamic DC stays closed and only on on_reduced_to_0.
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_hit",
      "effects": [{"gate": {"save": {
          "ability": "con", "dc": {"base": 5, "plus_damage_taken": True}}},
          "damage": {"dice": "1d4", "type": "fire"}}]},
     "gate.save.dc must be an integer"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_death",
      "effects": [{"gate": {"save": {
          "ability": "con", "dc": {"base": 5, "plus_damage_taken": True}}},
          "damage": {"dice": "1d4", "type": "fire"}}]},
     "gate.save.dc must be an integer"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_reduced_to_0",
      "effects": [{"revive": {}, "gate": {"save": {
          "ability": "con", "dc": {"base": 31, "plus_damage_taken": True}}}}]},
     "dynamic object is invalid"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_reduced_to_0",
      "effects": [{"revive": {}, "gate": {"save": {
          "ability": "con", "dc": {"base": 5, "plus_damage_taken": False}}}}]},
     "dynamic object is invalid"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_reduced_to_0",
      "effects": [{"revive": {}, "gate": {"save": {
          "ability": "con", "dc": {"base": 5}}}}]},
     "dynamic object is invalid"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_reduced_to_0",
      "effects": [{"revive": {}, "gate": {"save": {
          "ability": "con", "dc": 0}}}]},
     "must be in 1..30"),
    # on_death payload subset mirrors S1 triggered effects; no gate dynamic DC.
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_death",
      "effects": [{"modifier": {"armor_class": 1}}]},
     "modifier is not enabled for trigger on_death"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_death",
      "effects": [{"revive": {}}]},
     "revive is not enabled for trigger on_death"),
    # on_turn_start only allows heal/temp_hp/condition/remove_condition.
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_turn_start",
      "effects": [{"damage": {"dice": "1d4", "type": "fire"}}]},
     "damage is not enabled for trigger on_turn_start"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_turn_start",
      "effects": [{"push": {"feet": 10}}]},
     "push is not enabled for trigger on_turn_start"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_turn_start",
      "effects": [{"heal": {"dice": "1d4"}, "gate": {"size_at_most": "small"}}]},
     "gate is not enabled for trigger on_turn_start"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_turn_start",
      "effects": [{"condition": {"code": "prone"},
                   "lifetime": {"rounds": 2}}]},
     "lifetime is not enabled for trigger on_turn_start"),
    ({"id": "x", "name": "X", "text": "T", "trigger": "on_turn_start",
      "effects": [{"heal": {"dice": "1d4"}}], "when": {"anything": 1}},
     "when is not allowed for trigger on_turn_start"),
])
def test_s2_schema_rejections(rule: dict, needle: str) -> None:
    _reject({"ability_rules": [rule]}, needle)


def test_s2_enabled_table_defensive_reduced_to_0_checks() -> None:
    def _reject(rule: dict, needle: str) -> None:
        with pytest.raises(AbilityRuleError) as caught:
            validate_rule_enabled(rule, "L")
        assert needle in str(caught.value)

    _reject(
        {"trigger": "on_reduced_to_0", "effects": [
            {"revive": {}, "gate": {"size_at_most": "small"}},
        ]},
        "gate has field not enabled: size_at_most",
    )
    _reject(
        {"trigger": "on_reduced_to_0", "effects": [
            {"revive": {}, "gate": {"save": {"ability": "con"}}},
        ]},
        "gate.save.dc is required",
    )
    _reject(
        {"trigger": "on_reduced_to_0", "effects": [
            {"revive": {"hp": 1}},
        ]},
        "revive",
    )
    _reject(
        {"trigger": "on_reduced_to_0", "effects": [
            {"gate": {"save": {"ability": "con", "dc": 10}}, "revive": {}},
            {"revive": {}},
        ]},
        "must list exactly 1 entry",
    )
    _reject(
        {"trigger": "on_reduced_to_0", "effects": [
            {"revive": {}, "gate": {"save": {"ability": "con", "dc": 10}}},
        ], "when": {"attack_kind": "melee"}},
        "when has field not enabled: attack_kind",
    )

def test_bloodied_predicate_boundaries() -> None:
    from src.rulesets.dnd2024.combat.ability_rules import _bloodied

    assert _bloodied({"hp": 20, "max_hp": 40}) is True
    assert _bloodied({"hp": 1, "max_hp": 2}) is True
    assert _bloodied({"hp": 1, "max_hp": 3}) is True
    assert _bloodied({"hp": 21, "max_hp": 40}) is False
    assert _bloodied({"hp": 40, "max_hp": 40}) is False
    assert _bloodied({"hp": 0, "max_hp": 40}) is False
    assert _bloodied({"hp": -1, "max_hp": 40}) is False
    assert _bloodied({"hp": 1, "max_hp": 1}) is False
    assert _bloodied({"hp": True, "max_hp": 40}) is False
    assert _bloodied({"hp": 5}) is False
    assert _bloodied({}) is False


def test_passive_attack_kind_filters_melee_and_ranged_rolls() -> None:
    from src.rulesets.dnd2024.abilities import evaluator

    rule = {
        "trigger": "passive",
        "when": {
            "roll": "attack", "attack_kind": "melee", "requires": ["bloodied"],
        },
        "effects": [{"modifier": {"roll": {"mode": "advantage"}}}],
    }
    context = {
        "roll": "attack", "attack_kind": "melee",
        "requires": {"bloodied": True},
    }
    assert evaluator.match(rule, context) is True
    assert evaluator.match(rule, {**context, "attack_kind": "ranged"}) is False
    assert evaluator.match(rule, {**context, "requires": {"bloodied": False}}) is False

    any_rule = _passive(
        [{"modifier": {"roll": {"mode": "advantage"}}}],
        when={
            "roll": "attack", "attack_kind": "any", "requires": ["bloodied"],
        },
    )
    _check({"ability_rules": [any_rule]})
    assert evaluator.match(any_rule, context) is True
    assert evaluator.match(any_rule, {**context, "attack_kind": "ranged"}) is True
    assert evaluator.match(any_rule, {**context, "requires": {"bloodied": False}}) is False
    assert evaluator.match(any_rule, {"roll": "save", "requires": {"bloodied": True}}) is False
    assert evaluator.match(any_rule, {**context, "attack_kind": None}) is False
    assert evaluator.match(any_rule, {**context, "attack_kind": "spell"}) is False


def test_unsettled_combat_passives_are_an_explicit_subset() -> None:
    from src.rulesets.dnd2024.combat.primitives import (
        PASSIVE_TRAITS,
        UNSETTLED_PASSIVE_TRAITS,
    )

    assert UNSETTLED_PASSIVE_TRAITS <= PASSIVE_TRAITS
    assert UNSETTLED_PASSIVE_TRAITS == frozenset({
        "immutable_form", "air_form", "fire_form", "vampire_weakness",
    })
