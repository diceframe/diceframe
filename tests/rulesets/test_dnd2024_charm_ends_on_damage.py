"""Charmed ends on *your or your allies'* damage: the source rule.

The 2024 charm spells read "for the duration or until you or your allies
damage it".  That is narrower than the "takes any damage" that Turn Undead and
Hold Person carry: damage dealt by the target's own side (its fellow monsters,
a hazard nobody on the caster's side caused) leaves the charm in place.

Two pieces make the sentence land:

* ``spell_effects`` can now declare ``ends_on_damage`` at the top level, with
  a second value ``"caster_or_allies"`` beside the existing "any damage" flag;
  the value travels onto the condition instance where the caster's actor id
  already lives;
* damage events name who dealt them (``source_actor_id``), and the reducer's
  friendly sweep compares that dealer's *side* with the caster's.

What is pinned: the declaration, the party's hit (weapon and spell) ending it,
an enemy's damage not ending it, an ally's hit counting as the caster's side,
the fail-open direction when the dealer is unknown, and the load-time
rejection of values and placements that would silently mean something else.
"""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import replace

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
)
from src.rulesets.dnd2024.combat.reducer_health import damage_ends_condition
from src.rulesets.dnd2024.combat.visibility import (
    public_event_batch,
    public_pending_decision,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import stable_batch_id

from test_dnd2024_hold_person import (
    add_enemy_condition,
    attack,
    cast,
    damage_to,
    end_turn,
    enemy,
    enemy_conditions,
    events_of,
    new_combat,
)

CASTER = "player:gm"


def _charm(engine, instance, *, rolls=(1,)) -> dict:
    """Cast Charm Person on goblin-1 with a failed save."""

    result = cast(engine, instance, "spell:charm_person", 1, ["enemy:goblin-1"], rolls=rolls)
    assert "charmed" in enemy_conditions(instance), "the save should have failed"
    return result


def _apply_raw(engine, instance, events: list[dict]) -> list[dict]:
    version = int(ruleset_runtime.state(instance)["version"])
    intent = {
        "intent_id": f"test:{version}", "expected_version": version,
        "type": "gm_condition", "submitted_by": "gm",
    }
    batch = {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "gm_condition",
        "expected_version": version, "result_version": version + 1,
        "events": [
            {"type": "intent.submitted", "intent_type": "gm_condition",
             "actor_id": CASTER, "submitted_by": "gm"},
            *events,
        ],
        "source_ref": "test",
    }
    result = engine.apply_batch(instance, batch)
    assert result["applied"], result
    return result["event_batch"]["events"]


# --------------------------------------------------------------------------
# the declaration and the instance it stamps
# --------------------------------------------------------------------------


def test_charm_person_declares_the_caster_side_rule() -> None:
    _, engine, instance = new_combat()

    assert engine.catalog.spell_effects["charm_person"]["ends_on_damage"] == (
        "caster_or_allies"
    )
    result = _charm(engine, instance)
    applied = next(
        event for event in events_of(result)
        if event["type"] == "condition.applied" and event.get("condition") == "charmed"
    )
    # 两半都落在实例上：规则值（哪种伤害结束它）与施法者（"你的"是谁）。
    assert applied["ends_on_damage"] == "caster_or_allies"
    assert applied["source_actor_id"] == CASTER
    assert enemy_conditions(instance)["charmed"]["ends_on_damage"] == "caster_or_allies"


def test_charm_monster_declares_the_same_caster_side_rule() -> None:
    """Charm Monster 的原文与 Charm Person 逐字相同（"until you or your
    allies damage it"），所以同一条规则必须也落在它身上。"""

    _, engine, _instance = new_combat()

    assert engine.catalog.spell_effects["charm_monster"]["ends_on_damage"] == (
        "caster_or_allies"
    )


def test_the_rule_survives_a_save_load_round_trip() -> None:
    _, engine, instance = new_combat(equipment=["item:dagger"])
    _charm(engine, instance)

    restored = GameInstance.from_dict(json.loads(json.dumps(instance.to_dict())))
    meta = enemy_conditions(restored)["charmed"]
    assert meta["ends_on_damage"] == "caster_or_allies"
    assert meta["source_actor_id"] == CASTER

    result = attack(
        engine, restored, actor_id=CASTER, target_id="enemy:goblin-1",
        weapon="item:dagger", rolls=[15, 3, 1, 2],
    )
    assert damage_to(result, "enemy:goblin-1")["source_actor_id"] == CASTER
    assert "charmed" not in enemy_conditions(restored)


# --------------------------------------------------------------------------
# party damage ends it
# --------------------------------------------------------------------------


def test_a_weapon_hit_from_the_party_ends_the_charm() -> None:
    _, engine, instance = new_combat(equipment=["item:dagger"])
    _charm(engine, instance)

    result = attack(
        engine, instance, actor_id=CASTER, target_id="enemy:goblin-1",
        weapon="item:dagger", rolls=[15, 3, 1, 2],
    )

    damage = damage_to(result, "enemy:goblin-1")
    assert damage["source_actor_id"] == CASTER
    assert "charmed" not in enemy_conditions(instance)


def test_the_casters_spell_damage_ends_the_charm() -> None:
    _, engine, instance = new_combat(equipment=["item:dagger"])
    _charm(engine, instance)

    result = cast(engine, instance, "spell:magic_missile", 1, ["enemy:goblin-1"],
                  rolls=[1, 1, 1])

    assert damage_to(result, "enemy:goblin-1")["source_actor_id"] == CASTER
    assert "charmed" not in enemy_conditions(instance)


def test_an_allies_damage_counts_as_the_casters_side() -> None:
    """原文是"you or your allies"：同阵营的另一个玩家打中也会结束。"""

    _, engine, instance = new_combat(allies=("ally",))
    _charm(engine, instance)

    result = cast(engine, instance, "spell:magic_missile", 1, ["enemy:goblin-1"],
                  rolls=[1, 1, 1], uid="ally")

    assert damage_to(result, "enemy:goblin-1")["source_actor_id"] == "player:ally"
    assert "charmed" not in enemy_conditions(instance)


# --------------------------------------------------------------------------
# the other side's damage does not
# --------------------------------------------------------------------------


def test_damage_from_the_targets_own_side_leaves_the_charm_in_place() -> None:
    _, engine, instance = new_combat(enemies=[enemy("goblin-1"), enemy("goblin-2", position=25)])
    _charm(engine, instance)
    # 另一只怪物写的持续伤害：付款人是 goblin-2，不是施法者那一方。
    add_enemy_condition(instance, "acid_arrow_acid", {
        "source_actor_id": "enemy:goblin-2",
        "source_spell_ref": "spell:acid_arrow",
        "duration": "target_turn_end",
        "ticks": [{
            "at": "holder_turn_end", "damage": "2d4", "damage_type": "acid",
            "upcast_damage": "1d4", "slot_level": 2, "spell_level": 2,
            "source_actor_id": "enemy:goblin-2",
        }],
    })

    result = end_turn(engine, instance, "enemy:goblin-1", rolls=[1, 1])

    damage = damage_to(result, "enemy:goblin-1")
    assert damage["source_actor_id"] == "enemy:goblin-2"
    assert damage["amount"] > 0
    # 伤害落地了，魅惑还在：不是"伤害没打出来"造成的假绿。
    assert "charmed" in enemy_conditions(instance)
    assert any(
        event["type"] == "condition.removed"
        and event.get("condition") == "acid_arrow_acid"
        for event in events_of(result)
    )


def test_unknown_attribution_ends_the_state() -> None:
    """没有施害者的伤害按"结束"处理：判据只能在知道来源时收窄。

    另一头是漏洞：队伍砍中魅惑目标却因为少一个字段而继续被魅惑。所以
    "不知道谁打的"走"结束"，只有明确来自别方阵营的伤害才被放过。
    """

    _, engine, instance = new_combat()
    _charm(engine, instance)

    _apply_raw(engine, instance, [{
        "type": "resource.changed", "resource": "hp",
        "target_id": "enemy:goblin-1", "delta": -3, "amount": 3,
        "damage_type": "force", "critical": False, "rolls": [],
    }])

    assert "charmed" not in enemy_conditions(instance)


# --------------------------------------------------------------------------
# public projection
# --------------------------------------------------------------------------


def test_public_damage_projection_keeps_the_attribution() -> None:
    event = {
        "type": "resource.changed", "resource": "hp",
        "target_id": "enemy:goblin-1", "source_actor_id": CASTER,
        "delta": -3, "amount": 3, "damage_type": "force", "rolls": [3],
    }
    decision = {
        "decision_id": "d", "kind": "test", "assigned_to": "gm",
        "damage_event": dict(event),
    }
    shown = public_pending_decision(decision, viewer_id="gm")
    assert shown is not None
    assert shown["damage_event"]["source_actor_id"] == CASTER
    batch = public_event_batch({"events": [dict(event)]}, viewer_id="gm")
    assert batch["events"][0]["source_actor_id"] == CASTER


# --------------------------------------------------------------------------
# the pure predicate, in a table
# --------------------------------------------------------------------------

@pytest.mark.parametrize(
    "meta, event, expected",
    [
        # 老口径不变：任何伤害都结束。
        ({"ends_on_damage": True}, {"source_actor_id": "enemy:goblin-2"}, True),
        ({"ends_on_damage": True}, {}, True),
        # 没有这个标志就不归它管。
        ({}, {"source_actor_id": "player:gm"}, False),
        ({"ends_on_damage": False}, {"source_actor_id": "player:gm"}, False),
        # 施法者那一方：本人、另一个玩家、同伴。
        ({"ends_on_damage": "caster_or_allies", "source_actor_id": "player:gm"},
         {"source_actor_id": "player:gm"}, True),
        ({"ends_on_damage": "caster_or_allies", "source_actor_id": "player:gm"},
         {"source_actor_id": "player:ally"}, True),
        ({"ends_on_damage": "caster_or_allies", "source_actor_id": "player:gm"},
         {"source_actor_id": "companion:wolf"}, True),
        # 另一方：不结束。
        ({"ends_on_damage": "caster_or_allies", "source_actor_id": "player:gm"},
         {"source_actor_id": "enemy:goblin-2"}, False),
        # 来源未知 / 施法者未知 / 前缀损坏：按结束（不把队伍自己的命中藏掉）。
        ({"ends_on_damage": "caster_or_allies", "source_actor_id": "player:gm"}, {}, True),
        ({"ends_on_damage": "caster_or_allies"}, {"source_actor_id": "enemy:goblin-2"}, True),
        ({"ends_on_damage": "caster_or_allies", "source_actor_id": "player:gm"},
         {"source_actor_id": "goblin-2"}, True),
    ],
)
def test_damage_ends_condition_table(meta, event, expected) -> None:
    assert damage_ends_condition(meta, event) is expected


# --------------------------------------------------------------------------
# load-time rejection
# --------------------------------------------------------------------------


def _catalog_with(mutate) -> Dnd2024CombatCatalog:
    bundle = Dnd2024Runtime().load_bundle("en")
    entities = deepcopy(bundle.entities)
    effects = entities["combat_catalog"]["srd_combat_core"]["spell_effects"]
    mutate(effects)
    return Dnd2024CombatCatalog.from_bundle(replace(bundle, entities=entities))


@pytest.mark.parametrize(
    "mutate",
    [
        # 值域只有布尔与点名的那一格；别的字符串没人解释得了。
        lambda effects: effects["charm_person"].update({"ends_on_damage": "anyone"}),
        lambda effects: effects["charm_person"].update({"ends_on_damage": "1d4"}),
        lambda effects: effects["charm_person"].update({"ends_on_damage": 1}),
        # 形状表说了算：`buff` 不是这条规则的落点，写进去就是"声明了没人读"。
        lambda effects: effects["bless"].update({"ends_on_damage": True}),
    ],
)
def test_malformed_ends_on_damage_declarations_fail_closed(mutate) -> None:
    with pytest.raises(CombatCatalogError):
        _catalog_with(mutate)
