"""S0-MM25: rider 的移动前提（GAP-28）——「命中前朝目标直线移动 N 尺」。

SRD 2024 的冲锋句（Boar / Elk / Warhorse / Allosaurus 等 16 只）：

    "If the target is a Large or smaller creature and the elk moved 20+ feet
     straight toward it immediately before the hit, the target has the Prone
     condition."

S0-MM25 之前，这些 rider 已经导进 ``srd_monsters.json``，但移动前提被导入器
跨过去，引擎不移动也能击倒 / 给免费 Bite。这一片补三件事：

* 导入器捕获移动前提，落成 rider 的 ``requires_move``；
* 引擎在 ``economy.move_run`` 记本回合行动者的最近一段同向直线自愿移动；
* 唯一应用点 ``apply_statblock_riders`` 按整数几何（网格：叉积 / 点积射线；
  1D：终点在前方且同向）判定，不成立就发 ``dnd2024.rider.skipped``。

每条断言都从真实入口（``resolve_intent`` → ``apply_batch``）进；纯几何与
强制位移清零用模块函数直测（reducer 调的是同一个函数）。
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.effect_items import normalize_rider
from src.rulesets.dnd2024.combat.move_requirements import (
    MOVE_GATE_REASON,
    record_move,
    straight_toward_feet,
)
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.statblock_validation import validate_enemy_profiles

from test_dnd2024_srd_importer import IMP


@dataclass
class SequenceRng:
    values: list[int]

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum
        return value


BOAR_GORE = (
    "Melee Attack Roll: +3, reach 5 ft. 4 (1d6 + 1) Piercing damage. If the "
    "target is a Medium or smaller creature and the boar moved 20+ feet "
    "straight toward it immediately before the hit, the target takes an extra "
    "3 (1d6) Piercing damage and has the Prone condition."
)
ELK_RAM = (
    "Melee Attack Roll: +5, reach 5 ft. 6 (1d6 + 3) Bludgeoning damage. If "
    "the target is a Large or smaller creature and the elk moved 20+ feet "
    "straight toward it immediately before the hit, the target takes an extra "
    "3 (1d6) Bludgeoning damage and has the Prone condition."
)
MINOTAUR_GORE = (
    "Melee Attack Roll: +6, reach 5 ft. 18 (4d6 + 4) Piercing damage. If the "
    "target is a Large or smaller creature and the minotaur moved 10+ feet "
    "straight toward it immediately before the hit, the target takes an extra "
    "10 (3d6) Piercing damage and has the Prone condition."
)
ALLOSAURUS_BITE = "Melee Attack Roll: +6, reach 5 ft. 15 (2d10 + 4) Piercing damage."
ALLOSAURUS_CLAWS = (
    "Melee Attack Roll: +6, reach 5 ft. 8 (1d8 + 4) Slashing damage. If the "
    "target is a Large or smaller creature and the allosaurus moved 30+ feet "
    "straight toward it immediately before the hit, the target has the Prone "
    "condition, and the allosaurus can make one Bite attack against it."
)

BOARD = {
    "id": "scene:field", "width": 12, "height": 10, "cell_size": 5,
    "distance_metric": "dnd2024", "walls": [],
}
BOAR = "enemy:boar"


def _attacks(*rows: tuple[str, str]) -> list[dict]:
    attacks = IMP.map_attacks([
        {"name": name, "action_type": "ACTION", "desc": desc}
        for name, desc in rows
    ])
    for attack in attacks:
        attack["attack_bonus"] = 20
    return attacks


def _character(runtime: Dnd2024Runtime, preset_id: str = "stalwart_guardian") -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    return runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Arden"},
    )


def _instance(*, player_hp: int = 60, player_max_hp: int = 60) -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-move-riders", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime)
    resources = first["ruleset_character"]["resources"]
    resources["max_hp"] = player_max_hp
    resources["hp"] = player_hp
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()), instance


def _enemy(
    enemy_id: str, *, attacks: list[dict], speed: int = 40, position: int = 5,
    size: str = "medium",
) -> dict:
    return {
        "id": enemy_id, "name": enemy_id.title(), "hp": 60, "armor_class": 16,
        "speed": speed, "position": position, "initiative_modifier": 30,
        "size": size,
        "abilities": {"str": 15, "dex": 10, "con": 13, "int": 10, "wis": 11, "cha": 13},
        "saving_throws": {}, "attacks": attacks, "actions": [],
    }


def _grid(cell: tuple[int, int], footprint: dict | None = None) -> dict:
    row = {"x": cell[0], "y": cell[1]}
    if footprint is not None:
        row["footprint"] = footprint
    return row


def _start(engine, instance, enemy: dict, positions: dict) -> None:
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
        "board": dict(BOARD), "spatial_positions": positions,
    }, SequenceRng([1, 20]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True


def _resolve(engine, instance, intent: dict, rolls: list[int] | None = None) -> dict:
    version = int(ruleset_runtime.state(instance)["version"])
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"{intent['type']}-{version}", "expected_version": version,
        "submitted_by": "gm", **intent,
    }, SequenceRng(list(rolls or [])))
    if resolved.get("ok"):
        applied = engine.apply_batch(instance, resolved["event_batch"])
        assert applied["applied"] is True, applied
    return resolved


def _move(engine, instance, actor: str, cell: tuple[int, int]) -> dict:
    resolved = _resolve(engine, instance, {
        "type": "move", "actor_id": actor,
        "target_cell": {"x": cell[0], "y": cell[1]},
    }, [1])
    assert resolved["ok"] is True, resolved
    return resolved["event_batch"]


def _attack(engine, instance, actor: str, attack_id: str, rolls: list[int]) -> list[dict]:
    resolved = _resolve(engine, instance, {
        "type": "attack", "actor_id": actor,
        "target_id": "player:gm", "attack_id": attack_id,
    }, rolls)
    assert resolved["ok"] is True, resolved
    return list(resolved["event_batch"]["events"])


def _combat(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


def _prone_applied(events: list[dict]) -> bool:
    return any(
        event.get("type") == "condition.applied" and event.get("condition") == "prone"
        for event in events
    )


def _skipped(events: list[dict]) -> list[dict]:
    return [event for event in events if event.get("type") == "dnd2024.rider.skipped"]


def _boar_fight(*, enemy_cell=(1, 5), player_cell=(6, 5)):
    engine, instance = _instance()
    enemy = _enemy("boar", attacks=_attacks(("Gore", BOAR_GORE)))
    _start(engine, instance, enemy, {
        "player:gm": _grid(player_cell),
        BOAR: _grid(enemy_cell),
    })
    return engine, instance


# ---------------------------------------------------------------------------
# Importer & contract
# ---------------------------------------------------------------------------


def test_importer_attaches_the_move_precondition_to_the_riders_it_gates() -> None:
    attacks = _attacks(("Gore", BOAR_GORE), ("Ram", ELK_RAM))
    gore = next(attack for attack in attacks if attack["id"] == "gore-0")
    assert gore["riders"] == [
        {
            "kind": "extra_damage",
            "damage": [{"dice": "1d6", "type": "piercing"}],
            "max_target_size": "medium",
            "requires_move": {"kind": "straight_toward", "min_feet": 20},
        },
        {
            "kind": "prone", "max_target_size": "medium", "duration": "until_stand",
            "requires_move": {"kind": "straight_toward", "min_feet": 20},
        },
    ]
    ram = next(attack for attack in attacks if attack["id"] == "ram-0")
    assert ram["riders"][0]["requires_move"] == {
        "kind": "straight_toward", "min_feet": 20,
    }
    # 10+ 尺的 Minotaur 保留原文数字，不是统一写 20。
    minotaur = next(attack for attack in _attacks(("Gore", MINOTAUR_GORE))
                    if attack["id"] == "gore-0")
    assert minotaur["riders"][0]["requires_move"] == {
        "kind": "straight_toward", "min_feet": 10,
    }


def test_importer_puts_the_move_precondition_on_both_allosaurus_riders() -> None:
    attacks = _attacks(("Bite", ALLOSAURUS_BITE), ("Claws", ALLOSAURUS_CLAWS))
    claws = next(attack for attack in attacks if attack["id"] == "claws-0")
    assert claws["riders"] == [
        {
            "kind": "prone", "max_target_size": "large", "duration": "until_stand",
            "requires_move": {"kind": "straight_toward", "min_feet": 30},
        },
        {
            "kind": "free_attack", "max_target_size": "large",
            "requires_move": {"kind": "straight_toward", "min_feet": 30},
            "attack_id": "bite-0",
        },
    ]


def test_a_movement_precondition_without_the_size_gate_stays_unparsed() -> None:
    """整句原则：没有体型门这一截，就不半解析成无条件 rider。"""

    assert IMP.parse_riders(
        "Melee Attack Roll: +5, reach 5 ft. 6 (1d6 + 3) Bludgeoning damage. If "
        "the elk moved 20+ feet straight toward it immediately before the hit, "
        "the target has the Prone condition.",
    ) == []


def test_normalize_rider_accepts_the_precondition_without_changing_the_item() -> None:
    gated = {
        "kind": "prone", "max_target_size": "medium", "duration": "until_stand",
        "requires_move": {"kind": "straight_toward", "min_feet": 20},
    }
    plain = {
        "kind": "prone", "max_target_size": "medium", "duration": "until_stand",
    }
    assert normalize_rider(gated) == normalize_rider(plain)
    assert normalize_rider(gated) is not None


def test_statblock_validation_closes_the_requires_move_shape() -> None:
    def profile(requirement: object) -> dict:
        return {
            "id": "brewer", "name": "Brewer", "cr": "1", "hp": 20,
            "armor_class": 13, "speed": 30,
            "attacks": [{
                "id": "gore-0", "name": "Gore", "attack_bonus": 5,
                "damage": "1d6+2", "range": 5, "long_range": 5,
                "riders": [{
                    "kind": "prone", "max_target_size": "medium",
                    "duration": "until_stand", "requires_move": requirement,
                }],
            }],
        }

    validate_enemy_profiles([profile({"kind": "straight_toward", "min_feet": 20})])
    for bad in (
        {"kind": "straight_toward"},
        {"min_feet": 20},
        {"kind": "charge", "min_feet": 20},
        {"kind": "straight_toward", "min_feet": True},
        {"kind": "straight_toward", "min_feet": 0},
        {"kind": "straight_toward", "min_feet": 999},
        {"kind": "straight_toward", "min_feet": 20, "bonus": 1},
        "straight_toward",
    ):
        with pytest.raises(CombatIntentError, match="requires_move"):
            validate_enemy_profiles([profile(bad)])


# ---------------------------------------------------------------------------
# Move facts (geometry) — direct on the module the reducer calls
# ---------------------------------------------------------------------------


def _grid_combat(economy: dict) -> dict:
    return {
        "position_mode": "grid",
        "board": {"width": 12, "height": 10, "cell_size": 5},
        "spatial_position": {
            "enemy:boar": {"x": 4, "y": 5, "footprint": {"w": 1, "h": 1}},
            "player:gm": {"x": 5, "y": 5, "footprint": {"w": 1, "h": 1}},
        },
        "economy": economy,
    }


def test_the_move_fact_is_a_straight_ray_through_the_targets_space() -> None:
    economy = {"actor_id": "enemy:boar"}
    combat = _grid_combat(economy)
    record_move(combat, "enemy:boar", {"x": 0, "y": 5})
    assert economy["move_run"] == {"dir": [1, 0], "to": [4, 5], "feet": 20}
    assert straight_toward_feet(combat, "enemy:boar", "player:gm") == 20

    # 目标偏了一格：不在射线上。
    combat["spatial_position"]["player:gm"] = {"x": 5, "y": 6}
    assert straight_toward_feet(combat, "enemy:boar", "player:gm") == 0
    # 目标在身后：在线上但不在前方。
    combat["spatial_position"]["player:gm"] = {"x": 3, "y": 5}
    assert straight_toward_feet(combat, "enemy:boar", "player:gm") == 0
    # Large 目标：射线穿过它的任一占据格即可。
    economy["move_run"] = {"dir": [1, 0], "to": [4, 5], "feet": 20}
    combat["spatial_position"]["player:gm"] = {
        "x": 5, "y": 4, "footprint": {"w": 2, "h": 2},
    }
    assert straight_toward_feet(combat, "enemy:boar", "player:gm") == 20


def test_a_diagonal_run_uses_the_same_ray_rule() -> None:
    economy = {"actor_id": "enemy:boar"}
    combat = _grid_combat(economy)
    combat["spatial_position"]["enemy:boar"] = {"x": 1, "y": 1}
    combat["spatial_position"]["player:gm"] = {"x": 5, "y": 5}
    record_move(combat, "enemy:boar", {"x": 0, "y": 0})
    assert economy["move_run"] == {"dir": [1, 1], "to": [1, 1], "feet": 5}
    assert straight_toward_feet(combat, "enemy:boar", "player:gm") == 5
    combat["spatial_position"]["player:gm"] = {"x": 5, "y": 4}
    assert straight_toward_feet(combat, "enemy:boar", "player:gm") == 0


def test_forced_displacement_clears_the_run_and_speaks_for_the_actor_only() -> None:
    economy = {"actor_id": "enemy:boar"}
    combat = _grid_combat(economy)
    record_move(combat, "enemy:boar", {"x": 0, "y": 5})
    assert economy["move_run"]["feet"] == 20

    # 被推走：这段直线作废，不能拿 20 尺旧账去撞人。
    combat["spatial_position"]["enemy:boar"] = {"x": 6, "y": 5}
    record_move(combat, "enemy:boar", {"x": 4, "y": 5}, forced=True)
    assert "move_run" not in economy
    assert straight_toward_feet(combat, "enemy:boar", "player:gm") == 0

    # 不是当前行动者：别人的回合里的位移不进这个账。
    record_move(combat, "player:gm", {"x": 3, "y": 5})
    assert "move_run" not in economy


def test_theater_movement_fact_is_one_dimensional() -> None:
    economy = {"actor_id": "enemy:allosaurus"}
    combat = {
        "position_mode": "theater",
        "positions": {"enemy:allosaurus": 5, "player:gm": 0},
        "economy": economy,
    }
    record_move(combat, "enemy:allosaurus", 35)
    assert economy["move_run"] == {"dir": -1, "to": 5, "feet": 30}
    assert straight_toward_feet(combat, "enemy:allosaurus", "player:gm") == 30
    # 目标在身后：同向但不对着它。
    combat["positions"]["player:gm"] = 10
    assert straight_toward_feet(combat, "enemy:allosaurus", "player:gm") == 0


# ---------------------------------------------------------------------------
# Engine: grid boar
# ---------------------------------------------------------------------------


def test_a_boar_that_ran_twenty_feet_straight_knocks_the_target_prone() -> None:
    engine, instance = _boar_fight()
    _move(engine, instance, BOAR, (5, 5))
    assert _combat(instance)["economy"]["move_run"] == {
        "dir": [1, 0], "to": [5, 5], "feet": 20,
    }

    events = _attack(engine, instance, BOAR, "gore-0", [10, 4])
    assert _prone_applied(events)
    assert _skipped(events) == []


def test_a_fifteen_foot_run_leaves_the_target_standing() -> None:
    engine, instance = _boar_fight(enemy_cell=(2, 5))
    _move(engine, instance, BOAR, (5, 5))
    assert _combat(instance)["economy"]["move_run"]["feet"] == 15

    events = _attack(engine, instance, BOAR, "gore-0", [10, 4])
    assert not _prone_applied(events)
    # S0-MM26：boar 同一句现在落两条 rider（额外伤害 + 击倒），两条同门被拒。
    assert _skipped(events) == [{
        "type": "dnd2024.rider.skipped", "target_id": "player:gm",
        "source_actor_id": BOAR, "kind": "rider", "reason": MOVE_GATE_REASON,
    }] * 2
    assert _combat(instance)["economy"]["action"] == 0


def test_a_run_that_is_not_aimed_at_the_target_does_not_count() -> None:
    engine, instance = _boar_fight(enemy_cell=(1, 5), player_cell=(6, 6))
    # 直线朝东跑 20 尺，终点 (5,5) 贴到 (6,6) 的斜邻格：够得着，但不在射线上。
    _move(engine, instance, BOAR, (5, 5))
    events = _attack(engine, instance, BOAR, "gore-0", [10, 4])
    assert not _prone_applied(events)
    assert [row["reason"] for row in _skipped(events)] == [
        MOVE_GATE_REASON, MOVE_GATE_REASON,
    ]


def test_two_straight_moves_in_the_same_direction_add_up() -> None:
    engine, instance = _boar_fight(enemy_cell=(1, 5), player_cell=(7, 5))
    _move(engine, instance, BOAR, (4, 5))
    assert _combat(instance)["economy"]["move_run"]["feet"] == 15
    _move(engine, instance, BOAR, (6, 5))
    assert _combat(instance)["economy"]["move_run"] == {
        "dir": [1, 0], "to": [6, 5], "feet": 25,
    }

    events = _attack(engine, instance, BOAR, "gore-0", [10, 4])
    assert _prone_applied(events)
    assert _skipped(events) == []


def test_a_change_of_direction_starts_a_fresh_run() -> None:
    engine, instance = _boar_fight(enemy_cell=(0, 5), player_cell=(6, 5))
    _move(engine, instance, BOAR, (2, 5))  # 东 10
    _move(engine, instance, BOAR, (2, 4))  # 北 5（转向）
    _move(engine, instance, BOAR, (2, 5))  # 南 5（再转）
    _move(engine, instance, BOAR, (5, 5))  # 东 15：只算这一段
    assert _combat(instance)["economy"]["move_run"] == {
        "dir": [1, 0], "to": [5, 5], "feet": 15,
    }

    events = _attack(engine, instance, BOAR, "gore-0", [10, 4])
    assert not _prone_applied(events)
    assert [row["reason"] for row in _skipped(events)] == [
        MOVE_GATE_REASON, MOVE_GATE_REASON,
    ]


def test_a_diagonal_charge_lands_on_the_ray_diagonal_to_the_target() -> None:
    engine, instance = _boar_fight(enemy_cell=(1, 1), player_cell=(6, 6))
    _move(engine, instance, BOAR, (5, 5))
    assert _combat(instance)["economy"]["move_run"] == {
        "dir": [1, 1], "to": [5, 5], "feet": 20,
    }
    events = _attack(engine, instance, BOAR, "gore-0", [10, 4])
    assert _prone_applied(events)
    assert _skipped(events) == []


# ---------------------------------------------------------------------------
# Engine: theater (1D) allosaurus — the other entry to the same fact
# ---------------------------------------------------------------------------


def _theater_start(engine, instance, enemy: dict) -> None:
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }, SequenceRng([1, 20]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True


def _theater_fight(*, position: int):
    engine, instance = _instance()
    _theater_start(engine, instance, _enemy(
        "allosaurus", position=position, speed=30, size="large",
        attacks=_attacks(("Bite", ALLOSAURUS_BITE), ("Claws", ALLOSAURUS_CLAWS)),
    ))
    return engine, instance


def test_the_allosaurus_without_a_run_gets_neither_prone_nor_a_free_bite() -> None:
    engine, instance = _theater_fight(position=5)
    events = _attack(engine, instance, "enemy:allosaurus", "claws-0", [10, 4])
    assert not _prone_applied(events)
    assert not any(
        event.get("type") == "dnd2024.attack.granted" for event in events
    )
    assert [row["reason"] for row in _skipped(events)] == [
        MOVE_GATE_REASON, MOVE_GATE_REASON,
    ]
    assert "granted_attacks" not in _combat(instance)


def test_a_twenty_five_foot_theater_run_is_still_short_of_thirty() -> None:
    engine, instance = _theater_fight(position=30)
    move = _resolve(engine, instance, {
        "type": "move", "actor_id": "enemy:allosaurus", "distance": -25,
    }, [1])
    assert move["ok"] is True, move
    assert _combat(instance)["economy"]["move_run"] == {
        "dir": -1, "to": 5, "feet": 25,
    }

    events = _attack(engine, instance, "enemy:allosaurus", "claws-0", [10, 4])
    assert not _prone_applied(events)
    assert not any(
        event.get("type") == "dnd2024.attack.granted" for event in events
    )


def test_a_thirty_foot_theater_run_grants_prone_and_the_free_bite() -> None:
    engine, instance = _theater_fight(position=35)
    move = _resolve(engine, instance, {
        "type": "move", "actor_id": "enemy:allosaurus", "distance": -30,
    }, [1])
    assert move["ok"] is True, move

    events = _attack(engine, instance, "enemy:allosaurus", "claws-0", [10, 4])
    assert _prone_applied(events)
    assert any(
        event.get("type") == "dnd2024.attack.granted" for event in events
    )
    assert _skipped(events) == []
    assert _combat(instance)["granted_attacks"]["enemy:allosaurus"]["free"] == [{
        "attack_id": "bite-0", "source": "statblock_rider", "target_id": "player:gm",
    }]
