"""IT-4b：物品激活的 ``temp_hp`` 轴，以及探索层对它的归约。

本文件证明三件事：

1. 一件"给临时生命值"的物品在两个引擎产生**同一形状**的 ``resource.changed``
   事件（``resource: "temp_hp"``）；
2. 落盘后 ``resources.temp_hp`` 变了而 ``resources.hp`` **没变**——这是本片
   真正的修复：探索层的归约此前只读 ``delta``、不看 ``resource``，同一条事件
   会被当成回血直接加进 hp；
3. 已有临时生命值更高时保留原值（``max`` 语义，与 ``combat/reducer_health``
   同口径）。
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.exploration.engine import Dnd2024ExplorationEngine
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_activation_declaration,
)
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.resting import Dnd2024RestEngine
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

HEROISM = "item:potion_of_heroism"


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


def _heroism() -> dict:
    """与打包数据同形的一份替身：flat 10、bonus action、可给别人。"""

    return {
        "schema_version": 1, "kind": "item", "id": "potion_of_heroism",
        "source_ref": "test:item:potion_of_heroism", "automation_level": "guided",
        "item_type": "potion", "rarity": "rare", "consumable": True,
        "guided_choice": "player: after drinking, track the 1-hour Bless by hand",
        "activation": {
            "cost": "bonus_action", "target": "ally",
            "effect": {"mode": "temp_hp", "temp_hp": 10},
        },
    }


def _party() -> tuple[Dnd2024Runtime, GameInstance]:
    runtime = Dnd2024Runtime()
    hero = _character(runtime, "stalwart_guardian", "Arden")
    ally = _character(runtime, "curious_arcanist", "Mira")
    runtime.load_bundle("en").entities["item"][_heroism()["id"]] = _heroism()
    instance = GameInstance(
        game_key=("test", "dnd2024-item-temp-hp", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": hero}
    instance.players["ally"] = {"character_name": "Mira", "character_sheet": ally}
    assert instance.bind_ruleset_runtime(hero["rule_binding"])
    reconciler = Dnd2024CharacterStateReconciler(runtime.load_bundle("en"))
    reconciler.reconcile(hero, frozenset({"equipment"}))
    reconciler.reconcile(ally, frozenset({"equipment"}))
    return runtime, instance


def _carry(instance: GameInstance, uid: str, refs: dict[str, int]) -> None:
    instance.players[uid]["character_sheet"]["inventory"] = [
        {"name": ref, "item_ref": ref, "type": "gear", "qty": qty}
        for ref, qty in refs.items()
    ]


def _resources(instance: GameInstance, uid: str) -> dict:
    return instance.players[uid]["character_sheet"]["ruleset_character"]["resources"]


def _engine(runtime: Dnd2024Runtime) -> Dnd2024ExplorationEngine:
    return Dnd2024ExplorationEngine(runtime.load_bundle("en"), "en")


def _submit(
    engine: Dnd2024ExplorationEngine, instance: GameInstance, **fields,
) -> dict:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": f"it4b-{len(fields)}-{version}",
        "type": "exploration.activate_item",
        "expected_version": version,
        "submitted_by": "gm",
        "actor_id": "player:gm",
        **fields,
    }
    return engine.resolve_intent(instance, intent, SequenceRng([]))


def _events(result: dict) -> list[dict]:
    assert result["ok"] is True, result
    return list(result["event_batch"]["events"])


def _of_type(events: list[dict], kind: str) -> dict:
    found = [event for event in events if event["type"] == kind]
    assert len(found) == 1, events
    return found[0]


def _kinds(result: dict) -> list[str]:
    # ``intent.submitted`` 是每批都有的簿记行，不属于这次激活的形状。
    return [
        event["type"] for event in _events(result)
        if event["type"] != "intent.submitted"
    ]


def test_exploration_grants_temp_hp_without_touching_hp() -> None:
    runtime, instance = _party()
    _carry(instance, "gm", {HEROISM: 1})
    _resources(instance, "gm")["hp"] = 7
    _resources(instance, "ally")["hp"] = 4
    engine = _engine(runtime)

    result = _submit(engine, instance, target_id="player:ally", item_ref=HEROISM)
    assert _kinds(result) == [
        "dnd2024.item.consumed",
        "resource.changed",
        "dnd2024.item.activated",
    ]
    changed = _of_type(result["event_batch"]["events"], "resource.changed")
    # 逐字形状与战斗侧 ``spell_resolution`` / ``hit_resolution`` 的临时生命值事件
    # 一致：``resource`` 是判别键，``delta`` 与 ``amount`` 同值，``rolls`` 是空
    # 数组而不是省掉的键。
    assert changed["resource"] == "temp_hp"
    assert changed["target_id"] == "player:ally"
    assert changed["amount"] == 10
    assert changed["delta"] == 10
    assert changed["rolls"] == []
    assert changed["source_actor_id"] == "player:gm"

    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    # 这才是重点：临时生命值不是治疗。hp 一动，归约就把 ``delta`` 当回血了。
    assert _resources(instance, "ally")["temp_hp"] == 10
    assert _resources(instance, "ally")["hp"] == 4
    assert _resources(instance, "gm")["hp"] == 7


@pytest.mark.parametrize(
    ("existing", "expected"),
    [
        # 已有更高的一层：保留原值。写成覆盖的话这里是 10。
        (15, 15),
        # 已有更低的一层：新值盖过它。写成取小的话这里是 3。
        (3, 10),
    ],
)
def test_a_second_grant_keeps_the_higher_value(
    existing: int, expected: int,
) -> None:
    """两个方向都要测，否则 ``max`` 与"覆盖"在某一边给出同一个答案。

    只测"从 0 开始"的话，``max``、覆盖、取大三种写法全部得 10，删掉分支照样绿。
    """

    runtime, instance = _party()
    _carry(instance, "gm", {HEROISM: 1})
    _resources(instance, "ally")["temp_hp"] = existing
    engine = _engine(runtime)

    result = _submit(engine, instance, target_id="player:ally", item_ref=HEROISM)
    assert result["ok"] is True, result
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    assert _resources(instance, "ally")["temp_hp"] == expected


def test_combat_grants_temp_hp_on_the_ally() -> None:
    runtime, instance = _party()
    _carry(instance, "gm", {HEROISM: 1})
    _resources(instance, "ally")["hp"] = 4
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
    state = ruleset_runtime.state(instance)["combat"]
    state["turn_index"] = list(state["initiative"]).index("player:gm")

    result = combat.resolve_intent(instance, {
        "intent_id": "heroism-ally", "type": "activate_item", "expected_version": 1,
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": "player:ally", "item_ref": HEROISM,
    }, SequenceRng([]))
    assert result["ok"] is True, result
    kinds = [
        event["type"] for event in result["event_batch"]["events"]
        if event["type"] != "intent.submitted"
    ]
    # 与探索态同一序，只多一条动作成本。
    assert kinds == [
        "dnd2024.action.spent",
        "dnd2024.item.consumed",
        "resource.changed",
        "dnd2024.item.activated",
    ]
    changed = _of_type(result["event_batch"]["events"], "resource.changed")
    assert changed["resource"] == "temp_hp"
    assert changed["amount"] == 10
    assert changed["target_id"] == "player:ally"

    assert combat.apply_batch(instance, result["event_batch"])["applied"] is True
    assert _resources(instance, "ally")["temp_hp"] == 10
    assert _resources(instance, "ally")["hp"] == 4


def test_a_long_rest_takes_the_temporary_hp_away() -> None:
    """脱战没有时钟，长休是这件物品唯一的到期点（债 6）。

    这条用例存在的理由不是"长休该清临时生命值"（那件事在
    ``resting/engine.py`` 里早就写好了），而是证明**本片授予的那 10 点走的是
    同一条资源键**：写错键名（比如 ``temp_hp_max``）时前一条用例照样绿，
    长休却什么都清不掉。
    """

    runtime, instance = _party()
    _carry(instance, "gm", {HEROISM: 1})
    engine = _engine(runtime)
    result = _submit(engine, instance, target_id="player:ally", item_ref=HEROISM)
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    assert _resources(instance, "ally")["temp_hp"] == 10

    rest = Dnd2024RestEngine(runtime.load_bundle("en"))
    character = instance.players["ally"]["character_sheet"]["ruleset_character"]
    rested = rest.complete_long_rest(character)

    assert rested["character"]["resources"]["temp_hp"] == 0
    assert {"type": "lose_temp_hp", "before": 10} in rested["events"]


def test_the_action_dock_offers_the_item_and_reports_temp_hp() -> None:
    """动作坞里既要有这件物品，也要有目标身上的临时生命值。

    服务端记了账而界面读不到，玩家看到的就是"喝了药但数字没变"。
    """

    runtime, instance = _party()
    _carry(instance, "gm", {HEROISM: 1})
    _resources(instance, "ally")["temp_hp"] = 6
    engine = _engine(runtime)

    actions = engine.available_intents(instance, "player:gm")
    dock = next(
        action for action in actions if action["type"] == "exploration.activate_item"
    )
    assert [row["item_ref"] for row in dock["items"]] == [HEROISM]
    targets = {row["actor_id"]: row for row in dock["targets"]}
    assert targets["player:ally"]["temp_hp"] == 6
    assert targets["player:gm"]["temp_hp"] == 0


@pytest.mark.parametrize(
    "effect",
    [
        # 两轴同给：两个来源都会写一条 resource.changed，读的一侧只能挑一个。
        {"mode": "healing", "healing": "2d4+2", "temp_hp": 10},
        {"mode": "temp_hp", "temp_hp": 10, "healing": "1d4"},
        # mode 与载荷对不上。
        {"mode": "healing", "temp_hp": 10},
        {"mode": "temp_hp"},
        # 临时生命值不可能是 0 或负数，也不是骰子公式。
        {"mode": "temp_hp", "temp_hp": 0},
        {"mode": "temp_hp", "temp_hp": -5},
        {"mode": "temp_hp", "temp_hp": True},
        {"mode": "temp_hp", "temp_hp": "10"},
        # 未知 mode 仍然 fail closed。
        {"mode": "resistance", "temp_hp": 10},
    ],
)
def test_ambiguous_effect_declarations_fail_at_load(effect: dict) -> None:
    item = {
        "kind": "item", "item_type": "potion",
        "activation": {"cost": "bonus_action", "target": "ally", "effect": effect},
    }
    with pytest.raises(ItemActivationError):
        validate_activation_declaration(item)


def test_a_clean_temp_hp_declaration_normalises_to_one_axis() -> None:
    item = {
        "kind": "item", "item_type": "potion",
        "activation": {
            "cost": "bonus_action", "target": "ally",
            "effect": {"mode": "temp_hp", "temp_hp": 10},
        },
    }
    assert validate_activation_declaration(item) == {
        "cost": "bonus_action",
        "target": "ally",
        "effect": {"mode": "temp_hp", "temp_hp": 10},
        "charge_cost": None,
    }
