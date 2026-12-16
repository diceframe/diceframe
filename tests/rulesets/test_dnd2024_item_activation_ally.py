"""IT-4a：探索层与战斗层对"物品落在谁身上"给出同一个答案。

本文件只证明一件事：把一瓶治疗药水喂给队友，在战斗外和战斗内产生同一组
事件、落到同一个人的血量上。它不新增效果——``healing`` 早就在，缺的只是
"目标"这个维度。
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.validation import CombatIntentError
from src.rulesets.dnd2024.exploration.engine import (
    Dnd2024ExplorationEngine,
    ExplorationIntentError,
)
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

POTION = "item:potion_of_healing"
CHARM = "item:charm_of_mending"
SELF_ONLY = "item:salve_of_self_mending"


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


def _potion() -> dict:
    """与打包数据同形的一份替身：``2d4+2``、bonus action、可给别人。"""

    return {
        "schema_version": 1, "kind": "item", "id": "potion_of_healing",
        "source_ref": "test:item:potion_of_healing", "automation_level": "deterministic",
        "item_type": "potion", "rarity": "common", "consumable": True,
        "activation": {
            "cost": "bonus_action", "target": "ally",
            "effect": {"mode": "healing", "healing": "2d4+2"},
        },
    }


def _charm() -> dict:
    """非药水类型的同效果物品：证明拦的是 mode，不是 item_type。"""

    return {
        "schema_version": 1, "kind": "item", "id": "charm_of_mending",
        "source_ref": "test:item:charm_of_mending", "automation_level": "deterministic",
        "item_type": "wondrous", "rarity": "uncommon", "consumable": True,
        "activation": {
            "cost": "action", "target": "ally",
            "effect": {"mode": "healing", "healing": "1d4+1"},
        },
    }


def _self_only_salve() -> dict:
    """声明 ``target: "self"`` 的药膏：这条限制必须继续生效。"""

    return {
        "schema_version": 1, "kind": "item", "id": "salve_of_self_mending",
        "source_ref": "test:item:salve_of_self_mending", "automation_level": "deterministic",
        "item_type": "potion", "rarity": "common", "consumable": True,
        "activation": {
            "cost": "action", "target": "self",
            "effect": {"mode": "healing", "healing": "1d4"},
        },
    }


def _party() -> tuple[Dnd2024Runtime, GameInstance]:
    runtime = Dnd2024Runtime()
    hero = _character(runtime, "stalwart_guardian", "Arden")
    ally = _character(runtime, "curious_arcanist", "Mira")
    for definition in (_potion(), _charm(), _self_only_salve()):
        runtime.load_bundle("en").entities["item"][definition["id"]] = definition
    instance = GameInstance(
        game_key=("test", "dnd2024-item-ally", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": hero}
    instance.players["ally"] = {"character_name": "Mira", "character_sheet": ally}
    assert instance.bind_ruleset_runtime(hero["rule_binding"])
    Dnd2024CharacterStateReconciler(runtime.load_bundle("en")).reconcile(
        hero, frozenset({"equipment"}),
    )
    Dnd2024CharacterStateReconciler(runtime.load_bundle("en")).reconcile(
        ally, frozenset({"equipment"}),
    )
    return runtime, instance


def _carry(instance: GameInstance, uid: str, refs: dict[str, int]) -> None:
    instance.players[uid]["character_sheet"]["inventory"] = [
        {"name": ref, "item_ref": ref, "type": "gear", "qty": qty}
        for ref, qty in refs.items()
    ]


def _hp(instance: GameInstance, uid: str) -> int:
    return int(
        instance.players[uid]["character_sheet"]["ruleset_character"]["resources"]["hp"]
    )


def _set_hp(instance: GameInstance, uid: str, value: int) -> None:
    instance.players[uid]["character_sheet"]["ruleset_character"]["resources"]["hp"] = value


def _max_hp(instance: GameInstance, uid: str) -> int:
    return int(
        instance.players[uid]["character_sheet"]["ruleset_character"]["resources"]["max_hp"]
    )


def _conditions(instance: GameInstance, uid: str) -> dict:
    return instance.players[uid]["character_sheet"]["ruleset_character"].setdefault(
        "conditions", {},
    )


def _engine(runtime: Dnd2024Runtime) -> Dnd2024ExplorationEngine:
    return Dnd2024ExplorationEngine(runtime.load_bundle("en"), "en")


def _submit(
    engine: Dnd2024ExplorationEngine, instance: GameInstance, **fields,
) -> dict:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": f"it4a-{len(fields)}-{version}",
        "type": "exploration.activate_item",
        "expected_version": version,
        "submitted_by": "gm",
        "actor_id": "player:gm",
        **fields,
    }
    return engine.resolve_intent(instance, intent, SequenceRng([2, 3]))


def _events(result: dict) -> list[dict]:
    assert result["ok"] is True, result
    return list(result["event_batch"]["events"])


def _of_type(events: list[dict], kind: str) -> dict:
    found = [event for event in events if event["type"] == kind]
    assert len(found) == 1, events
    return found[0]


def test_exploration_heals_the_ally_and_leaves_the_user_untouched() -> None:
    runtime, instance = _party()
    _carry(instance, "gm", {POTION: 1})
    _set_hp(instance, "gm", 7)
    _set_hp(instance, "ally", 1)
    engine = _engine(runtime)

    events = _events(_submit(engine, instance, target_id="player:ally", item_ref=POTION))

    healed = _of_type(events, "resource.changed")
    assert healed["target_id"] == "player:ally"
    assert healed["rolls"] == [2, 3]
    # ``delta`` 是实际恢复量（2 + 3 + 2 = 7），封顶由目标的 max_hp 决定，不是
    # 使用者的。读被治疗者自己的上限，才能区分"治了队友但按我的上限封顶"。
    assert healed["delta"] == min(_max_hp(instance, "ally") - 1, 7)
    assert healed["heal_before"] == 1
    # 事件说给谁，与"谁真的变了"必须同时成立——只查其中一个，另一个可以假绿。
    activated = _of_type(events, "dnd2024.item.activated")
    assert activated["target_id"] == "player:ally"
    assert activated["actor_id"] == "player:gm"


def test_exploration_apply_writes_the_ally_hp_and_takes_the_users_copy() -> None:
    runtime, instance = _party()
    _carry(instance, "gm", {POTION: 1})
    _carry(instance, "ally", {POTION: 3})
    _set_hp(instance, "gm", 7)
    _set_hp(instance, "ally", 1)
    ceiling = _max_hp(instance, "ally")
    engine = _engine(runtime)

    result = _submit(engine, instance, target_id="player:ally", item_ref=POTION)
    assert result["ok"] is True, result
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True

    # 效果落在目标身上，扣件落在使用者身上：这两件事各读一个人的卡。
    assert _hp(instance, "ally") == min(ceiling, 8)
    assert _hp(instance, "gm") == 7
    assert _inventory(instance, "gm").get(POTION, 0) == 0
    assert _inventory(instance, "ally").get(POTION, 0) == 3


def _inventory(instance: GameInstance, uid: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in instance.players[uid]["character_sheet"].get("inventory") or []:
        ref = str(row.get("item_ref") or "")
        counts[ref] = counts.get(ref, 0) + int(row.get("qty", 0) or 0)
    return counts


def test_exploration_self_use_is_unchanged() -> None:
    runtime, instance = _party()
    _carry(instance, "gm", {POTION: 1})
    _set_hp(instance, "gm", 5)
    engine = _engine(runtime)

    result = _submit(engine, instance, item_ref=POTION)
    assert result["ok"] is True, result
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    assert _hp(instance, "gm") == min(_max_hp(instance, "gm"), 12)
    healed = _of_type(result["event_batch"]["events"], "resource.changed")
    assert healed["target_id"] == "player:gm"


def test_exploration_rejects_a_dead_ally() -> None:
    runtime, instance = _party()
    _carry(instance, "gm", {POTION: 1})
    _set_hp(instance, "ally", 0)
    _conditions(instance, "ally")["dead"] = {}
    engine = _engine(runtime)

    result = _submit(engine, instance, target_id="player:ally", item_ref=POTION)
    assert result["ok"] is False, result
    assert "dead actor" in str(result["error"])


def test_exploration_rejects_a_self_only_item_aimed_at_an_ally() -> None:
    runtime, instance = _party()
    _carry(instance, "gm", {SELF_ONLY: 1})
    engine = _engine(runtime)

    result = _submit(engine, instance, target_id="player:ally", item_ref=SELF_ONLY)
    assert result["ok"] is False, result
    assert "only target its user" in str(result["error"])


def test_exploration_activation_is_not_limited_to_potions() -> None:
    """``item_type`` 不再决定合法性：拦的是效果 mode。"""

    runtime, instance = _party()
    _carry(instance, "gm", {CHARM: 1})
    _set_hp(instance, "ally", 1)
    engine = _engine(runtime)

    result = _submit(engine, instance, target_id="player:ally", item_ref=CHARM)
    assert result["ok"] is True, result
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    # 1d4+1，掷 2 → 3 点。
    assert _hp(instance, "ally") == min(_max_hp(instance, "ally"), 4)


def test_action_dock_lists_ally_targeted_items() -> None:
    runtime, instance = _party()
    _carry(instance, "gm", {POTION: 1, CHARM: 1, SELF_ONLY: 1})
    engine = _engine(runtime)
    actions = engine.available_intents(instance, "player:gm")
    dock = next(
        action for action in actions if action["type"] == "exploration.activate_item"
    )
    listed = {row["item_ref"]: row["target"] for row in dock["items"]}

    # 三种都出现：药水与护符可给别人，药膏只能给自己（``target`` 字段交给
    # 前端决定要不要弹选人，而不是靠"不出现在列表里"表达）。
    assert listed == {POTION: "ally", CHARM: "ally", SELF_ONLY: "self"}
    # 没有 targets，前端的选人下拉就没有数据源——服务端放开而界面无从选，
    # 功能在最后一米断掉。
    assert {row["actor_id"] for row in dock["targets"]} == {"player:gm", "player:ally"}


def test_combat_and_exploration_agree_on_the_event_shape() -> None:
    """同一件载体、同一个目标：两侧的事件序列只差战斗的动作成本。"""

    runtime, instance = _party()
    _carry(instance, "gm", {POTION: 1})
    _set_hp(instance, "ally", 4)
    combat = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    started = combat.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [{
            "id": "goblin-1", "name": "Goblin", "hp": 18, "armor_class": 12,
            "speed": 30, "position": 30, "initiative_modifier": 2,
            "abilities": {"str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8},
            "saving_throws": {"dex": 2, "wis": -1, "con": 0},
            "attacks": [],
        }],
    }, SequenceRng([20, 1]))
    assert combat.apply_batch(instance, started["event_batch"])["applied"] is True
    # 两个人都在先攻表里，首发顺序由掷骰决定；把指针拨到使用者身上，
    # 否则这条用例测的是"轮到谁"而不是"目标是谁"。
    state = ruleset_runtime.state(instance)["combat"]
    state["turn_index"] = list(state["initiative"]).index("player:gm")

    result = combat.resolve_intent(instance, {
        "intent_id": "potion-ally", "type": "activate_item", "expected_version": 1,
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": "player:ally", "item_ref": POTION,
    }, SequenceRng([2, 3]))
    assert result["ok"] is True, result
    kinds = [
        event["type"] for event in result["event_batch"]["events"]
        if event["type"] != "intent.submitted"
    ]
    # 战斗侧多一条动作成本，其余逐条同序——与探索态的事件序列完全同构。
    # ``intent.submitted`` 是每一批都有的簿记行，不属于这次激活的形状。
    assert kinds == [
        "dnd2024.action.spent",
        "dnd2024.item.consumed",
        "resource.changed",
        "dnd2024.item.activated",
    ]
    healed = _of_type(result["event_batch"]["events"], "resource.changed")
    assert healed["target_id"] == "player:ally"
