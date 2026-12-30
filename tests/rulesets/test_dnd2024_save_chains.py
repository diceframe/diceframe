"""S0-MM20: monster failure chains and long-rest afflictions through the engine.

The importer builds the shapes from the printed sentences; the combat engine
settles the repeat-save upgrade chain; the resting engine settles the disease
save and the drained Hit Point maximum.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.resting import Dnd2024RestEngine
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_srd_importer import IMP


@dataclass
class SequenceRng:
    values: list[int]

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum
        return value


BASILISK_GAZE = (
    "Constitution Saving Throw: DC 12, each creature in a 30-foot Cone. "
    "If the basilisk sees its reflection within the Cone, the basilisk must "
    "make this save. First Failure The target has the Restrained condition and "
    "repeats the save at the end of its next turn if it is still Restrained, "
    "ending the effect on itself on a success. Second Failure The target has "
    "the Petrified condition instead of the Restrained condition."
)
COCKATRICE_BITE = (
    "Melee Attack Roll: +3, reach 5 ft. 3 (1d4 + 1) Piercing damage. If the "
    "target is a creature, it is subjected to the following effect. "
    "Constitution Saving Throw: DC 11. First Failure The target has the "
    "Restrained condition. The target repeats the save at the end of its next "
    "turn if it is still Restrained, ending the effect on itself on a success. "
    "Second Failure The target has the Petrified condition, instead of the "
    "Restrained condition, for 24 hours."
)
DEATH_DOG_BITE = (
    "Melee Attack Roll: +4, reach 5 ft. 4 (1d4 + 2) Piercing damage. If the "
    "target is a creature, it is subjected to the following effect. "
    "Constitution Saving Throw: DC 12. First Failure The target has the "
    "Poisoned condition. While Poisoned, the target's Hit Point maximum "
    "doesn't return to normal when finishing a Long Rest, and it repeats the "
    "save every 24 hours that elapse, ending the effect on itself on a "
    "success. Subsequent Failures: The Poisoned target's Hit Point maximum "
    "decreases by 5 (1d10)."
)
OTYUGH_BITE = (
    "Melee Attack Roll: +6, reach 5 ft. 12 (2d8 + 3) Piercing damage, and the "
    "target has the Poisoned condition. Whenever the Poisoned target finishes "
    "a Long Rest, it is subjected to the following effect. Constitution Saving "
    "Throw: DC 15. Failure: The target's Hit Point maximum decreases by 5 "
    "(1d10) and doesn't return to normal until the Poisoned condition ends on "
    "the target. Success: The Poisoned condition ends."
)


def _parsed_action(name: str, desc: str) -> dict:
    actions = IMP.map_actions(
        [{"name": name, "action_type": "ACTION", "desc": desc}], [],
    )
    assert len(actions) == 1, actions
    return actions[0]


def _character(runtime: Dnd2024Runtime, preset_id: str = "stalwart_guardian") -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    return runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Arden"},
    )


def _instance() -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-save-chains", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime)
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()), instance


def _enemy(
    action: dict | None = None, *, attack: dict | None = None, position: int = 30,
) -> dict:
    return {
        "id": "monster-1", "name": "Monster", "hp": 60, "armor_class": 16,
        "speed": 30, "position": position, "initiative_modifier": 30, "size": "medium",
        "abilities": {"str": 15, "dex": 10, "con": 13, "int": 10, "wis": 11, "cha": 13},
        "saving_throws": {},
        "attacks": [attack] if attack else [],
        "actions": [action] if action else [],
    }


def _start(engine, instance, enemy: dict) -> None:
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([1, 20]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"]


def _events(engine, instance, intent: dict, rolls: list[int]) -> list[dict]:
    resolved = engine.resolve_intent(instance, intent, SequenceRng(list(rolls)))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]["events"]


def _save_action(engine, instance, rolls: list[int]) -> list[dict]:
    intent = {
        "intent_id": "gaze-1", "type": "save_action",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:monster-1",
        "action_id": "save-0", "target_ids": ["player:gm"],
    }
    return _events(engine, instance, intent, rolls)


def _end_turn(engine, instance, actor_id: str, rolls: list[int] | None = None) -> list[dict]:
    intent = {
        "intent_id": f"end:{actor_id}:{ruleset_runtime.state(instance)['version']}",
        "type": "end_turn", "submitted_by": "gm", "actor_id": actor_id,
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
    }
    return _events(engine, instance, intent, list(rolls or []))


def _player_conditions(engine, instance) -> dict:
    combat = ruleset_runtime.state(instance)["combat"]
    return engine._actor_view(instance, combat, "player:gm")["conditions"]


def _of_type(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event.get("type") == kind]


# ---------------------------------------------------------------------------
# Importer shapes
# ---------------------------------------------------------------------------


def test_importer_parses_condition_only_save_action_with_upgrade_chain() -> None:
    actions = IMP.map_actions([{
        "name": "Petrifying Gaze (Recharge 4-6)", "action_type": "ACTION",
        "desc": BASILISK_GAZE, "usage_limits": {"type": "RECHARGE", "param": 4},
    }], [])
    assert len(actions) == 1
    action = actions[0]
    assert action["kind"] == "save_action"
    assert action["ability"] == "con" and action["dc"] == 12
    assert action["area"] == {"shape": "cone", "size_ft": 30}
    assert action["usage_limits"] == {"recharge": {"from": 4, "to": 6}}
    assert action["on_fail"] == [{
        "condition": {"code": "restrained"},
        "lifetime": {"duration": "until_removed"},
        "upkeep": {
            "repeat_save": "con",
            "repeat_fail": [{
                "condition": {"code": "petrified"},
                "lifetime": {"duration": "until_removed"},
            }],
        },
    }]
    assert "on_success" not in action


def test_importer_parses_bonus_action_save_with_recharge() -> None:
    actions = IMP.map_actions([{
        "name": "Petrifying Gaze (Recharge 4-6)", "action_type": "BONUS_ACTION",
        "desc": BASILISK_GAZE, "usage_limits": {"type": "RECHARGE", "param": 4},
    }], [])
    assert len(actions) == 1
    assert actions[0]["cost"] == "bonus_action"
    assert actions[0]["usage_limits"] == {"recharge": {"from": 4, "to": 6}}


def test_importer_builds_attack_rider_chain_without_catalog_code_key() -> None:
    attack = IMP.parse_prose_attack({"name": "Petrifying Bite", "desc": COCKATRICE_BITE}, 0)
    assert attack is not None
    rider = attack["riders"][0]
    assert rider == {
        "kind": "condition", "condition": "restrained",
        "save": {"ability": "con", "dc": 11},
        "duration": "until_removed",
        "repeat_save": "con",
        "repeat_fail": [{"condition": "petrified", "duration": "24_hours"}],
    }
    assert IMP.unmapped({
        "name": "Cockatrice", "size": "Small",
        "actions": [{"name": "Petrifying Bite", "action_type": "ACTION", "desc": COCKATRICE_BITE}],
    }) == []


def test_importer_reads_disease_poison_into_affliction_meta() -> None:
    death_dog = IMP.parse_prose_attack({"name": "Bite", "desc": DEATH_DOG_BITE}, 0)
    assert death_dog["riders"] == [{
        "kind": "condition", "condition": "poisoned",
        "meta": {"affliction": {
            "save": {"ability": "con", "dc": 12},
            "hp_max_drain": "1d10",
            "on_success": "remove_condition",
            "blocks_max_hp_recovery": True,
        }},
        "save": {"ability": "con", "dc": 12},
        "duration": "until_removed",
    }]
    otyugh = IMP.parse_prose_attack({"name": "Bite", "desc": OTYUGH_BITE}, 0)
    assert otyugh["riders"] == [{
        "kind": "condition", "condition": "poisoned",
        "meta": {"affliction": {
            "save": {"ability": "con", "dc": 15},
            "hp_max_drain": "1d10",
            "on_success": "remove_condition",
            "blocks_max_hp_recovery": True,
        }},
        "duration": "until_removed",
    }]
    assert IMP.unmapped({
        "name": "Otyugh", "size": "Large",
        "actions": [{"name": "Bite", "action_type": "ACTION", "desc": OTYUGH_BITE}],
    }) == []


# ---------------------------------------------------------------------------
# Combat: repeat-save upgrade chain
# ---------------------------------------------------------------------------


def test_failed_repeat_save_upgrades_restrained_to_petrified() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_parsed_action("Petrifying Gaze", BASILISK_GAZE)))

    events = _save_action(engine, instance, [1])
    applied = _of_type(events, "condition.applied")
    assert [row["condition"] for row in applied] == ["restrained"]
    assert applied[0]["duration"] == "until_removed"
    assert applied[0]["save_repeat"] == {"ability": "con", "dc": 12}
    assert applied[0]["repeat_fail"][0]["condition"]["code"] == "petrified"
    restrained_meta = _player_conditions(engine, instance)["restrained"]
    assert restrained_meta["save_repeat"] == {"ability": "con", "dc": 12}
    assert restrained_meta["repeat_fail"][0]["condition"]["code"] == "petrified"

    _end_turn(engine, instance, "enemy:monster-1")
    end_events = _end_turn(engine, instance, "player:gm", [1])
    checks = [
        event for event in _of_type(end_events, "check.resolved")
        if event.get("kind") == "saving_throw" and event.get("repeat_save")
    ]
    assert checks and checks[0]["success"] is False
    removed = [
        event for event in _of_type(end_events, "condition.removed")
        if event.get("condition") == "restrained"
    ]
    assert removed and removed[0]["reason"] == "save_repeat"
    upgraded = [
        event for event in _of_type(end_events, "condition.applied")
        if event.get("condition") == "petrified"
    ]
    assert len(upgraded) == 1
    assert upgraded[0]["duration"] == "until_removed"
    conditions = _player_conditions(engine, instance)
    assert "restrained" not in conditions
    assert "petrified" in conditions


def test_successful_repeat_save_ends_restrained_without_escalation() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_parsed_action("Petrifying Gaze", BASILISK_GAZE)))
    _save_action(engine, instance, [1])
    _end_turn(engine, instance, "enemy:monster-1")

    end_events = _end_turn(engine, instance, "player:gm", [20])
    removed = [
        event for event in _of_type(end_events, "condition.removed")
        if event.get("condition") == "restrained"
    ]
    assert removed and removed[0]["reason"] == "save_repeat"
    assert not [
        event for event in _of_type(end_events, "condition.applied")
        if event.get("condition") == "petrified"
    ]
    assert _player_conditions(engine, instance) == {}


def test_attack_rider_chain_writes_repeat_snapshot_and_24_hour_deadline() -> None:
    engine, instance = _instance()
    attack = IMP.parse_prose_attack({"name": "Petrifying Bite", "desc": COCKATRICE_BITE}, 0)
    assert attack is not None
    attack["attack_bonus"] = 30
    _start(engine, instance, _enemy(attack=attack, position=5))

    # attack roll (natural 20), damage die, Constitution save fails
    events = _events(engine, instance, {
        "intent_id": "bite-1", "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:monster-1",
        "target_id": "player:gm", "attack_id": attack["id"],
    }, [20, 1, 1])
    applied = [
        event for event in _of_type(events, "condition.applied")
        if event.get("condition") == "restrained"
    ]
    assert len(applied) == 1
    assert applied[0]["save_repeat"] == {"ability": "con", "dc": 11}
    assert applied[0]["repeat_fail"][0]["condition"]["code"] == "petrified"
    restrained_meta = _player_conditions(engine, instance)["restrained"]
    assert restrained_meta["save_repeat"] == {"ability": "con", "dc": 11}
    assert restrained_meta["repeat_fail"][0]["condition"]["code"] == "petrified"

    _end_turn(engine, instance, "enemy:monster-1")
    end_events = _end_turn(engine, instance, "player:gm", [1])
    upgraded = [
        event for event in _of_type(end_events, "condition.applied")
        if event.get("condition") == "petrified"
    ]
    assert len(upgraded) == 1
    assert upgraded[0]["duration"] == "24_hours"
    assert upgraded[0]["expires_at_minute"] == 24 * 60


def test_disease_bite_carries_affliction_meta_into_the_player_sheet() -> None:
    engine, instance = _instance()
    attack = IMP.parse_prose_attack({"name": "Bite", "desc": DEATH_DOG_BITE}, 0)
    assert attack is not None
    attack["attack_bonus"] = 30
    _start(engine, instance, _enemy(attack=attack, position=5))

    # attack roll, damage die, Constitution save fails
    events = _events(engine, instance, {
        "intent_id": "bite-1", "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:monster-1",
        "target_id": "player:gm", "attack_id": attack["id"],
    }, [20, 1, 1])
    applied = [
        event for event in _of_type(events, "condition.applied")
        if event.get("condition") == "poisoned"
    ]
    assert len(applied) == 1
    assert applied[0]["affliction"] == {
        "save": {"ability": "con", "dc": 12},
        "hp_max_drain": "1d10",
        "on_success": "remove_condition",
        "blocks_max_hp_recovery": True,
    }
    sheet = instance.players["gm"]["character_sheet"]["ruleset_character"]
    poisoned = sheet["conditions"]["poisoned"]
    assert poisoned["affliction"] == applied[0]["affliction"]
    assert "save_repeat" not in poisoned


# ---------------------------------------------------------------------------
# Resting: affliction save and Hit Point maximum drain
# ---------------------------------------------------------------------------


def _rest_engine() -> tuple[Dnd2024RestEngine, dict]:
    runtime = Dnd2024Runtime()
    engine = Dnd2024RestEngine(runtime.load_bundle("en"))
    return engine, engine.sync_resources(_character(runtime)["ruleset_character"])


def test_long_rest_affliction_failure_drains_max_hp_and_blocks_recovery() -> None:
    engine, character = _rest_engine()
    character["resources"]["hp"] = 5
    character["conditions"] = {"poisoned": {
        "duration": "until_removed",
        "affliction": {
            "save": {"ability": "con", "dc": 12},
            "hp_max_drain": "1d10",
            "on_success": "remove_condition",
            "blocks_max_hp_recovery": True,
        },
    }}
    before_max = character["resources"]["max_hp"]

    result = engine.complete_long_rest(deepcopy(character), rng=SequenceRng([1, 7]))
    rested = result["character"]
    assert rested["resources"]["max_hp"] == before_max - 7
    assert rested["resources"]["max_hp_reduction"] == 7
    assert rested["resources"]["hp"] == before_max - 7
    saves = [event for event in result["events"] if event["type"] == "affliction_save"]
    assert saves == [{
        "type": "affliction_save", "condition": "poisoned", "ability": "con",
        "dc": 12, "roll": 1, "modifier": 4, "total": 5, "success": False,
    }]
    reduced = [event for event in result["events"] if event["type"] == "max_hp_reduced"]
    assert reduced and reduced[0]["rolls"] == [7] and reduced[0]["amount"] == 7
    assert not [event for event in result["events"] if event["type"] == "restore_max_hp"]


def test_long_rest_affliction_success_ends_condition_and_restores_max_hp() -> None:
    engine, character = _rest_engine()
    before_max = character["resources"]["max_hp"]
    character["resources"]["max_hp"] = before_max - 6
    character["resources"]["max_hp_reduction"] = 6
    character["resources"]["hp"] = before_max - 6
    character["conditions"] = {"poisoned": {
        "duration": "until_removed",
        "affliction": {
            "save": {"ability": "con", "dc": 15},
            "hp_max_drain": "1d10",
            "on_success": "remove_condition",
            "blocks_max_hp_recovery": True,
        },
    }}

    result = engine.complete_long_rest(deepcopy(character), rng=SequenceRng([20]))
    rested = result["character"]
    assert "poisoned" not in rested["conditions"]
    assert rested["resources"]["max_hp"] == before_max
    assert rested["resources"]["max_hp_reduction"] == 0
    assert rested["resources"]["hp"] == before_max
    restored = [event for event in result["events"] if event["type"] == "restore_max_hp"]
    assert restored and restored[0]["after"] == before_max


def test_long_rest_restores_drained_max_hp_when_no_condition_blocks_it() -> None:
    engine, character = _rest_engine()
    before_max = character["resources"]["max_hp"]
    character["resources"]["max_hp"] = before_max - 4
    character["resources"]["max_hp_reduction"] = 4
    character["resources"]["hp"] = 1
    rested = engine.complete_long_rest(deepcopy(character), rng=SequenceRng([]))["character"]
    assert rested["resources"]["max_hp"] == before_max
    assert rested["resources"]["max_hp_reduction"] == 0
    assert rested["resources"]["hp"] == before_max


def test_long_rest_affliction_save_applies_worn_bonus_and_revive_penalty() -> None:
    engine, character = _rest_engine()
    character["equipment"] = {"item_refs": ["item:ring_of_protection"]}
    character["attunement"] = {"refs": ["item:ring_of_protection"]}
    character["conditions"] = {"poisoned": {
        "duration": "until_removed",
        "affliction": {
            "save": {"ability": "con", "dc": 12},
            "hp_max_drain": "1d10",
            "on_success": "remove_condition",
            "blocks_max_hp_recovery": True,
        },
    }}
    # modifier=+4, ring_of_protection=+1 => roll 7 gives total 12 (success).
    result = engine.complete_long_rest(deepcopy(character), rng=SequenceRng([7]))
    saves = [event for event in result["events"] if event["type"] == "affliction_save"]
    assert saves == [{
        "type": "affliction_save", "condition": "poisoned", "ability": "con",
        "dc": 12, "roll": 7, "modifier": 4, "total": 12, "success": True,
        "item_bonus": 1,
    }]
    assert "poisoned" not in result["character"]["conditions"]

    # Without attunement, the ring grants no save bonus.
    unattuned = deepcopy(character)
    unattuned["attunement"] = {"refs": []}
    result_unattuned = engine.complete_long_rest(unattuned, rng=SequenceRng([7, 3]))
    saves_unattuned = [event for event in result_unattuned["events"] if event["type"] == "affliction_save"]
    assert saves_unattuned == [{
        "type": "affliction_save", "condition": "poisoned", "ability": "con",
        "dc": 12, "roll": 7, "modifier": 4, "total": 11, "success": False,
    }]

    # revive_penalty applies before the long rest decays it.
    penalized = deepcopy(character)
    penalized["revive_penalty"] = 4
    result_penalized = engine.complete_long_rest(penalized, rng=SequenceRng([10, 2]))
    saves_penalized = [event for event in result_penalized["events"] if event["type"] == "affliction_save"]
    assert saves_penalized == [{
        "type": "affliction_save", "condition": "poisoned", "ability": "con",
        "dc": 12, "roll": 10, "modifier": 4, "total": 11, "success": False,
        "item_bonus": 1, "revive_penalty": 4,
    }]
    assert result_penalized["character"]["revive_penalty"] == 3


def test_statblock_validation_rejects_orphan_repeat_save_rider() -> None:
    import pytest
    from src.rulesets.dnd2024.combat.primitives import CombatIntentError
    from src.rulesets.dnd2024.statblock_validation import validate_enemy_profiles

    enemy = _enemy(attack={
        "id": "bite", "name": "Bite", "attack_bonus": 4,
        "damage": [{"dice": "1d6+2", "type": "piercing"}],
        "range": 5, "long_range": 5,
        "riders": [{
            "kind": "condition", "condition": "restrained",
            "duration": "until_removed", "repeat_save": "con",
        }],
    })
    with pytest.raises(CombatIntentError, match="repeat_fail"):
        validate_enemy_profiles([enemy])

