"""S0-MM14: the four dragon breath shapes, settled by the real engine.

Each breath is parsed from its printed sentence by the importer, then fed to a
stat-block enemy through ``combat.start`` and the ``save_action`` intent.  The
assertions read the event ledger and the authoritative condition ledger, not
hand-built payloads.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.engine.world.contracts import clock_from_total_minutes
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.check_modes import (
    check_mode_sources, condition_flags,
)
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_srd_importer import IMP


@dataclass
class SequenceRng:
    values: list[int]

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum
        return value


def _character(runtime: Dnd2024Runtime, preset_id: str, name: str) -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    return runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": name},
    )


def _instance(preset_id: str = "stalwart_guardian") -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-dragon-breaths", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime, preset_id, "Arden")
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()), instance


SLEEP = (
    "Constitution Saving Throw: DC 15, each creature in a 30-foot Cone. "
    "Failure: The target has the Incapacitated condition until the end of its next turn, "
    "at which point it repeats the save. Second Failure The target has the Unconscious "
    "condition for {minutes}. This effect ends for the target if it takes damage or a "
    "creature within 5 feet of it takes an action to wake it."
)
PARALYZING = (
    "Constitution Saving Throw: DC 15, each creature in a 30-foot Cone. "
    "First Failure The target has the Incapacitated condition until the end of its next turn, "
    "when it repeats the save. Second Failure The target has the Paralyzed condition, and it "
    "repeats the save at the end of each of its turns, ending the effect on itself on a "
    "success. After 1 minute, it succeeds automatically."
)
SLOWING = (
    "Constitution Saving Throw: DC 15, each creature in a 30-foot Cone. "
    "Failure: The target can't take Reactions; its Speed is halved; and it can take either an "
    "action or a Bonus Action on its turn, not both. This effect lasts until the end of its "
    "next turn."
)
REPULSION = (
    "Strength Saving Throw: DC 15, each creature in a 30-foot Cone. "
    "Failure: The target is pushed up to 40 feet straight away from the dragon and has the "
    "Prone condition."
)
WEAKENING = (
    "Strength Saving Throw: DC 15, each creature that isn't currently affected by this breath "
    "in a 30-foot Cone. Failure: The target has Disadvantage on Strength-based D20 Test and "
    "subtracts 3 (1d6) from its damage rolls. It repeats the save at the end of each of its "
    "turns, ending the effect on itself on a success. After 1 minute, it succeeds automatically."
)


def _breath(name: str, desc: str) -> dict:
    actions = IMP.map_actions(
        [{"name": name, "action_type": "ACTION", "desc": desc}], [],
    )
    assert len(actions) == 1, actions
    return actions[0]


def _enemy(action: dict, position: int = 30) -> dict:
    return {
        "id": "wyrmling-1", "name": "Wyrmling", "hp": 60, "armor_class": 16,
        "speed": 30, "position": position, "initiative_modifier": 30, "size": "medium",
        "abilities": {"str": 15, "dex": 10, "con": 13, "int": 10, "wis": 11, "cha": 13},
        "saving_throws": {},
        "attacks": [],
        "actions": [action],
    }


def _start(engine, instance, action: dict, position: int = 30) -> None:
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [_enemy(action, position)],
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([1, 20]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"]


def _breathe(engine, instance, rolls: list[int]) -> dict:
    intent = {
        "intent_id": "breath-1", "type": "save_action",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:wyrmling-1",
        "action_id": "save-0", "target_ids": ["player:gm"],
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng(list(rolls)))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]


def _end_turn(engine, instance, actor_id: str, rolls: list[int] | None = None) -> list[dict]:
    intent = {
        "intent_id": f"end:{actor_id}:{ruleset_runtime.state(instance)['version']}",
        "type": "end_turn", "submitted_by": "gm", "actor_id": actor_id,
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng(list(rolls or [])))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]["events"]


def _player_conditions(engine, instance) -> dict:
    combat = ruleset_runtime.state(instance)["combat"]
    return engine._actor_view(instance, combat, "player:gm")["conditions"]


def _of_type(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event.get("type") == kind]


# ---------------------------------------------------------------------------
# Slowing Breath: source-bound condition effect, ends on the target's next turn
# ---------------------------------------------------------------------------


def test_slowing_breath_applies_a_condition_effect_until_the_targets_next_turn() -> None:
    engine, instance = _instance()
    _start(engine, instance, _breath("Slowing Breath", SLOWING))

    batch = _breathe(engine, instance, [1])

    applied = _of_type(batch["events"], "condition.applied")
    assert len(applied) == 1
    assert applied[0]["condition"] == "slowing_breath"
    assert applied[0]["duration"] == "target_turn_end"
    meta = _player_conditions(engine, instance)["slowing_breath"]
    assert meta["duration"] == "target_turn_end"
    entry = engine.catalog.conditions["slowing_breath"]
    assert entry["speed_halved"] is True
    assert entry["cannot_take_reactions"] is True
    assert entry["turn_choice_limit"] == ["action", "bonus_action"]
    flags = condition_flags(engine.catalog.conditions, {"slowing_breath": meta})
    assert flags["speed_halved"] is True
    assert flags["cannot_take_reactions"] is True
    assert engine._turn_choice_limit({"slowing_breath": meta}) == [
        "action", "bonus_action",
    ]

    _end_turn(engine, instance, "enemy:wyrmling-1")
    _end_turn(engine, instance, "player:gm")
    assert "slowing_breath" not in _player_conditions(engine, instance)


def test_slowing_breath_on_a_successful_save_leaves_no_condition() -> None:
    engine, instance = _instance()
    _start(engine, instance, _breath("Slowing Breath", SLOWING))

    batch = _breathe(engine, instance, [20])

    assert not _of_type(batch["events"], "condition.applied")
    assert "slowing_breath" not in _player_conditions(engine, instance)


# ---------------------------------------------------------------------------
# Repulsion Breath: push + Prone
# ---------------------------------------------------------------------------


def test_repulsion_breath_pushes_away_and_knocks_prone() -> None:
    engine, instance = _instance()
    _start(engine, instance, _breath("Repulsion Breath", REPULSION))
    before = ruleset_runtime.state(instance)["combat"]["positions"]["player:gm"]

    batch = _breathe(engine, instance, [1])

    pushes = [
        event for event in _of_type(batch["events"], "dnd2024.position.changed")
        if event.get("target_id") == "player:gm" or event.get("actor_id") == "player:gm"
    ]
    assert pushes, batch["events"]
    assert pushes[0]["feet"] == 40
    after = ruleset_runtime.state(instance)["combat"]["positions"]["player:gm"]
    enemy = ruleset_runtime.state(instance)["combat"]["positions"]["enemy:wyrmling-1"]
    assert abs(after - enemy) > abs(before - enemy), (before, after, enemy)
    conditions = _player_conditions(engine, instance)
    assert conditions["prone"]["duration"] == "until_stand"


def test_repulsion_breath_on_a_successful_save_does_not_move_or_prone() -> None:
    engine, instance = _instance()
    _start(engine, instance, _breath("Repulsion Breath", REPULSION))
    before = ruleset_runtime.state(instance)["combat"]["positions"]["player:gm"]

    batch = _breathe(engine, instance, [20])

    assert not _of_type(batch["events"], "condition.applied")
    assert ruleset_runtime.state(instance)["combat"]["positions"]["player:gm"] == before
    assert "prone" not in _player_conditions(engine, instance)


# ---------------------------------------------------------------------------
# Sleep Breath: two-stage failure (incapacitated -> repeat -> unconscious)
# ---------------------------------------------------------------------------


def test_sleep_breath_remains_in_effect_when_combat_ends_early() -> None:
    engine, instance = _instance()
    _start(engine, instance, _breath("Sleep Breath", SLEEP.format(minutes="10 minutes")))
    _breathe(engine, instance, [1])
    _end_turn(engine, instance, "enemy:wyrmling-1")
    _end_turn(engine, instance, "player:gm", rolls=[1])
    state = _player_conditions(engine, instance)["unconscious"]
    started_deadline = state["expires_at_minute"]
    for _ in range(10):
        _end_turn(engine, instance, "enemy:wyrmling-1")
        _end_turn(engine, instance, "player:gm")
    assert _player_conditions(engine, instance)["unconscious"]["expires_at_minute"] == (
        started_deadline - 1
    )

    resolved = engine.resolve_intent(instance, {
        "intent_id": "end-combat", "type": "combat.end", "submitted_by": "gm",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
    }, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"]

    conditions = instance.get_character_sheet("gm")["ruleset_character"]["conditions"]
    deadline = conditions["unconscious"]["expires_at_minute"]
    instance.world_state["clock"] = clock_from_total_minutes(deadline - 1)
    runtime = Dnd2024Runtime()
    assert runtime.expire_world_clock(instance)["applied"] is False
    instance.world_state["clock"] = clock_from_total_minutes(deadline)
    assert runtime.expire_world_clock(instance)["applied"] is True
    assert "unconscious" not in instance.get_character_sheet("gm")["ruleset_character"]["conditions"]


def test_sleep_breath_turns_are_clamped_to_world_clock_time_between_fights() -> None:
    engine, instance = _instance()
    _start(engine, instance, _breath("Sleep Breath", SLEEP.format(minutes="10 minutes")))
    _breathe(engine, instance, [1])
    _end_turn(engine, instance, "enemy:wyrmling-1")
    _end_turn(engine, instance, "player:gm", rolls=[1])
    conditions = instance.get_character_sheet("gm")["ruleset_character"]["conditions"]
    deadline = conditions["unconscious"]["expires_at_minute"]
    assert conditions["unconscious"]["turns_remaining"] == 100

    resolved = engine.resolve_intent(instance, {
        "intent_id": "end-combat", "type": "combat.end", "submitted_by": "gm",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
    }, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"]

    # Five of the ten minutes pass between the two fights.
    instance.world_state["clock"] = clock_from_total_minutes(deadline - 5)
    restart = {
        "intent_id": "start-2", "type": "combat.start",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm",
        "enemies": [_enemy(_breath("Sleep Breath", SLEEP.format(minutes="10 minutes")))],
    }
    resumed = engine.resolve_intent(instance, restart, SequenceRng([1, 20]))
    assert resumed["ok"] is True, resumed
    aligned = _of_type(resumed["event_batch"]["events"], "dnd2024.condition.realigned")
    assert aligned == [{
        "type": "dnd2024.condition.realigned", "target_id": "player:gm",
        "condition": "unconscious", "turns_remaining": 50,
    }]
    assert engine.apply_batch(instance, resumed["event_batch"])["applied"]

    condition = _player_conditions(engine, instance)["unconscious"]
    assert condition["turns_remaining"] == 50
    assert condition["expires_at_minute"] == deadline


@pytest.mark.parametrize(("minutes", "duration", "turns"), [
    ("1 minute", "one_minute", 10),
    ("10 minutes", "10_minute", 100),
])
def test_sleep_breath_upgrades_to_unconscious_on_the_repeated_save(
    minutes: str, duration: str, turns: int,
) -> None:
    engine, instance = _instance()
    _start(engine, instance, _breath("Sleep Breath", SLEEP.format(minutes=minutes)))

    batch = _breathe(engine, instance, [1])
    applied = _of_type(batch["events"], "condition.applied")
    assert applied[0]["condition"] == "incapacitated"
    assert applied[0]["duration"] == "target_turn_end"
    assert applied[0]["ends_on_damage"] is True
    assert applied[0]["save_repeat"] == {"ability": "con", "dc": 15}
    assert applied[0]["repeat_fail"][0]["condition"]["code"] == "unconscious"
    assert "incapacitated" in _player_conditions(engine, instance)

    _end_turn(engine, instance, "enemy:wyrmling-1")
    events = _end_turn(engine, instance, "player:gm", rolls=[1])

    checks = [
        event for event in _of_type(events, "check.resolved")
        if event.get("kind") == "saving_throw" and event.get("repeat_save")
    ]
    assert checks and checks[0]["success"] is False
    assert any(
        event["type"] == "condition.removed"
        and event.get("condition") == "incapacitated"
        for event in events
    )
    upgraded = [
        event for event in _of_type(events, "condition.applied")
        if event.get("condition") == "unconscious"
    ]
    assert len(upgraded) == 1
    assert upgraded[0]["duration"] == duration
    assert upgraded[0]["turns_remaining"] == turns
    assert upgraded[0]["ends_on_damage"] is True
    conditions = _player_conditions(engine, instance)
    assert "incapacitated" not in conditions
    assert conditions["unconscious"]["duration"] == duration
    assert conditions["unconscious"]["turns_remaining"] == turns
    assert conditions["unconscious"]["ends_on_damage"] is True


def test_sleep_breath_ends_early_when_the_initial_save_repeats_successfully() -> None:
    engine, instance = _instance()
    _start(engine, instance, _breath("Sleep Breath", SLEEP.format(minutes="10 minutes")))
    _breathe(engine, instance, [1])

    _end_turn(engine, instance, "enemy:wyrmling-1")
    events = _end_turn(engine, instance, "player:gm", rolls=[20])

    assert any(
        event["type"] == "condition.removed"
        and event.get("condition") == "incapacitated"
        for event in events
    )
    assert not any(
        event["type"] == "condition.applied"
        and event.get("condition") == "unconscious"
        for event in events
    )
    assert "incapacitated" not in _player_conditions(engine, instance)


def test_sleep_breath_on_a_successful_initial_save_applies_nothing() -> None:
    engine, instance = _instance()
    _start(engine, instance, _breath("Sleep Breath", SLEEP.format(minutes="10 minutes")))

    batch = _breathe(engine, instance, [20])

    assert not _of_type(batch["events"], "condition.applied")
    assert _player_conditions(engine, instance) == {}


# ---------------------------------------------------------------------------
# Paralyzing Breath: two-stage failure, then repeat saves up to one minute
# ---------------------------------------------------------------------------


def test_paralyzing_breath_upgrades_to_paralyzed_then_a_success_ends_it() -> None:
    engine, instance = _instance()
    _start(engine, instance, _breath("Paralyzing Breath", PARALYZING))

    batch = _breathe(engine, instance, [1])
    applied = _of_type(batch["events"], "condition.applied")
    assert applied[0]["condition"] == "incapacitated"
    assert applied[0]["repeat_fail"][0]["condition"]["code"] == "paralyzed"

    _end_turn(engine, instance, "enemy:wyrmling-1")
    events = _end_turn(engine, instance, "player:gm", rolls=[1])
    upgraded = [
        event for event in _of_type(events, "condition.applied")
        if event.get("condition") == "paralyzed"
    ]
    assert len(upgraded) == 1
    assert upgraded[0]["duration"] == "one_minute"
    assert upgraded[0]["turns_remaining"] == 10
    assert upgraded[0]["save_repeat"] == {"ability": "con", "dc": 15}
    conditions = _player_conditions(engine, instance)
    assert "incapacitated" not in conditions
    assert conditions["paralyzed"]["turns_remaining"] == 10
    flags = condition_flags(engine.catalog.conditions, conditions)
    assert flags["incapacitated"] is True
    assert flags["auto_fail_saves"] >= {"str", "dex"}

    # The paralyzed target keeps repeating the save at the end of each turn.
    _end_turn(engine, instance, "enemy:wyrmling-1")
    events = _end_turn(engine, instance, "player:gm", rolls=[20])
    assert any(
        event["type"] == "condition.removed"
        and event.get("condition") == "paralyzed"
        for event in events
    )
    assert "paralyzed" not in _player_conditions(engine, instance)


def test_paralyzing_breath_on_a_successful_save_applies_nothing() -> None:
    engine, instance = _instance()
    _start(engine, instance, _breath("Paralyzing Breath", PARALYZING))

    batch = _breathe(engine, instance, [20])

    assert not _of_type(batch["events"], "condition.applied")
    assert _player_conditions(engine, instance) == {}


def test_save_action_contract_accepts_v2_rows_and_rejects_nested_gates() -> None:
    from src.rulesets.dnd2024.combat.primitives import CombatIntentError
    from src.rulesets.dnd2024.combat.validation_multiattack import validate_save_action

    base = {
        "id": "save-0", "name": "Probe", "kind": "save_action",
        "ability": "con", "dc": 15,
        "on_fail": [{
            "condition": {"code": "incapacitated"},
            "lifetime": {"duration": "target_turn_end"},
        }],
    }
    validate_save_action(base, "probe")

    unknown = {**base, "on_fail": [{**base["on_fail"][0], "script": "x"}]}
    with pytest.raises(CombatIntentError):
        validate_save_action(unknown, "probe")

    nested_gate = {
        **base,
        "on_fail": [{
            **base["on_fail"][0],
            "gate": {"save": {"ability": "con", "dc": 15}},
        }],
    }
    with pytest.raises(CombatIntentError, match="second gate"):
        validate_save_action(nested_gate, "probe")


# ---------------------------------------------------------------------------
# Weakening Breath: Strength-based D20 Test disadvantage, damage-roll subtraction
# ---------------------------------------------------------------------------


def test_weakening_breath_applies_a_repeating_strength_penalty() -> None:
    engine, instance = _instance()
    _start(engine, instance, _breath("Weakening Breath", WEAKENING))
    batch = _breathe(engine, instance, [1])

    applied = [
        event for event in _of_type(batch["events"], "condition.applied")
        if event.get("condition") == "weakening_breath_d6"
    ]
    assert len(applied) == 1
    assert applied[0]["duration"] == "one_minute"
    assert applied[0]["save_repeat"] == {"ability": "str", "dc": 15}
    assert applied[0]["turns_remaining"] == 10
    meta = _player_conditions(engine, instance)["weakening_breath_d6"]
    assert meta["save_repeat"] == {"ability": "str", "dc": 15}
    condition = engine.catalog.conditions["weakening_breath_d6"]
    assert condition["damage_roll_modifier"] == {"dice": "-1d6"}
    registry = engine.catalog.conditions
    active = {"weakening_breath_d6": meta}
    assert check_mode_sources(registry, active, surface="ability_check", mode="disadvantage", ability="str") == [
        "weakening_breath_d6",
    ]
    assert check_mode_sources(registry, active, surface="skill_check", mode="disadvantage", ability="str") == [
        "weakening_breath_d6",
    ]
    assert check_mode_sources(registry, active, surface="saving_throw", mode="disadvantage", ability="str") == [
        "weakening_breath_d6",
    ]
    assert check_mode_sources(registry, active, surface="ability_check", mode="disadvantage", ability="dex") == []


def test_weakening_breath_successful_save_and_repeat_save_ends() -> None:
    engine, instance = _instance()
    _start(engine, instance, _breath("Weakening Breath", WEAKENING))
    saved = _breathe(engine, instance, [20])
    assert not _of_type(saved["events"], "condition.applied")
    assert _player_conditions(engine, instance) == {}

    second, second_instance = _instance()
    _start(second, second_instance, _breath("Weakening Breath", WEAKENING))
    _breathe(second, second_instance, [1])
    _end_turn(second, second_instance, "enemy:wyrmling-1")
    kept = _end_turn(second, second_instance, "player:gm", rolls=[1])
    assert not [
        event for event in _of_type(kept, "condition.removed")
        if event.get("condition") == "weakening_breath_d6"
    ]
    assert "weakening_breath_d6" in _player_conditions(second, second_instance)
    _end_turn(second, second_instance, "enemy:wyrmling-1")
    # The repeat save is itself a Strength saving throw: while weakened it
    # rolls with Disadvantage, so a success needs both dice to clear the DC.
    ended = _end_turn(second, second_instance, "player:gm", rolls=[20, 20])
    resolution = next(
        event for event in ended
        if event.get("type") == "check.resolved" and event.get("kind") == "saving_throw"
    )
    assert resolution["rolls"] == [20, 20] and resolution["success"] is True
    assert any(
        event.get("type") == "condition.removed"
        and event.get("condition") == "weakening_breath_d6"
        and event.get("reason") == "save_repeat"
        for event in ended
    )
    assert "weakening_breath_d6" not in _player_conditions(second, second_instance)


def test_weakening_breath_refuses_a_target_already_affected_by_this_breath() -> None:
    engine, instance = _instance()
    _start(engine, instance, _breath("Weakening Breath", WEAKENING))
    _breathe(engine, instance, [1])
    _end_turn(engine, instance, "enemy:wyrmling-1")
    _end_turn(engine, instance, "player:gm", rolls=[1])

    rejected = engine.validate_intent(instance, {
        "intent_id": "breath-again", "type": "save_action",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:wyrmling-1",
        "action_id": "save-0", "target_ids": ["player:gm"],
    })
    assert rejected["ok"] is False
    assert "already affected" in str(rejected.get("error") or "")
    # 候选投影与校验读同一份有效条件：已被命中的目标不再出现在目标列表里，
    # 玩家不会点一个只能换来报错的选项。
    breath_rows = [
        row for row in engine.available_intents(instance, "gm")
        if row.get("type") == "save_action" and row.get("action_id") == "save-0"
    ]
    assert len(breath_rows) == 1
    assert breath_rows[0]["targets"] == []


def test_weakening_breath_penalises_strength_attacks_and_weapon_damage() -> None:
    engine, instance = _instance("woodland_guide")
    _start(engine, instance, _breath("Weakening Breath", WEAKENING), position=5)
    _breathe(engine, instance, [1])
    _end_turn(engine, instance, "enemy:wyrmling-1")

    intent = {
        "intent_id": "atk-staff", "type": "attack", "submitted_by": "gm",
        "actor_id": "player:gm", "target_id": "enemy:wyrmling-1",
        "weapon_ref": "item:quarterstaff",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([15, 15, 5, 5, 4]))
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    check = next(
        event for event in _of_type(events, "check.resolved")
        if event.get("kind") == "attack"
    )
    assert check["advantage_mode"] == "disadvantage"
    assert check["advantage_sources"] == [
        {"code": "weakening_breath_d6", "mode": "disadvantage"},
    ]
    assert check["rolls"] == [15, 15]
    damage = next(
        event for event in _of_type(events, "resource.changed")
        if event.get("resource") == "hp" and event.get("target_id") == "enemy:wyrmling-1"
    )
    assert damage["rolls"] == [5]
    assert damage["damage_roll_penalty"] == {
        "dice": "-1d6", "rolls": [5], "total": -5,
        "sources": [{
            "condition_id": "weakening_breath_d6",
            "dice": "-1d6", "rolls": [5], "total": -5,
        }],
    }
    # 1d6 (5) + Str 1 - 1d6 (5) = 1
    assert damage["amount"] == 1


def test_weakening_breath_leaves_dextrous_attacks_alone_but_still_penalises_damage() -> None:
    engine, instance = _instance("woodland_guide")
    _start(engine, instance, _breath("Weakening Breath", WEAKENING), position=5)
    _breathe(engine, instance, [1])
    _end_turn(engine, instance, "enemy:wyrmling-1")

    intent = {
        "intent_id": "atk-scimitar", "type": "attack", "submitted_by": "gm",
        "actor_id": "player:gm", "target_id": "enemy:wyrmling-1",
        "weapon_ref": "item:scimitar",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([15, 5, 4]))
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    check = next(
        event for event in _of_type(events, "check.resolved")
        if event.get("kind") == "attack"
    )
    assert check["advantage_mode"] == ""
    assert check["advantage_sources"] == []
    assert check["rolls"] == [15]
    damage = next(
        event for event in _of_type(events, "resource.changed")
        if event.get("resource") == "hp" and event.get("target_id") == "enemy:wyrmling-1"
    )
    assert damage["damage_roll_penalty"] == {
        "dice": "-1d6", "rolls": [4], "total": -4,
        "sources": [{
            "condition_id": "weakening_breath_d6",
            "dice": "-1d6", "rolls": [4], "total": -4,
        }],
    }
    # 1d6 (5) + Dex 2 - 1d6 (4) = 3
    assert damage["amount"] == 3


def test_weakening_breath_disadvantages_strength_ability_checks_only() -> None:
    engine, instance = _instance("woodland_guide")
    _start(engine, instance, _breath("Weakening Breath", WEAKENING))
    _breathe(engine, instance, [1])
    _end_turn(engine, instance, "enemy:wyrmling-1")

    def check(ability: str, rolls: list[int]) -> dict:
        resolved = engine.resolve_intent(instance, {
            "intent_id": f"check-{ability}", "type": "ability_check",
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
            "submitted_by": "gm", "actor_id": "player:gm",
            "ability": ability, "dc": 12, "check_cost": "none",
        }, SequenceRng(rolls))
        assert resolved["ok"] is True, resolved
        assert engine.apply_batch(instance, resolved["event_batch"])["applied"]
        return next(
            event for event in resolved["event_batch"]["events"]
            if event.get("type") == "check.resolved" and event.get("kind") == "ability_check"
        )

    strength = check("str", [10, 5])
    assert strength["advantage_mode"] == "disadvantage"
    assert [row["code"] for row in strength["advantage_sources"]] == ["weakening_breath_d6"]
    assert strength["rolls"] == [10, 5] and strength["natural"] == 5
    dexterity = check("dex", [12])
    assert dexterity.get("advantage_mode", "") == ""
    assert not dexterity.get("advantage_sources")
    assert dexterity["rolls"] == [12]


def test_weakening_breath_penalises_spell_damage_rolls_too() -> None:
    engine, instance = _instance("curious_arcanist")
    _start(engine, instance, _breath("Weakening Breath", WEAKENING))
    _breathe(engine, instance, [1])
    _end_turn(engine, instance, "enemy:wyrmling-1")

    resolved = engine.resolve_intent(instance, {
        "intent_id": "ray-1", "type": "cast_spell",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm", "target_id": "enemy:wyrmling-1",
        "spell_ref": "spell:ray_of_frost", "slot_level": 0,
    }, SequenceRng([15, 6, 4]))
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    check = next(
        event for event in _of_type(events, "check.resolved")
        if event.get("kind") == "spell_attack"
    )
    # A spell attack uses the caster's Intelligence, not Strength: no Disadvantage.
    assert check.get("advantage_mode", "") == ""
    assert check["rolls"] == [15]
    damage = next(
        event for event in _of_type(events, "resource.changed")
        if event.get("resource") == "hp" and event.get("target_id") == "enemy:wyrmling-1"
    )
    assert damage["rolls"] == [6]
    assert damage["damage_roll_penalty"] == {
        "dice": "-1d6", "rolls": [4], "total": -4,
        "sources": [{
            "condition_id": "weakening_breath_d6",
            "dice": "-1d6", "rolls": [4], "total": -4,
        }],
    }
    assert damage["amount"] == 2


def test_damage_roll_penalty_aggregates_every_active_condition() -> None:
    from src.rulesets.dnd2024.combat.check_modes import (
        apply_damage_roll_penalty,
        damage_penalty_amount,
        damage_penalty_terms,
        damage_roll_penalty,
        roll_damage_roll_penalty,
    )

    registry = {
        "zeta_weakening": {"damage_roll_modifier": {"dice": "-1d4"}},
        "alpha_enfeebled": {"damage_roll_modifier": {"dice": "-1d6"}},
        "plain": {},
    }
    active = {"zeta_weakening": {}, "alpha_enfeebled": {}, "plain": {}}
    # Deterministic order independent of catalog key order; both conditions
    # contribute instead of the first registry hit shadowing the rest.
    terms = damage_roll_penalty(registry, active)
    assert terms == [("alpha_enfeebled", "-1d6"), ("zeta_weakening", "-1d4")]

    signed, evidence = roll_damage_roll_penalty(terms, SequenceRng([5, 2]))
    assert signed == -7
    assert evidence == {
        "dice": "-1d6-1d4",
        "rolls": [5, 2],
        "total": -7,
        "sources": [
            {
                "condition_id": "alpha_enfeebled",
                "dice": "-1d6", "rolls": [5], "total": -5,
            },
            {
                "condition_id": "zeta_weakening",
                "dice": "-1d4", "rolls": [2], "total": -2,
            },
        ],
    }
    assert damage_penalty_terms(evidence) == terms
    assert damage_penalty_amount(evidence) == -7
    # Older events kept the magnitude in ``total`` and the sign in ``dice``.
    assert damage_penalty_amount({"dice": "-1d6", "total": 4}) == -4

    amount, applied = apply_damage_roll_penalty(registry, active, 10, SequenceRng([6, 3]))
    assert amount == 1
    assert applied is not None and applied["total"] == -9


def test_form_attack_ability_is_empty_for_preview_and_settlement() -> None:
    actor = {"abilities": {"str": 18, "dex": 12}}
    form_profile = {"source": "form", "ranged": False, "damage_modifier": 4, "attack_bonus": 6}
    assert Dnd2024CombatEngine.attack_ability(actor, form_profile) == ""
    assert Dnd2024CombatEngine.attack_ability(actor, {"ranged": False}) == "str"


def test_damage_roll_modifier_regex_requires_a_signed_pure_dice_term() -> None:
    from src.rulesets.dnd2024.combat.catalog import DAMAGE_ROLL_MODIFIER_RE

    for good in ("-1d6", "+1d4", "-2d8"):
        assert DAMAGE_ROLL_MODIFIER_RE.fullmatch(good), good
    for bad in ("1d6", "-1d6+2", "1d6-1d4", "-0d6", "-1d0", "-1d6 "):
        assert DAMAGE_ROLL_MODIFIER_RE.fullmatch(bad) is None, bad
