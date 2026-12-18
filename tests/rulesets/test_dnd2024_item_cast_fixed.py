"""IT-8：物品自带的固定 DC / 攻击加值（``activation.cast_fixed``）。

SRD 的魔杖、魔环、卷轴写的是"save DC 13 / +5 to hit"：这两个数是**物品的**，
不是施法者的法术豁免 DC 与法术攻击加值。这一片钉住四件事：

1. 数据形状只准住在带 ``spells`` 的激活里，键与取值范围都封闭；
2. 结算时固定值替代施法者自己的数值，并在事件里标明来源是 ``item``；
3. 施法者的 Innate Sorcery 不给物品固定值 +1，也不会被写回角色视图；
4. 动作坞把 ``cast_fixed`` 透给前端，玩家能看到"这一条的 DC/加值来自物品"。
"""

from __future__ import annotations

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.item_cast import item_caster_view
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    normalise_cast_fixed,
    validate_activation_declaration,
)
from tests.rulesets.test_dnd2024_item_embedded_spell import (
    SequenceRng,
    _applied,
    _carry,
    _event,
    _in_combat,
    _party,
)

DC_ITEM = "item:test_wand_fixed_dc"
ATTACK_ITEM = "item:test_rod_fixed_attack"


def _install(runtime, definition: dict) -> str:
    runtime.load_bundle("en").entities["item"][definition["id"]] = definition
    return f"item:{definition['id']}"


def _fixed_item(item_id: str, spell: str, cast_fixed: dict) -> dict:
    return {
        "schema_version": 1, "kind": "item", "id": item_id,
        "source_ref": f"test:item:{item_id}", "automation_level": "deterministic",
        "item_type": "wand", "rarity": "uncommon",
        "activation": {
            "cost": "action",
            "spells": [{"spell": spell, "charge_cost": 0}],
            "cast_fixed": cast_fixed,
        },
    }


def _activate(combat, instance, spell: str, item_ref: str, rng: SequenceRng) -> dict:
    from src.engine.modules import ruleset_runtime

    return combat.resolve_intent(instance, {
        "intent_id": f"fixed-{spell}", "type": "activate_item",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": "enemy:goblin-1", "item_ref": item_ref, "spell": spell,
    }, rng)


def _dock_row(combat, instance, item_ref: str) -> dict | None:
    for action in combat.available_intents(instance, "gm"):
        if action["type"] != "activate_item":
            continue
        for row in action["items"]:
            if row["item_ref"] == item_ref:
                return row
    return None


# --------------------------------------------------------------------------
# 1. 数据形状
# --------------------------------------------------------------------------

def test_cast_fixed_is_accepted_on_a_spell_activation() -> None:
    declaration = validate_activation_declaration({"activation": {
        "cost": "action",
        "spells": [{"spell": "hold_monster", "charge_cost": 0}],
        "cast_fixed": {"save_dc": 13, "attack_bonus": 5},
    }})

    assert declaration is not None
    assert declaration["cast_fixed"] == {"save_dc": 13, "attack_bonus": 5}


def test_cast_fixed_without_spells_is_refused() -> None:
    with pytest.raises(ItemActivationError, match="cast_fixed requires spells"):
        validate_activation_declaration({"activation": {
            "cost": "action", "target": "self",
            "effect": {"mode": "healing", "healing": "2d4+2"},
            "cast_fixed": {"save_dc": 13},
        }})


@pytest.mark.parametrize("raw", [
    {},
    {"save_dc": 0},
    {"save_dc": 31},
    {"save_dc": True},
    {"save_dc": 13.0},
    {"attack_bonus": -1},
    {"attack_bonus": 16},
    {"save_dc": 13, "area": 2},
])
def test_cast_fixed_rejects_bad_shapes(raw) -> None:
    with pytest.raises(ItemActivationError):
        normalise_cast_fixed(raw)


# --------------------------------------------------------------------------
# 2. 结算：数字来自物品，不是施法者
# --------------------------------------------------------------------------

def test_fixed_dc_replaces_the_casters_spell_dc_and_names_its_source() -> None:
    runtime, instance = _party()
    _install(runtime, _fixed_item("test_wand_fixed_dc", "hold_monster", {"save_dc": 13}))
    _carry(runtime, instance, "gm", {DC_ITEM: 1})
    combat = _in_combat(runtime, instance)

    result = _activate(combat, instance, "hold_monster", DC_ITEM, SequenceRng([1]))
    _applied(combat, instance, result)

    save = next(
        event for event in result["event_batch"]["events"]
        if event.get("type") == "check.resolved" and event.get("kind") == "saving_throw"
    )
    assert save["target"] == 13
    assert save["dc_source"] == "item"
    # 这条豁免来自物品，不是 Innate Sorcery 的 +1：不该带那两枚对账键。
    assert "innate_sorcery" not in save


def test_fixed_attack_bonus_replaces_the_casters_spell_attack_bonus() -> None:
    runtime, instance = _party()
    _install(runtime, _fixed_item("test_rod_fixed_attack", "guiding_bolt", {"attack_bonus": 5}))
    _carry(runtime, instance, "gm", {ATTACK_ITEM: 1})
    combat = _in_combat(runtime, instance)

    result = _activate(
        combat, instance, "guiding_bolt", ATTACK_ITEM,
        SequenceRng([10, 1, 1, 1, 1]),
    )
    _applied(combat, instance, result)

    attack = _event(result, "check.resolved")
    assert attack["kind"] == "spell_attack"
    assert attack["modifier"] == 5
    assert attack["modifier_source"] == "item"


def test_an_area_cast_settles_with_the_fixed_dc() -> None:
    """区域路径共享 ``cast_fixed``：区域豁免的 DC 不是施法者自己的。"""

    runtime, instance = _party()
    combat = _in_combat(runtime, instance)
    state = ruleset_runtime.state(instance)["combat"]
    events = combat._spell_events(
        instance, state,
        {"actor_id": "player:gm", "spell_ref": "spell:thunderwave",
         "slot_level": 1, "target_ids": []},
        SequenceRng([1, 1, 1]), pay_cost=False, cast_fixed={"save_dc": 13},
    )

    saves = [
        event for event in events
        if event.get("type") == "check.resolved"
        and event.get("kind") == "saving_throw"
    ]
    assert saves and all(event["target"] == 13 for event in saves)


def test_item_caster_view_does_not_stack_caster_numbers_or_innate_sorcery() -> None:
    actor = {
        "spell_save_dc": 17,
        "spell_attack_bonus": 9,
        "conditions": {"innate_sorcery": {"rounds": 10}, "bless": {}},
    }

    view = item_caster_view(actor, {"save_dc": 13, "attack_bonus": 5})

    assert view["spell_save_dc"] == 13
    assert view["spell_attack_bonus"] == 5
    assert "innate_sorcery" not in view["conditions"]
    assert "bless" in view["conditions"]
    # 不改写原 actor 视图
    assert actor["spell_save_dc"] == 17
    assert actor["spell_attack_bonus"] == 9
    assert "innate_sorcery" in actor["conditions"]


# --------------------------------------------------------------------------
# 3. 动作坞透出来源
# --------------------------------------------------------------------------

def test_the_dock_row_exposes_cast_fixed_for_each_offered_spell() -> None:
    runtime, instance = _party()
    _install(runtime, _fixed_item("test_wand_fixed_dc", "hold_monster", {"save_dc": 13}))
    _carry(runtime, instance, "gm", {DC_ITEM: 1})
    combat = _in_combat(runtime, instance)

    row = _dock_row(combat, instance, DC_ITEM)

    assert row is not None
    assert [entry["spell"] for entry in row["spells"]] == ["hold_monster"]
    assert row["spells"][0]["cast_fixed"] == {"save_dc": 13}
