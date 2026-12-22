"""MONSTER-ABILITIES S0: ``ability_rules`` schema, modifier values, passive facts."""

from __future__ import annotations

import random

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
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
    ({"ability_rules": [{"id": "x", "name": "X", "text": "T", "trigger": "on_hit", "effects": [{"damage": {"dice": "1d6", "type": "fire"}}]}]}, ".trigger is not enabled in this slice"),
    ({"ability_rules": [_passive([{"damage": {"dice": "1d6", "type": "fire"}}])]}, "damage is not enabled"),
    ({"ability_rules": [_passive([{"modifier": {"roll": {"mode": "advantage"}}}])]}, "field not enabled: roll"),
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
    ({"roll": "attack"}, "attack roll requires exactly roll and requires"),
    ({"roll": "attack", "requires": []}, "requires must be a non-empty list"),
    ({"roll": "attack", "requires": ["flanked"]}, "requires has unknown condition"),
    ({"roll": "save", "against": "weapon"}, "against is invalid"),
    ({"roll": "save", "against": "spell", "requires": ["ally_within_5ft"]}, "requires exactly roll and against"),
    ({"roll": "skill"}, "roll is invalid"),
    ({"roll": "attack", "requires": ["ally_within_5ft"]}, "when is not enabled"),
    ({"roll": "save", "against": "spell"}, "when is not enabled"),
])
def test_passive_when_shapes(when: dict, needle: str) -> None:
    _reject({"ability_rules": [_passive(
        [{"modifier": {"armor_class": 1}}], when=when,
    )]}, needle)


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
