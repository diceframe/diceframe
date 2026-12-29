"""GAP-104 / GAP-105: recharge-limited attacks and untimed conditions.

GAP-104 puts ``usage_limits`` on attack profiles (Rock / Gore ...), spends it
through the same action ledger as save actions, hides exhausted attacks from
the availability list and rolls them back at the owner's turn start.
GAP-105 models "has the X condition." with no stated deadline as
``until_removed``: no turn counter, no ``combat`` fallback, only an explicit
removal ends it.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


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


def _instance() -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-attack-recharge", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime, "stalwart_guardian", "Arden")
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()), instance


def _attack_profile(
    attack_id: str, *, usage: dict | None = None, riders: list[dict] | None = None,
    range_ft: int = 5,
) -> dict:
    row: dict = {
        "id": attack_id, "name": attack_id.title(), "attack_bonus": 30,
        "damage": [{"dice": "1d6+2", "type": "slashing"}],
        "range": range_ft, "long_range": range_ft,
    }
    if usage is not None:
        row["usage_limits"] = usage
    if riders is not None:
        row["riders"] = riders
    return row


def _enemy(attacks: list[dict], actions: list[dict] | None = None) -> dict:
    row: dict = {
        "id": "fiend-1", "name": "Fiend", "hp": 40, "armor_class": 13,
        "speed": 30, "position": 5, "initiative_modifier": 30, "size": "medium",
        "creature_type": "fiend",
        "abilities": {"str": 14, "dex": 12, "con": 14, "int": 10, "wis": 12, "cha": 12},
        "saving_throws": {},
        "attacks": attacks,
    }
    if actions is not None:
        row["actions"] = actions
    return row


def _events(engine, instance, intent: dict, rng) -> list[dict]:
    if isinstance(rng, list):
        rng = SequenceRng(list(rng))
    resolved = engine.resolve_intent(instance, intent, rng)
    assert resolved.get("ok") is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied.get("applied") is True, applied
    return resolved["event_batch"]["events"]


def _start(engine, instance, enemy: dict) -> list[dict]:
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }
    return _events(engine, instance, intent, [1, 20])


def _version(instance: GameInstance) -> int:
    return int(ruleset_runtime.state(instance)["version"])


def _attack(
    engine, instance, attack_id: str, *, rolls: list[int] | None = None,
    expect_ok: bool = True,
):
    intent = {
        "intent_id": f"atk-{attack_id}-{_version(instance)}", "type": "attack",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "enemy:fiend-1", "target_id": "player:gm",
        "attack_id": attack_id,
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng(list(rolls or [15])))
    if not expect_ok:
        return resolved
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]["events"]


def _multiattack(engine, instance, *, rolls: list[int] | None = None):
    intent = {
        "intent_id": f"ma-{_version(instance)}", "type": "multiattack",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "enemy:fiend-1", "target_id": "player:gm",
        "action_id": "multiattack-0",
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng(list(rolls or [15])))
    if not resolved.get("ok"):
        return resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]["events"]


def _end_turn(engine, instance, actor_id: str, rolls: list[int] | None = None) -> list[dict]:
    intent = {
        "intent_id": f"end:{actor_id}:{_version(instance)}", "type": "end_turn",
        "submitted_by": "gm", "actor_id": actor_id,
        "expected_version": _version(instance),
    }
    return _events(engine, instance, intent, list(rolls or []))


def _give_action_back(instance) -> None:
    ruleset_runtime.state(instance)["combat"]["economy"]["action"] = 1


def _of(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event.get("type") == kind]


def _enemy_usage(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]["enemies"]["fiend-1"]["usage"]


def _player_conditions(engine, instance) -> dict:
    combat = ruleset_runtime.state(instance)["combat"]
    return engine._actor_view(instance, combat, "player:gm")["conditions"]


def _sheet_conditions(instance) -> dict:
    sheet = instance.players["gm"]["character_sheet"]["ruleset_character"]
    return sheet.get("conditions") or {}


def _apply_gm_condition(
    engine, instance, action: str, condition: str, *, duration: str | None = None,
) -> list[dict]:
    intent: dict = {
        "intent_id": f"gm-condition-{condition}-{action}-{_version(instance)}",
        "type": "gm_condition", "action": action, "condition": condition,
        "target_id": "player:gm", "expected_version": _version(instance),
        "submitted_by": "gm",
    }
    if duration is not None:
        intent["duration"] = duration
    return _events(engine, instance, intent, [])


ROCK = _attack_profile("rock-0", usage={"recharge": {"from": 6, "to": 6}}, range_ft=25)


# ---------------------------------------------------------------------------
# GAP-104: recharge-limited attacks
# ---------------------------------------------------------------------------


def test_a_recharge_attack_is_spent_then_refused_until_its_turn_start_roll() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy([_attack_profile("claw-0"), dict(ROCK)]))

    events = _attack(engine, instance, "rock-0")
    used = _of(events, "dnd2024.action.used")
    assert used == [{
        "type": "dnd2024.action.used", "actor_id": "enemy:fiend-1",
        "action_id": "rock-0", "usage_limits": {"recharge": {"from": 6, "to": 6}},
    }]
    assert _enemy_usage(instance)["rock-0"] == {"used": 1, "available": False}

    _give_action_back(instance)
    refused = _attack(engine, instance, "rock-0", expect_ok=False)
    assert refused["ok"] is False
    assert "not available" in refused["error"]
    assert _enemy_usage(instance)["rock-0"] == {"used": 1, "available": False}

    # An unrelated attack is still usable (the usage belongs to Rock alone).
    _give_action_back(instance)
    _attack(engine, instance, "claw-0")

    # Turn passes: the owner's turn start rolls for spent recharge attacks only.
    first_turn_end = _end_turn(engine, instance, "enemy:fiend-1")
    assert _of(first_turn_end, "dnd2024.action.recharge_rolled") == []
    low = _end_turn(engine, instance, "player:gm", [5])
    assert _of(low, "dnd2024.action.recharge_rolled") == [{
        "type": "dnd2024.action.recharge_rolled", "actor_id": "enemy:fiend-1",
        "action_id": "rock-0", "roll": 5, "from": 6, "to": 6,
    }]
    assert _enemy_usage(instance)["rock-0"]["available"] is False

    _end_turn(engine, instance, "enemy:fiend-1")
    high = _end_turn(engine, instance, "player:gm", [6])
    assert _of(high, "dnd2024.action.recharge_rolled")[0]["roll"] == 6
    assert _enemy_usage(instance)["rock-0"]["available"] is True
    _attack(engine, instance, "rock-0")


def test_an_exhausted_recharge_attack_disappears_from_the_attack_row() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy([_attack_profile("claw-0"), dict(ROCK)]))
    _attack(engine, instance, "rock-0")
    _give_action_back(instance)

    rows = engine.available_intents(instance, "gm")
    attack_row = next(row for row in rows if row.get("type") == "attack")
    assert [weapon["id"] for weapon in attack_row["weapons"]] == ["claw-0"]


def test_a_malformed_attack_usage_limit_is_refused() -> None:
    engine, instance = _instance()
    bad = _attack_profile("rock-0", usage={"recharge": {"from": 1, "to": 2}})
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [_enemy([bad])],
    }

    resolved = engine.resolve_intent(instance, intent, SequenceRng([1, 20]))

    assert resolved["ok"] is False


def test_a_recharge_attack_referenced_by_a_multiattack_still_spends_its_use() -> None:
    engine, instance = _instance()
    action = {
        "id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
        "repeat": {"attack_id": "rock-0", "count": 1},
    }
    _start(engine, instance, _enemy([dict(ROCK)], [action]))

    events = _multiattack(engine, instance, rolls=[15, 2, 3])

    assert _of(events, "dnd2024.action.used") == [{
        "type": "dnd2024.action.used", "actor_id": "enemy:fiend-1",
        "action_id": "rock-0", "usage_limits": {"recharge": {"from": 6, "to": 6}},
    }]
    assert _enemy_usage(instance)["rock-0"] == {"used": 1, "available": False}


def test_a_multiattack_cannot_repeat_a_recharge_limited_attack() -> None:
    engine, instance = _instance()
    action = {
        "id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
        "repeat": {"attack_id": "rock-0", "count": 2},
    }
    _start(engine, instance, _enemy([dict(ROCK)], [action]))

    resolved = _multiattack(engine, instance)

    assert resolved["ok"] is False
    assert "recharge-limited" in resolved["error"]


# ---------------------------------------------------------------------------
# GAP-105: conditions with no stated duration (until_removed)
# ---------------------------------------------------------------------------


def test_an_until_removed_condition_survives_turn_ends() -> None:
    engine, instance = _instance()
    poisoned = {"kind": "condition", "condition": "poisoned", "duration": "until_removed"}
    _start(engine, instance, _enemy([
        _attack_profile("claw-0", riders=[poisoned]),
    ]))

    events = _attack(engine, instance, "claw-0", rolls=[15, 2, 3])
    applied = [
        event for event in _of(events, "condition.applied")
        if event.get("condition") == "poisoned"
    ]
    assert applied and applied[0]["duration"] == "until_removed"
    assert applied[0]["target_id"] == "player:gm"
    assert "poisoned" in _player_conditions(engine, instance)

    # Both the source's and the target's turn ends pass: no counter, no expiry.
    _end_turn(engine, instance, "enemy:fiend-1")
    _end_turn(engine, instance, "player:gm")
    _end_turn(engine, instance, "enemy:fiend-1")
    _end_turn(engine, instance, "player:gm")

    assert "poisoned" in _player_conditions(engine, instance)


# ---------------------------------------------------------------------------
# Review fixes: sustain rank, movement goal, Multiattack projection, ledger
# ---------------------------------------------------------------------------


def test_until_removed_outranks_a_finite_source_of_the_same_condition() -> None:
    from src.rulesets.dnd2024.combat.primitives import prefer_condition_meta

    until_removed = {"duration": "until_removed"}
    one_turn = {"duration": "target_turn_end", "turns_remaining": 1}
    # 短时同名条件不能把 until_removed 换成会到期的那份，反之则可以。
    assert prefer_condition_meta(until_removed, one_turn) == until_removed
    assert prefer_condition_meta(one_turn, until_removed) == until_removed


def test_a_short_poison_cannot_cut_an_until_removed_poison_short() -> None:
    engine, instance = _instance()
    poisoned = {"kind": "condition", "condition": "poisoned", "duration": "until_removed"}
    _start(engine, instance, _enemy([_attack_profile("claw-0", riders=[poisoned])]))
    _attack(engine, instance, "claw-0", rolls=[15, 2, 3])
    assert _player_conditions(engine, instance)["poisoned"]["duration"] == "until_removed"

    _apply_gm_condition(engine, instance, "apply", "poisoned", duration="target_turn_end")
    assert _player_conditions(engine, instance)["poisoned"]["duration"] == "until_removed"

    _end_turn(engine, instance, "enemy:fiend-1")
    _end_turn(engine, instance, "player:gm")
    assert "poisoned" in _player_conditions(engine, instance)


def test_an_until_removed_condition_survives_combat_end_and_clears_when_removed() -> None:
    engine, instance = _instance()
    poisoned = {"kind": "condition", "condition": "poisoned", "duration": "until_removed"}
    _start(engine, instance, _enemy([_attack_profile("claw-0", riders=[poisoned])]))
    _attack(engine, instance, "claw-0", rolls=[15, 2, 3])

    _events(engine, instance, {
        "intent_id": "end-combat", "type": "combat.end",
        "expected_version": _version(instance), "submitted_by": "gm",
    }, [])
    assert ruleset_runtime.state(instance)["combat"]["status"] == "ended"
    assert "poisoned" in _sheet_conditions(instance)

    # It is not a combat-scoped marker: a next fight starts with it still on
    # the sheet, and only an explicit removal clears it.
    _events(engine, instance, {
        "intent_id": "start-2", "type": "combat.start",
        "expected_version": _version(instance), "submitted_by": "gm",
        "enemies": [_enemy([_attack_profile("claw-0")])],
    }, [1, 20])
    assert "poisoned" in _player_conditions(engine, instance)
    removed = _apply_gm_condition(engine, instance, "remove", "poisoned")
    assert any(
        event.get("type") == "condition.removed" and event.get("condition") == "poisoned"
        for event in removed
    )
    assert "poisoned" not in _sheet_conditions(instance)


def test_a_spent_recharge_attack_is_not_the_movement_goal() -> None:
    engine, instance = _instance()
    enemy = _enemy([
        _attack_profile("claw-0"),
        _attack_profile("rock-0", usage={"recharge": {"from": 6, "to": 6}}, range_ft=25),
    ])
    enemy["position"] = 30
    _start(engine, instance, enemy)

    # Rock is still available and out of range: walk to its 25 ft range, not melee.
    pending = engine.next_automatic_intent(instance)
    assert pending is not None and pending["type"] == "move"
    assert pending["distance"] == -5

    # Rock is spent: the only usable attack is the 5 ft claw, so approach to 5 ft.
    ruleset_runtime.state(instance)["combat"]["enemies"]["fiend-1"].setdefault(
        "usage", {},
    )["rock-0"] = {"used": 1, "available": False}
    pending = engine.next_automatic_intent(instance)
    assert pending is not None and pending["type"] == "move"
    assert pending["distance"] == -25


def test_exhausted_attacks_leave_repeat_pool_and_at_least_multiattacks_off_the_panel() -> None:
    engine, instance = _instance()
    actions = [
        {
            "id": "multiattack-0", "name": "Repeat Rock", "kind": "multiattack",
            "repeat": {"attack_id": "rock-0", "count": 1},
        },
        {
            "id": "multiattack-1", "name": "Pick", "kind": "multiattack",
            "pool": {"attacks": ["rock-0", "claw-0"], "count": 1},
        },
        {
            "id": "multiattack-2", "name": "Required Rock", "kind": "multiattack",
            "pool": {
                "attacks": ["rock-0", "claw-0"], "count": 1,
                "at_least": [{"attack_id": "rock-0", "count": 1}],
            },
        },
        {
            "id": "multiattack-3", "name": "Combo Rock", "kind": "multiattack",
            "combo": [
                {"attack_id": "rock-0", "count": 1},
                {"attack_id": "claw-0", "count": 1},
            ],
        },
    ]
    _start(engine, instance, _enemy([
        _attack_profile("claw-0"),
        _attack_profile("rock-0", usage={"recharge": {"from": 6, "to": 6}}, range_ft=25),
    ], actions))
    _attack(engine, instance, "rock-0")
    _give_action_back(instance)

    rows = engine.available_intents(instance, "gm")
    multiattacks = [
        row for row in rows
        if row.get("type") == "multiattack" and row.get("actor_id") == "enemy:fiend-1"
    ]
    assert [row["action_id"] for row in multiattacks] == ["multiattack-1"]
    assert [item["id"] for item in multiattacks[0]["pool"]["attacks"]] == ["claw-0"]

    refused = engine.resolve_intent(instance, {
        "intent_id": "ma-spent", "type": "multiattack",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "enemy:fiend-1", "target_id": "player:gm",
        "action_id": "multiattack-0",
    }, SequenceRng([15]))
    assert refused["ok"] is False
    assert "not available" in refused["error"]


def test_an_action_id_that_collides_with_an_attack_id_is_refused_at_load() -> None:
    engine, instance = _instance()
    action = {
        "id": "rock-0", "name": "Same Id", "kind": "multiattack",
        "repeat": {"attack_id": "rock-0", "count": 1},
    }
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [_enemy([dict(ROCK)], [action])],
    }, SequenceRng([1, 20]))

    assert resolved["ok"] is False
    assert "action id" in resolved["error"]


def test_turn_start_rolls_a_shared_recharge_id_once() -> None:
    from src.rulesets.dnd2024.combat.turn_start import turn_start_recharge_events

    limits = {"recharge": {"from": 6, "to": 6}}
    actor = {
        "actor_id": "enemy:fiend-1",
        "usage": {"spark-0": {"used": 1, "available": False}},
        "actions": [{"id": "spark-0", "usage_limits": limits}],
        "attacks": [{"id": "spark-0", "usage_limits": limits}],
    }
    events = turn_start_recharge_events(actor, SequenceRng([4, 5]))
    assert events == [{
        "type": "dnd2024.action.recharge_rolled",
        "actor_id": "enemy:fiend-1", "action_id": "spark-0",
        "roll": 4, "from": 6, "to": 6,
    }]


def test_a_per_day_attack_spends_its_budget_and_multiattack_refuses_overspend() -> None:
    engine, instance = _instance()
    limited = _attack_profile("rock-0", usage={"per_day": 1}, range_ft=25)
    _start(engine, instance, _enemy([limited]))
    _attack(engine, instance, "rock-0")
    assert _enemy_usage(instance)["rock-0"] == {"used": 1, "available": False}
    _give_action_back(instance)
    refused = _attack(engine, instance, "rock-0", expect_ok=False)
    assert refused["ok"] is False and "not available" in refused["error"]

    engine, instance = _instance()
    action = {
        "id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
        "combo": [{"attack_id": "rock-0", "count": 2}],
    }
    _start(engine, instance, _enemy([limited], [action]))
    resolved = _multiattack(engine, instance)
    assert resolved["ok"] is False
    assert "per-day" in resolved["error"]
