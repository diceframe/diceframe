"""IT-4c C2：物品的限时抗性（抗性药水）。

要证明的三件事：

1. 声明 → 事件：``activation.effect`` 的 ``resistance`` 轴产出 ``condition.applied``，
   meta 同时带"抗什么"（``resist_damage_types``）与"抗到哪一分钟"
   （``expires_at_minute``）；
2. 事件 → 机制：那条 meta 真的让 ``_resist_damage`` 减半一次，且**不改消费方**
   ——本片没有第六个抗性来源；
3. 到期 → 失效：世界时钟走过一小时后，脱战的清扫把条件删掉，同一场战斗的伤害
   不再减半（C1 与 C2 在这里接上）。
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.engine.world_events import advance_world_time
from src.engine.world_state import clock_from_minutes, ensure_world_state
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
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

RESISTANCE = "item:potion_of_fire_resistance"
HEALING = "item:potion_of_healing"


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


def _resistance() -> dict:
    """与打包数据同形的一份替身（内容文件另有断言，见 test_the_packaged_item）。"""

    return {
        "schema_version": 1, "kind": "item", "id": "potion_of_fire_resistance",
        "source_ref": "test:item:potion_of_fire_resistance",
        "automation_level": "deterministic", "item_type": "potion",
        "rarity": "uncommon", "consumable": True,
        "activation": {
            "cost": "bonus_action", "target": "self",
            "effect": {
                "mode": "resistance", "resistance": "fire", "duration_minutes": 60,
            },
        },
    }


def _healing() -> dict:
    return {
        "schema_version": 1, "kind": "item", "id": "potion_of_healing",
        "source_ref": "test:item:potion_of_healing", "automation_level": "deterministic",
        "item_type": "potion", "rarity": "common", "consumable": True,
        "activation": {
            "cost": "bonus_action", "target": "ally",
            "effect": {"mode": "healing", "healing": "2d4+2"},
        },
    }


def _party() -> tuple[Dnd2024Runtime, GameInstance]:
    runtime = Dnd2024Runtime()
    hero = _character(runtime, "stalwart_guardian", "Arden")
    ally = _character(runtime, "curious_arcanist", "Mira")
    entities = runtime.load_bundle("en").entities
    entities["item"][_resistance()["id"]] = _resistance()
    entities["item"][_healing()["id"]] = _healing()
    instance = GameInstance(
        game_key=("test", "dnd2024-item-resistance", "bot"),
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


def _canonical(instance: GameInstance, uid: str) -> dict:
    return instance.players[uid]["character_sheet"]["ruleset_character"]


def _conditions(instance: GameInstance, uid: str) -> dict:
    return _canonical(instance, uid).setdefault("conditions", {})


def _at(instance: GameInstance, minute: int) -> None:
    """把世界时钟拨到第 1 天的第 ``minute`` 分钟。

    必须是**完整**的世界状态容器：``advance_world_time`` 会校验 schema，
    只塞一个 ``{"clock": ...}`` 会被判 malformed（那正是我们想要的 fail-closed）。
    """

    state = ensure_world_state(None)
    state["clock"] = clock_from_minutes(minute)
    instance.world_state = state


def _exploration(runtime: Dnd2024Runtime) -> Dnd2024ExplorationEngine:
    return Dnd2024ExplorationEngine(runtime.load_bundle("en"), "en")


def _activate(
    engine: Dnd2024ExplorationEngine, instance: GameInstance, item_ref: str, *,
    intent_id: str = "it4c-activate", target: str = "player:gm",
) -> dict:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    return engine.resolve_intent(instance, {
        "intent_id": intent_id,
        "type": "exploration.activate_item",
        "expected_version": version,
        "submitted_by": "gm",
        "actor_id": "player:gm",
        "target_id": target,
        "item_ref": item_ref,
    }, SequenceRng([]))


def _applied(engine: Dnd2024ExplorationEngine, instance: GameInstance, result: dict) -> None:
    assert result["ok"] is True, result
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True


def _start_combat(
    engine: Dnd2024CombatEngine, instance: GameInstance,
) -> dict:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    return engine.resolve_intent(instance, {
        "intent_id": "start-it4c", "type": "combat.start",
        "expected_version": version, "submitted_by": "gm",
        "enemies": [{
            "id": "goblin-1", "name": "Goblin", "hp": 18, "armor_class": 12,
            "speed": 30, "position": 5, "initiative_modifier": 2,
            "abilities": {"str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8},
            "saving_throws": {"dex": 2, "wis": -1, "con": 0},
            "attacks": [{
                "id": "brand", "name": "Burning Brand", "attack_bonus": 4,
                "damage": "1d6+2", "damage_type": "fire", "range": 5,
            }],
        }],
    }, SequenceRng([20, 1]))


def _enemy_hit(
    engine: Dnd2024CombatEngine, instance: GameInstance,
) -> dict:
    """让火把哥布林砍玩家一刀，返回那条伤害事件（掷骰固定）。"""

    state = ruleset_runtime.state(instance)["combat"]
    state["turn_index"] = list(state["initiative"]).index("enemy:goblin-1")
    result = engine.resolve_intent(instance, {
        "intent_id": "brand-1", "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:goblin-1",
        "target_id": "player:gm", "attack_id": "brand",
    }, SequenceRng([15, 4]))
    assert result["ok"] is True, result
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    damage = [
        event for event in result["event_batch"]["events"]
        if event["type"] == "resource.changed" and event.get("damage_type") == "fire"
    ]
    assert len(damage) == 1, result["event_batch"]["events"]
    return damage[0]


def test_drinking_in_exploration_stamps_a_timed_resistance() -> None:
    runtime, instance = _party()
    _carry(instance, "gm", {RESISTANCE: 1})
    _at(instance, 30)
    engine = _exploration(runtime)

    result = _activate(engine, instance, RESISTANCE)

    kinds = [
        event["type"] for event in result["event_batch"]["events"]
        if event["type"] != "intent.submitted"
    ]
    assert kinds == [
        "dnd2024.item.consumed", "condition.applied", "dnd2024.item.activated",
    ]
    applied = next(
        event for event in result["event_batch"]["events"]
        if event["type"] == "condition.applied"
    )
    # 键序逐字断言：读者按顺序读这条事件（见 test_dnd2024_effect_event_key_order）。
    assert list(applied) == [
        "type", "target_id", "condition", "duration_minutes",
        "expires_at_minute", "resist_damage_types", "source_actor_id", "item_ref",
    ]
    assert applied["condition"] == "resistance_fire"
    assert applied["expires_at_minute"] == 90
    assert applied["resist_damage_types"] == ["fire"]
    assert applied["source_actor_id"] == "player:gm"

    _applied(engine, instance, result)
    stored = _conditions(instance, "gm")["resistance_fire"]
    assert stored["expires_at_minute"] == 90
    assert stored["resist_damage_types"] == ["fire"]


@pytest.mark.parametrize("sipped", [False, True])
def test_the_stamped_resistance_halves_fire_damage_once(sipped: bool) -> None:
    """两侧都要断：不喝是全伤、喝了正好一半，且事件指名来源。"""

    runtime, instance = _party()
    _carry(instance, "gm", {RESISTANCE: 1})
    _at(instance, 30)
    exploration = _exploration(runtime)
    if sipped:
        _applied(exploration, instance, _activate(exploration, instance, RESISTANCE))

    combat = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    started = _start_combat(combat, instance)
    assert combat.apply_batch(instance, started["event_batch"])["applied"] is True
    damage = _enemy_hit(combat, instance)

    # 1d6+2 掷 4 → 6 点火焰伤害；抗性只减半一次。
    assert damage["amount"] == (3 if sipped else 6)
    assert damage["delta"] == -damage["amount"]
    if sipped:
        assert damage["resisted"] is True
        assert damage["resistance"] == "resistance_fire"
    else:
        assert "resistance" not in damage


def test_the_hour_running_out_stops_the_halving() -> None:
    """C1 与 C2 的接缝：清扫之后，同一场战斗的伤害不再减半。"""

    runtime, instance = _party()
    _carry(instance, "gm", {RESISTANCE: 1, HEALING: 1})
    _at(instance, 30)
    exploration = _exploration(runtime)
    _applied(exploration, instance, _activate(exploration, instance, RESISTANCE))
    assert "resistance_fire" in _conditions(instance, "gm")

    advance_world_time(instance, 60)
    # 任意一条脱战意图都会把过期的状态扫掉；用第二瓶药当触发器。
    _applied(
        exploration, instance,
        _activate(exploration, instance, HEALING, intent_id="it4c-trigger"),
    )
    assert "resistance_fire" not in _conditions(instance, "gm")

    combat = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    started = _start_combat(combat, instance)
    assert combat.apply_batch(instance, started["event_batch"])["applied"] is True
    damage = _enemy_hit(combat, instance)
    assert damage["amount"] == 6
    assert "resistance" not in damage


def test_drinking_again_refreshes_instead_of_stacking() -> None:
    runtime, instance = _party()
    _carry(instance, "gm", {RESISTANCE: 2})
    _at(instance, 30)
    engine = _exploration(runtime)
    _applied(engine, instance, _activate(engine, instance, RESISTANCE, intent_id="sip-1"))

    advance_world_time(instance, 10)
    _applied(engine, instance, _activate(engine, instance, RESISTANCE, intent_id="sip-2"))

    conditions = _conditions(instance, "gm")
    assert list(conditions) == ["resistance_fire"]
    assert conditions["resistance_fire"]["expires_at_minute"] == 100


def test_combat_activation_produces_the_same_event() -> None:
    """两引擎同一工厂：战斗内喝出来的条件与脱战逐字同形（只多一条动作成本）。"""

    runtime, instance = _party()
    _carry(instance, "gm", {RESISTANCE: 1})
    _at(instance, 30)
    combat = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    started = _start_combat(combat, instance)
    assert combat.apply_batch(instance, started["event_batch"])["applied"] is True
    state = ruleset_runtime.state(instance)["combat"]
    state["turn_index"] = list(state["initiative"]).index("player:gm")

    result = combat.resolve_intent(instance, {
        "intent_id": "drink-in-combat", "type": "activate_item",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": "player:gm", "item_ref": RESISTANCE,
    }, SequenceRng([]))

    assert result["ok"] is True, result
    applied = [
        event for event in result["event_batch"]["events"]
        if event["type"] == "condition.applied"
    ]
    assert len(applied) == 1
    assert list(applied[0]) == [
        "type", "target_id", "condition", "duration_minutes",
        "expires_at_minute", "resist_damage_types", "source_actor_id", "item_ref",
    ]
    assert applied[0]["expires_at_minute"] == 90


@pytest.mark.parametrize(
    ("effect", "reason"),
    [
        # 只给类型不给时长：读的一方就得替数据编一个"多久"。
        ({"mode": "resistance", "resistance": "fire"}, "duration_minutes"),
        # 两轴同给：同一件物品既是回血又是抗性，读的一方必须猜。
        (
            {"mode": "resistance", "resistance": "fire", "duration_minutes": 60,
             "healing": "1d4"},
            "payload",
        ),
        # 类型不在伤害类型表里：静默无效比拒绝更糟。
        (
            {"mode": "resistance", "resistance": "holy", "duration_minutes": 60},
            "damage type",
        ),
        # 时长为 0 或布尔：都不是"可持续的分钟数"。
        (
            {"mode": "resistance", "resistance": "fire", "duration_minutes": True},
            "duration_minutes",
        ),
    ],
)
def test_a_half_declared_resistance_is_refused(effect: dict, reason: str) -> None:
    item = deepcopy(_resistance())
    item["activation"]["effect"] = effect
    with pytest.raises(ItemActivationError) as caught:
        validate_activation_declaration(item)
    assert reason in str(caught.value)


def test_the_potion_is_offered_in_the_exploration_action_dock() -> None:
    """``_SUPPORTED_ACTIVATION_MODES`` 漏加 ``resistance`` 时，物品会从动作坞消失。

    卡面数据全对、事件形状全对，玩家却点不到——这类"少一个白名单"只能由
    枚举入口的用例抓到，直接提交意图的用例一律绕过它。
    """

    runtime, instance = _party()
    _carry(instance, "gm", {RESISTANCE: 1})
    engine = _exploration(runtime)

    offered = next(
        action for action in engine.available_intents(instance, "gm")
        if action["type"] == "exploration.activate_item"
    )
    refs = [row["item_ref"] for row in offered["items"]]
    assert refs == [RESISTANCE]
    assert offered["targets"], "自饮物品也要有目标列表，否则前端无从渲染"


def test_the_packaged_item_declares_an_hour_of_fire_resistance() -> None:
    """数据文件本身：非普通、可消耗、自饮、60 分钟火焰抗性。"""

    runtime = Dnd2024Runtime()
    bundle = runtime.load_bundle("en")
    item = bundle.get("item", "potion_of_fire_resistance")
    assert item["rarity"] == "uncommon"
    assert item["consumable"] is True
    declaration = validate_activation_declaration(item)
    assert declaration is not None
    assert declaration["target"] == "self"
    assert declaration["effect"] == {
        "mode": "resistance", "resistance": "fire", "duration_minutes": 60,
    }
