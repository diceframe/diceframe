"""S0-GEO13: how far a token can actually walk, priced cell by cell.

The client used to answer this itself (``battleView.ts::gridReachableCells``:
a chebyshev radius minus walls, no path search, no difficult terrain) and then
gate clicks on the answer.  An approximation as a gate refuses moves the server
would accept, which is why the authoritative set belongs on this side.

The tests pin four things that a "reasonable looking" implementation gets
wrong:

* **a wall is stepped around, not only shot through**.  ``check_move`` prices
  one straight line, so the reachable set must not be that line;
* **the unit price is the gate's** — ``cell_size`` a step, diagonals included,
  plus ``cell_size`` again when the cell entered is difficult terrain and the
  mover walks.  Reachable agrees with ``terrain.move_cost_ft`` wherever a
  straight move is legal, and is cheaper only where a detour saves mud;
* **occupancy and walls still refuse**, the same predicates the gate uses;
* **nothing of this lands in state**: the projection appears in the gameplay
  view for the acting token and nowhere else.

This file deliberately builds combat dictionaries directly for the pure
function: it takes a combat mapping, not an instance, and a fixture army would
only hide which field a case depends on.  The two projection cases drive the
real start path.
"""

from __future__ import annotations

import pytest

from src.rulesets.dnd2024.combat import spatial
from src.rulesets.dnd2024.combat.terrain import move_cost_ft, reachable_cells
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import monk_draft

from test_dnd2024_grid_combat import _combat, _start

RUNTIME = Dnd2024Runtime()
PLAYER = "player:gm"
ENEMY = "enemy:goblin-1"

MEDIUM = {"w": 1, "h": 1}


@pytest.fixture(scope="module")
def sheet() -> dict:
    return RUNTIME.finalize_character(None, monk_draft(RUNTIME))


def _board(width: int = 6, height: int = 6, walls: list | None = None) -> dict:
    return {
        "id": "scene:test", "width": width, "height": height,
        "cell_size": 5, "distance_metric": "dnd2024",
        "walls": list(walls or []),
    }


def _combat_with(
    positions: dict, *, walls: list | None = None, zones: dict | None = None,
    enemies: dict | None = None, board: dict | None = None,
) -> dict:
    return {
        "position_mode": "grid",
        "board": board or _board(walls=walls),
        "spatial_position": positions,
        "zones": zones or {},
        "enemies": enemies or {},
        "economy": {},
    }


def _at(x: int, y: int, w: int = 1, h: int = 1) -> dict:
    return {"x": x, "y": y, "footprint": {"w": w, "h": h}}


def _mud(x: float, y: float) -> dict:
    """A one-cell patch of difficult terrain, anchored like the real zones."""

    return {
        "projection": "grid_2d", "shape": "cube", "size_ft": 5,
        "origin_point": {"x": x, "y": y}, "difficult_terrain": True,
    }


# --- the shape of the answer ---------------------------------------------

def test_an_open_board_reaches_the_chebyshev_ball_and_never_its_start() -> None:
    """斜走也是 5 尺（``distance_ft`` 是切比雪夫），所以价 = 距离 × 格距。"""

    combat = _combat_with({PLAYER: _at(0, 0)})
    cells = reachable_cells(combat, PLAYER, budget_ft=10)

    assert (0, 0) not in cells, "起点不是「能走到的地方」"
    assert cells == {
        (x, y): 5 * max(x, y)
        for x in range(3) for y in range(3) if (x, y) != (0, 0)
    }


def test_a_zero_budget_reaches_nothing() -> None:
    combat = _combat_with({PLAYER: _at(2, 2)})

    assert reachable_cells(combat, PLAYER, budget_ft=0) == {}
    assert reachable_cells(combat, PLAYER, budget_ft=-5) == {}


def test_a_theatre_combat_has_no_cells_and_no_error() -> None:
    """「哪几格」是一维棋盘答不出的问题，答案只能是空，不是猜。"""

    combat = {
        "position_mode": "theater", "positions": {PLAYER: 0},
        "board": {"wall": None}, "spatial_position": {},
    }

    assert reachable_cells(combat, PLAYER, budget_ft=30) == {}


def test_a_grid_actor_without_a_coordinate_is_empty_not_an_exception() -> None:
    combat = _combat_with({})

    assert reachable_cells(combat, PLAYER, budget_ft=30) == {}


# --- walls ----------------------------------------------------------------

def _short_wall() -> dict:
    """A two-cell wall on the line between (3,5) and (5,5), in cell units."""

    return {"x0": 3.0, "y0": 5.0, "x1": 5.0, "y1": 5.0}


def test_a_wall_is_stepped_around_rather_than_only_shot_through() -> None:
    """直走一步就穿墙（5 尺），绕过墙的右端要三步（15 尺）。

    这正是前端那份近似做不到的事：它逐段判墙，于是墙后整片都不可达——
    而服务端只要求"别穿墙"，不要求"别绕路"。
    """

    combat = _combat_with({PLAYER: _at(4, 4)}, walls=[_short_wall()])

    assert spatial.wall_blocks(combat["board"], _at(4, 4), _at(4, 5), channel="move") is True

    tight = reachable_cells(combat, PLAYER, budget_ft=10)
    loose = reachable_cells(combat, PLAYER, budget_ft=15)

    assert (4, 5) not in tight, "10 尺走不完绕行"
    assert loose[(4, 5)] == 15, "(4,4)→(5,4)→(5,5)→(4,5)"
    # 直线价照旧只收 5 尺——它答的是另一个问题，不会因为绕路而变。
    assert move_cost_ft(combat, PLAYER, {"x": 4, "y": 5}) == 5


# --- occupancy -------------------------------------------------------------

def test_another_token_owns_its_cells() -> None:
    combat = _combat_with({PLAYER: _at(0, 0), ENEMY: _at(1, 1)})
    cells = reachable_cells(combat, PLAYER, budget_ft=10)

    assert (1, 1) not in cells
    assert (1, 0) in cells


def test_a_swarm_claims_no_cell_at_all_so_anyone_may_step_there() -> None:
    """门禁对 swarm 的豁免是双向的（"and vice versa"），可达格必须同一条。"""

    swarm = {"goblin-1": {"traits": [{"id": "swarm"}], "speeds": {"walk": 30}}}
    combat = _combat_with(
        {PLAYER: _at(0, 0), ENEMY: _at(1, 1)}, enemies=swarm,
    )

    assert (1, 1) in reachable_cells(combat, PLAYER, budget_ft=10)


def test_a_swarm_may_walk_into_a_body_that_owns_the_cell() -> None:
    swarm = {"goblin-1": {"traits": [{"id": "swarm"}], "speeds": {"walk": 30}}}
    combat = _combat_with(
        {PLAYER: _at(1, 1), ENEMY: _at(0, 0)}, enemies=swarm,
    )

    assert (1, 1) in reachable_cells(combat, ENEMY, budget_ft=10)


# --- price ----------------------------------------------------------------

def test_mud_costs_one_more_step_and_a_detour_can_beat_the_straight_line() -> None:
    """斜线穿过两格泥地（+10），L 形多走一步但不进泥（+5）：绕路更便宜。"""

    combat = _combat_with(
        {PLAYER: _at(0, 0)},
        zones={"mud:1": _mud(1.5, 1.5), "mud:2": _mud(2.5, 2.5)},
    )
    cells = reachable_cells(combat, PLAYER, budget_ft=30)

    # 直线：3 步 15 尺 + 两格泥 10 尺。
    assert move_cost_ft(combat, PLAYER, {"x": 3, "y": 3}) == 25
    # 折线：(0,0)→(1,0)→(2,1)→(3,2)→(3,3)，4 步 20 尺，一格泥都不进。
    assert cells[(3, 3)] == 20


def test_a_straight_clear_move_prices_exactly_like_move_cost_ft() -> None:
    """无泥无墙时两者必须逐格相等——否则"绕路省下的钱"会变成"少收的钱"。"""

    combat = _combat_with({PLAYER: _at(0, 0)})
    cells = reachable_cells(combat, PLAYER, budget_ft=25)

    assert cells
    for cell, cost in cells.items():
        target = {"x": cell[0], "y": cell[1]}
        assert cost == move_cost_ft(combat, PLAYER, target), cell


def test_a_flyer_crosses_the_same_mud_for_free() -> None:
    """飞行不付地面价（``difficult_terrain_extra_ft`` 的同一条判据）。"""

    enemies = {"goblin-1": {"speeds": {"walk": 30, "fly": 60}}}
    combat = _combat_with(
        {ENEMY: _at(0, 0)},
        zones={"mud:1": _mud(1.5, 1.5), "mud:2": _mud(2.5, 2.5)},
        enemies=enemies,
    )

    assert reachable_cells(combat, ENEMY, budget_ft=30)[(3, 3)] == 15


# --- fear -----------------------------------------------------------------

def test_a_step_that_ends_closer_to_the_feared_source_is_not_reachable() -> None:
    """Frightened 判的是"终点更近"，所以横着走、再走远都是合法的。"""

    combat = _combat_with({PLAYER: _at(2, 2), ENEMY: _at(0, 0)})
    cells = reachable_cells(
        combat, PLAYER, budget_ft=5, approach_sources=[ENEMY],
    )

    assert (1, 1) not in cells, "落进 1 格距离就是靠近"
    assert (2, 1) in cells, "等距（2 格）不算靠近"
    assert (3, 3) in cells
    assert (3, 2) in cells


# --- the projection -------------------------------------------------------

def test_the_gameplay_view_names_the_acting_tokens_reachable_cells(sheet) -> None:
    engine, instance, _ = _start(sheet)
    projected = engine.gameplay_view(instance)["combat"]

    assert projected["current_actor_id"], "开局必须有一个行动者"
    assert "reachable" in projected, projected.keys()
    assert projected["reachable"]["budget_ft"] == int(
        projected["economy"]["movement"] or 0
    )
    cells = projected["reachable"]["cells"]
    assert cells, "行动者的回合开始时至少能走到相邻格"
    for key in cells:
        x, y = key.split(",")
        assert str(int(x)) == x and str(int(y)) == y, key


def test_the_theatre_view_never_grows_the_key(sheet) -> None:
    """theater 的键集合一字不动：加法契约靠"不出现"表达"这里没有"。"""

    engine, instance, _ = _start(sheet, board=False)
    projected = engine.gameplay_view(instance)["combat"]

    assert "reachable" not in projected
    assert "board" not in projected
