"""IT-4c C1：脱战侧的到期清扫。

要证明的事只有一件，但它有三个面，缺一面就会写成"事件流说删了、机制没删"：

1. **清扫真的发生**：世界时钟走过 ``expires_at_minute`` 之后，探索的下一次意图
   带着 ``condition.removed``（紧跟 ``intent.submitted``，与战斗侧同口径），
   落盘后条件从角色上消失；
2. **边界是 ``now >= expires``**：少一分钟还在（口径抄错了会早一分钟掉）；
3. **清扫发生在校验与结算之前**：一条已过期的状态不能再影响这一次意图——
   这一条用"不能回血"条件做双向探针，只发事件不做 fork 的实现会在这里红。

本文件不管抗性：C1 的验收只用两个手写的条件就能证完，不依赖任何物品数据。
"""

from __future__ import annotations

from dataclasses import dataclass
from copy import deepcopy

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.exploration.engine import Dnd2024ExplorationEngine
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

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
    runtime.load_bundle("en").entities["item"][_healing()["id"]] = _healing()
    instance = GameInstance(
        game_key=("test", "dnd2024-exploration-expiry", "bot"),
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
    """把世界时钟拨到第 1 天的第 ``minute`` 分钟。"""

    instance.world_state = {"clock": {"day": 1, "minute": minute}}


def _engine(runtime: Dnd2024Runtime) -> Dnd2024ExplorationEngine:
    return Dnd2024ExplorationEngine(runtime.load_bundle("en"), "en")


def _drink(
    engine: Dnd2024ExplorationEngine, instance: GameInstance, *, target: str = "player:gm",
    intent_id: str = "it4c-drink", expected_version: int | None = None,
) -> dict:
    version = (
        int(ruleset_runtime.state(instance).get("version", 0) or 0)
        if expected_version is None else expected_version
    )
    return engine.resolve_intent(instance, {
        "intent_id": intent_id,
        "type": "exploration.activate_item",
        "expected_version": version,
        "submitted_by": "gm",
        "actor_id": "player:gm",
        "target_id": target,
        "item_ref": HEALING,
    }, SequenceRng([]))


def _events(result: dict) -> list[dict]:
    assert result["ok"] is True, result
    return list(result["event_batch"]["events"])


def _removals(result: dict) -> list[dict]:
    return [event for event in _events(result) if event["type"] == "condition.removed"]


def test_a_state_past_its_deadline_is_removed_on_the_next_intent() -> None:
    runtime, instance = _party()
    _carry(instance, "gm", {HEALING: 1})
    _at(instance, 30)
    _conditions(instance, "gm")["mage_armor"] = {
        "duration": "one_hour", "expires_at_minute": 30, "armor_class_minimum": 13,
    }
    engine = _engine(runtime)

    result = _drink(engine, instance)

    events = _events(result)
    # 顺序是契约：ids/清扫紧跟簿记行，效果事件在它后面。
    assert [event["type"] for event in events][:2] == [
        "intent.submitted", "condition.removed",
    ]
    removed = _removals(result)[0]
    assert removed["target_id"] == "player:gm"
    assert removed["condition"] == "mage_armor"
    assert removed["reason"] == "duration expired"

    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    assert "mage_armor" not in _conditions(instance, "gm")


def test_a_minute_before_the_deadline_the_state_is_still_live() -> None:
    """``now >= expires`` 的另一侧：写反了（``>``）这条会绿、上面那条会红。"""

    runtime, instance = _party()
    _carry(instance, "gm", {HEALING: 1})
    _at(instance, 30)
    _conditions(instance, "gm")["mage_armor"] = {
        "duration": "one_hour", "expires_at_minute": 31,
    }
    engine = _engine(runtime)

    result = _drink(engine, instance)

    assert _removals(result) == []
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    assert _conditions(instance, "gm")["mage_armor"]["expires_at_minute"] == 31


@pytest.mark.parametrize(
    ("expires_at", "blocked"),
    [
        # 已过期：清扫让这次结算看不见它，药水应当真的回血（不带 blocked_by）。
        (30, False),
        # 一分钟后才过期：这次结算仍要看得见它，药水被挡住。
        (31, True),
    ],
)
def test_the_sweep_reaches_the_resolution_of_the_same_intent(
    expires_at: int, blocked: bool,
) -> None:
    """只发 ``condition.removed``、不做 fork 的实现会在这条上红。

    探针用的是 ``cannot_regain_hp``：它不改变意图是否合法，只改变治疗效果是否
    被挡——所以它测的正是"这次结算读到的是不是清扫后的状态"。
    """

    runtime, instance = _party()
    _carry(instance, "gm", {HEALING: 1})
    _at(instance, 30)
    _conditions(instance, "gm")["cannot_regain_hp"] = {
        "duration": "one_hour", "expires_at_minute": expires_at,
    }
    engine = _engine(runtime)

    result = _drink(engine, instance)

    healed = [
        event for event in _events(result)
        if event["type"] == "resource.changed" and event.get("resource") == "hp"
    ]
    assert len(healed) == 1
    if blocked:
        assert healed[0]["blocked_by"] == "cannot_regain_hp"
        assert _removals(result) == []
    else:
        assert "blocked_by" not in healed[0]
        assert len(_removals(result)) == 1


def test_a_retry_replays_instead_of_sweeping_a_second_time() -> None:
    """重放在清扫之前：同一条意图再来一次，不能再产出 ``condition.removed``。"""

    runtime, instance = _party()
    _carry(instance, "gm", {HEALING: 1})
    _at(instance, 30)
    _conditions(instance, "gm")["mage_armor"] = {"expires_at_minute": 30}
    engine = _engine(runtime)

    first = _drink(engine, instance)
    assert len(_removals(first)) == 1
    version = int(first["event_batch"]["expected_version"])
    assert engine.apply_batch(instance, first["event_batch"])["applied"] is True

    # 同一条意图（同 intent_id、同 expected_version）再来一次：走 replay 分支。
    replay = _drink(engine, instance, expected_version=version)
    assert replay.get("replayed") is True
    assert [event["type"] for event in replay["events"]] == [
        event["type"] for event in first["events"]
    ]


def test_a_state_with_its_own_expiry_handler_is_not_swept_here() -> None:
    """``superior_defense`` 有自己的两套时限（回合 + 分钟），不归这条清扫管。

    归这里管就会有两处各删一次：第二处是静默 ``pop``，事件流里只留一条。
    """

    runtime, instance = _party()
    _carry(instance, "gm", {HEALING: 1})
    _at(instance, 300)
    _conditions(instance, "gm")["superior_defense"] = {"expires_at_minute": 1}
    engine = _engine(runtime)

    result = _drink(engine, instance)

    assert _removals(result) == []
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    assert "superior_defense" in _conditions(instance, "gm")


def test_an_expired_state_on_a_companion_is_swept_too() -> None:
    """队伍枚举必须覆盖同伴：只扫玩家的实现会把同伴的旧加值带进下一场战斗。"""

    runtime, instance = _party()
    # 必须是副本：与玩家共用一个 dict 的话，两条清扫会命中同一个对象，
    # 用例就分不清"扫到同伴"和"扫到玩家"。
    companion = deepcopy(_canonical(instance, "ally"))
    companion.setdefault("resources", {})["hp"] = 5
    companion.setdefault("conditions", {})["mage_armor"] = {"expires_at_minute": 10}
    party = ruleset_runtime.state(instance).setdefault("party", {"companions": {}})
    party.setdefault("companions", {})["mira"] = {
        "id": "mira", "name": "Mira", "controller": "ai", "active": True,
        "ruleset_character": companion,
    }
    _carry(instance, "gm", {HEALING: 1})
    _at(instance, 30)
    engine = _engine(runtime)

    result = _drink(engine, instance)

    removed = _removals(result)
    assert [event["target_id"] for event in removed] == ["companion:mira"]
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    stored = ruleset_runtime.state(instance)["party"]["companions"]["mira"]
    assert "mage_armor" not in stored["ruleset_character"]["conditions"]
