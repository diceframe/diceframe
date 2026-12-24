"""MM stat-block schema alignment: SRD catalog ↔ content pack ↔ combat contract."""

from __future__ import annotations

import ast
import json
import random
from pathlib import Path

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.content.catalog import catalog_from_sources
from src.rulesets.dnd2024.content.contracts import (
    validate_monster_profile,
    validate_npc_statblock,
)
from src.rulesets.dnd2024.content.encounter import expand_encounter_enemies
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.statblock_schema import (
    ENEMY_KEYS,
    RUNTIME_ONLY_KEYS,
    STATBLOCK_PROFILE_KEYS,
)

ROOT = Path(__file__).resolve().parents[1]
SRD_CATALOG = (
    ROOT / "templates/rulesets/dnd2024_srd/content/monster_catalogs/srd_monsters.json"
)


def _full_monster() -> dict:
    return {
        "profile_id": "clockwork_brute",
        "name": "Clockwork Brute",
        "source_ref": "module:castle-module",
        "description": "A ticking iron sentinel.",
        "creature_type": "construct",
        "subtype": "clockwork",
        "size": "medium",
        "cr": "2",
        "xp": 450,
        "proficiency_bonus": 2,
        "hit_dice": "4d8+4",
        "passive_perception": 10,
        "hp": 22,
        "armor_class": 14,
        "speeds": {"walk": 30, "fly": 60, "hover": True},
        "abilities": {"str": 15, "dex": 12, "con": 13, "int": 5, "wis": 10, "cha": 6},
        "saving_throws": {"dex": 3},
        "skills": {"stealth": 4},
        "senses": {"darkvision": 60},
        "languages": ["language:common"],
        "resist_damage_types": ["fire"],
        "immune_damage_types": ["poison"],
        "vulnerable_damage_types": ["lightning"],
        "condition_immunities": ["poisoned"],
        "attacks": [
            {
                "id": "slam-0", "name": "Slam", "attack_bonus": 5, "range": 5,
                "long_range": 5,
                "damage": [
                    {"dice": "1d8+3", "type": "bludgeoning"},
                    {"dice": "1d4", "type": "fire"},
                ],
                "riders": [{"kind": "prone", "max_target_size": "large",
                            "duration": "until_stand"}],
            },
        ],
        "actions": [
            {"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
             "repeat": {"attack_id": "slam-0", "count": 2}},
            {"id": "steam-0", "name": "Steam Breath", "kind": "save_action",
             "ability": "con", "dc": 12,
             "on_fail": [{"damage": [{"dice": "2d6", "type": "fire"}]}],
             "on_success": [{"damage": [{"dice": "1d6", "type": "fire"}]}],
             "area": {"shape": "cone", "size_ft": 15},
             "usage_limits": {"recharge": {"from": 5, "to": 6}}},
        ],
        "traits": [{"id": "pack_tactics", "name": "Pack Tactics", "text": "Ally nearby."}],
        "reactions": [{"id": "parry", "kind": "ac_bonus", "bonus": 2}],
    }


def test_every_srd_statblock_passes_the_content_pack_contract() -> None:
    payload = json.loads(SRD_CATALOG.read_text(encoding="utf-8"))
    entries = payload["entries"]
    assert len(entries) == 181
    for entry in entries:
        record = {key: value for key, value in entry.items() if key != "id"}
        record["profile_id"] = entry["id"]
        record["source_ref"] = "core:srd"
        validated = validate_monster_profile(record)
        assert validated["profile_id"] == entry["id"]


def test_content_contract_has_no_second_statblock_field_whitelist() -> None:
    assert STATBLOCK_PROFILE_KEYS == ENEMY_KEYS - RUNTIME_ONLY_KEYS
    required = {
        "actions", "traits", "reactions", "speeds", "cr", "size", "senses",
        "saving_throws", "skills", "subtype", "passive_perception", "hit_dice",
        "proficiency_bonus", "xp", "languages", "resist_damage_types",
        "immune_damage_types", "vulnerable_damage_types", "condition_immunities",
    }
    assert required <= STATBLOCK_PROFILE_KEYS
    for forbidden in RUNTIME_ONLY_KEYS:
        assert forbidden not in STATBLOCK_PROFILE_KEYS

    for relative in ("src/rulesets/dnd2024/content/contracts.py",
                     "src/rulesets/dnd2024/content/encounter.py"):
        tree = ast.parse((ROOT / relative).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Set):
                continue
            strings = {
                item.value for item in node.elts
                if isinstance(item, ast.Constant) and isinstance(item.value, str)
            }
            assert not {"hp", "armor_class", "attacks"} <= strings, (
                f"hardcoded stat-block field whitelist in {relative}"
            )


def test_full_mm_statblock_survives_catalog_and_encounter_expansion() -> None:
    profile = _full_monster()
    validated = validate_monster_profile(profile)
    for key in ("actions", "traits", "reactions", "speeds", "resist_damage_types",
                "senses", "saving_throws", "skills", "languages", "cr", "size"):
        assert validated[key] == profile[key]

    catalog = catalog_from_sources([
        ("module:castle-module", {"monster": {profile["profile_id"]: validated}}),
    ])
    instances = expand_encounter_enemies(
        catalog,
        [{"ref": "monster:clockwork_brute"}],
        default_source="module:castle-module",
    )
    assert len(instances) == 1
    enemy = instances[0]
    assert enemy["id"] == "clockwork_brute"
    for key in ("actions", "traits", "reactions", "speeds", "resist_damage_types",
                "senses", "saving_throws", "skills", "languages", "cr", "size"):
        assert enemy[key] == profile[key]


def test_npc_statblock_shares_the_same_mm_shape() -> None:
    record = _full_monster()
    record.pop("profile_id")
    record["statblock_id"] = "clockwork_captain"
    validated = validate_npc_statblock(record)
    assert validated["statblock_id"] == "clockwork_captain"
    assert validated["actions"][0]["kind"] == "multiattack"
    assert "profile_id" not in validated


def test_module_multiattack_and_traits_reach_combat_settlement() -> None:
    profile = {**_full_monster(), "cr": "1", "xp": 50}
    profile["attacks"] = [{
        **profile["attacks"][0],
        "damage": [{"dice": "1d4", "type": "bludgeoning"}],
        "riders": [],
    }]
    validated = validate_monster_profile(profile)
    catalog = catalog_from_sources([
        ("module:castle-module", {"monster": {profile["profile_id"]: validated}}),
    ])
    enemy = expand_encounter_enemies(
        catalog, [{"ref": "monster:clockwork_brute"}],
        default_source="module:castle-module",
    )[0]

    runtime = Dnd2024Runtime()
    engine = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    instance = GameInstance(
        game_key=("test", "statblock-alignment", "bot"),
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
    started_event = next(
        event for event in started["event_batch"]["events"]
        if event["type"] == "dnd2024.combat.started"
    )
    settled_enemy = started_event["enemies"]["clockwork_brute"]
    assert settled_enemy["actions"][0]["kind"] == "multiattack"
    assert settled_enemy["traits"][0]["id"] == "pack_tactics"
    assert settled_enemy["speeds"]["fly"] == 60
    assert settled_enemy["resist_damage_types"] == ["fire"]

    actor = "enemy:clockwork_brute"
    for _ in range(12):
        combat = ruleset_runtime.state(instance)["combat"]
        current = str(combat["initiative"][combat["turn_index"]])
        if current == actor:
            break
        version = int(ruleset_runtime.state(instance)["version"])
        ended = engine.resolve_intent(instance, {
            "intent_id": f"end-{version}", "type": "end_turn",
            "expected_version": version, "submitted_by": "gm", "actor_id": current,
        }, random.Random(1))
        assert ended["ok"] is True, ended
        assert engine.apply_batch(instance, ended["event_batch"])["applied"] is True
    else:
        raise AssertionError("the module monster never got a turn")

    multi = engine.resolve_intent(instance, {
        "intent_id": "multi-1", "type": "multiattack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": actor,
        "target_id": "player:gm", "action_id": "multiattack-0",
    }, random.Random(3))
    assert multi["ok"] is True, multi
    attack_checks = [
        event for event in multi["event_batch"]["events"]
        if event.get("type") == "check.resolved" and event.get("kind") == "attack"
    ]
    assert len(attack_checks) == 2


def _spellcasting_action() -> dict:
    return {
        "id": "spellcasting", "name": "Spellcasting", "kind": "spellcasting",
        "cost": "action", "ability": "wis", "save_dc": 13,
        "requires_components": True,
        "description": "The brute casts Spirit Guardians.",
        "spells": [
            {"spell": "light"},
            {"spell": "spirit_guardians", "usage_limits": {"per_day": 1}},
            {"spell": "hold_monster"},
        ],
    }


def test_a_content_pack_monster_casts_from_its_spellcasting_action() -> None:
    record = {**_full_monster(), "cr": "1", "xp": 200}
    record["actions"] = [_spellcasting_action()]
    validated = validate_monster_profile(record)
    catalog = catalog_from_sources([
        ("module:castle-module", {"monster": {record["profile_id"]: validated}}),
    ])
    enemy = expand_encounter_enemies(
        catalog, [{"ref": "monster:clockwork_brute"}],
        default_source="module:castle-module",
    )[0]

    runtime = Dnd2024Runtime()
    engine = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    instance = GameInstance(
        game_key=("test", "statblock-content-cast", "bot"),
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

    actor = "enemy:clockwork_brute"
    for _ in range(12):
        combat = ruleset_runtime.state(instance)["combat"]
        current = str(combat["initiative"][combat["turn_index"]])
        if current == actor:
            break
        version = int(ruleset_runtime.state(instance)["version"])
        ended = engine.resolve_intent(instance, {
            "intent_id": f"end-{version}", "type": "end_turn",
            "expected_version": version, "submitted_by": "gm", "actor_id": current,
        }, random.Random(1))
        assert ended["ok"] is True, ended
        assert engine.apply_batch(instance, ended["event_batch"])["applied"] is True
    else:
        raise AssertionError("the content-pack monster never got a turn")

    version = int(ruleset_runtime.state(instance)["version"])
    cast = engine.resolve_intent(instance, {
        "intent_id": "content-cast-1", "type": "spellcasting",
        "expected_version": version, "submitted_by": "gm", "actor_id": actor,
        "action_id": "spellcasting", "spell_ref": "spell:hold_monster",
        "target_ids": ["player:gm"],
    }, random.Random(3))
    assert cast["ok"] is True, cast
    assert engine.apply_batch(instance, cast["event_batch"])["applied"] is True
    check = next(
        event for event in cast["event_batch"]["events"]
        if event.get("type") == "check.resolved"
        and event.get("kind") == "saving_throw"
        and event.get("source_actor_id") == actor
    )
    assert check["target"] == 13 and check["dc_source"] == "statblock"


def test_a_module_monster_spellcasting_action_uses_the_shared_contract() -> None:
    record = _full_monster()
    record["actions"].append(_spellcasting_action())
    validated = validate_monster_profile(record)
    action = validated["actions"][-1]
    assert action["kind"] == "spellcasting"
    assert action["spells"][1] == {
        "spell": "spirit_guardians", "usage_limits": {"per_day": 1},
    }
    for mutate in (
        lambda row: row.update({"ability": "luck"}),
        lambda row: row.update({"spells": []}),
        lambda row: row.update({"spells": [{"spell": "spell:light"}]}),
        lambda row: row.update({"spells": [{"spell": "light", "slot_level": 0}]}),
        lambda row: row.update({"spells": [{"spell": "light", "unknown": 1}]}),
        lambda row: row.update({"unknown": 1}),
        lambda row: row.update({"save_dc": True}),
    ):
        bad = _full_monster()
        action = _spellcasting_action()
        mutate(action)
        bad["actions"].append(action)
        with pytest.raises(ValueError):
            validate_monster_profile(bad)


def _legendary_actions() -> dict:
    return {
        "legendary_action_uses": 3,
        "legendary_actions": [
            {
                "id": "slam", "name": "Slam",
                "description": "The brute slams a creature.",
                "cost": 1, "option_limit": None,
                "effect": {
                    "kind": "attack", "attack_ids": ["slam-0"],
                    "displacement": {
                        "kind": "move", "fraction": "half", "provokes": True,
                    },
                },
            },
            {
                "id": "steam_vent", "name": "Steam Vent",
                "description": "The brute vents scalding steam.",
                "cost": 2, "option_limit": "until_owner_turn_start",
                "effect": {
                    "kind": "save_action", "ability": "con", "dc": 12,
                    "on_fail": [{"damage": [{"dice": "2d6", "type": "fire"}]}],
                    "on_success": [{"damage": [{"dice": "1d6", "type": "fire"}]}],
                    "area": {"shape": "cone", "size_ft": 15},
                },
            },
            {
                "id": "arcane_backlash", "name": "Arcane Backlash",
                "description": "The brute casts Hold Monster.",
                "cost": 1, "option_limit": None,
                "effect": {
                    "kind": "spellcasting", "spell": "hold_monster",
                    "ability": "int", "save_dc": 13,
                    "requires_components": True,
                },
            },
            {
                "id": "lunge", "name": "Lunge",
                "description": "The brute lunges dramatically.",
                "cost": 1, "option_limit": None,
                "effect": {"kind": "not_automated"},
            },
        ],
    }


def test_a_module_monster_legendary_actions_use_the_shared_contract() -> None:
    record = {**_full_monster(), **_legendary_actions()}
    validated = validate_monster_profile(record)
    assert validated["legendary_action_uses"] == 3
    assert [row["id"] for row in validated["legendary_actions"]] == [
        "slam", "steam_vent", "arcane_backlash", "lunge",
    ]

    npc = _full_monster()
    npc.update(_legendary_actions())
    npc.pop("profile_id")
    npc["statblock_id"] = "clockwork_captain"
    assert validate_npc_statblock(npc)["legendary_action_uses"] == 3

    for mutate in (
        lambda row: row.pop("legendary_action_uses"),
        lambda row: row.update({"legendary_action_uses": 0}),
        lambda row: row.update({"legendary_action_uses": True}),
        lambda row: row.update({"legendary_actions": []}),
        lambda row: row["legendary_actions"][0].update({"cost": 4}),
        lambda row: row["legendary_actions"][0].update({"cost": True}),
        lambda row: row["legendary_actions"][0].update({"option_limit": "forever"}),
        lambda row: row["legendary_actions"][0].update({"unknown": 1}),
        lambda row: row["legendary_actions"][1].update({"id": "slam"}),
        lambda row: row["legendary_actions"][0]["effect"].update(
            {"attack_ids": ["missing-attack"]}),
        lambda row: row["legendary_actions"][0]["effect"].update(
            {"displacement": {"kind": "move", "fraction": "full", "provokes": True}}),
        lambda row: row["legendary_actions"][2]["effect"].update(
            {"spell": "spell:hold_monster"}),
        lambda row: row["legendary_actions"][3]["effect"].update({"dc": 12}),
        lambda row: row["legendary_actions"][2].update(
            {"effect": {"kind": "weird"}}),
    ):
        bad = {**_full_monster(), **_legendary_actions()}
        mutate(bad)
        with pytest.raises(ValueError):
            validate_monster_profile(bad)


def test_module_legendary_actions_reach_combat_start() -> None:
    record = {
        **_full_monster(), **_legendary_actions(), "cr": "1", "xp": 50,
    }
    record["attacks"] = [{
        **record["attacks"][0],
        "damage": [{"dice": "1d4", "type": "bludgeoning"}],
        "riders": [],
    }]
    validated = validate_monster_profile(record)
    catalog = catalog_from_sources([
        ("module:castle-module", {"monster": {record["profile_id"]: validated}}),
    ])
    enemy = expand_encounter_enemies(
        catalog, [{"ref": "monster:clockwork_brute"}],
        default_source="module:castle-module",
    )[0]
    assert enemy["legendary_action_uses"] == 3
    assert len(enemy["legendary_actions"]) == 4

    runtime = Dnd2024Runtime()
    engine = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    instance = GameInstance(
        game_key=("test", "statblock-alignment-la", "bot"),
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
    started_event = next(
        event for event in started["event_batch"]["events"]
        if event["type"] == "dnd2024.combat.started"
    )
    settled_enemy = started_event["enemies"]["clockwork_brute"]
    assert settled_enemy["legendary_action_uses"] == 3
    assert [row["id"] for row in settled_enemy["legendary_actions"]] == [
        "slam", "steam_vent", "arcane_backlash", "lunge",
    ]
