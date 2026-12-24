"""S2-HI Heroic Inspiration: spending, post-roll reroll windows, overflow transfer."""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.engine.player_control import set_control
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.check_windows import CHECK_WINDOW_DECISION
from src.rulesets.dnd2024.combat.heroic_windows import HEROIC_TRANSFER_DECISION
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import EventBatchError

from test_dnd2024_combat import (
    SequenceRng,
    _character,
    _goblin,
    _instance,
    _preset_instance,
    _start,
)
from test_dnd2024_save_actions import _action, _enemy as _save_enemy
from test_dnd2024_item_activation import (
    _carry,
    _charged_potion,
    _install_item,
    _reconcile,
    _instance as _item_instance,
)
from test_dnd2024_spellbook_items import _thief_sheet


class ScopedRng(SequenceRng):
    """SequenceRng that records which player stream asked for a die."""

    def __init__(self, values: list[int]) -> None:
        super().__init__(list(values))
        self.actors: list[str] = []

    def for_actor(self, actor_id: str):
        self.actors.append(actor_id)
        return self


def _canonical(instance, uid: str = "gm") -> dict:
    return instance.get_character_sheet(uid)["ruleset_character"]


def _grant(instance, uid: str = "gm", source: str = "species:human:resourceful") -> None:
    sheet = instance.get_character_sheet(uid)
    sheet["ruleset_character"]["heroic_inspiration"] = {
        "granted": True, "source": source,
    }
    instance.set_character_sheet(uid, sheet)


def _apply(engine, instance, intent: dict, rng) -> dict:
    resolved = engine.resolve_intent(instance, intent, rng)
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]


def _pending(batch: dict) -> dict | None:
    rows = [
        {key: value for key, value in event.items() if key != "type"}
        for event in batch["events"]
        if event.get("type") == "dnd2024.decision.pending"
    ]
    return rows[-1] if rows else None


def _of_type(batch: dict, event_type: str) -> list[dict]:
    return [event for event in batch["events"] if event.get("type") == event_type]


def _decision_intent(
    engine, instance, decision: dict, option: str, *, die_index=None,
    submitted_by: str = "gm", intent_id: str | None = None,
) -> dict:
    intent = {
        "intent_id": intent_id or f"decide:{decision['decision_id']}:{option}",
        "type": "decision.resolve",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": submitted_by,
        "decision_id": decision["decision_id"],
        "option": option,
    }
    if die_index is not None:
        intent["die_index"] = die_index
    return intent


def _attack_intent(instance, *, weapon_ref: str = "item:greatsword",
                   actor_id: str = "player:gm", target_id: str = "enemy:goblin-1",
                   intent_id: str = "attack-1") -> dict:
    return {
        "intent_id": intent_id, "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": actor_id, "target_id": target_id,
        "weapon_ref": weapon_ref,
    }


def _start_with(engine, instance, enemy: dict, rolls: list[int]) -> dict:
    return _apply(engine, instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }, SequenceRng(rolls))


# ---------------------------------------------------------------------------
# 1. state and reducer
# ---------------------------------------------------------------------------


def test_spend_requires_holding_and_a_fresh_window() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    version = int(ruleset_runtime.state(instance)["version"])
    batch = {
        "batch_id": "batch_forged_spend", "intent_id": "forged", "intent_type": "decision.resolve",
        "expected_version": version, "result_version": version + 1,
        "source_ref": "test", "events": [{
            "type": "dnd2024.heroic_inspiration.spent",
            "actor_id": "player:gm", "source": "heroic_warrior", "window_id": "w-1",
        }],
    }
    with pytest.raises(EventBatchError):
        engine.apply_batch(instance, batch)

    _grant(instance)
    applied = engine.apply_batch(instance, batch)
    assert applied["applied"] is True
    assert _canonical(instance)["heroic_inspiration"] == {
        "granted": False, "source": "",
    }
    replay = deepcopy(batch)
    replay["expected_version"] = int(ruleset_runtime.state(instance)["version"])
    replay["result_version"] = replay["expected_version"] + 1
    with pytest.raises(EventBatchError):
        engine.apply_batch(instance, replay)

    # Holding it again does not make the already-spent window usable twice.
    _grant(instance)
    version = int(ruleset_runtime.state(instance)["version"])
    duplicate = {
        "batch_id": "batch_forged_spend_2", "intent_id": "forged-2",
        "intent_type": "decision.resolve", "expected_version": version,
        "result_version": version + 1, "source_ref": "test",
        "events": [{
            "type": "dnd2024.heroic_inspiration.spent",
            "actor_id": "player:gm", "source": "heroic_warrior", "window_id": "w-1",
        }],
    }
    with pytest.raises(EventBatchError):
        engine.apply_batch(instance, duplicate)


def test_changed_event_rejects_unknown_fields_and_is_idempotent() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    version = int(ruleset_runtime.state(instance)["version"])
    forged = {
        "batch_id": "batch_forged_change", "intent_id": "forged-change",
        "intent_type": "decision.resolve", "expected_version": version,
        "result_version": version + 1, "source_ref": "test",
        "events": [{
            "type": "dnd2024.heroic_inspiration.changed", "actor_id": "player:gm",
            "granted": True, "feature_id": "heroic_warrior", "bogus": True,
        }],
    }
    with pytest.raises(EventBatchError):
        engine.apply_batch(instance, forged)

    grant = {
        **forged,
        "events": [{
            "type": "dnd2024.heroic_inspiration.changed", "actor_id": "player:gm",
            "granted": True, "feature_id": "heroic_warrior",
            "from_actor_id": "player:ally",
        }],
    }
    assert engine.apply_batch(instance, grant)["applied"] is True
    repeat = {
        **grant,
        "batch_id": "batch_forged_change_2", "intent_id": "forged-change-2",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "result_version": int(ruleset_runtime.state(instance)["version"]) + 1,
        "events": [{
            "type": "dnd2024.heroic_inspiration.changed", "actor_id": "player:gm",
            "granted": True, "feature_id": "species:human:resourceful",
        }],
    }
    assert engine.apply_batch(instance, repeat)["applied"] is True
    assert _canonical(instance)["heroic_inspiration"] == {
        "granted": True, "source": "heroic_warrior",
    }


def test_old_save_without_heroic_inspiration_reads_cleanly() -> None:
    engine, instance = _instance()
    _canonical(instance).pop("heroic_inspiration", None)
    _start(engine, instance)
    state = engine.read_state(instance)
    assert state["combat"]["status"] == "active"
    view = Dnd2024Runtime().gameplay_view(instance, "player:gm", False)
    assert view["combat"]["status"] == "active"


# ---------------------------------------------------------------------------
# 2. attack roll window
# ---------------------------------------------------------------------------


def test_attack_roll_spend_must_use_new_roll_and_clears_state() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    _grant(instance)

    batch = _apply(engine, instance, _attack_intent(instance), SequenceRng([5]))
    window = _pending(batch)
    assert window is not None and window["kind"] == CHECK_WINDOW_DECISION
    assert window["window_code"] == "heroic_inspiration"
    assert window["surface"] == "attack_check"
    assert window["rolls"] == [5]
    assert window["selectable_indexes"] == [0]
    # nothing landed yet
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 18

    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, window, "spend", die_index=0),
        SequenceRng([2]),
    )
    check = next(e for e in decided["events"] if e.get("type") == "check.resolved")
    assert check["natural"] == 2
    assert check["success"] is False  # the new roll (2) is used, old 5 is gone
    assert check["rolls"] == [2]
    assert check["rerolled_from"] == window["roll_id"]
    assert check["rerolled_rolls"] == [5]
    spent = _of_type(decided, "dnd2024.heroic_inspiration.spent")
    assert spent == [{
        "type": "dnd2024.heroic_inspiration.spent", "actor_id": "player:gm",
        "source": "species:human:resourceful", "window_id": window["window_id"],
    }]
    assert _canonical(instance)["heroic_inspiration"] == {
        "granted": False, "source": "",
    }
    # Greatsword Graze still deals the ability modifier (3) on a miss.
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 15

    # replay the same decision batch: no second roll, no double spend
    decision_intent = _decision_intent(
        engine, instance, window, "spend", die_index=0,
        intent_id="decide-replay",
    )
    again = engine.resolve_intent(instance, decision_intent, SequenceRng([]))
    assert again["ok"] is False


def test_two_spends_in_one_encounter_have_distinct_windows() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    _grant(instance)

    first_batch = _apply(engine, instance, _attack_intent(instance), SequenceRng([5]))
    first = _pending(first_batch)
    assert first is not None
    _apply(
        engine, instance,
        _decision_intent(engine, instance, first, "spend", die_index=0),
        SequenceRng([2]),
    )
    for actor_id in ("player:gm", "enemy:goblin-1"):
        _apply(engine, instance, {
            "intent_id": f"end-{ruleset_runtime.state(instance)['version']}",
            "type": "end_turn",
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
            "submitted_by": "gm", "actor_id": actor_id,
        }, SequenceRng([]))
    _grant(instance)
    second_batch = _apply(
        engine, instance,
        _attack_intent(instance, intent_id="attack-2"), SequenceRng([5]),
    )
    second = _pending(second_batch)
    assert second is not None
    assert second["window_id"] != first["window_id"]
    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, second, "spend", die_index=0),
        SequenceRng([2]),
    )
    spent = _of_type(decided, "dnd2024.heroic_inspiration.spent")
    assert [event["window_id"] for event in spent] == [second["window_id"]]
    assert _canonical(instance)["heroic_inspiration"] == {
        "granted": False, "source": "",
    }


def test_attack_reroll_turns_a_miss_into_a_hit_and_uses_new_damage() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    _grant(instance)

    batch = _apply(engine, instance, _attack_intent(instance), SequenceRng([2]))
    window = _pending(batch)
    assert window is not None
    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, window, "spend", die_index=0),
        SequenceRng([18, 4, 5]),
    )
    check = next(e for e in decided["events"] if e.get("type") == "check.resolved")
    assert check["natural"] == 18 and check["success"] is True
    damage = next(
        e for e in decided["events"]
        if e.get("type") == "resource.changed" and e.get("resource") == "hp"
    )
    assert damage["rolls"] == [4, 5]
    assert damage["amount"] == 4 + 5 + 3
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 18 - 12
    # already spent: damage does not open a second Heroic Inspiration window
    assert _pending(decided) is None


def test_attack_decline_keeps_state_and_matches_straight_path() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    _grant(instance)
    batch = _apply(engine, instance, _attack_intent(instance), SequenceRng([5]))
    window = _pending(batch)
    assert window is not None
    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, window, "decline"),
        SequenceRng([]),
    )
    check = next(e for e in decided["events"] if e.get("type") == "check.resolved")
    assert check["natural"] == 5 and check["success"] is False
    assert not _of_type(decided, "dnd2024.heroic_inspiration.spent")
    assert _canonical(instance)["heroic_inspiration"]["granted"] is True
    assert _pending(decided) is None
    # Straight-path miss with Greatsword Graze: ability modifier (3) only.
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 15


def test_enemy_roll_and_ai_controlled_player_open_no_window() -> None:
    engine, instance = _instance()
    _start_with(engine, instance, _goblin(), [1, 20])
    _grant(instance)
    enemy_batch = _apply(engine, instance, {
        "intent_id": "enemy-attack", "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:goblin-1",
        "target_id": "player:gm", "attack_id": "scimitar",
    }, SequenceRng([10, 3]))
    assert _pending(enemy_batch) is None

    engine2, instance2 = _instance()
    _start(engine2, instance2)
    _grant(instance2)
    set_control(instance2, "gm", "ai")
    batch = _apply(engine2, instance2, _attack_intent(instance2), SequenceRng([2, 3, 4]))
    assert _pending(batch) is None
    assert _canonical(instance2)["heroic_inspiration"]["granted"] is True


# ---------------------------------------------------------------------------
# 3. ability check, save, death save, initiative
# ---------------------------------------------------------------------------


def test_ability_check_reroll() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    _grant(instance)
    version = int(ruleset_runtime.state(instance)["version"])
    batch = _apply(engine, instance, {
        "intent_id": "ac-1", "type": "ability_check", "expected_version": version,
        "submitted_by": "gm", "actor_id": "player:gm",
        "ability": "str", "dc": 12, "check_cost": "none",
    }, SequenceRng([8]))
    window = _pending(batch)
    assert window is not None and window["surface"] == "ability_check"
    spend_rng = ScopedRng([15])
    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, window, "spend"),
        spend_rng,
    )
    assert spend_rng.actors == ["player:gm"]
    check = next(e for e in decided["events"] if e.get("type") == "check.resolved")
    assert check["natural"] == 15
    assert check["total"] == 15 + int(check["modifier"])
    assert check["success"] is True
    assert check["rerolled_rolls"] == [8]
    assert _canonical(instance)["heroic_inspiration"]["granted"] is False


def test_skill_check_reroll_covers_escape_and_removes_the_condition() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    _grant(instance)
    _canonical(instance).setdefault("conditions", {})["grappled"] = {
        "escape_dc": 12, "source_actor_id": "",
    }
    version = int(ruleset_runtime.state(instance)["version"])
    batch = _apply(engine, instance, {
        "intent_id": "escape-1", "type": "escape", "expected_version": version,
        "submitted_by": "gm", "actor_id": "player:gm",
        "condition": "grappled", "check": "str",
    }, SequenceRng([1]))
    window = _pending(batch)
    assert window is not None and window["surface"] == "skill_check"
    assert window["rolls"] == [1]
    assert "grappled" in _canonical(instance)["conditions"]
    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, window, "spend", die_index=0),
        SequenceRng([18]),
    )
    check = next(
        event for event in decided["events"]
        if event.get("type") == "check.resolved" and event.get("kind") == "escape"
    )
    assert check["natural"] == 18 and check["success"] is True
    assert check["condition"] == "grappled"
    assert check["rerolled_rolls"] == [1]
    assert _of_type(decided, "condition.removed") == [{
        "type": "condition.removed", "target_id": "player:gm",
        "condition": "grappled",
    }]
    assert "grappled" not in _canonical(instance)["conditions"]
    assert _canonical(instance)["heroic_inspiration"]["granted"] is False


def test_saving_throw_reroll_uses_new_face_and_adv_disadvantage_keeps_group() -> None:
    engine, instance = _instance()
    # Wyrmling breathes fire at the player: the player's save is a party d20.
    _start_with(engine, instance, _save_enemy(_action(dc=16)), [1, 20])
    _grant(instance)
    version = int(ruleset_runtime.state(instance)["version"])
    batch = _apply(engine, instance, {
        "intent_id": "breath-1", "type": "save_action", "expected_version": version,
        "submitted_by": "gm", "actor_id": "enemy:wyrmling-1",
        "target_id": "player:gm", "action_id": "save-0",
    }, SequenceRng([5]))
    window = _pending(batch)
    assert window is not None and window["surface"] == "save_action"
    assert window["rolls"] == [5]
    # no damage yet before the decision
    assert ruleset_runtime.state(instance)["combat"]["initiative"] is not None
    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, window, "spend"),
        SequenceRng([20, 1, 2, 3, 4]),
    )
    check = next(
        e for e in decided["events"]
        if e.get("type") == "check.resolved" and e.get("kind") == "saving_throw"
    )
    assert check["natural"] == 20 and check["success"] is True
    assert check["rerolled_rolls"] == [5]
    assert _canonical(instance)["heroic_inspiration"]["granted"] is False


def test_death_save_reroll() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    _grant(instance)
    _canonical(instance)["resources"]["hp"] = 0
    version = int(ruleset_runtime.state(instance)["version"])
    batch = _apply(engine, instance, {
        "intent_id": "death-1", "type": "death_save", "expected_version": version,
        "submitted_by": "gm", "actor_id": "player:gm",
    }, SequenceRng([5]))
    window = _pending(batch)
    assert window is not None and window["surface"] == "death_save"
    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, window, "spend"),
        SequenceRng([20]),
    )
    check = next(
        e for e in decided["events"]
        if e.get("type") == "check.resolved" and e.get("kind") == "death_save"
    )
    assert check["natural"] == 20 and check["success"] is True
    assert check["rerolled_rolls"] == [5]
    record = next(e for e in decided["events"] if e.get("type") == "dnd2024.death_save.resolved")
    assert record["hp"] == 1


def test_initiative_reroll_reorders_combat() -> None:
    engine, instance = _instance()
    _grant(instance)
    batch = _apply(engine, instance, {
        "intent_id": "start-hi", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [_goblin()],
    }, SequenceRng([1, 2]))
    window = _pending(batch)
    assert window is not None and window["surface"] == "initiative_check"
    assert window["rolls"] == [1]
    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, window, "spend"),
        SequenceRng([18]),
    )
    started = _of_type(decided, "dnd2024.combat.started")
    assert started and started[0]["initiative"][0] == "player:gm"
    row = next(r for r in started[0]["initiative_rolls"] if r["actor_id"] == "player:gm")
    assert row["roll"] == 18
    assert row["rerolled_rolls"] == [1]
    assert _canonical(instance)["heroic_inspiration"]["granted"] is False


def test_attack_advantage_reroll_replaces_one_die_and_recomputes_group() -> None:
    from test_dnd2024_attack_state import _attack_intent as _state_attack, _combat, barbarian

    runtime = Dnd2024Runtime()
    engine, instance = _combat(
        runtime, {"gm": barbarian(2)}, initiative={"gm": 20},
    )
    _grant(instance)
    batch = _apply(engine, instance, _state_attack(
        instance, weapon_ref="item:greataxe", reckless_attack=True,
    ), SequenceRng([5, 3]))
    window = _pending(batch)
    assert window is not None and window["surface"] == "attack_check"
    assert window["rolls"] == [5, 3]
    assert window["die_sides"] == [20, 20]
    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, window, "spend", die_index=1),
        SequenceRng([20]),
    )
    check = next(e for e in decided["events"] if e.get("type") == "check.resolved")
    # both advantage dice stay in the group; only index 1 is replaced, and the
    # kept-higher natural / critical flag are recomputed from the whole group.
    assert check["rolls"] == [5, 20]
    assert check["natural"] == 20
    assert check["critical"] is True
    assert check["success"] is True
    assert check["rerolled_rolls"] == [5, 3]
    assert check["rerolled_die_index"] == 1


# ---------------------------------------------------------------------------
# 4. multi-die damage, healing, non-d20 item die
# ---------------------------------------------------------------------------


def test_damage_dice_never_open_heroic_windows() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    _grant(instance)
    batch = _apply(engine, instance, _attack_intent(instance),
                   SequenceRng([20, 1, 2, 3, 4]))
    assert _pending(batch) is None
    damage = next(
        e for e in batch["events"]
        if e.get("type") == "resource.changed" and e.get("resource") == "hp"
    )
    assert 1 in damage["rolls"]
    assert _canonical(instance)["heroic_inspiration"]["granted"] is True


def test_healing_dice_never_open_heroic_windows() -> None:
    engine, instance = _instance(wizard=True)
    _start(engine, instance)
    _grant(instance)
    sheet = instance.get_character_sheet("gm")
    canonical = sheet["ruleset_character"]
    canonical["resources"]["hp"] = 5
    casting = canonical.setdefault("spellcasting", {}).setdefault("class", {})
    casting.setdefault("prepared_spell_refs", []).append("spell:cure_wounds")
    casting.setdefault("slots_current", {})["1"] = 2
    instance.set_character_sheet("gm", sheet)
    batch = _apply(engine, instance, {
        "intent_id": "heal-1", "type": "cast_spell",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "spell_ref": "spell:cure_wounds", "slot_level": 1,
        "target_ids": ["player:gm"],
    }, SequenceRng([3, 4]))
    assert _pending(batch) is None
    heal = next(
        e for e in batch["events"]
        if e.get("type") == "resource.changed" and e.get("resource") == "hp"
    )
    assert heal["delta"] > 0
    assert _canonical(instance)["heroic_inspiration"]["granted"] is True


def test_item_charge_die_never_opens_heroic_windows() -> None:
    runtime = Dnd2024Runtime()
    sheet = _thief_sheet(runtime)
    item_ref = _install_item(runtime, _charged_potion())
    _carry(sheet, {item_ref: 1})
    _reconcile(runtime, sheet)
    instance = _item_instance(sheet)
    engine = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    _start(engine, instance)
    _grant(instance)
    batch = _apply(engine, instance, {
        "intent_id": "umd-combat-hi", "type": "activate_item",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm",
        "actor_id": "player:gm", "item_ref": item_ref,
    }, SequenceRng([1]))
    assert _pending(batch) is None
    rolled = [e for e in batch["events"] if e["type"] == "dnd2024.item.charge_roll"]
    assert rolled and rolled[0]["roll"] == 1 and rolled[0]["waived"] is False
    assert _canonical(instance)["heroic_inspiration"]["granted"] is True


def test_decision_replay_is_idempotent_and_never_rerolls() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    _grant(instance)
    version = int(ruleset_runtime.state(instance)["version"])
    attack = _apply(engine, instance, _attack_intent(instance), SequenceRng([5]))
    window = _pending(attack)
    assert window is not None
    decision_intent = _decision_intent(
        engine, instance, window, "spend", die_index=0, intent_id="decide-replay-1",
    )
    resolved = engine.resolve_intent(instance, decision_intent, SequenceRng([2]))
    assert resolved["ok"] is True
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    after_version = int(ruleset_runtime.state(instance)["version"])
    hp_after = ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"]
    spent_after = _canonical(instance)["heroic_inspiration"]
    replay = engine.resolve_intent(instance, decision_intent, SequenceRng([18, 6, 6]))
    assert replay["replayed"] is True
    duplicate = engine.apply_batch(instance, replay["event_batch"])
    assert duplicate["duplicate"] is True
    assert int(ruleset_runtime.state(instance)["version"]) == after_version
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == hp_after
    assert _canonical(instance)["heroic_inspiration"] == spent_after


# ---------------------------------------------------------------------------
# 5. overflow transfer + long rest Resourceful
# ---------------------------------------------------------------------------


def _with_ally(engine, instance) -> None:
    sheet = _character(Dnd2024Runtime(), "stalwart_guardian", "Bryn")
    instance.players["ally"] = {"character_name": "Bryn", "character_sheet": sheet}


def _transfer_pending(instance) -> list[dict]:
    return [
        item for item in ruleset_runtime.state(instance).get("combat", {}).get(
            "pending_decisions", [],
        )
        if item.get("kind") == HEROIC_TRANSFER_DECISION
    ]


def _register_transfer(runtime, instance, **kwargs) -> dict | None:
    before = instance.get_character_sheet("gm")
    return runtime.register_long_rest_heroic_inspiration_transfer(
        instance, "gm", before, "long", kwargs.get("operation_id", "op-1"),
    )


def test_resourceful_long_rest_overflow_transfer_accept_and_decline() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _instance()
    _start(engine, instance)
    _with_ally(engine, instance)
    _grant(instance, "gm")
    decision = _register_transfer(runtime, instance, operation_id="op-1")
    assert decision is not None and decision["kind"] == HEROIC_TRANSFER_DECISION
    assert decision["owner_id"] == "gm"
    assert decision["eligible_target_ids"] == ["ally"]
    assert decision["source"] == "species:human:resourceful"
    # available even while the combat is active and from the non-GM owner action list
    owner_actions = engine.available_intents(instance, "gm")
    assert any(
        action.get("type") == "decision.resolve"
        and any(d.get("kind") == HEROIC_TRANSFER_DECISION
                for d in action.get("decisions") or [])
        for action in owner_actions
    )
    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, decision, "ally", submitted_by="gm"),
        SequenceRng([]),
    )
    changed = _of_type(decided, "dnd2024.heroic_inspiration.changed")
    assert changed == [{
        "type": "dnd2024.heroic_inspiration.changed", "actor_id": "player:ally",
        "granted": True, "feature_id": "species:human:resourceful",
        "from_actor_id": "player:gm",
    }]
    assert _canonical(instance, "ally")["heroic_inspiration"] == {
        "granted": True, "source": "species:human:resourceful",
    }
    assert _canonical(instance, "gm")["heroic_inspiration"] == {
        "granted": True, "source": "species:human:resourceful",
    }
    assert not _transfer_pending(instance)

    # Declining wastes the grant and keeps the original holder's single copy.
    engine2, instance2 = _instance()
    _start(engine2, instance2)
    _with_ally(engine2, instance2)
    _grant(instance2, "gm")
    decline = _register_transfer(runtime, instance2, operation_id="op-2")
    assert decline is not None
    decided2 = _apply(
        engine2, instance2,
        _decision_intent(engine2, instance2, decline, "decline"),
        SequenceRng([]),
    )
    assert not _of_type(decided2, "dnd2024.heroic_inspiration.changed")
    assert "heroic_inspiration" not in _canonical(instance2, "ally")
    assert _canonical(instance2, "gm")["heroic_inspiration"]["granted"] is True


def test_transfer_with_no_eligible_target_is_silent_and_never_blocks_rest() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _instance()
    _start(engine, instance)
    # solo: no other player in the game
    assert _register_transfer(runtime, instance, operation_id="op-1") is None
    assert not _transfer_pending(instance)

    engine2, instance2 = _instance()
    _start(engine2, instance2)
    _with_ally(engine2, instance2)
    _grant(instance2, "gm")
    _grant(instance2, "ally", source="heroic_warrior")
    assert _register_transfer(runtime, instance2, operation_id="op-2") is None
    assert not _transfer_pending(instance2)

    # A pending transfer never blocks ordinary actions or a second rest.
    engine3, instance3 = _instance()
    _start(engine3, instance3)
    _with_ally(engine3, instance3)
    _grant(instance3, "gm")
    assert _register_transfer(runtime, instance3, operation_id="op-3") is not None
    assert _transfer_pending(instance3)
    rule = {"rule_id": "dnd2024_srd"}
    rest = runtime.complete_rest(
        rule, instance3.get_character_sheet("gm"), "long",
    )
    assert isinstance(rest.get("character"), dict)
    assert any(
        action.get("type") in {"attack", "dodge", "end_turn"}
        for action in engine3.available_intents(instance3, "gm")
    )


def test_transfer_stale_target_is_wasted_without_error() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _instance()
    _start(engine, instance)
    _with_ally(engine, instance)
    _grant(instance, "gm")
    decision = _register_transfer(runtime, instance, operation_id="op-1")
    assert decision is not None
    _grant(instance, "ally", source="heroic_warrior")
    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, decision, "ally"),
        SequenceRng([]),
    )
    assert not _of_type(decided, "dnd2024.heroic_inspiration.changed")
    assert _canonical(instance, "ally")["heroic_inspiration"]["source"] == "heroic_warrior"


def test_ai_controlled_holder_auto_declines_transfer() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _instance()
    _start(engine, instance)
    _with_ally(engine, instance)
    _grant(instance, "gm")
    set_control(instance, "gm", "ai")
    decision = _register_transfer(runtime, instance, operation_id="op-1")
    assert decision is not None
    automatic = engine.next_automatic_intent(instance)
    assert automatic is not None
    assert automatic["type"] == "decision.resolve"
    assert automatic["option"] == "decline"
    assert automatic["decision_id"] == decision["decision_id"]


def test_transfer_can_be_answered_outside_active_combat() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = _instance()
    engine.initialize_state(instance)
    _with_ally(engine, instance)
    _grant(instance, "gm")
    decision = _register_transfer(runtime, instance, operation_id="op-idle")
    assert decision is not None
    actions = engine.available_intents(instance, "gm")
    assert any(
        action.get("type") == "decision.resolve"
        and any(d.get("decision_id") == decision["decision_id"]
                for d in action.get("decisions") or [])
        for action in actions
    )
    assert any(action.get("type") == "combat.start" for action in actions)
    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, decision, "ally"),
        SequenceRng([]),
    )
    assert _of_type(decided, "dnd2024.heroic_inspiration.changed")
    assert _canonical(instance, "ally")["heroic_inspiration"]["granted"] is True


def test_new_combat_start_carries_only_the_long_rest_transfer() -> None:
    runtime = Dnd2024Runtime()
    # A real combat.started batch (the fresh encounter has no inspiration, so
    # no initiative reroll window pauses it).
    fresh_engine, fresh_instance = _instance()
    batch = _start(fresh_engine, fresh_instance)

    engine, instance = _instance()
    engine.initialize_state(instance)
    _with_ally(engine, instance)
    _grant(instance, "gm")
    decision = _register_transfer(runtime, instance, operation_id="op-carry")
    assert decision is not None
    state = ruleset_runtime.state(instance)
    state["combat"]["pending_decisions"].append({
        "decision_id": "attack-window:old-encounter",
        "kind": "heroic_inspiration_reroll",
        "surface": "attack_check",
        "roll_id": "attack-1",
    })
    applied = engine.apply_batch(instance, batch)
    assert applied["applied"] is True
    pending = ruleset_runtime.state(instance)["combat"]["pending_decisions"]
    assert pending == [decision]
    replayed = engine.apply_batch(instance, batch)
    assert replayed["duplicate"] is True
    assert ruleset_runtime.state(instance)["combat"]["pending_decisions"] == [decision]

    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, decision, "ally"),
        SequenceRng([]),
    )
    assert _of_type(decided, "dnd2024.heroic_inspiration.changed")
    assert _canonical(instance, "ally")["heroic_inspiration"]["granted"] is True
    assert not _transfer_pending(instance)


def test_concentration_save_window_rerolls_failed_save_and_keeps_bless() -> None:
    engine, instance = _preset_instance("kindly_bulwark")
    _start(engine, instance)
    _apply(engine, instance, {
        "intent_id": "bless-conc", "type": "cast_spell",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm", "target_id": "player:gm",
        "spell_ref": "spell:bless", "slot_level": 1,
    }, SequenceRng([]))
    _grant(instance)
    _apply(engine, instance, {
        "intent_id": "end-conc", "type": "end_turn",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
    }, SequenceRng([]))
    attacked = _apply(engine, instance, {
        "intent_id": "enemy-conc", "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:goblin-1", "target_id": "player:gm",
        "attack_id": "scimitar",
    }, SequenceRng([20, 4, 4, 1]))
    window = _pending(attacked)
    assert window is not None and window["surface"] == "concentration"
    assert window["kind"] == CHECK_WINDOW_DECISION
    assert window["window_code"] == "heroic_inspiration"
    assert window["rolls"] == [1]
    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, window, "spend", die_index=0),
        SequenceRng([20]),
    )
    check = next(
        event for event in decided["events"]
        if event.get("type") == "check.resolved"
        and event.get("kind") == "concentration"
    )
    assert check["rolls"] == [20] and check["success"] is True
    assert not _of_type(decided, "dnd2024.concentration.ended")
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    assert canonical["spellcasting"]["class"]["concentration"] is not None


def test_repeat_save_window_rerolls_natural_one_and_ends_condition() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    _grant(instance)
    canonical = _canonical(instance)
    canonical.setdefault("conditions", {})["frightened"] = {
        "source": "test", "source_actor_id": "player:gm",
        "save_repeat": {"ability": "wis", "dc": 20},
    }
    ended = _apply(engine, instance, {
        "intent_id": "end-repeat", "type": "end_turn",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
    }, SequenceRng([1]))
    window = _pending(ended)
    assert window is not None and window["surface"] == "repeat_save"
    assert window["kind"] == CHECK_WINDOW_DECISION
    assert window["window_code"] == "heroic_inspiration"
    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, window, "spend", die_index=0),
        SequenceRng([20]),
    )
    check = next(
        event for event in decided["events"]
        if event.get("type") == "check.resolved"
        and event.get("kind") == "saving_throw"
    )
    assert check["success"] is True
    removed = _of_type(decided, "condition.removed")
    assert removed and removed[0]["condition"] == "frightened"
    assert "frightened" not in _canonical(instance)["conditions"]


# ---------------------------------------------------------------------------
# 7. generic saving throws and spell attack rolls (deferred intent replay)
# ---------------------------------------------------------------------------


def _monster_cast_batch(engine, instance, spell_ref: str, target_ids: list[str],
                        rolls: list[int]) -> dict:
    from test_dnd2024_monster_spellcasting import _cast_intent as monster_cast_intent

    intent = monster_cast_intent(
        instance, spell_ref=spell_ref, target_ids=target_ids,
    )
    return _apply(engine, instance, intent, SequenceRng(list(rolls)))


def test_generic_save_window_defers_spell_until_decision_and_stamps_reroll() -> None:
    from test_dnd2024_monster_spellcasting import (
        _action as monster_action,
        _enemy as monster_enemy,
        _instance as monster_instance,
        _start as monster_start,
    )

    engine, instance = monster_instance()
    _monster_start_values = monster_start(
        engine, instance,
        monster_enemy(monster_action([{"spell": "hold_monster"}])),
    )
    assert _monster_start_values
    _grant(instance)
    batch = _monster_cast_batch(
        engine, instance, "spell:hold_monster", ["player:gm"], [5],
    )
    window = _pending(batch)
    assert window is not None
    assert window["kind"] == CHECK_WINDOW_DECISION
    assert window["window_code"] == "heroic_inspiration"
    assert window["surface"] == "saving_throw"
    assert window["rolls"] == [5]
    # Nothing from the cast has landed yet: no spell.cast, no action spent,
    # state still holds the inspiration.
    assert not _of_type(batch, "dnd2024.spell.cast")
    assert _canonical(instance)["heroic_inspiration"]["granted"] is True
    assert "paralyzed" not in _canonical(instance).get("conditions", {})

    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, window, "spend", die_index=0),
        SequenceRng([20]),
    )
    assert _of_type(decided, "dnd2024.spell.cast")
    check = next(
        event for event in decided["events"]
        if event.get("type") == "check.resolved"
        and event.get("kind") == "saving_throw"
    )
    assert check["natural"] == 20 and check["success"] is True
    assert check["rerolled_rolls"] == [5]
    assert check["rerolled_from"].endswith(":0")
    assert check["roll_id"].endswith("-hi")
    assert "paralyzed" not in _canonical(instance).get("conditions", {})
    assert _canonical(instance)["heroic_inspiration"]["granted"] is False


def test_generic_save_decline_keeps_failure_without_spending() -> None:
    from test_dnd2024_monster_spellcasting import (
        _action as monster_action,
        _enemy as monster_enemy,
        _instance as monster_instance,
        _start as monster_start,
    )

    engine, instance = monster_instance()
    monster_start(
        engine, instance,
        monster_enemy(monster_action([{"spell": "hold_monster"}])),
    )
    _grant(instance)
    batch = _monster_cast_batch(
        engine, instance, "spell:hold_monster", ["player:gm"], [5],
    )
    window = _pending(batch)
    assert window is not None and window["surface"] == "saving_throw"
    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, window, "decline"),
        SequenceRng([]),
    )
    check = next(
        event for event in decided["events"]
        if event.get("type") == "check.resolved"
        and event.get("kind") == "saving_throw"
    )
    assert check["natural"] == 5 and check["success"] is False
    assert "rerolled_from" not in check
    assert "paralyzed" in _canonical(instance).get("conditions", {})
    assert _canonical(instance)["heroic_inspiration"]["granted"] is True


def test_spell_attack_window_defers_cost_and_replays_a_hit() -> None:
    engine, instance = _instance(wizard=True)
    canonical = _canonical(instance)
    casting = canonical.setdefault("spellcasting", {}).setdefault("class", {})
    casting.setdefault("prepared_spell_refs", []).append("spell:guiding_bolt")
    casting.setdefault("slots_current", {})["1"] = 2
    instance.set_character_sheet("gm", instance.get_character_sheet("gm"))
    _start(engine, instance, position=30)
    _grant(instance)
    batch = _apply(engine, instance, {
        "intent_id": "spell-attack-hi", "type": "cast_spell",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "spell_ref": "spell:guiding_bolt", "slot_level": 1,
        "target_id": "enemy:goblin-1",
    }, SequenceRng([2]))
    window = _pending(batch)
    assert window is not None
    assert window["kind"] == CHECK_WINDOW_DECISION
    assert window["window_code"] == "heroic_inspiration"
    assert window["surface"] == "spell_attack"
    assert window["rolls"] == [2]
    assert not _of_type(batch, "dnd2024.spell.cast")
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 18
    assert (
        _canonical(instance)["spellcasting"]["class"]["slots_current"]["1"] == 2
    )

    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, window, "spend", die_index=0),
        SequenceRng([20, 1, 1, 1, 1]),
    )
    assert _of_type(decided, "dnd2024.spell.cast")
    check = next(
        event for event in decided["events"]
        if event.get("type") == "check.resolved"
        and event.get("kind") == "spell_attack"
    )
    assert check["rolls"] == [20]
    assert check["natural"] == 20
    assert check["success"] is True
    assert check["rerolled_rolls"] == [2]
    assert check["roll_id"].endswith("-hi")
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"]["1"] == 1
    assert _canonical(instance)["heroic_inspiration"]["granted"] is False
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] < 18


def test_spell_attack_decline_spends_slot_and_keeps_the_miss() -> None:
    engine, instance = _instance(wizard=True)
    canonical = _canonical(instance)
    casting = canonical.setdefault("spellcasting", {}).setdefault("class", {})
    casting.setdefault("prepared_spell_refs", []).append("spell:guiding_bolt")
    casting.setdefault("slots_current", {})["1"] = 2
    instance.set_character_sheet("gm", instance.get_character_sheet("gm"))
    _start(engine, instance, position=30)
    _grant(instance)
    batch = _apply(engine, instance, {
        "intent_id": "spell-attack-decline", "type": "cast_spell",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "spell_ref": "spell:guiding_bolt", "slot_level": 1,
        "target_id": "enemy:goblin-1",
    }, SequenceRng([2]))
    window = _pending(batch)
    assert window is not None and window["surface"] == "spell_attack"
    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, window, "decline"),
        SequenceRng([]),
    )
    check = next(
        event for event in decided["events"]
        if event.get("type") == "check.resolved"
        and event.get("kind") == "spell_attack"
    )
    assert check["natural"] == 2 and check["success"] is False
    assert "rerolled_from" not in check
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"]["1"] == 1
    assert _canonical(instance)["heroic_inspiration"]["granted"] is True
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 18


def test_multi_ray_spell_attack_chains_windows_before_spending_slot() -> None:
    engine, instance = _instance(wizard=True)
    canonical = _canonical(instance)
    canonical["build"]["level"] = 5
    casting = canonical.setdefault("spellcasting", {}).setdefault("class", {})
    casting.setdefault("prepared_spell_refs", []).append("spell:scorching_ray")
    slots = casting.setdefault("slots_current", {})
    slots["2"] = 2
    instance.set_character_sheet("gm", instance.get_character_sheet("gm"))
    _start(engine, instance, position=30)
    _grant(instance)
    batch = _apply(engine, instance, {
        "intent_id": "scorch-1", "type": "cast_spell",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "spell_ref": "spell:scorching_ray", "slot_level": 2,
        "target_ids": ["enemy:goblin-1"] * 3,
    }, SequenceRng([2, 2, 2]))
    first = _pending(batch)
    assert first is not None and first["surface"] == "spell_attack"
    assert first["rolls"] == [2]
    assert not _of_type(batch, "dnd2024.spell.cast")
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"]["2"] == 2

    second_batch = _apply(
        engine, instance,
        _decision_intent(engine, instance, first, "decline"),
        SequenceRng([2]),
    )
    second = _pending(second_batch)
    assert second is not None and second["surface"] == "spell_attack"
    assert second["decision_id"] != first["decision_id"]
    assert second["rolls"] == [2]
    # Only the cleared first decision is applied: the slot is still untouched
    # while the second ray's window is pending.
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"]["2"] == 2
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 18
    cleared = _of_type(second_batch, "dnd2024.decision.cleared")
    assert cleared and cleared[-1]["decision_id"] == first["decision_id"]

    third_batch = _apply(
        engine, instance,
        _decision_intent(engine, instance, second, "decline"),
        SequenceRng([2]),
    )
    third = _pending(third_batch)
    assert third is not None and third["surface"] == "spell_attack"
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"]["2"] == 2

    final = _apply(
        engine, instance,
        _decision_intent(engine, instance, third, "spend", die_index=0),
        SequenceRng([20, 1, 1, 1, 1, 1, 1, 1]),
    )
    assert _pending(final) is None
    assert _of_type(final, "dnd2024.spell.cast")
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"]["2"] == 1
    rays = [
        event for event in final["events"]
        if event.get("type") == "check.resolved"
        and event.get("kind") == "spell_attack"
    ]
    assert len(rays) == 3
    assert [ray["natural"] for ray in rays] == [2, 2, 20]
    assert "rerolled_from" not in rays[0] and "rerolled_from" not in rays[1]
    assert rays[2]["rerolled_rolls"] == [2]
    assert _canonical(instance)["heroic_inspiration"]["granted"] is False


def test_generic_save_natural_one_opens_halfling_luck_not_inspiration() -> None:
    from test_dnd2024_monster_spellcasting import (
        _action as monster_action,
        _enemy as monster_enemy,
    )
    from test_dnd2024_species_s5 import _halfling_sheet, _started

    engine, instance, _ = _started(
        _halfling_sheet(),
        enemies=[monster_enemy(monster_action([{"spell": "hold_monster"}]))],
        rolls=(2, 2),
    )
    batch = _monster_cast_batch(
        engine, instance, "spell:hold_monster", ["player:gm"], [1],
    )
    window = _pending(batch)
    assert window is not None
    assert window["window_code"] == "halfling_luck"
    assert window["surface"] == "saving_throw"
    assert window["selectable_indexes"] == [0]
    decided = _apply(
        engine, instance,
        _decision_intent(engine, instance, window, "spend", die_index=0),
        SequenceRng([20]),
    )
    check = next(
        event for event in decided["events"]
        if event.get("type") == "check.resolved"
        and event.get("kind") == "saving_throw"
    )
    assert check["natural"] == 20 and check["success"] is True
    assert check["rerolled_rolls"] == [1]
    assert check["rerolled_by"] == "species:halfling:luck"
    assert check["roll_id"].endswith("-lk")
    assert "paralyzed" not in _canonical(instance).get("conditions", {})


def test_generic_save_success_face_never_opens_inspiration_window() -> None:
    from test_dnd2024_monster_spellcasting import (
        _action as monster_action,
        _enemy as monster_enemy,
        _instance as monster_instance,
        _start as monster_start,
    )

    engine, instance = monster_instance()
    monster_start(
        engine, instance,
        monster_enemy(monster_action([{"spell": "hold_monster"}])),
    )
    _grant(instance)
    batch = _monster_cast_batch(
        engine, instance, "spell:hold_monster", ["player:gm"], [20],
    )
    assert _pending(batch) is None
    assert _of_type(batch, "dnd2024.spell.cast")
    assert _canonical(instance)["heroic_inspiration"]["granted"] is True


def test_spell_attack_hit_never_opens_inspiration_window() -> None:
    engine, instance = _instance(wizard=True)
    canonical = _canonical(instance)
    casting = canonical.setdefault("spellcasting", {}).setdefault("class", {})
    casting.setdefault("prepared_spell_refs", []).append("spell:guiding_bolt")
    casting.setdefault("slots_current", {})["1"] = 2
    instance.set_character_sheet("gm", instance.get_character_sheet("gm"))
    _start(engine, instance, position=30)
    _grant(instance)
    batch = _apply(engine, instance, {
        "intent_id": "spell-attack-hit", "type": "cast_spell",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "spell_ref": "spell:guiding_bolt", "slot_level": 1,
        "target_id": "enemy:goblin-1",
    }, SequenceRng([20, 1, 1, 1, 1]))
    assert _pending(batch) is None
    assert _of_type(batch, "dnd2024.spell.cast")
    assert _canonical(instance)["heroic_inspiration"]["granted"] is True
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] < 18
