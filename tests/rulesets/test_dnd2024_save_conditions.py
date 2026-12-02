"""S0-MM10B：存档动作的结果行携带条件。"""

from __future__ import annotations

from dataclasses import dataclass

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

BOARD = {
    "id": "scene:marsh", "width": 10, "height": 8, "cell_size": 5,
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
        game_key=("test", "dnd2024-save-condition", "bot"),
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


def _constrict(max_size: str = "medium") -> dict:
    """Constrictor 的 Constrict：伤害 + Grappled（escape DC 12）。"""

    return {
        "id": "save-0", "name": "Constrict", "kind": "save_action",
        "ability": "str", "dc": 12, "max_target_size": max_size,
        "on_fail": [
            {"damage": [{"dice": "3d4", "type": "bludgeoning"}]},
            {"condition": "grappled", "escape_dc": 12},
        ],
    }


def _snake(action: dict) -> dict:
    return {
        "id": "snake-1", "name": "Snake", "hp": 40, "armor_class": 12,
        "speed": 30, "position": 5, "initiative_modifier": 10, "size": "medium",
        "abilities": {"str": 15, "dex": 12, "con": 12, "int": 1, "wis": 10, "cha": 3},
        "saving_throws": {}, "attacks": [], "actions": [action],
    }


def _start(engine, instance, enemy: dict, *, grid: bool = False) -> None:
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }
    if grid:
        intent["board"] = dict(BOARD)
        intent["spatial_positions"] = {
            "player:gm": {"x": 1, "y": 1},
            "enemy:snake-1": {"x": 4, "y": 4},
        }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True


def _player_conditions(instance) -> dict:
    sheet = instance.players["gm"]["character_sheet"]["ruleset_character"]
    return sheet.get("conditions") or {}


def _pass_turn_to(engine, instance, actor_id: str) -> None:
    """回合归属与这条规则无关，测试只关心结果行。"""

    combat = ruleset_runtime.state(instance)["combat"]
    initiative = list(combat.get("initiative") or [])
    combat["turn_index"] = initiative.index(actor_id)
    economy = combat.setdefault("economy", {})
    economy["actor_id"] = actor_id
    economy["action"] = 1
    economy["bonus_action"] = 1
    economy["movement"] = int(economy.get("speed", 0) or 30)


def _constrict_intent(instance, *, target: str = "player:gm") -> dict:
    return {
        "intent_id": "constrict-1", "type": "save_action",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:snake-1",
        "action_id": "save-0", "target_id": target,
    }


def _roll_save(engine, instance, *, ok: bool = True) -> dict:
    """豁免骰由 rng 决定：1 点必失败，20 点必成功。"""

    intent = _constrict_intent(instance)
    resolved = engine.resolve_intent(instance, intent, SequenceRng([20 if ok else 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]


def test_a_failed_save_takes_damage_and_grapples() -> None:
    """两行各自落地：伤害是伤害，条件是条件，不是二选一。"""

    engine, instance = _instance()
    _start(engine, instance, _snake(_constrict()))
    _pass_turn_to(engine, instance, "enemy:snake-1")

    batch = _roll_save(engine, instance, ok=False)

    damage = [
        event for event in batch["events"]
        if event.get("type") == "resource.changed"
        and event.get("target_id") == "player:gm"
        and str(event.get("resource")) == "hp"
    ]
    assert damage, "失败行的伤害必须真的落地"
    assert damage[0]["amount"] == 3 and damage[0]["amount"] and damage[0]["delta"] == -3
    assert damage[0]["damage_type"] == "bludgeoning"
    applied = [
        event for event in batch["events"]
        if event.get("type") == "condition.applied" and event.get("condition") == "grappled"
    ]
    assert applied, "失败行里的 Grappled 必须真的落地"
    assert applied[0]["escape_dc"] == 12
    assert "grappled" in _player_conditions(instance)


def test_a_successful_save_takes_no_condition() -> None:
    engine, instance = _instance()
    _start(engine, instance, _snake(_constrict()))
    _pass_turn_to(engine, instance, "enemy:snake-1")

    _roll_save(engine, instance, ok=True)

    assert "grappled" not in _player_conditions(instance)


def test_the_escape_action_ends_the_grapple() -> None:
    """挣脱走既有路径：不需要为这条规则新写任何东西。"""

    engine, instance = _instance()
    _start(engine, instance, _snake(_constrict()))
    _pass_turn_to(engine, instance, "enemy:snake-1")
    _roll_save(engine, instance, ok=False)
    assert "grappled" in _player_conditions(instance)

    _pass_turn_to(engine, instance, "player:gm")
    intent = {
        "intent_id": "escape-1", "type": "escape",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "condition": "grappled", "check": "str",
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([20]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    assert "grappled" not in _player_conditions(instance)


def test_a_target_above_the_declared_size_is_refused() -> None:
    """动作声明了 "Medium or smaller"，Medium 的玩家不该被 Small 上限挡住；
    这里把上限压到 small，验证门真的在动作级生效。"""

    engine, instance = _instance()
    _start(engine, instance, _snake(_constrict(max_size="small")))
    _pass_turn_to(engine, instance, "enemy:snake-1")

    resolved = engine.resolve_intent(instance, _constrict_intent(instance), SequenceRng([20]))

    assert resolved["ok"] is False
    assert "too large" in resolved["error"]


def test_a_medium_target_passes_a_medium_gate() -> None:
    engine, instance = _instance()
    _start(engine, instance, _snake(_constrict(max_size="medium")))
    _pass_turn_to(engine, instance, "enemy:snake-1")

    resolved = engine.resolve_intent(instance, _constrict_intent(instance), SequenceRng([20]))

    assert resolved["ok"] is True, resolved


def test_the_grid_keeps_the_target_where_it_stood() -> None:
    """存档动作不移动任何人；网格那条路另有一套位置结构，要断言它没被碰到。"""

    engine, instance = _instance()
    _start(engine, instance, _snake(_constrict()), grid=True)
    _pass_turn_to(engine, instance, "enemy:snake-1")

    _roll_save(engine, instance, ok=False)

    cells = ruleset_runtime.state(instance)["combat"]["spatial_position"]
    assert cells["player:gm"] == {"x": 1, "y": 1, "footprint": {"w": 1, "h": 1}}


def test_the_shipped_catalog_carries_the_grapple_rows() -> None:
    """数据侧回归：导入器把这条退回缺口时，引擎用例仍会全绿。"""

    import json
    from pathlib import Path

    path = Path("templates/rulesets/dnd2024_srd/content/monster_catalogs/srd_monsters.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    by_id = {row["id"]: row for row in catalog["entries"]}

    for creature_id in ("constrictor-snake", "giant-constrictor-snake"):
        actions = [
            action for action in by_id[creature_id].get("actions") or []
            if action.get("name") == "Constrict"
        ]
        assert actions, creature_id
        action = actions[0]
        expected_size = "medium" if creature_id == "constrictor-snake" else "large"
        assert action["max_target_size"] == expected_size
        assert any(
            row.get("condition") == "grappled" for row in action["on_fail"]
        ), creature_id
        gaps = catalog["skipped"].get(creature_id) or catalog["incomplete"].get(creature_id) or []
        assert not any("Constrict" in row for row in gaps), creature_id


def test_a_multiattack_through_constrict_also_obeys_the_size_gate() -> None:
    """Multiattack 是另一条入口：只在校验独立动作时判体型门，巨蛇就能缠巨物。"""

    engine, instance = _instance()
    snake = _snake(_constrict(max_size="medium"))
    snake["attacks"] = [{
        "id": "bite-0", "name": "Bite", "attack_bonus": 4,
        "damage": "1d8+2", "damage_type": "piercing", "range": 5,
    }]
    snake["actions"].append({
        "id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
        "combo": [{"attack_id": "bite-0", "count": 1}, {"action_id": "save-0", "count": 1}],
    })
    _start(engine, instance, snake)
    _pass_turn_to(engine, instance, "enemy:snake-1")
    sheet = instance.players["gm"]["character_sheet"]["ruleset_character"]
    sheet["identity"]["size"] = "huge"

    intent = {
        "intent_id": "ma-1", "type": "multiattack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:snake-1",
        "action_id": "multiattack-0", "target_id": "player:gm",
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([20, 15]))

    assert resolved["ok"] is False
    assert "too large" in resolved["error"]
