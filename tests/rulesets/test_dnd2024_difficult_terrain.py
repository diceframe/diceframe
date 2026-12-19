"""S0-TERRAIN1: difficult terrain is the price of a path, not a fact about who is in it.

The rules charge one extra foot for every foot of difficult terrain crossed.
That is a per-foot-of-path price, so this slice needs two things the board did
not have: a path (``spatial.move_cost_ft`` is a straight-line distance between
two cells and says nothing about what lies between them) and a reason to charge
it (a creature that is flying does not pay — and in this engine "flying" means
"the budget was funded by the fly speed", see ``statblock.movement_mode``).

What this pins, and nothing else:

* flat ground still costs the distance: terrain must not become a tax on every
  move;
* a full crossing charges for the cells actually crossed, so 20 feet through
  mud costs 30 — not double the whole move;
* entering one muddy cell costs 5, because the charge is per cell crossed and
  not "you touched it, pay double";
* a creature whose budget is funded by flight pays nothing extra, and its
  budget is unchanged: the price and the budget come from the same speed;
* the price the gate accepts is the price the event records — one function, so
  a move cannot be refused for 40 feet while the event says 20;
* two overlapping patches of mud do not charge twice for the same cell;
* a theatre board has no cells to cross, so it charges nothing.  That is the
  projection's limit, and it is recorded here rather than left to be
  rediscovered as a bug.

The known limits are recorded in the slice report: a player character's speed
types come from the turn's economy snapshot (``fly_speed`` / ``swim_speed``,
condition grants merged in), so a player is priced by what funded the turn; and
the AI's candidate generator still quotes flat distance (GAP-70).
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import terrain as terrain_rules
from src.rulesets.dnd2024.combat.pending_movement import _move_event
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
)
from src.rulesets.dnd2024.combat.statblock import movement_budget, movement_mode
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng, goblin, monk_draft, monk_instance

from test_dnd2024_combat import _companion, _seed_companion, _set_turn

RUNTIME = Dnd2024Runtime()
PLAYER = "player:gm"
MIRA = "companion:mira"
GOBLIN = "enemy:goblin-1"
BAT = "enemy:bat-1"
MEPHIT = "enemy:mephit-1"
SAVE_DC = 17

BOARD = {
    "id": "scene:road", "width": 20, "height": 20, "cell_size": 5,
    "distance_metric": "dnd2024", "walls": [],
}

#: `grease` is a 10-ft cube.  Origin on a cell corner keeps the covered cells
#: unambiguous: the cube spans [4, 6] in both axes, i.e. exactly cells 4 and 5.
GREASE_ORIGIN = {"x": 5.0, "y": 5.0}
MUD_CELLS = {(4, 4), (4, 5), (5, 4), (5, 5)}


@pytest.fixture(scope="module")
def sheet() -> dict:
    return RUNTIME.finalize_character(None, monk_draft(RUNTIME))


def _flier() -> dict:
    """A bat: walk 5, fly 30.  Its budget is 30 and its mode is flight."""

    enemy = goblin(position=0)
    enemy.update({
        "id": "bat-1", "name": "Bat", "hp": 40, "armor_class": 13,
        "speeds": {"walk": 5, "fly": 30}, "initiative_modifier": 0,
    })
    enemy.pop("speed", None)
    return enemy


def _large() -> dict:
    """An ogre: walk 60, and a body two cells wide."""

    enemy = goblin(position=0)
    enemy.update({
        "id": "ogre-1", "name": "Ogre", "hp": 400, "armor_class": 11,
        "speeds": {"walk": 60}, "initiative_modifier": 0, "size": "large",
    })
    enemy.pop("speed", None)
    return enemy


def _mephit() -> dict:
    """A mephit: walk 30 and fly 30.  Flight is not faster, only equal."""

    enemy = goblin(position=0)
    enemy.update({
        "id": "mephit-1", "name": "Dust Mephit", "hp": 400, "armor_class": 12,
        "speeds": {"walk": 30, "fly": 30}, "initiative_modifier": 0,
    })
    enemy.pop("speed", None)
    return enemy


def _combat(
    sheet: dict, *, player_cell: tuple[int, int] = (3, 3),
    bat_cell: tuple[int, int] = (1, 1), large_cell: tuple[int, int] = (15, 15),
    goblin_cell: tuple[int, int] = (10, 10),
    mephit_cell: tuple[int, int] = (10, 16),
    on_board: bool = True,
):
    engine, instance = monk_instance(RUNTIME, deepcopy(sheet), uid="gm")
    companion = _companion("mira", "Mira", hp=400, slots={1: 3}, prepared=["spell:grease"])
    companion["ruleset_character"]["derived"]["spell_save_dc"] = SAVE_DC
    _seed_companion(instance, companion)

    enemies = [
        {**goblin(position=0), "hp": 400, "max_hp": 400}, _flier(), _large(),
        _mephit(),
    ]
    intent = {
        "intent_id": "start-terrain", "type": "combat.start",
        "expected_version": 0, "submitted_by": "gm",
        "enemies": enemies,
        "player_positions": {"gm": 0},
    }
    if on_board:
        intent["board"] = deepcopy(BOARD)
        intent["spatial_positions"] = {
            PLAYER: {"x": player_cell[0], "y": player_cell[1]},
            MIRA: {"x": 1, "y": 10},
            GOBLIN: {"x": goblin_cell[0], "y": goblin_cell[1]},
            BAT: {"x": bat_cell[0], "y": bat_cell[1]},
            MEPHIT: {"x": mephit_cell[0], "y": mephit_cell[1]},
            "enemy:ogre-1": {
                "x": large_cell[0], "y": large_cell[1],
                "footprint": {"w": 2, "h": 2},
            },
        }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([20, 1, 15]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _grease(engine, instance, *, times: int = 1, on_board: bool = True) -> None:
    """Cast the one spell this slice lights up, on a corner so cells are exact."""

    for _ in range(times):
        # 两次施放之间要换回它自己的回合：第二次施放仍要付一个动作。
        _set_turn(engine, instance, MIRA)
        version = int(ruleset_runtime.state(instance)["version"])
        intent = {
            "intent_id": f"grease-{version}", "type": "cast_spell",
            "expected_version": version, "submitted_by": "gm", "actor_id": MIRA,
            "spell_ref": "spell:grease", "slot_level": 1,
            "target_ids": [GOBLIN],
        }
        if on_board:
            intent["area_origin"] = dict(GREASE_ORIGIN)
        cast = engine.resolve_intent(instance, intent, SequenceRng([1] * 40))
        assert cast["ok"] is True, cast
        assert engine.apply_batch(instance, cast["event_batch"])["applied"] is True


def _combat_state(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


def _walk(engine, instance, actor_id: str, cell: tuple[int, int]) -> dict:
    version = int(ruleset_runtime.state(instance)["version"])
    return engine.resolve_intent(instance, {
        "intent_id": f"walk-{version}", "type": "move", "expected_version": version,
        "submitted_by": "gm", "actor_id": actor_id,
        "target_cell": {"x": cell[0], "y": cell[1]},
    }, SequenceRng([1]))


def _walk_ok(engine, instance, actor_id: str, cell: tuple[int, int]) -> dict:
    resolved = _walk(engine, instance, actor_id, cell)
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]


def _charged(batch: dict) -> int:
    """The one ``position.changed`` this move emitted, in feet."""

    moved = [
        event for event in batch["events"]
        if event["type"] == "dnd2024.position.changed"
    ]
    assert len(moved) == 1, moved
    return int(moved[0]["movement_cost"])


# --- the price of a path ----------------------------------------------------


def test_flat_ground_still_costs_the_distance(sheet) -> None:
    """地形不是对所有移动收税：没踩到泥地的一段路仍是 25 尺。"""

    engine, instance = _combat(sheet, player_cell=(3, 3))
    _grease(engine, instance)
    _set_turn(engine, instance, PLAYER)

    batch = _walk_ok(engine, instance, PLAYER, (3, 8))

    assert _charged(batch) == 25
    assert _combat_state(instance)["economy"]["movement"] == 5


def test_crossing_mud_costs_an_extra_foot_per_foot(sheet) -> None:
    """(3,4) → (7,4)：20 尺路里经过 2 格泥地，付 30 尺。"""

    engine, instance = _combat(sheet, player_cell=(3, 4))
    _grease(engine, instance)
    _set_turn(engine, instance, PLAYER)

    batch = _walk_ok(engine, instance, PLAYER, (7, 4))

    assert _charged(batch) == 30, "20 尺路 + 2 格 × 5 尺"
    assert _combat_state(instance)["economy"]["movement"] == 0


def test_entering_one_muddy_cell_costs_one_cell(sheet) -> None:
    """进一格泥地是 +5，不是"这段路翻倍"。"""

    engine, instance = _combat(sheet, player_cell=(3, 4))
    _grease(engine, instance)
    _set_turn(engine, instance, PLAYER)

    batch = _walk_ok(engine, instance, PLAYER, (4, 4))

    assert _charged(batch) == 10


def test_the_gate_and_the_event_agree_on_the_boundary(sheet) -> None:
    """同一个数：预算 30 放行、预算 29 拒绝，放行时事件也记 30。

    门禁与事件各算一遍"距离 + 地形"是这段代码最容易出的错：门禁按 30 放行、
    事件记 20，于是玩家走完了却还剩一截预算。这条把两边钉在同一个边界上。
    """

    engine, instance = _combat(sheet, player_cell=(3, 4))
    _grease(engine, instance)
    _set_turn(engine, instance, PLAYER)

    tight = _combat_state(instance)
    tight["economy"]["movement"] = 29
    refused = _walk(engine, instance, PLAYER, (7, 4))
    assert refused["ok"] is False
    assert "costs 30 feet" in str(refused.get("error")), refused

    _set_turn(engine, instance, PLAYER)
    batch = _walk_ok(engine, instance, PLAYER, (7, 4))
    assert _charged(batch) == 30
    assert _combat_state(instance)["economy"]["movement"] == 0


def test_a_muddy_move_past_the_budget_is_refused(sheet) -> None:
    """30 尺的速度走完 30 尺路要付 40 尺：拒绝，而不是少走一格。"""

    engine, instance = _combat(sheet, player_cell=(1, 4))
    _grease(engine, instance)
    _set_turn(engine, instance, PLAYER)

    resolved = _walk(engine, instance, PLAYER, (7, 4))

    assert resolved["ok"] is False
    assert "costs 40 feet" in str(resolved.get("error")), resolved


def test_two_overlapping_patches_do_not_charge_twice(sheet) -> None:
    """两片重叠的泥地，同一格只收一次：价钱按格算，不按区域算。"""

    engine, instance = _combat(sheet, player_cell=(3, 4))
    _grease(engine, instance, times=2)
    zones = _combat_state(instance)["zones"]
    assert len(zones) == 2, zones
    _set_turn(engine, instance, PLAYER)

    batch = _walk_ok(engine, instance, PLAYER, (7, 4))

    assert _charged(batch) == 30


def test_the_mud_is_gone_when_the_zone_is_gone(sheet) -> None:
    """地形随区域到期而消失：同一段路恢复原价，不需要谁去"清理地形"。"""

    engine, instance = _combat(sheet, player_cell=(3, 4))
    _grease(engine, instance)
    for _ in range(60):
        combat = _combat_state(instance)
        if not combat.get("zones"):
            break
        # end_turn 只由当前行动者的座位发：按 initiative 顺序轮下去。
        current = str(combat["initiative"][int(combat["turn_index"])])
        version = int(ruleset_runtime.state(instance)["version"])
        ended = engine.resolve_intent(instance, {
            "intent_id": f"end-{version}", "type": "end_turn",
            "expected_version": version, "submitted_by": "gm",
            "actor_id": current,
        }, SequenceRng([1] * 20))
        assert ended["ok"] is True, ended
        assert engine.apply_batch(instance, ended["event_batch"])["applied"] is True
    assert not _combat_state(instance).get("zones"), "10 轮内该到期"

    _set_turn(engine, instance, PLAYER)

    batch = _walk_ok(engine, instance, PLAYER, (7, 4))

    assert _charged(batch) == 20


# --- who pays ---------------------------------------------------------------
def test_a_flier_pays_nothing_extra(sheet) -> None:
    """预算由飞行出资，就不按步行的价钱收费：同一段路 20 尺。"""

    engine, instance = _combat(sheet, player_cell=(1, 1), bat_cell=(3, 4))
    _grease(engine, instance)
    _set_turn(engine, instance, BAT)

    batch = _walk_ok(engine, instance, BAT, (7, 4))

    assert _charged(batch) == 20
    assert _combat_state(instance)["economy"]["movement"] == 10, "预算仍是 30"


def test_a_large_mover_pays_for_its_body_not_its_anchor(sheet) -> None:
    """2×2 的身体擦过泥地时，锚点那一格是干的也要付。

    锚点是 token 画在哪儿，不是身体在哪儿。只按锚点采样会让大体型单位用一条
    细线穿过泥地，价钱按细线算。
    """

    engine, instance = _combat(
        sheet, player_cell=(1, 1), bat_cell=(1, 7), large_cell=(2, 4),
    )
    _grease(engine, instance)
    _set_turn(engine, instance, "enemy:ogre-1")

    batch = _walk_ok(engine, instance, "enemy:ogre-1", (6, 4))

    # 4 步路，只有最后一步身下无泥：3 格 × 5 尺。
    assert _charged(batch) == 35


def test_the_budget_is_funded_by_exactly_one_speed() -> None:
    """`movement_budget` 是 max(walk, fly)，所以恰好一种速度出资。

    地形价必须与预算同源：不能拿飞行速度的预算、按步行的价钱收费。
    """

    for speeds in ({"walk": 30}, {"walk": 5, "fly": 30}, {"walk": 40, "fly": 10}):
        mode = movement_mode(speeds)
        assert movement_budget(speeds) == speeds[mode], speeds


# --- projections and declarations -------------------------------------------


def test_a_theatre_board_has_no_path_to_price(sheet) -> None:
    """一维战场没有"经过哪些格子"，所以加不了价——投影的限制，不是遗漏。"""

    engine, instance = _combat(sheet, on_board=False)
    _grease(engine, instance, on_board=False)
    _set_turn(engine, instance, PLAYER)

    resolved = engine.resolve_intent(
        instance, {
            "intent_id": "walk-theatre", "type": "move",
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
            "submitted_by": "gm", "actor_id": PLAYER, "distance": 10,
        }, SequenceRng([1]),
    )
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    assert _combat_state(instance)["economy"]["movement"] == 20


def test_difficult_terrain_must_be_declared_on_an_area() -> None:
    """写在非区域模式上会变成一个没人读的载荷，所以装载期就拒绝。"""

    Dnd2024CombatCatalog._validate_difficult_terrain(
        {"mode": "area", "difficult_terrain": True,
         "settlements": [{"at": "enter"}]},
        "grease",
    )
    with pytest.raises(CombatCatalogError, match="only applies to area"):
        Dnd2024CombatCatalog._validate_difficult_terrain(
            {"mode": "saving_throw", "difficult_terrain": True}, "blight",
        )
    with pytest.raises(CombatCatalogError, match="must be a boolean"):
        Dnd2024CombatCatalog._validate_difficult_terrain(
            {"mode": "area", "difficult_terrain": "yes"}, "grease",
        )


def test_a_muddy_area_that_never_lasts_is_refused() -> None:
    """含 `on_create` 的区域是瞬时的、不建 zone，地形价会无处安放。"""

    with pytest.raises(CombatCatalogError, match="needs a lasting zone"):
        Dnd2024CombatCatalog._validate_difficult_terrain(
            {"mode": "area", "difficult_terrain": True,
             "settlements": [{"at": "on_create"}]},
            "fireball",
        )


def test_grease_declares_the_half_its_text_states() -> None:
    """`grease` 的原文第一句就是 "turns it into Difficult Terrain"，数据此前只写了 prone。"""

    catalog = Dnd2024CombatCatalog.from_bundle(RUNTIME.load_bundle("en"))

    assert catalog.spell_effects["grease"]["difficult_terrain"] is True


# --- bounds, forms, and action-bought movement ------------------------------


def _explode_path(*_args, **_kwargs):
    raise AssertionError("an off-board target must not be walked cell by cell")


def test_a_far_off_board_cell_is_refused_without_difficult_terrain(
    sheet, monkeypatch,
) -> None:
    """一个 100_000_000 的坐标在采样任何路径之前就被拒绝。"""

    engine, instance = _combat(sheet, player_cell=(3, 4))
    _set_turn(engine, instance, PLAYER)
    monkeypatch.setattr(terrain_rules, "grid_path_cells", _explode_path)

    resolved = _walk(engine, instance, PLAYER, (100_000_000, 0))

    assert resolved["ok"] is False, resolved
    assert "POSITION_OUT_OF_BOARD" in str(resolved.get("error")), resolved


def test_a_far_off_board_cell_is_refused_with_difficult_terrain(
    sheet, monkeypatch,
) -> None:
    """有泥地也一样：门禁先证明目标格在棋盘内，再算地面价。"""

    engine, instance = _combat(sheet, player_cell=(3, 4))
    _grease(engine, instance)
    _set_turn(engine, instance, PLAYER)
    monkeypatch.setattr(terrain_rules, "grid_path_cells", _explode_path)

    resolved = _walk(engine, instance, PLAYER, (100_000_000, 0))

    assert resolved["ok"] is False, resolved
    assert "POSITION_OUT_OF_BOARD" in str(resolved.get("error")), resolved


def test_no_difficult_zone_never_samples_a_path(sheet, monkeypatch) -> None:
    """没有泥地就没有路价：空棋盘在采样路径之前就返回 0。"""

    engine, instance = _combat(sheet, player_cell=(3, 4))
    combat = _combat_state(instance)
    assert not combat.get("zones")
    monkeypatch.setattr(terrain_rules, "grid_path_cells", _explode_path)

    assert terrain_rules.difficult_terrain_extra_ft(
        combat, PLAYER, {"x": 7, "y": 4},
    ) == 0


def test_terrain_does_not_sample_an_off_board_path(sheet, monkeypatch) -> None:
    """地形自身再防一层：绕过门禁的调用方也拿不到一条一亿步的路径。"""

    engine, instance = _combat(sheet, player_cell=(3, 4))
    _grease(engine, instance)
    combat = _combat_state(instance)
    assert combat.get("zones")
    monkeypatch.setattr(terrain_rules, "grid_path_cells", _explode_path)

    assert terrain_rules.difficult_terrain_extra_ft(
        combat, PLAYER, {"x": 100_000_000, "y": 0},
    ) == 0


def test_a_creature_whose_fly_speed_equals_walk_is_priced_as_flying(sheet) -> None:
    """飞 30、走 30 不是"步行"：预算由飞行出资，泥地不该加价。"""

    assert movement_mode({"walk": 30, "fly": 30}) == "fly"
    engine, instance = _combat(
        sheet, player_cell=(1, 1), bat_cell=(1, 6), mephit_cell=(3, 4),
    )
    _grease(engine, instance)
    _set_turn(engine, instance, MEPHIT)

    batch = _walk_ok(engine, instance, MEPHIT, (7, 4))

    assert _charged(batch) == 20
    assert _combat_state(instance)["economy"]["movement"] == 10


def test_an_active_form_funds_the_move_with_its_own_speeds(sheet) -> None:
    """形态有 speeds 时，脚属于形态而不是原形：飞行形态不付泥地价。"""

    engine, instance = _combat(sheet)
    _grease(engine, instance)
    _combat_state(instance)["enemies"]["goblin-1"]["form"] = {
        "form_id": "flying", "speeds": {"fly": 30},
    }
    _set_turn(engine, instance, GOBLIN)

    batch = _walk_ok(engine, instance, GOBLIN, (5, 5))

    assert _charged(batch) == 25, "10→5 是 25 尺路；飞行不付 (5,5) 的泥地价"


def test_a_grant_without_cost_feet_must_fit_its_distance_after_terrain(
    sheet,
) -> None:
    """15 尺的额度走 15 尺泥地要付 30 尺：按真实移动力算，不能放行。"""

    engine, instance = _combat(sheet, goblin_cell=(3, 4))
    _grease(engine, instance)
    _combat_state(instance)["enemies"]["goblin-1"]["actions"].append({
        "id": "short-step", "name": "Short Step", "kind": "grant_move",
        "cost": "action",
        "distance": {"kind": "speed", "multiplier": 0.5},
        "provokes": True,
    })
    _set_turn(engine, instance, GOBLIN)
    version = int(ruleset_runtime.state(instance)["version"])

    resolved = engine.resolve_intent(instance, {
        "intent_id": "short-step", "type": "move", "expected_version": version,
        "submitted_by": "gm", "actor_id": GOBLIN, "action_id": "short-step",
        "target_cell": {"x": 6, "y": 4},
    }, SequenceRng([1]))

    assert resolved["ok"] is False, resolved
    assert "further than the action allows" in str(resolved.get("error")), resolved


def test_a_forced_push_through_mud_pays_only_the_distance(sheet) -> None:
    """被推过泥地的人没有花自己的速度：强制位移按直线价记账。"""

    engine, instance = _combat(sheet, player_cell=(3, 4))
    _grease(engine, instance)
    combat = _combat_state(instance)
    movement = {"target_cell": {"x": 7, "y": 4}}

    voluntary = _move_event(combat, movement, PLAYER)
    forced = _move_event(combat, movement, PLAYER, forced=True)

    assert voluntary["movement_cost"] == 30
    assert forced["movement_cost"] == 20


def test_a_grant_with_declared_cost_feet_does_not_pay_for_the_ground(
    sheet,
) -> None:
    """跳跃类声明了 cost_feet：几何照旧、扣费按声明，泥地不加价。"""

    engine, instance = _combat(sheet, goblin_cell=(3, 4))
    _grease(engine, instance)
    _combat_state(instance)["enemies"]["goblin-1"]["actions"].append({
        "id": "leap", "name": "Leap", "kind": "grant_move",
        "cost": "action",
        "distance": {"kind": "speed", "multiplier": 0.5},
        "cost_feet": 10,
        "provokes": False,
    })
    _set_turn(engine, instance, GOBLIN)
    version = int(ruleset_runtime.state(instance)["version"])

    resolved = engine.resolve_intent(instance, {
        "intent_id": "leap", "type": "move", "expected_version": version,
        "submitted_by": "gm", "actor_id": GOBLIN, "action_id": "leap",
        "target_cell": {"x": 6, "y": 4},
    }, SequenceRng([1]))

    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    assert _charged(resolved["event_batch"]) == 10
