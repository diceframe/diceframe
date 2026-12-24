"""MONSTER-ABILITIES S2: on_reduced_to_0, on_death, on_turn_start.

Drives the real engine per intent and checks the event ledger: the rules chain
damage writeback (pre-writeback interception via ``hp_floor`` + the standard
``dnd2024.character.revived`` event), death bursts with ``within_ft`` targets,
and per-turn regeneration / condition upkeep at turn start.
"""

from __future__ import annotations

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.reducer_health import (
    _reduce_character_revived,
    apply_hp_change,
)
from src.rulesets.events import EventBatchError

from test_dnd2024_monster_ability_triggers import (
    SequenceRng,
    _combat,
    _enemy,
    _enemy_attack,
    _enemy_state,
    _end_turn,
    _events,
    _featured,
    _hp,
    _instance,
    _of,
    _player_attack,
    _player_resources,
    _rule_hp,
    _start,
    _version,
)

ENEMY = "enemy:fiend-1"


def _revive_rule(rule_id: str = "undying", **extra) -> dict:
    rule: dict = {
        "id": rule_id, "name": "Undying", "text": "Clings to life.",
        "trigger": "on_reduced_to_0",
        "effects": [{"revive": {}}],
    }
    rule.update(extra)
    return rule


def _save_revive_rule(
    dc, rule_id: str = "undying", *, ability: str = "con", **extra,
) -> dict:
    rule: dict = {
        "id": rule_id, "name": "Undying", "text": "Clings to life.",
        "trigger": "on_reduced_to_0",
        "effects": [{"gate": {"save": {"ability": ability, "dc": dc}}, "revive": {}}],
    }
    rule.update(extra)
    return rule


def _death_burst(
    rule_id: str = "death_burst", *, feet: int = 5, dice: str = "1d4",
    damage_type: str = "fire", dc: int | None = None, **extra,
) -> dict:
    item: dict = {"damage": {"dice": dice, "type": damage_type}}
    if dc is not None:
        item["gate"] = {"save": {"ability": "dex", "dc": dc}}
        item["damage"]["half_on_success"] = True
    rule: dict = {
        "id": rule_id, "name": "Death Burst", "text": "Explodes on death.",
        "trigger": "on_death", "targets": {"within_ft": feet},
        "effects": [item],
    }
    rule.update(extra)
    return rule


def _regen_rule(dice: str = "1d6", rule_id: str = "regen") -> dict:
    return {
        "id": rule_id, "name": "Regeneration", "text": "Heals at turn start.",
        "trigger": "on_turn_start", "effects": [{"heal": {"dice": dice}}],
    }


def _check_of(events: list[dict], kind: str | None = None) -> list[dict]:
    return [
        event for event in _of(events, "check.resolved")
        if kind is None or event.get("kind") == kind
    ]


def _revived(events: list[dict]) -> list[dict]:
    return _of(events, "dnd2024.character.revived")


# ---------------------------------------------------------------------------
# 1. on_reduced_to_0: static / dynamic saves, unconditional revive, ordering
# ---------------------------------------------------------------------------


def test_static_save_success_revives_to_one_and_blocks_victory() -> None:
    engine, instance = _instance()
    _start(engine, instance, [
        _enemy([_save_revive_rule(13)], hp=3),
    ], [20, 1])

    events = _player_attack(engine, instance, [15, 15])

    damage = _hp(events, ENEMY)[0]
    assert damage["amount"] == 4 and damage["delta"] == -4
    assert damage["hp_floor"] == 1
    check = _check_of(events, "saving_throw")[0]
    assert check["actor_id"] == ENEMY
    assert check["ability"] == "con" and check["target"] == 13
    assert check["success"] is True
    assert check["source_feature"] == "trait:undying"
    revived = _revived(events)[0]
    assert list(revived) == [
        "type", "actor_id", "hp", "source_feature",
    ]
    assert revived == {
        "type": "dnd2024.character.revived", "actor_id": ENEMY,
        "hp": 1, "source_feature": "trait:undying",
    }
    assert events.index(damage) < events.index(check) < events.index(revived)
    assert _enemy_state(instance)["hp"] == 1
    assert "defeated" not in (_enemy_state(instance).get("conditions") or {})
    assert not _of(events, "dnd2024.combat.ended")
    assert _combat(instance)["status"] == "active"


def test_static_save_failure_dies_runs_on_death_and_skips_on_damaged() -> None:
    engine, instance = _instance()
    rules = [
        _save_revive_rule(25),
        _death_burst(dice="1d4"),
        {
            "id": "retort", "name": "Retort", "text": "Strikes back.",
            "trigger": "on_damaged",
            "effects": [{"damage": {"dice": "1d4", "type": "piercing"}}],
        },
    ]
    _start(engine, instance, [_enemy(rules, hp=3)], [20, 1])

    events = _player_attack(engine, instance, [15, 1, 3])

    damage = _hp(events, ENEMY)[0]
    assert "hp_floor" not in damage
    check = _check_of(events, "saving_throw")[0]
    assert check["success"] is False
    assert _enemy_state(instance)["hp"] == 0
    assert _enemy_state(instance)["conditions"]["defeated"] == {
        "source": "zero_hp",
    }
    burst = _rule_hp(events, "trait:death_burst")
    assert [(e["target_id"], e["amount"], e["damage_type"]) for e in burst] == [
        ("player:gm", 3, "fire"),
    ]
    assert events.index(damage) < events.index(check) < events.index(burst[0])
    assert _rule_hp(events, "trait:retort") == []
    assert _revived(events) == []
    ended = _of(events, "dnd2024.combat.ended")
    assert ended == [{"type": "dnd2024.combat.ended", "reason": "victory"}]
    assert events.index(burst[0]) < events.index(ended[0])
    assert _combat(instance)["status"] == "ended"
    assert _combat(instance)["outcome"] == "victory"


def test_dynamic_dc_uses_post_resistance_damage_and_full_amount() -> None:
    # 4 bludgeoning halved to 2 by resistance: DC = base 5 + 2 = 7.
    rules = [
        {
            "id": "hardy", "name": "Hardy", "text": "Shrugs off blows.",
            "trigger": "passive",
            "effects": [{"modifier": {"resistance": ["bludgeoning"]}}],
        },
        _save_revive_rule({"base": 5, "plus_damage_taken": True}),
    ]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, hp=2)], [20, 1])

    events = _player_attack(engine, instance, [15, 5])

    damage = _hp(events, ENEMY)[0]
    assert damage["amount"] == 2 and damage.get("resisted") is True
    check = _check_of(events, "saving_throw")[0]
    assert check["target"] == 7
    assert check["success"] is True
    assert _revived(events) and _enemy_state(instance)["hp"] == 1

    # Not truncated by remaining HP: 4 damage at 1 HP -> DC = 5 + 4 = 9.
    # CON +2 with roll 5 = 7 fails; truncating to 1 HP would make DC 6 pass.
    engine, instance = _instance()
    _start(engine, instance, [
        _enemy([_save_revive_rule({"base": 5, "plus_damage_taken": True})], hp=1),
    ], [20, 1])
    events = _player_attack(engine, instance, [15, 5])

    check = _check_of(events, "saving_throw")[0]
    assert check["target"] == 9 and check["success"] is False
    assert _revived(events) == []
    assert _enemy_state(instance)["hp"] == 0


def test_unconditional_revive_rolls_no_save() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_enemy([_revive_rule()], hp=1)], [20, 1])

    events = _player_attack(engine, instance, [15])

    assert _check_of(events, "saving_throw") == []
    assert _revived(events) == [{
        "type": "dnd2024.character.revived", "actor_id": ENEMY,
        "hp": 1, "source_feature": "trait:undying",
    }]
    assert _enemy_state(instance)["hp"] == 1
    assert _hp(events, ENEMY)[0]["hp_floor"] == 1


def test_first_successful_revive_stops_later_rules() -> None:
    # First rule's save fails; the second (unconditional) revives.
    rules = [
        _save_revive_rule(25, rule_id="first"),
        _revive_rule("second"),
    ]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, hp=3)], [20, 1])

    events = _player_attack(engine, instance, [15, 1])

    checks = _check_of(events, "saving_throw")
    assert [(c["source_feature"], c["success"]) for c in checks] == [
        ("trait:first", False),
    ]
    assert [e["source_feature"] for e in _revived(events)] == ["trait:second"]
    assert _enemy_state(instance)["hp"] == 1

    # First rule succeeds: the second is never evaluated (no dice, no events).
    rules = [
        _save_revive_rule(1, rule_id="first"),
        _revive_rule("second"),
    ]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, hp=3)], [20, 1])
    rng = SequenceRng([15, 2])

    resolved = engine.resolve_intent(instance, {
        "intent_id": "patk-first", "type": "attack",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "target_id": ENEMY,
        "weapon_ref": "unarmed_strike",
    }, rng)
    assert resolved["ok"] is True, resolved
    engine.apply_batch(instance, resolved["event_batch"])
    events = resolved["event_batch"]["events"]

    assert [e["source_feature"] for e in _revived(events)] == ["trait:first"]
    assert rng.values == []
    assert [e["source_feature"] for e in _check_of(events, "saving_throw")] == [
        "trait:first",
    ]


def test_on_reduced_to_0_when_damage_type_not_and_not_from_critical() -> None:
    # damage_type_not bludgeoning: unarmed bludgeoning is excluded -> dies.
    engine, instance = _instance()
    _start(engine, instance, [
        _enemy([_revive_rule(when={"damage_type_not": ["bludgeoning"]})], hp=1),
    ], [20, 1])
    events = _player_attack(engine, instance, [15])
    assert _revived(events) == []
    assert _enemy_state(instance)["hp"] == 0

    # damage_type_not fire: bludgeoning still revives.
    engine, instance = _instance()
    _start(engine, instance, [
        _enemy([_revive_rule(when={"damage_type_not": ["fire"]})], hp=1),
    ], [20, 1])
    assert _revived(_player_attack(engine, instance, [15]))

    # not_from_critical: a critical hit is excluded.
    engine, instance = _instance()
    _start(engine, instance, [
        _enemy([_revive_rule(when={"not_from_critical": True})], hp=1),
    ], [20, 1])
    crit = _player_attack(engine, instance, [20, 1])
    assert _check_of(crit, "saving_throw") == []
    assert _revived(crit) == []
    assert _enemy_state(instance)["hp"] == 0

    engine, instance = _instance()
    _start(engine, instance, [
        _enemy([_revive_rule(when={"not_from_critical": True})], hp=1),
    ], [20, 1])
    normal = _player_attack(engine, instance, [15])
    assert _revived(normal)


def test_on_reduced_to_0_uses_ledger_and_recharge_blocks_second_trigger() -> None:
    rules = [_revive_rule(uses={"recharge": {"from": 5, "to": 6}})]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, hp=3)], [20, 1])

    events = _player_attack(engine, instance, [15])
    used = _of(events, "dnd2024.ability_rule.used")
    assert used == [{
        "type": "dnd2024.ability_rule.used", "actor_id": ENEMY,
        "rule_id": "undying", "source_feature": "trait:undying",
        "scope": "recharge", "round": 1, "turn_index": 0,
    }]
    assert _revived(events)
    assert _enemy_state(instance)["usage"]["ability_rules"]["undying"] == {
        "ready": False, "used_turn": None,
    }

    _combat(instance)["economy"]["attacks_remaining"] = 1
    second = _player_attack(engine, instance, [15])
    assert _revived(second) == []
    assert _enemy_state(instance)["hp"] == 0
    assert _combat(instance)["status"] == "ended"


def test_revive_keeps_on_damaged_after_real_hp_loss_only() -> None:
    rules = [
        _revive_rule(),
        {
            "id": "retort", "name": "Retort", "text": "Strikes back.",
            "trigger": "on_damaged",
            "effects": [{"damage": {"dice": "1d4", "type": "piercing"}}],
        },
    ]
    # 4 HP - 4 = 0, revived at 1: lost 3 HP > 0 -> on_damaged fires.
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, hp=4)], [20, 1])
    before_hp = _player_resources(instance)["hp"]
    events = _player_attack(engine, instance, [15, 3])

    revived = _revived(events)[0]
    retort = _rule_hp(events, "trait:retort")[0]
    assert retort["target_id"] == "player:gm" and retort["amount"] == 3
    assert events.index(revived) < events.index(retort)
    assert _player_resources(instance)["hp"] == before_hp - 3

    # 1 HP - 4 = 0, revived at 1: lost 0 HP -> on_damaged does not fire.
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, hp=1)], [20, 1])
    before_hp = _player_resources(instance)["hp"]
    events = _player_attack(engine, instance, [15, 3])

    assert _revived(events)
    assert _rule_hp(events, "trait:retort") == []
    assert _player_resources(instance)["hp"] == before_hp


# ---------------------------------------------------------------------------
# 2. on_reduced_to_0 across damage paths: save_action and persistent tick
# ---------------------------------------------------------------------------


def test_on_reduced_to_0_fires_on_save_action_damage() -> None:
    from test_dnd2024_monster_ability_triggers import (
        _inject,
        _settle_save_on_enemy,
        _fire_action as _action,
    )
    engine, instance = _instance()
    _start(engine, instance, [
        _enemy(position=20),
        _enemy([_revive_rule()], idx=2, hp=1, position=5),
    ], [1, 20])

    events = _settle_save_on_enemy(
        engine, instance, action=_action("2d6"), rolls=(1, 2, 2),
    )
    assert _check_of(events, "saving_throw")[0]["success"] is False
    damage = _hp(events, "enemy:fiend-2")[0]
    assert damage["amount"] == 4 and damage["hp_floor"] == 1
    revived = _revived(events)[0]
    assert revived["actor_id"] == "enemy:fiend-2"
    assert events.index(damage) < events.index(revived)
    _inject(engine, instance, events)
    assert _enemy_state(instance, 2)["hp"] == 1
    assert "defeated" not in (_enemy_state(instance, 2).get("conditions") or {})


def test_on_reduced_to_0_fires_on_persistent_tick_damage() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_enemy([_revive_rule()], hp=1)], [20, 1])
    from test_dnd2024_monster_ability_triggers import _inject

    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": ENEMY,
        "condition": "acid_arrow_acid", "source_actor_id": "player:gm",
        "source_spell_ref": "spell:acid_arrow", "duration": "target_turn_end",
        "ticks": [{
            "at": "holder_turn_end", "damage": "1d4", "damage_type": "acid",
            "upcast_damage": "1d4", "slot_level": 2, "spell_level": 2,
            "source_actor_id": "player:gm",
        }],
    }])
    _end_turn(engine, instance, "player:gm")
    events = _end_turn(engine, instance, ENEMY, [2])

    damage = _hp(events, ENEMY)[0]
    assert damage["amount"] == 2 and damage["hp_floor"] == 1
    revived = _revived(events)[0]
    assert events.index(damage) < events.index(revived)
    assert _enemy_state(instance)["hp"] == 1
    assert "defeated" not in (_enemy_state(instance).get("conditions") or {})


# ---------------------------------------------------------------------------
# 3. on_death: within_ft, half_on_success, order, zero targets, chains
# ---------------------------------------------------------------------------


def test_on_death_within_ft_multi_target_order_and_half_on_success() -> None:
    engine, instance = _instance()
    _start(engine, instance, [
        _enemy([
            _death_burst(dice="2d6", dc=11),
        ], hp=1, position=5),
        _enemy(idx=2, hp=40, position=5),
        _enemy(idx=3, hp=40, position=10),
        _enemy(idx=4, hp=40, position=20),
    ], [20, 1])
    before_hp = _player_resources(instance)["hp"]
    # Targets sorted by actor_id: fiend-2, fiend-3, player:gm.
    # Saves: fiend-2 rolls 1 (fail, full 6); fiend-3 rolls 12 (+1=13, success,
    # half 4); player rolls 10 (+2=12, success, half 5).
    events = _player_attack(engine, instance, [15, 1, 3, 3, 12, 4, 4, 10, 5, 5])

    assert _enemy_state(instance)["hp"] == 0
    burst = _rule_hp(events, "trait:death_burst")
    assert [(e["target_id"], e["amount"]) for e in burst] == [
        ("enemy:fiend-2", 6),
        ("enemy:fiend-3", 4),
        ("player:gm", 5),
    ]
    assert [e["damage_type"] for e in burst] == ["fire", "fire", "fire"]
    checks = _check_of(events, "saving_throw")
    assert [(c["actor_id"], c["success"]) for c in checks] == [
        ("enemy:fiend-2", False),
        ("enemy:fiend-3", True),
        ("player:gm", True),
    ]
    assert all(c["target"] == 11 for c in checks)
    assert _enemy_state(instance, 2)["hp"] == 34
    assert _enemy_state(instance, 3)["hp"] == 36
    assert _player_resources(instance)["hp"] == before_hp - 5
    # 敌人未全灭，没有胜利事件。
    assert not _of(events, "dnd2024.combat.ended")


def _deadly_event(events_engine, instance, *, victim: str, rng_values: list[int]):
    event = {
        "type": "resource.changed", "resource": "hp", "target_id": victim,
        "delta": -4, "amount": 4, "damage_type": "bludgeoning",
        "critical": False, "rolls": [], "source_actor_id": "player:gm",
    }
    rule_events = events_engine._ability_rule_damage_events(
        instance, _combat(instance), [event], SequenceRng(rng_values),
        melee=False,
    )
    return event, rule_events


def test_on_death_within_ft_zero_targets_emits_no_rule_events() -> None:
    engine, instance = _instance()
    _start(engine, instance, [
        _enemy([_death_burst(feet=5)], hp=1, position=20),
    ], [20, 1], positions={"gm": 0})

    damage, rule_events = _deadly_event(engine, instance, victim=ENEMY, rng_values=[])
    assert damage["amount"] == 4
    assert _rule_hp(rule_events, "trait:death_burst") == []
    assert _featured(rule_events) == []


def test_on_death_within_ft_distance_boundary() -> None:
    def kill(feet: int):
        engine, instance = _instance()
        _start(engine, instance, [
            _enemy([_death_burst(feet=feet, dice="1d4")], hp=1, position=15),
        ], [20, 1], positions={"gm": 0})
        return _deadly_event(engine, instance, victim=ENEMY, rng_values=[2])

    # Victim at 15, player at 0: distance 15.
    _damage, near = kill(15)
    assert [e["target_id"] for e in _rule_hp(near, "trait:death_burst")] == [
        "player:gm",
    ]
    _damage, far = kill(10)
    assert _rule_hp(far, "trait:death_burst") == []


def test_on_death_chain_triggers_second_burst_and_terminates() -> None:
    engine, instance = _instance()
    _start(engine, instance, [
        _enemy([_death_burst("burst_one", dice="1d4", damage_type="fire")],
               hp=1, position=15),
        _enemy([_death_burst("burst_two", dice="1d4", damage_type="cold")],
               idx=2, hp=1, position=15),
    ], [20, 1], positions={"gm": 10})
    # Player at 10, both enemies at 15 (distance 5). Enemy 1 dies from a
    # save_action from enemy? Use direct player? Player can't hit at 15? Move
    # player 10 and enemy 15 => distance 5, unarmed reach 5 works.
    events = _player_attack(engine, instance, [15, 1, 2, 3])

    # Unarmed deals 4 to fiend-1 (hp 1 -> 0): burst_one hits fiend-2 (2 dmg)
    # and player (1 dmg); fiend-2 dies and burst_two hits only player (1 dmg),
    # excluding already-dead fiend-1 (it was 15 ft? predicted dead anyway).
    first = _rule_hp(events, "trait:burst_one")
    second = _rule_hp(events, "trait:burst_two")
    assert [(e["target_id"], e["damage_type"]) for e in first] == [
        ("enemy:fiend-2", "fire"),
        ("player:gm", "fire"),
    ]
    assert [(e["target_id"], e["damage_type"]) for e in second] == [
        ("player:gm", "cold"),
    ]
    assert _enemy_state(instance)["hp"] == 0
    assert _enemy_state(instance, 2)["hp"] == 0
    assert _combat(instance)["status"] == "ended"
    ended = _of(events, "dnd2024.combat.ended")
    assert ended == [{"type": "dnd2024.combat.ended", "reason": "victory"}]


def test_on_death_payload_subset_temp_hp_condition_and_push() -> None:
    rules = [{
        "id": "dying_curse", "name": "Dying Curse", "text": "Curses nearby foes.",
        "trigger": "on_death", "targets": {"within_ft": 5},
        "effects": [
            {"temp_hp": {"flat": 3}},
            {"condition": {"code": "frightened"}},
            {"push": {"feet": 10, "size_at_most": "large"}},
        ],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, hp=1, position=5)], [20, 1])
    events = _player_attack(engine, instance, [15])

    temp = [
        e for e in _of(events, "resource.changed")
        if e.get("resource") == "temp_hp"
    ]
    assert temp and temp[0]["target_id"] == "player:gm"
    assert temp[0]["amount"] == 3 and temp[0]["source_feature"] == "trait:dying_curse"
    applied = _of(events, "condition.applied")
    assert applied and applied[0]["condition"] == "frightened"
    assert applied[0]["source_feature"] == "trait:dying_curse"
    pushed = _of(events, "dnd2024.position.changed")
    assert pushed and pushed[0]["actor_id"] == "player:gm"
    assert pushed[0]["feet"] == 10 and pushed[0]["source_feature"] == "trait:dying_curse"


# ---------------------------------------------------------------------------
# 4. on_turn_start: regeneration, recharge ordering, payload subset
# ---------------------------------------------------------------------------


def test_on_turn_start_heal_and_recharge_roll_order() -> None:
    rules = [
        {
            "id": "blink", "name": "Blink", "text": "Recharges 5-6.",
            "trigger": "on_hit", "targets": "self",
            "uses": {"recharge": {"from": 5, "to": 6}},
            "effects": [{"condition": {"code": "poisoned"}}],
        },
        _regen_rule("1d6"),
    ]
    engine, instance = _instance()
    start = _start(engine, instance, [
        _enemy(rules, hp=30, damage="1d4-4"),
    ], [1, 20])
    # First turn is the monster's; combat.start has no combat aggregate, so
    # on_turn_start effects are skipped there.
    assert not _featured(start)
    first = _enemy_attack(engine, instance, [15, 2])
    assert _of(first, "dnd2024.ability_rule.used")[0]["rule_id"] == "blink"
    assert _enemy_state(instance)["usage"]["ability_rules"]["blink"] == {
        "ready": False, "used_turn": None,
    }
    end_enemy = _end_turn(engine, instance, ENEMY)
    assert not _of(end_enemy, "dnd2024.ability_rule.recharge_rolled")
    assert _rule_hp(end_enemy, "trait:regen") == []

    # Player wounds the monster, then ends the turn: the monster's next turn
    # starts with the rule recharge roll (5) before the on_turn_start heal (3).
    _player_attack(engine, instance, [15])
    assert _enemy_state(instance)["hp"] == 26
    events = _end_turn(engine, instance, "player:gm", [5, 3])
    recharge = _of(events, "dnd2024.ability_rule.recharge_rolled")
    heal = _rule_hp(events, "trait:regen")
    assert [(e["rule_id"], e["roll"]) for e in recharge] == [("blink", 5)]
    assert [(e["target_id"], e["amount"], e["rolls"]) for e in heal] == [
        (ENEMY, 3, [3]),
    ]
    assert events.index(recharge[0]) < events.index(heal[0])
    assert _enemy_state(instance)["hp"] == 29
    assert _enemy_state(instance)["usage"]["ability_rules"]["blink"] == {
        "ready": True, "used_turn": None,
    }


def test_on_turn_start_temp_hp_condition_and_remove_condition() -> None:
    rule = {
        "id": "aura_upkeep", "name": "Aura Upkeep", "text": "Upkeep.",
        "trigger": "on_turn_start",
        "effects": [
            {"temp_hp": {"flat": 2}},
            {"condition": {"code": "poisoned"}},
            {"remove_condition": ["prone"]},
        ],
    }
    engine, instance = _instance()
    _start(engine, instance, [_enemy([rule], hp=30)], [1, 20])
    from test_dnd2024_monster_ability_triggers import _inject

    _inject(engine, instance, [
        {
            "type": "condition.applied", "target_id": ENEMY,
            "condition": "prone", "duration": "combat",
            "source_actor_id": "player:gm",
        },
        {
            "type": "condition.applied", "target_id": ENEMY,
            "condition": "frightened", "duration": "combat",
            "source_actor_id": "player:gm",
        },
    ])
    _end_turn(engine, instance, ENEMY)
    events = _end_turn(engine, instance, "player:gm")

    temp = [
        e for e in _of(events, "resource.changed")
        if e.get("resource") == "temp_hp"
    ]
    assert [(e["target_id"], e["amount"]) for e in temp] == [(ENEMY, 2)]
    assert temp[0]["source_feature"] == "trait:aura_upkeep"
    applied = [
        e for e in _of(events, "condition.applied")
        if e.get("source_feature") == "trait:aura_upkeep"
    ]
    assert [e["condition"] for e in applied] == ["poisoned"]
    removed = [
        e for e in _of(events, "condition.removed")
        if e.get("condition") == "prone"
    ]
    assert len(removed) == 1
    conditions = _enemy_state(instance)["conditions"]
    assert "prone" not in conditions and "poisoned" in conditions
    assert "frightened" in conditions


# ---------------------------------------------------------------------------
# 5. replay idempotence and reducer-level hp_floor / revived coverage
# ---------------------------------------------------------------------------


def test_revive_batch_replay_is_idempotent() -> None:
    engine, instance = _instance()
    _start(engine, instance, [
        _enemy([_save_revive_rule(13)], hp=3),
    ], [20, 1])
    intent = {
        "intent_id": "patk-replay", "type": "attack",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "target_id": ENEMY,
        "weapon_ref": "unarmed_strike",
    }
    rng = SequenceRng([15, 15])
    resolved = engine.resolve_intent(instance, intent, rng)
    assert resolved["ok"] is True
    batch = resolved["event_batch"]
    assert engine.apply_batch(instance, batch)["applied"] is True
    before = json_state(instance)
    assert engine.apply_batch(instance, batch)["applied"] is False
    assert json_state(instance) == before
    assert _enemy_state(instance)["hp"] == 1
    assert rng.values == []
    replayed = engine.resolve_intent(instance, intent, SequenceRng([]))
    assert replayed["replayed"] is True
    assert replayed["event_batch"] == batch


def json_state(instance) -> str:
    import json

    return json.dumps(
        ruleset_runtime.state(instance), sort_keys=True, ensure_ascii=False,
    )


def test_reducer_hp_floor_and_monster_revived_for_enemies_and_summons() -> None:
    snapshot = {
        "ruleset_state": {
            "combat": {
                "enemies": {
                    "fiend-1": {
                        "hp": 3, "max_hp": 20,
                        "conditions": {"prone": {"source": "test"}},
                    },
                },
            },
            "party": {
                "summons": {
                    "wolf-1": {"hp": 2, "max_hp": 10, "conditions": {}},
                },
            },
        },
    }
    apply_hp_change(snapshot, {
        "type": "resource.changed", "resource": "hp",
        "target_id": "enemy:fiend-1", "delta": -10, "hp_floor": 1,
    }, None)
    enemy = snapshot["ruleset_state"]["combat"]["enemies"]["fiend-1"]
    assert enemy["hp"] == 1
    assert "defeated" not in enemy["conditions"]
    assert "prone" in enemy["conditions"]

    apply_hp_change(snapshot, {
        "type": "resource.changed", "resource": "hp",
        "target_id": "summon:wolf-1", "delta": -10, "hp_floor": 1,
    }, None)
    summon = snapshot["ruleset_state"]["party"]["summons"]["wolf-1"]
    assert summon["hp"] == 1

    _reduce_character_revived(snapshot, {
        "type": "dnd2024.character.revived", "actor_id": "enemy:fiend-1",
        "hp": 1, "source_feature": "trait:undying",
    }, None)
    assert enemy["hp"] == 1
    _reduce_character_revived(snapshot, {
        "type": "dnd2024.character.revived", "actor_id": "summon:wolf-1",
        "hp": 1, "source_feature": "trait:undying",
    }, None)
    assert summon["hp"] == 1

    with pytest.raises(EventBatchError, match="revived actor must be an existing player"):
        _reduce_character_revived(snapshot, {
            "type": "dnd2024.character.revived", "actor_id": "enemy:missing",
            "hp": 1,
        }, None)


def test_on_death_cascade_stops_at_depth_eight() -> None:
    enemies = [
        _enemy([_death_burst("burst", dice="1d4", damage_type="fire")],
               idx=index, hp=1, position=5 * index)
        for index in range(1, 11)
    ]
    engine, instance = _instance()
    _start(engine, instance, enemies, [20, 1])

    events = _player_attack(engine, instance, [15] + [1] * 20)

    burst = _rule_hp(events, "trait:burst")
    enemy_hits = [e for e in burst if e["target_id"].startswith("enemy:")]
    # Enemy 1 at depth 0 hits enemy 2 (depth 1) -> ... -> enemy 8 (depth 7)
    # hits enemy 9 at depth 8, where rule triggers are skipped: enemy 9 still
    # takes the damage and dies, but enemy 10 is never reached.
    assert [e["target_id"] for e in enemy_hits] == [
        f"enemy:fiend-{index}" for index in range(2, 10)
    ]
    for index in range(1, 10):
        assert _enemy_state(instance, index)["hp"] == 0
    assert _enemy_state(instance, 10)["hp"] == 1
    assert _combat(instance)["status"] == "active"
    assert not _of(events, "dnd2024.combat.ended")

# ---------------------------------------------------------------------------
# 4. S0-MM13: importer-generated trait rules settle through the real engine
# ---------------------------------------------------------------------------


def _attack_check(events: list[dict]) -> dict:
    return next(
        event for event in _of(events, "check.resolved")
        if event.get("kind") == "attack"
    )


def _generated_rules(name: str, desc: str) -> list[dict]:
    import importlib.util
    from pathlib import Path

    script = Path(__file__).resolve().parents[2] / "scripts/rulesets/import_srd_beasts.py"
    spec = importlib.util.spec_from_file_location("srd_importer_for_ability_s2", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    rules = module.parse_trait_ability_rules({"name": name, "desc": desc})
    assert rules, (name, desc)
    return rules


_MAGMA_BURST_TEXT = (
    "The magmin explodes when it dies. Dexterity Saving Throw: DC 11, each "
    "creature in a 5-foot Emanation originating from the magmin. Failure: "
    "7 (2d6) Fire damage. Success: Half damage."
)
_ZOMBIE_FORTITUDE_TEXT = (
    "If damage reduces the zombie to 0 Hit Points, it makes a Constitution "
    "saving throw (DC 5 plus the damage taken) unless the damage is Radiant "
    "or from a Critical Hit. On a successful save, the zombie drops to 1 Hit "
    "Point instead."
)
_BLOODIED_FURY_TEXT = "While Bloodied, the boar has Advantage on attack rolls."
_BLOODIED_FRENZY_TEXT = (
    "While Bloodied, the berserker has Advantage on attack rolls and saving "
    "throws."
)


def test_importer_death_burst_settles_as_an_on_death_burst() -> None:
    rules = _generated_rules("Death Burst", _MAGMA_BURST_TEXT)
    engine, instance = _instance()
    _start(engine, instance, [
        _enemy(rules, hp=1, position=5),
        _enemy(idx=2, hp=40, position=5),
        _enemy(idx=3, hp=40, position=10),
        _enemy(idx=4, hp=40, position=20),
    ], [20, 1])
    before_hp = _player_resources(instance)["hp"]
    events = _player_attack(
        engine, instance, [15, 1, 3, 3, 12, 4, 4, 10, 5, 5],
    )

    assert _enemy_state(instance)["hp"] == 0
    burst = _rule_hp(events, "trait:death_burst")
    assert [(e["target_id"], e["amount"]) for e in burst] == [
        ("enemy:fiend-2", 6),
        ("enemy:fiend-3", 4),
        ("player:gm", 5),
    ]
    assert all(e["damage_type"] == "fire" for e in burst)
    checks = _check_of(events, "saving_throw")
    assert [(c["actor_id"], c["success"], c["target"]) for c in checks] == [
        ("enemy:fiend-2", False, 11),
        ("enemy:fiend-3", True, 11),
        ("player:gm", True, 11),
    ]
    assert all(c["source_feature"] == "trait:death_burst" for c in checks)
    assert _enemy_state(instance, 2)["hp"] == 34
    assert _enemy_state(instance, 3)["hp"] == 36
    assert _player_resources(instance)["hp"] == before_hp - 5


def test_importer_undead_fortitude_uses_dynamic_dc_and_exclusions() -> None:
    rules = _generated_rules("Undead Fortitude", _ZOMBIE_FORTITUDE_TEXT)

    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, hp=3)], [20, 1])
    events = _player_attack(engine, instance, [15, 10])

    check = _check_of(events, "saving_throw")[0]
    assert check["actor_id"] == ENEMY and check["ability"] == "con"
    assert check["target"] == 9  # 5 plus the 4 damage taken
    assert check["success"] is True
    assert check["source_feature"] == "trait:undead_fortitude"
    assert _revived(events) == [{
        "type": "dnd2024.character.revived", "actor_id": ENEMY,
        "hp": 1, "source_feature": "trait:undead_fortitude",
    }]
    assert _enemy_state(instance)["hp"] == 1

    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, hp=3)], [20, 1])
    failed = _player_attack(engine, instance, [15, 1])
    assert _check_of(failed, "saving_throw")[0]["success"] is False
    assert _revived(failed) == []
    assert _enemy_state(instance)["hp"] == 0

    # Radiant damage and critical hits are excluded before any roll happens.
    for damage_type, critical in (("radiant", False), ("bludgeoning", True)):
        engine, instance = _instance()
        _start(engine, instance, [_enemy(rules, hp=1)], [20, 1])
        event = {
            "type": "resource.changed", "resource": "hp", "target_id": ENEMY,
            "delta": -4, "amount": 4, "damage_type": damage_type,
            "critical": critical, "rolls": [], "source_actor_id": "player:gm",
        }
        produced = engine._ability_rule_damage_events(
            instance, _combat(instance), [event], SequenceRng([]), melee=False,
        )
        assert _check_of(produced, "saving_throw") == []
        assert _revived(produced) == []


def test_importer_bloodied_fury_grants_attack_advantage_only_when_bloodied() -> None:
    rules = _generated_rules("Bloodied Fury", _BLOODIED_FURY_TEXT)

    # 8 hp -> 4 after the hit: 4 <= 8 // 2, so the boar is Bloodied.
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, hp=8)], [20, 1])
    _player_attack(engine, instance, [15])
    assert _enemy_state(instance)["hp"] == 4
    _end_turn(engine, instance, "player:gm")
    events = _enemy_attack(engine, instance, [3, 18])

    check = _attack_check(events)
    assert check["advantage_mode"] == "advantage"
    assert [row["code"] for row in check["advantage_sources"]] == [
        "trait:bloodied_fury",
    ]

    # 12 hp -> 8 after the hit: 8 > 12 // 2, still above half.
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, hp=12)], [20, 1])
    _player_attack(engine, instance, [15])
    assert _enemy_state(instance)["hp"] == 8
    _end_turn(engine, instance, "player:gm")
    events = _enemy_attack(engine, instance, [3])
    check = _attack_check(events)
    assert check["advantage_mode"] == ""
    assert check["advantage_sources"] == []

    # Full health: the conditional passive never fires.
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, hp=40)], [1, 20])
    events = _enemy_attack(engine, instance, [15])
    check = _attack_check(events)
    assert check["advantage_mode"] == ""
    assert check["advantage_sources"] == []


def test_importer_bloodied_frenzy_grants_attack_and_save_advantage() -> None:
    rules = _generated_rules("Bloodied Frenzy", _BLOODIED_FRENZY_TEXT)
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, hp=8)], [20, 1])
    _player_attack(engine, instance, [15])
    assert _enemy_state(instance)["hp"] == 4

    # Saving throws while Bloodied use the generated save rule.
    combat = _combat(instance)
    view = engine._actor_view(instance, combat, ENEMY)
    check = engine._saving_throw_check(
        instance, combat, view, ENEMY, "dex", 15, "player:gm",
        [], SequenceRng([3, 18]),
    )
    assert check["advantage_mode"] == "advantage"
    assert [row["code"] for row in check["advantage_sources"]] == [
        "trait:bloodied_frenzy_save",
    ]
    assert check["rolls"] == [3, 18]

    # Attacks while Bloodied use the attack half of the same printed trait.
    _end_turn(engine, instance, "player:gm")
    events = _enemy_attack(engine, instance, [3, 18])
    attack_check = _attack_check(events)
    assert attack_check["advantage_mode"] == "advantage"
    assert [row["code"] for row in attack_check["advantage_sources"]] == [
        "trait:bloodied_frenzy_attack",
    ]

    # Full health: neither half fires.
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, hp=40)], [20, 1])
    combat = _combat(instance)
    view = engine._actor_view(instance, combat, ENEMY)
    plain = engine._saving_throw_check(
        instance, combat, view, ENEMY, "dex", 15, "player:gm",
        [], SequenceRng([3]),
    )
    assert plain.get("advantage_mode") in (None, "")
    assert plain.get("advantage_sources") in (None, [])
    assert plain["rolls"] == [3]

def test_importer_agile_waives_the_opportunity_attack() -> None:
    from test_dnd2024_monster_ability_triggers import _move, _pending_kinds

    rules = _generated_rules(
        "Agile",
        "The deer doesn't provoke an Opportunity Attack when it moves out of "
        "an enemy's reach.",
    )
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, position=5)], [1, 20])

    events = _move(engine, instance, 20)

    assert _pending_kinds(events) == []
    assert _of(events, "dnd2024.position.changed")
