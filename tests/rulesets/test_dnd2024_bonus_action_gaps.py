"""S0-MM21: bonus-action gaps (target prerequisites, condition-only saves, Hasten).

Covers the importer shapes and the engine paths they rely on: save actions
gated by a target condition (Trample), damage-less condition-only save actions
(Captain's Charm / Quick Grapple), and a recharge-limited convert_action
(Hasten).
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.combat.validation_multiattack import validate_save_action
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


TRAMPLE = (
    "Dexterity Saving Throw: DC 16, one creature within 5 feet that has the "
    "Prone condition. Failure: 17 (2d10 + 6) Bludgeoning damage. Success: Half damage."
)
CAPTAINS_CHARM = (
    "Wisdom Saving Throw: DC 14, one creature the pirate can see within 30 feet. "
    "Failure: The target has the Charmed condition until the start of the "
    "pirate's next turn."
)
QUICK_GRAPPLE = (
    "Dexterity Saving Throw: DC 13, one Medium or smaller creature the bugbear "
    "can see within 10 feet. Failure: The target has the Grappled condition "
    "(escape DC 13)."
)
HASTEN = "The golem takes the Dash and Disengage actions."
AQUATIC_CHARGE = (
    "The sahuagin swims up to its Swim Speed straight toward an enemy it can see."
)


def _bonus_action(name: str, desc: str, **extra) -> dict:
    rows = IMP.map_actions(
        [{"name": name, "action_type": "BONUS_ACTION", "desc": desc, **extra}], [],
    )
    assert len(rows) == 1, rows
    return rows[0]


def _character(runtime: Dnd2024Runtime, preset_id: str = "stalwart_guardian") -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    return runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Arden"},
    )


def _instance() -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-bonus-action-gaps", "bot"),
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


def _resolve(engine, instance, intent: dict, rolls: list[int]) -> dict:
    resolved = engine.resolve_intent(instance, intent, SequenceRng(list(rolls)))
    if resolved.get("ok"):
        applied = engine.apply_batch(instance, resolved["event_batch"])
        assert applied["applied"] is True, applied
    return resolved


def _save_action(engine, instance, target: str = "player:gm", rolls=None) -> dict:
    intent = {
        "intent_id": f"save-{ruleset_runtime.state(instance)['version']}",
        "type": "save_action",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:monster-1",
        "action_id": "save-0", "target_ids": [target],
    }
    return _resolve(engine, instance, intent, list(rolls or [1, 1, 1]))


def _of_type(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event.get("type") == kind]


def _player_conditions(engine, instance) -> dict:
    combat = ruleset_runtime.state(instance)["combat"]
    return engine._actor_view(instance, combat, "player:gm")["conditions"]


def _save_action_targets(engine, instance) -> list[dict]:
    # 当前行动者是敌人，GM 视角的可用意图投影的就是它的动作。
    for entry in engine.available_intents(instance, "gm"):
        if entry.get("action_id") == "save-0":
            return list(entry.get("targets") or [])
    return []


# ---------------------------------------------------------------------------
# Importer shapes
# ---------------------------------------------------------------------------


def test_trample_requires_a_prone_target_and_costs_a_bonus_action() -> None:
    row = _bonus_action("Trample", TRAMPLE)

    assert row["kind"] == "save_action"
    assert row["cost"] == "bonus_action"
    assert row["range_ft"] == 5
    assert row["requires_target_conditions"] == ["prone"]
    assert row["on_fail"][0]["damage"][0] == {"dice": "2d10+6", "type": "bludgeoning"}


def test_captains_charm_is_a_condition_only_bonus_save_action() -> None:
    row = _bonus_action("Captain's Charm", CAPTAINS_CHARM)

    assert row["kind"] == "save_action"
    assert row["cost"] == "bonus_action"
    assert row["ability"] == "wis" and row["dc"] == 14
    assert row["range_ft"] == 30 and row["requires_sight"] is True
    assert row["on_fail"] == [{"condition": "charmed", "duration": "attacker_next_turn_start"}]
    assert "requires_target_conditions" not in row


def test_quick_grapple_keeps_escape_dc_in_its_condition_row() -> None:
    row = _bonus_action("Quick Grapple", QUICK_GRAPPLE)

    assert row["cost"] == "bonus_action"
    assert row["max_target_size"] == "medium"
    assert row["range_ft"] == 10 and row["requires_sight"] is True
    assert row["on_fail"] == [{"condition": "grappled", "escape_dc": 13}]


def test_hasten_grants_two_actions_with_a_recharge_limit() -> None:
    row = _bonus_action("Hasten", HASTEN, usage_limits={"type": "RECHARGE", "param": 5})

    assert row == {
        "id": "convert-0", "name": "Hasten", "kind": "convert_action",
        "cost": "bonus_action",
        "grants": ["dash", "disengage"],
        "usage_limits": {"recharge": {"from": 5, "to": 6}},
        "description": HASTEN,
    }


def test_aquatic_charge_is_a_bonus_action_swim_toward_a_target() -> None:
    row = _bonus_action("Aquatic Charge", AQUATIC_CHARGE)

    assert row["kind"] == "grant_move"
    assert row["cost"] == "bonus_action"
    assert row["distance"] == {"kind": "speed", "multiplier": 1}
    assert row["provokes"] is True
    assert row["toward"] == "target"


def test_target_condition_codes_are_checked_against_the_closed_set() -> None:
    action = {
        "id": "save-0", "name": "Trample", "kind": "save_action",
        "ability": "dex", "dc": 16,
        "on_fail": [{"damage": [{"dice": "2d10+6", "type": "bludgeoning"}]}],
        "requires_target_conditions": ["lying-down"],
    }
    with pytest.raises(CombatIntentError):
        validate_save_action(action, "Trample")


# ---------------------------------------------------------------------------
# Engine: target prerequisite
# ---------------------------------------------------------------------------


WOLF_BITE = {
    "id": "bite-0", "name": "Bite", "attack_bonus": 30,
    "damage": [{"dice": "1", "type": "piercing"}], "range": 5, "long_range": 5,
    "riders": [{"kind": "prone", "max_target_size": "medium"}],
}


def test_trample_rejects_a_target_that_is_not_prone_then_accepts_one() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        _bonus_action("Trample", TRAMPLE), attack=WOLF_BITE, position=5,
    ))

    rejected = _save_action(engine, instance)
    assert rejected["ok"] is False
    assert "required condition" in str(rejected.get("error") or "")
    assert _save_action_targets(engine, instance) == []

    # Bite knocks the target Prone; the prerequisite is now met.
    attack = _resolve(engine, instance, {
        "intent_id": "bite-1", "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:monster-1",
        "target_id": "player:gm", "attack_id": "bite-0",
    }, [20, 1])
    assert attack["ok"] is True, attack
    assert "prone" in _player_conditions(engine, instance)
    assert [row["actor_id"] for row in _save_action_targets(engine, instance)] == ["player:gm"]

    resolved = _save_action(engine, instance, rolls=[1, 4, 5])
    assert resolved["ok"] is True, resolved
    spent = _of_type(resolved["event_batch"]["events"], "dnd2024.action.spent")
    assert [event["resource"] for event in spent] == ["bonus_action"]


# ---------------------------------------------------------------------------
# Engine: condition-only save actions
# ---------------------------------------------------------------------------


def test_captains_charm_applies_charmed_until_the_actors_next_turn() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        _bonus_action("Captain's Charm", CAPTAINS_CHARM), position=30,
    ))

    resolved = _save_action(engine, instance, rolls=[1])
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    applied = _of_type(events, "condition.applied")
    assert [event["condition"] for event in applied] == ["charmed"]
    assert applied[0]["duration"] == "attacker_next_turn_start"
    assert "charmed" in _player_conditions(engine, instance)


def test_quick_grapple_writes_escape_dc_onto_the_grappled_condition() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        _bonus_action("Quick Grapple", QUICK_GRAPPLE), position=10,
    ))

    resolved = _save_action(engine, instance, rolls=[1])
    assert resolved["ok"] is True, resolved
    applied = _of_type(resolved["event_batch"]["events"], "condition.applied")
    assert [event["condition"] for event in applied] == ["grappled"]
    assert applied[0]["escape_dc"] == 13
    assert _player_conditions(engine, instance)["grappled"]["escape_dc"] == 13


# ---------------------------------------------------------------------------
# Engine: convert_action usage limits
# ---------------------------------------------------------------------------


def test_hasten_spends_usage_and_hides_the_conversion_until_recharged() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        _bonus_action("Hasten", HASTEN, usage_limits={"type": "RECHARGE", "param": 5}),
    ))

    visible = [
        entry for entry in engine.available_intents(instance, "gm")
        if entry.get("action_id") == "convert-0"
    ]
    assert {entry["type"] for entry in visible} == {"dash", "disengage"}

    resolved = _resolve(engine, instance, {
        "intent_id": "dash-1", "type": "dash",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:monster-1",
        "action_id": "convert-0",
    }, [15, 3])
    assert resolved["ok"] is True, resolved
    used = _of_type(resolved["event_batch"]["events"], "dnd2024.action.used")
    assert used and used[0]["action_id"] == "convert-0"
    assert used[0]["usage_limits"] == {"recharge": {"from": 5, "to": 6}}
    enemy = ruleset_runtime.state(instance)["combat"]["enemies"]["monster-1"]
    assert enemy["usage"]["convert-0"]["available"] is False
    entries = [
        entry for entry in engine.available_intents(instance, "gm")
        if entry.get("action_id") == "convert-0"
    ]
    assert entries == []


def test_a_spent_convert_action_is_refused_after_the_turn_refreshes() -> None:
    engine, instance = _instance()
    action = {
        "id": "convert-0", "name": "Nimble Escape", "kind": "convert_action",
        "cost": "action", "grants": ["dash"], "usage_limits": {"per_day": 1},
    }
    _start(engine, instance, _enemy(action))

    first = _resolve(engine, instance, {
        "intent_id": "dash-1", "type": "dash",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:monster-1",
        "action_id": "convert-0",
    }, [15, 3])
    assert first["ok"] is True, first

    for actor_id in ("enemy:monster-1", "player:gm"):
        end = _resolve(engine, instance, {
            "intent_id": f"end-{actor_id}",
            "type": "end_turn",
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
            "submitted_by": "gm", "actor_id": actor_id,
        }, [1, 15])
        assert end["ok"] is True, end

    second = _resolve(engine, instance, {
        "intent_id": "dash-2", "type": "dash",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:monster-1",
        "action_id": "convert-0",
    }, [15, 3])
    assert second["ok"] is False
    assert "not available yet" in str(second.get("error") or "")
