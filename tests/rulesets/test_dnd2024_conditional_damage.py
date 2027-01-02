"""S0-MM26：命中伤害的条件调整（GAP-126）——额外伤害与替代伤害。

SRD 2024 里两句共用同一个前提「the X moved N+ feet straight toward it
immediately before the hit」：

* ``the target takes an extra 3 (1d6) Piercing damage and has the Prone
  condition``（Boar / Elk / Warhorse / Giant Goat / Giant Boar / Giant Elk /
  Minotaur Skeleton / Rhinoceros / Minotaur of Baphomet / Wereboar /
  Triceratops，11 只）——前提成立时多掷一段骰子，与主伤害同类型合并结算；
* ``9 (2d6 + 2) Bludgeoning damage, or 11 (2d8 + 2) Bludgeoning damage if the
  seahorse moved 20+ feet …``（Giant Seahorse / Goat，2 只）——前提成立时用
  条件骰替换主伤害骰。

这一片把两类都落成 rider（``extra_damage`` / ``replace_damage``），由命中
拼骰处按 S0-MM25 同一套门（体型门 ``size_at_most`` + 移动门
``move_requirements``）判定；前提不成立时 ``apply_statblock_riders`` 留
``dnd2024.rider.skipped`` 回执（reason ``size_gate`` / ``move_gate``）。
每条引擎断言都从真实入口（``resolve_intent`` → ``apply_batch``）进。
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.conditional_damage import (
    CONDITIONAL_DAMAGE_KINDS,
    SIZE_GATE_REASON,
    conditional_damage_refusal,
)
from src.rulesets.dnd2024.combat.move_requirements import MOVE_GATE_REASON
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
TRICERATOPS_GORE = (
    "Melee Attack Roll: +9, reach 5 ft. 19 (2d12 + 6) Piercing damage. If the "
    "target is Huge or smaller and the triceratops moved 20+ feet straight "
    "toward it immediately before the hit, the target takes an extra 9 (2d8) "
    "Piercing damage and has the Prone condition."
)
GOAT_RAM = (
    "Melee Attack Roll: +2, reach 5 ft. 1 Bludgeoning damage, or 2 (1d4) "
    "Bludgeoning damage if the goat moved 20+ feet straight toward the target "
    "immediately before the hit."
)
SEAHORSE_RAM = (
    "Melee Attack Roll: +4, reach 5 ft. 9 (2d6 + 2) Bludgeoning damage, or "
    "11 (2d8 + 2) Bludgeoning damage if the seahorse moved 20+ feet straight "
    "toward the target immediately before the hit."
)
BLOODIED_BATS = (
    "Melee Attack Roll: +4, reach 5 ft. 5 (2d4) Piercing damage, or 2 (1d4) "
    "Piercing damage if the swarm is Bloodied."
)
ADVANTAGE_BITE = (
    "Melee Attack Roll: +7, reach 5 ft. 11 (2d6 + 4) Piercing damage, or 18 "
    "(4d6 + 4) Piercing damage if the chimera had Advantage on the attack "
    "roll."
)

BOARD = {
    "id": "scene:field", "width": 12, "height": 10, "cell_size": 5,
    "distance_metric": "dnd2024", "walls": [],
}
BOAR = "enemy:boar"
GOAT = "enemy:goat"
SEAHORSE = "enemy:giant-seahorse"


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
        game_key=("test", "dnd2024-conditional-damage", "bot"),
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


def _attack(
    engine, instance, actor: str, attack_id: str, rolls: list[int],
    target: str = "player:gm",
) -> list[dict]:
    resolved = _resolve(engine, instance, {
        "type": "attack", "actor_id": actor,
        "target_id": target, "attack_id": attack_id,
    }, rolls)
    assert resolved["ok"] is True, resolved
    return list(resolved["event_batch"]["events"])


def _combat(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


def _skipped(events: list[dict]) -> list[dict]:
    return [event for event in events if event.get("type") == "dnd2024.rider.skipped"]


def _damage_taken(events: list[dict], target: str = "player:gm") -> int:
    return sum(
        int(event.get("amount") or 0) for event in events
        if event.get("type") == "resource.changed"
        and event.get("resource") == "hp"
        and event.get("target_id") == target
    )


def _boar_fight(*, enemy_cell=(1, 5), player_cell=(6, 5)):
    engine, instance = _instance()
    enemy = _enemy("boar", attacks=_attacks(("Gore", BOAR_GORE)))
    _start(engine, instance, enemy, {
        "player:gm": _grid(player_cell),
        BOAR: _grid(enemy_cell),
    })
    return engine, instance


def _goat_fight(*, enemy_cell=(1, 5), player_cell=(6, 5)):
    engine, instance = _instance()
    enemy = _enemy("goat", attacks=_attacks(("Ram", GOAT_RAM)), speed=40)
    _start(engine, instance, enemy, {
        "player:gm": _grid(player_cell),
        GOAT: _grid(enemy_cell),
    })
    return engine, instance


def _seahorse_fight(*, enemy_cell=(1, 5), player_cell=(6, 5)):
    engine, instance = _instance()
    enemy = _enemy(
        "giant-seahorse", attacks=_attacks(("Ram", SEAHORSE_RAM)), speed=40,
    )
    _start(engine, instance, enemy, {
        "player:gm": _grid(player_cell),
        SEAHORSE: _grid(enemy_cell),
    })
    return engine, instance


# ---------------------------------------------------------------------------
# Importer & contract
# ---------------------------------------------------------------------------


def test_the_importer_reads_extra_damage_before_the_prone_rider() -> None:
    gore = _attacks(("Gore", BOAR_GORE))[0]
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
    # Triceratops 印的是 "If the target is Huge or smaller"（省了 creature，也
    # 没有 a/an）——旧的体型门正则匹配不上，整条 prone 丢了体型/移动前提。
    tri = _attacks(("Gore", TRICERATOPS_GORE))[0]
    assert tri["riders"][0] == {
        "kind": "extra_damage",
        "damage": [{"dice": "2d8", "type": "piercing"}],
        "max_target_size": "huge",
        "requires_move": {"kind": "straight_toward", "min_feet": 20},
    }
    assert tri["riders"][1]["max_target_size"] == "huge"
    assert tri["riders"][1]["requires_move"]["min_feet"] == 20


def test_the_importer_reads_the_conditional_replacement_and_keeps_the_base() -> None:
    goat = _attacks(("Ram", GOAT_RAM))[0]
    # goat 印的是 flat 1；旧的 prose 解析会抓到条件骰 1d4 当基础伤害。
    assert goat["damage"] == [{"dice": "1", "type": "bludgeoning"}]
    assert goat["riders"] == [{
        "kind": "replace_damage",
        "damage": [{"dice": "1d4", "type": "bludgeoning"}],
        "requires_move": {"kind": "straight_toward", "min_feet": 20},
    }]
    seahorse = _attacks(("Ram", SEAHORSE_RAM))[0]
    assert seahorse["damage"] == [{"dice": "2d6+2", "type": "bludgeoning"}]
    assert seahorse["riders"] == [{
        "kind": "replace_damage",
        "damage": [{"dice": "2d8+2", "type": "bludgeoning"}],
        "requires_move": {"kind": "straight_toward", "min_feet": 20},
    }]


def test_the_feed_attack_path_also_carries_the_replacement_rider() -> None:
    feed = IMP.map_attacks([{
        "name": "Ram", "action_type": "ACTION", "desc": SEAHORSE_RAM,
        "attacks": [{
            "damage_die_count": 2, "damage_die_type": "D6", "damage_bonus": 2,
            "damage_type": {"key": "bludgeoning"}, "to_hit_mod": 4, "reach": 5,
        }],
    }])[0]
    assert feed["damage"] == [{"dice": "2d6+2", "type": "bludgeoning"}]
    assert feed["riders"] == [{
        "kind": "replace_damage",
        "damage": [{"dice": "2d8+2", "type": "bludgeoning"}],
        "requires_move": {"kind": "straight_toward", "min_feet": 20},
    }]


def test_a_bloodied_or_advantage_or_clause_is_not_a_moved_replacement() -> None:
    assert IMP.moved_replace_damage_rider(BLOODIED_BATS) is None
    assert IMP.moved_replace_damage_rider(ADVANTAGE_BITE) is None
    # 没有体型门那一截（也没有 moved）的 extra 句不半解析成无条件伤害。
    bare = (
        "Melee Attack Roll: +3, reach 5 ft. 4 (1d6 + 1) Piercing damage. If the "
        "boar moved 20+ feet straight toward it immediately before the hit, the "
        "target takes an extra 3 (1d6) Piercing damage and has the Prone "
        "condition."
    )
    assert all(
        rider.get("kind") not in CONDITIONAL_DAMAGE_KINDS
        for rider in IMP._attack_riders_from_prose(bare)
    )


def test_statblock_validation_closes_the_conditional_damage_shape() -> None:
    def profile(rider: object) -> dict:
        return {
            "id": "brewer", "name": "Brewer", "cr": "1", "hp": 20,
            "armor_class": 13, "speed": 30,
            "attacks": [{
                "id": "gore-0", "name": "Gore", "attack_bonus": 5,
                "damage": "1d6+2", "range": 5, "long_range": 5,
                "riders": [rider],
            }],
        }

    good = {
        "kind": "extra_damage",
        "damage": [{"dice": "1d6", "type": "bludgeoning"}],
        "max_target_size": "medium",
        "requires_move": {"kind": "straight_toward", "min_feet": 20},
    }
    validate_enemy_profiles([profile(good)])
    validate_enemy_profiles([profile({
        "kind": "replace_damage",
        "damage": [{"dice": "1d4", "type": "bludgeoning"}],
        "requires_move": {"kind": "straight_toward", "min_feet": 20},
    })])
    from src.rulesets.dnd2024.combat.conditional_damage import hit_conditional_damage

    for formulas in (("1d4", "2d6"), ("2d6", "1d4")):
        duplicate = profile(good)
        attack = duplicate["attacks"][0]
        attack["riders"] = [
            {"kind": "replace_damage", "damage": [{"dice": dice, "type": "bludgeoning"}],
             "max_target_size": "medium"} for dice in formulas
        ]
        with pytest.raises(CombatIntentError):
            validate_enemy_profiles([duplicate])
        with pytest.raises(CombatIntentError):
            hit_conditional_damage({}, "a", {"size": "small"}, attack)
    bad_shapes = [
        {"kind": "extra_damage", "damage": "1d6", "max_target_size": "medium"},
        {"kind": "extra_damage", "damage": [], "max_target_size": "medium"},
        {"kind": "extra_damage", "damage": [
            {"dice": "1d6", "type": "bludgeoning"},
            {"dice": "1d4", "type": "bludgeoning"},
        ]},
        {"kind": "extra_damage", "damage": [{"dice": "1d6", "type": "fire"}]},
        {"kind": "extra_damage", "damage": [{"dice": "bogus", "type": "bludgeoning"}]},
        {"kind": "extra_damage", "damage": [{"dice": "1d6"}]},
        {"kind": "extra_damage", "damage": [{"dice": "1d6", "type": "bludgeoning"}],
         "bonus": 1},
        {"kind": "extra_damage", "damage": [{"dice": "1d6", "type": "bludgeoning"}],
         "max_target_size": "colossal"},
    ]
    for rider in bad_shapes:
        with pytest.raises(CombatIntentError):
            validate_enemy_profiles([profile(rider)])


def test_a_conditional_damage_gate_reads_size_and_move_facts() -> None:
    target = {"actor_id": "player:gm", "size": "large"}
    extra = {
        "kind": "extra_damage", "damage": [{"dice": "1d6", "type": "piercing"}],
        "max_target_size": "medium",
        "requires_move": {"kind": "straight_toward", "min_feet": 20},
    }
    # 体型先不过：缺棋盘/无移动账都只返回 size_gate。
    assert conditional_damage_refusal({}, "enemy:boar", target, extra) == SIZE_GATE_REASON
    target["size"] = "medium"
    assert conditional_damage_refusal(
        {}, "enemy:boar", target, extra,
    ) == MOVE_GATE_REASON


# ---------------------------------------------------------------------------
# Engine: extra damage (Boar)
# ---------------------------------------------------------------------------


def test_a_boar_that_ran_twenty_feet_deals_the_extra_dice() -> None:
    engine, instance = _boar_fight()
    _move(engine, instance, BOAR, (5, 5))
    events = _attack(engine, instance, BOAR, "gore-0", [10, 4, 5])
    # 主骰 1d6+1 掷 4 → 5；额外 1d6 掷 5 → 合计 10（同类型合并结算）。
    assert _damage_taken(events) == 10
    assert _skipped(events) == []


def test_without_the_run_the_extra_dice_are_not_rolled() -> None:
    engine, instance = _boar_fight(enemy_cell=(2, 5))
    _move(engine, instance, BOAR, (5, 5))
    assert _combat(instance)["economy"]["move_run"]["feet"] == 15

    events = _attack(engine, instance, BOAR, "gore-0", [10, 4])
    # 额外骰没掷：多给一个骰点也不会把伤害抬到 10。
    assert _damage_taken(events) == 5
    assert [row["reason"] for row in _skipped(events)] == [
        MOVE_GATE_REASON, MOVE_GATE_REASON,
    ]
    assert [row["kind"] for row in _skipped(events)] == ["rider", "rider"]


def test_a_target_above_the_size_limit_skips_extra_damage() -> None:
    engine, instance = _instance()
    attacks = _attacks(("Gore", BOAR_GORE))
    # 把额外伤害 rider 的体型上限改成 small（真实 SRD 是 medium）：玩家是
    # medium，跑够 20 尺也只吃基础伤害，且只额外伤害那条被体型门拒。
    attacks[0]["riders"][0]["max_target_size"] = "small"
    enemy = _enemy("boar", attacks=attacks, position=1)
    _start(engine, instance, enemy, {
        "player:gm": _grid((6, 5)),
        BOAR: _grid((1, 5)),
    })
    _move(engine, instance, BOAR, (5, 5))
    assert _combat(instance)["economy"]["move_run"]["feet"] == 20

    events = _attack(engine, instance, BOAR, "gore-0", [10, 4])
    assert _damage_taken(events) == 5
    assert [row["reason"] for row in _skipped(events)] == [SIZE_GATE_REASON]


def test_the_extra_dice_double_on_a_critical_hit() -> None:
    engine, instance = _boar_fight()
    _move(engine, instance, BOAR, (5, 5))
    # 重击：主骰 2d6+1（3+3+1=7）与额外 2d6（4+4=8）都翻倍 → 15。
    events = _attack(engine, instance, BOAR, "gore-0", [20, 3, 3, 4, 4])
    assert _damage_taken(events) == 15
    assert _skipped(events) == []


# ---------------------------------------------------------------------------
# Engine: replacement damage (Goat / Giant Seahorse)
# ---------------------------------------------------------------------------


def test_a_goat_that_ran_twenty_feet_deals_the_replacement_dice() -> None:
    engine, instance = _goat_fight()
    _move(engine, instance, GOAT, (5, 5))
    events = _attack(engine, instance, GOAT, "ram-0", [10, 3])
    assert _damage_taken(events) == 3
    assert _skipped(events) == []


def test_a_goat_that_did_not_run_still_deals_the_flat_base_damage() -> None:
    engine, instance = _goat_fight(enemy_cell=(2, 5))
    _move(engine, instance, GOAT, (5, 5))
    events = _attack(engine, instance, GOAT, "ram-0", [10])
    assert _damage_taken(events) == 1
    assert [row["reason"] for row in _skipped(events)] == [MOVE_GATE_REASON]


def test_a_giant_seahorse_replacement_keeps_its_flat_bonus() -> None:
    engine, instance = _seahorse_fight()
    _move(engine, instance, SEAHORSE, (5, 5))
    events = _attack(engine, instance, SEAHORSE, "ram-0", [10, 4, 4])
    # 条件骰 2d8+2（4+4+2=10）替换基础 2d6+2。
    assert _damage_taken(events) == 10
    assert _skipped(events) == []

    engine, instance = _seahorse_fight(enemy_cell=(2, 5))
    _move(engine, instance, SEAHORSE, (5, 5))
    events = _attack(engine, instance, SEAHORSE, "ram-0", [10, 3, 3])
    assert _damage_taken(events) == 8
    assert [row["reason"] for row in _skipped(events)] == [MOVE_GATE_REASON]


def test_a_replacement_dice_doubles_on_a_critical_while_the_flat_base_does_not() -> None:
    engine, instance = _goat_fight()
    _move(engine, instance, GOAT, (5, 5))
    # 重击：替换骰 2d4（2+3=5）翻倍；flat 基础 1 不翻倍。
    events = _attack(engine, instance, GOAT, "ram-0", [20, 2, 3])
    assert _damage_taken(events) == 5

    engine, instance = _goat_fight(enemy_cell=(5, 5))
    events = _attack(engine, instance, GOAT, "ram-0", [20])
    assert _damage_taken(events) == 1


# ---------------------------------------------------------------------------
# Engine: theater (1D) — the other entry to the same hit path
# ---------------------------------------------------------------------------


def _theater_fight(*, position: int):
    engine, instance = _instance()
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [_enemy("boar", attacks=_attacks(("Gore", BOAR_GORE)), position=position)],
    }, SequenceRng([1, 20]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def test_the_theater_path_applies_the_same_conditional_damage() -> None:
    engine, instance = _theater_fight(position=30)
    move = _resolve(engine, instance, {
        "type": "move", "actor_id": BOAR, "distance": -25,
    }, [1])
    assert move["ok"] is True, move
    events = _attack(engine, instance, BOAR, "gore-0", [10, 4, 5])
    assert _damage_taken(events) == 10
    assert _skipped(events) == []

    engine, instance = _theater_fight(position=15)
    move = _resolve(engine, instance, {
        "type": "move", "actor_id": BOAR, "distance": -10,
    }, [1])
    assert move["ok"] is True, move
    events = _attack(engine, instance, BOAR, "gore-0", [10, 4])
    assert _damage_taken(events) == 5
    assert [row["reason"] for row in _skipped(events)] == [
        MOVE_GATE_REASON, MOVE_GATE_REASON,
    ]
