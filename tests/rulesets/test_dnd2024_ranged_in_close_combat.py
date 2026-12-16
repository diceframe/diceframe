"""S0-RG2: ranged attacks in close combat.

The 2024 rule: a ranged attack roll has Disadvantage when an enemy that can see
the attacker and is not Incapacitated stands within 5 feet.  The source joins
the existing ``check_modes.attack_mode`` list, so Advantage/Disadvantage
cancellation still has exactly one implementation.
"""

from __future__ import annotations

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.check_modes import (
    attack_mode,
    policy,
    ranged_in_close_combat,
    spell_attack_is_ranged,
)

from test_dnd2024_flanking import _attack, _check, _codes, _goblin, _instance
from test_dnd2024_metamagic import _cast, _sorcerer
from test_dnd2024_obscurement_levels import _zone

SOURCE = "ranged_in_close_combat"


def _combat(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


def _mode(
    engine, instance, *, actor_id: str = "player:gm",
    target_id: str = "enemy:goblin-1", ranged: bool = True,
) -> dict:
    combat = _combat(instance)
    actor = engine._actor_view(instance, combat, actor_id)
    target = engine._actor_view(instance, combat, target_id)
    return attack_mode(
        engine, instance, actor, target, False, combat=combat, ranged=ranged,
    )


def _codes_of(mode: dict) -> list[str]:
    return [str(row["code"]) for row in mode.get("sources") or []]


# ---------------------------------------------------------------------------
# 1-2: ranged weapons vs melee / distance
# ---------------------------------------------------------------------------

def test_ranged_weapon_within_five_feet_rolls_with_disadvantage() -> None:
    _, engine, instance = _instance(equipment=("item:longbow",))
    check = _check(_attack(engine, instance, rolls=[12, 3, 1], weapon="item:longbow"))
    assert check["advantage_mode"] == "disadvantage"
    assert check["rolls"] == [12, 3]
    assert SOURCE in _codes(check)


def test_melee_and_outer_range_do_not_trigger() -> None:
    _, engine, instance = _instance()
    melee = _check(_attack(engine, instance, rolls=[12, 3]))
    assert SOURCE not in _codes(melee)
    assert melee["advantage_mode"] == ""

    _, far_engine, far_instance = _instance(
        equipment=("item:longbow",), enemies=[_goblin("goblin-1", position=6)],
    )
    far = _check(_attack(far_engine, far_instance, rolls=[12, 1], weapon="item:longbow"))
    assert SOURCE not in _codes(far)
    assert far["advantage_mode"] == ""

    _, far_engine2, far_instance2 = _instance(
        equipment=("item:longbow",), enemies=[_goblin("goblin-1", position=30)],
    )
    outer = _check(_attack(far_engine2, far_instance2, rolls=[12, 1], weapon="item:longbow"))
    assert SOURCE not in _codes(outer)


def test_ranged_gate_stays_closed_when_the_caller_does_not_declare_ranged() -> None:
    _, engine, instance = _instance(equipment=("item:longbow",))
    mode = _mode(engine, instance, ranged=False)
    assert SOURCE not in _codes_of(mode)


# ---------------------------------------------------------------------------
# 3: incapacitated / dead / blinded enemies
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "condition", ["incapacitated", "paralyzed", "stunned", "unconscious"],
)
def test_an_incapacitated_enemy_does_not_trigger(condition: str) -> None:
    _, engine, instance = _instance(equipment=("item:longbow",))
    _combat(instance)["enemies"]["goblin-1"].setdefault(
        "conditions", {},
    )[condition] = {"source": "test"}
    assert SOURCE not in _codes_of(_mode(engine, instance))


def test_blinded_or_dead_enemy_does_not_trigger() -> None:
    _, engine, instance = _instance(equipment=("item:longbow",))
    enemy = _combat(instance)["enemies"]["goblin-1"]
    enemy.setdefault("conditions", {})["blinded"] = {"source": "test"}
    assert SOURCE not in _codes_of(_mode(engine, instance))

    enemy["conditions"] = {}
    enemy["hp"] = 0
    assert SOURCE not in _codes_of(_mode(engine, instance))


# ---------------------------------------------------------------------------
# 4: "enemy that can see you"
# ---------------------------------------------------------------------------

def test_an_enemy_that_cannot_see_the_attacker_does_not_trigger() -> None:
    _, engine, instance = _instance(equipment=("item:longbow",))
    _zone(engine, instance, origin=0, radius=20, magical=False, level="heavily")
    combat = _combat(instance)
    actor = engine._actor_view(instance, combat, "player:gm")
    assert ranged_in_close_combat(engine, instance, combat, actor) is False
    assert SOURCE not in _codes_of(_mode(engine, instance))

    combat["enemies"]["goblin-1"].setdefault("senses", {})["blindsight"] = 30
    assert SOURCE in _codes_of(_mode(engine, instance))


def test_an_invisible_attacker_needs_an_enemy_that_can_see_through_it() -> None:
    _, engine, instance = _instance(equipment=("item:longbow",))
    combat = _combat(instance)
    actor = engine._actor_view(instance, combat, "player:gm")
    hidden = {
        **actor,
        "conditions": {**(actor.get("conditions") or {}), "invisible": {"source": "test"}},
    }
    target = engine._actor_view(instance, combat, "enemy:goblin-1")
    mode = attack_mode(engine, instance, hidden, target, False, combat=combat, ranged=True)
    assert SOURCE not in _codes_of(mode)

    combat["enemies"]["goblin-1"].setdefault("senses", {})["blindsight"] = 30
    mode = attack_mode(engine, instance, hidden, target, False, combat=combat, ranged=True)
    assert SOURCE in _codes_of(mode)


# ---------------------------------------------------------------------------
# 5: positions (theater / grid / missing)
# ---------------------------------------------------------------------------

def test_missing_positions_fail_closed() -> None:
    _, engine, instance = _instance(equipment=("item:longbow",))
    combat = _combat(instance)
    combat["positions"] = {}
    actor = engine._actor_view(instance, combat, "player:gm")
    assert ranged_in_close_combat(engine, instance, combat, actor) is False
    assert SOURCE not in _codes_of(_mode(engine, instance))


def test_grid_uses_five_foot_cells_and_ignores_two_cells_away() -> None:
    _, engine, instance = _instance(equipment=("item:longbow",))
    combat = _combat(instance)
    combat["position_mode"] = "grid"
    combat["board"] = {"width": 10, "height": 10, "cell_size": 5}
    combat["spatial_position"] = {
        "player:gm": {"x": 0, "y": 0}, "enemy:goblin-1": {"x": 1, "y": 0},
    }
    assert SOURCE in _codes_of(_mode(engine, instance))

    combat["spatial_position"]["enemy:goblin-1"] = {"x": 2, "y": 0}
    assert SOURCE not in _codes_of(_mode(engine, instance))

    combat["spatial_position"].pop("enemy:goblin-1")
    actor = engine._actor_view(instance, combat, "player:gm")
    assert ranged_in_close_combat(engine, instance, combat, actor) is False


# ---------------------------------------------------------------------------
# 6: spell attacks: ranged vs touch
# ---------------------------------------------------------------------------

def test_spell_attack_kind_comes_from_the_base_range() -> None:
    assert spell_attack_is_ranged({"range": 120}) is True
    assert spell_attack_is_ranged({"range": 60, "range_kind": "self"}) is True
    assert spell_attack_is_ranged({"range": 5}) is False
    assert spell_attack_is_ranged({"range": 5, "range_kind": "touch"}) is False
    assert spell_attack_is_ranged({"range": 5, "range_kind": "self"}) is False
    assert spell_attack_is_ranged({"range": 30, "range_kind": "feet"}) is True


def test_ranged_spell_attack_is_gated_but_touch_spell_is_not() -> None:
    engine, instance = _sorcerer(level=5)
    result = _cast(engine, instance, {
        "intent_id": "rg2-fire-bolt", "type": "cast_spell",
        "spell_ref": "spell:fire_bolt", "slot_level": 0,
        "target_id": "enemy:goblin-1",
    }, rolls=[10, 3, 4, 5, 6, 7, 8, 9] + [1] * 30)
    assert result["ok"] is True, result.get("error")
    check = next(
        event for event in result["event_batch"]["events"]
        if event.get("kind") == "spell_attack"
    )
    assert check["rolls"] == [10, 3]
    assert check["advantage_mode"] == "disadvantage"
    assert SOURCE in [row["code"] for row in check["advantage_sources"]]

    touch_engine, touch_instance = _sorcerer(
        level=5, extra_spells=("spell:shocking_grasp", "spell:produce_flame"),
    )
    touch = _cast(touch_engine, touch_instance, {
        "intent_id": "rg2-shocking-grasp", "type": "cast_spell",
        "spell_ref": "spell:shocking_grasp", "slot_level": 0,
        "target_id": "enemy:goblin-1",
    }, rolls=[10] + [1] * 30)
    assert touch["ok"] is True, touch.get("error")
    touch_check = next(
        event for event in touch["event_batch"]["events"]
        if event.get("kind") == "spell_attack"
    )
    assert touch_check["rolls"] == [10]
    assert SOURCE not in [
        row["code"] for row in touch_check["advantage_sources"]
    ]

    flame = _cast(touch_engine, touch_instance, {
        "intent_id": "rg2-produce-flame", "type": "cast_spell",
        "spell_ref": "spell:produce_flame", "slot_level": 0,
        "target_id": "enemy:goblin-1",
    }, rolls=[10, 3, 4, 5, 6, 7, 8, 9] + [1] * 30)
    assert flame["ok"] is True, flame.get("error")
    flame_check = next(
        event for event in flame["event_batch"]["events"]
        if event.get("kind") == "spell_attack"
    )
    assert SOURCE in [row["code"] for row in flame_check["advantage_sources"]]


# ---------------------------------------------------------------------------
# 7: existing cancellation is reused
# ---------------------------------------------------------------------------

def test_close_combat_disadvantage_cancels_against_prone_advantage() -> None:
    _, engine, instance = _instance(equipment=("item:longbow",))
    _combat(instance)["enemies"]["goblin-1"].setdefault(
        "conditions", {},
    )["prone"] = {"source": "test"}
    check = _check(_attack(engine, instance, rolls=[12, 1], weapon="item:longbow"))
    assert check["advantage_mode"] == ""
    assert check["rolls"] == [12]
    codes = set(_codes(check))
    assert {"prone", SOURCE} <= codes


# ---------------------------------------------------------------------------
# 8: preview / resolution agree
# ---------------------------------------------------------------------------

def test_policy_previews_report_the_same_source() -> None:
    _, engine, instance = _instance(equipment=("item:longbow",))
    preview = policy(engine, instance, "gm")
    assert preview["blocked_reason"] == ""
    bow = next(
        row for row in preview["previews"]
        if str(row.get("weapon_ref") or "").startswith("item:longbow")
    )
    assert bow["mode"] == "disadvantage"
    assert SOURCE in [row["code"] for row in bow["sources"]]
    assert bow["mode"] == _mode(engine, instance)["mode"]

    spell_engine, spell_instance = _sorcerer(level=5)
    spell_preview = policy(spell_engine, spell_instance, "gm")
    fire_bolt = next(
        row for row in spell_preview["previews"]
        if row.get("spell_ref") == "spell:fire_bolt"
    )
    assert fire_bolt["mode"] == "disadvantage"
    assert SOURCE in [row["code"] for row in fire_bolt["sources"]]

    check = _cast(spell_engine, spell_instance, {
        "intent_id": "rg2-fire-bolt-preview", "type": "cast_spell",
        "spell_ref": "spell:fire_bolt", "slot_level": 0,
        "target_id": "enemy:goblin-1",
    }, rolls=[10, 3, 4, 5, 6, 7, 8, 9] + [1] * 30)["event_batch"]["events"]
    resolved = next(
        event for event in check if event.get("kind") == "spell_attack"
    )
    assert resolved["advantage_mode"] == fire_bolt["mode"]


# ---------------------------------------------------------------------------
# 9: same-side creature next to the attacker does not trigger
# ---------------------------------------------------------------------------

def test_an_ally_within_five_feet_does_not_trigger() -> None:
    _, engine, instance = _instance(
        equipment=("item:longbow",), enemies=[_goblin("goblin-1", position=30)],
    )
    combat = _combat(instance)
    assert combat["positions"]["player:gm"] == 0
    assert combat["positions"]["companion:mira"] == 0
    assert SOURCE not in _codes_of(_mode(engine, instance))
