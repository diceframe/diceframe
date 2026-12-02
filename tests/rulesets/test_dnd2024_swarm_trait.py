"""S0-MM10C：群体（Swarm）——共享格子，且不能回血。"""

from __future__ import annotations

from dataclasses import dataclass

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

BOARD = {
    "id": "scene:crypt", "width": 10, "height": 8, "cell_size": 5,
    "distance_metric": "dnd2024", "walls": [],
}


@dataclass
class SequenceRng:
    values: list[int]

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum
        return value


def _instance() -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-swarm", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian")
    first = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Arden"},
    )
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()), instance


def _enemy(enemy_id: str, *, swarm: bool = False, position: int = 30) -> dict:
    traits = [{"id": "swarm"}] if swarm else []
    return {
        "id": enemy_id, "name": enemy_id.title(), "hp": 20, "armor_class": 12,
        "speed": 30, "position": position, "initiative_modifier": 10,
        "size": "medium", "traits": traits,
        "abilities": {"str": 10, "dex": 12, "con": 10, "int": 3, "wis": 10, "cha": 5},
        "saving_throws": {}, "attacks": [], "actions": [],
    }


def _start(engine, instance, enemies: list[dict], cells: dict[str, dict]) -> None:
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": enemies,
        "board": dict(BOARD), "spatial_positions": cells,
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([1, 20, 15, 10, 5]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True


def _pass_turn_to(engine, instance, actor_id: str) -> None:
    """把回合交给指定 actor：占据规则与"轮到谁"是两件事，测试只关心前者。"""

    combat = ruleset_runtime.state(instance)["combat"]
    initiative = list(combat.get("initiative") or [])
    combat["turn_index"] = initiative.index(actor_id)
    economy = combat.setdefault("economy", {})
    economy["actor_id"] = actor_id
    economy["action"] = 1
    economy["bonus_action"] = 1
    economy["movement"] = int(economy.get("speed", 0) or 30)


def _move(engine, instance, actor: str, cell: dict, *, expect_ok: bool = True) -> dict:
    intent = {
        "intent_id": f"move-{actor}-{cell['x']}-{cell['y']}",
        "type": "move",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": actor, "target_cell": dict(cell, footprint={"w": 1, "h": 1}),
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([1]))
    if not expect_ok:
        return resolved
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]


def test_a_swarm_may_start_on_the_same_cell_as_another_creature() -> None:
    """开局的坐标也是"占据"：它必须和移动走同一条豁免，否则重放会炸。"""

    engine, instance = _instance()
    _start(
        engine, instance,
        [_enemy("swarm-1", swarm=True), _enemy("goblin-1")],
        {
            "player:gm": {"x": 1, "y": 1},
            "enemy:swarm-1": {"x": 4, "y": 4},
            "enemy:goblin-1": {"x": 4, "y": 4},
        },
    )

    cells = ruleset_runtime.state(instance)["combat"]["spatial_position"]
    assert cells["enemy:swarm-1"] == cells["enemy:goblin-1"]


def _grid_combat() -> tuple[Dnd2024CombatEngine, GameInstance]:
    engine, instance = _instance()
    _start(
        engine, instance,
        [_enemy("swarm-1", swarm=True), _enemy("goblin-1"), _enemy("goblin-2")],
        {
            "player:gm": {"x": 1, "y": 1},
            "enemy:swarm-1": {"x": 4, "y": 4},
            "enemy:goblin-1": {"x": 6, "y": 4},
            "enemy:goblin-2": {"x": 8, "y": 4},
        },
    )
    return engine, instance


def test_a_swarm_may_walk_into_an_occupied_cell() -> None:
    engine, instance = _grid_combat()

    _pass_turn_to(engine, instance, "enemy:swarm-1")
    _move(engine, instance, "enemy:swarm-1", {"x": 6, "y": 4})

    cells = ruleset_runtime.state(instance)["combat"]["spatial_position"]
    assert cells["enemy:swarm-1"]["x"] == 6


def test_another_creature_may_walk_into_the_swarms_cell() -> None:
    """"and vice versa" 是另一半：别人也能站进群体的格子。"""

    engine, instance = _grid_combat()

    _pass_turn_to(engine, instance, "enemy:goblin-2")
    _move(engine, instance, "enemy:goblin-2", {"x": 4, "y": 4})

    cells = ruleset_runtime.state(instance)["combat"]["spatial_position"]
    assert cells["enemy:goblin-2"]["x"] == 4


def test_two_ordinary_creatures_still_cannot_share_a_cell() -> None:
    """放宽只能放给群体，不能顺手把占据规则一起废掉。"""

    engine, instance = _grid_combat()

    _pass_turn_to(engine, instance, "enemy:goblin-2")
    resolved = _move(engine, instance, "enemy:goblin-2", {"x": 6, "y": 4}, expect_ok=False)

    assert resolved["ok"] is False
    assert "GRID_MOVE_CELL_OCCUPIED" in resolved["error"]


def test_a_malformed_traits_field_does_not_share_a_cell() -> None:
    """`traits` 形状不对时按"非群体"处理：宁可共享格子失效，也不要静默放宽。"""

    engine, instance = _grid_combat()
    ruleset_runtime.state(instance)["combat"]["enemies"]["swarm-1"]["traits"] = "swarm"

    _pass_turn_to(engine, instance, "enemy:goblin-2")
    resolved = _move(engine, instance, "enemy:goblin-2", {"x": 4, "y": 4}, expect_ok=False)

    assert resolved["ok"] is False
    assert "GRID_MOVE_CELL_OCCUPIED" in resolved["error"]


def _hp_event(target: str, delta: int) -> dict:
    return {
        "type": "resource.changed", "target_id": target,
        "resource": "hp", "delta": delta, "healing": delta > 0,
    }


def _heal(engine, instance, target: str, amount: int) -> dict:
    version = int(ruleset_runtime.state(instance)["version"])
    return engine.apply_batch(instance, {
        "batch_id": f"batch_heal_{target}", "intent_id": f"heal-{target}",
        "intent_type": "class_capability", "expected_version": version,
        "result_version": version + 1, "source_ref": "test",
        "events": [_hp_event(target, amount)],
    })


def test_a_swarm_cannot_regain_hit_points() -> None:
    """圣疗与 Preserve Life 都不限阵营，所以这条路是可达的：落零而不是打回整批。"""

    engine, instance = _grid_combat()
    state = ruleset_runtime.state(instance)
    state["combat"]["enemies"]["swarm-1"]["hp"] = 10

    _heal(engine, instance, "enemy:swarm-1", 5)

    assert ruleset_runtime.state(instance)["combat"]["enemies"]["swarm-1"]["hp"] == 10


def test_a_batch_that_heals_a_swarm_still_heals_everyone_else() -> None:
    """整批回滚会连队友那份一起丢：一次多目标治疗不该被一只群体废掉。"""

    engine, instance = _grid_combat()
    combat = ruleset_runtime.state(instance)["combat"]
    combat["enemies"]["swarm-1"]["hp"] = 10
    combat["enemies"]["goblin-1"]["hp"] = 10

    version = int(ruleset_runtime.state(instance)["version"])
    engine.apply_batch(instance, {
        "batch_id": "batch_multi_heal", "intent_id": "heal-many",
        "intent_type": "class_capability", "expected_version": version,
        "result_version": version + 1, "source_ref": "test",
        "events": [_hp_event("enemy:swarm-1", 5), _hp_event("enemy:goblin-1", 5)],
    })

    after = ruleset_runtime.state(instance)["combat"]["enemies"]
    assert after["swarm-1"]["hp"] == 10
    assert after["goblin-1"]["hp"] == 15


def test_an_ordinary_creature_still_heals() -> None:
    """同一条路径对普通敌人不设限——否则就是拿规则之外的判断挡住合法事件。"""

    engine, instance = _grid_combat()
    ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] = 10

    _heal(engine, instance, "enemy:goblin-1", 5)

    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 15


def test_the_theater_mode_keeps_integer_positions() -> None:
    """一维位置没有占据概念：共享格子这条对剧场模式不产生任何行为。"""

    engine, instance = _instance()
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [_enemy("swarm-1", swarm=True), _enemy("goblin-1")],
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([1, 20, 15, 10]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    combat = ruleset_runtime.state(instance)["combat"]
    assert combat.get("position_mode") != "grid"
    assert isinstance(combat["positions"]["enemy:swarm-1"], int)
