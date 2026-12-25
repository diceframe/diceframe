"""S0-GEO13: which cells one move can reach, priced by the gate itself.

The client used to answer this itself (``battleView.ts::gridReachableCells``)
and gate clicks on the approximation.  The server projection now asks the same
question one ``move`` intent asks: a single straight move to ``target_cell``
must fit the board, stop off occupied cells, keep its straight line out of
walls, cross only passable creature spaces (2024 Moving Around Other
Creatures) and cost no more than the movement left.

The tests pin what a "reasonable looking" implementation gets wrong:

* **a wall blocks the straight move; walking around it is a separate move**.
  The projection is not a path search: a cell whose straight line crosses a
  wall is absent even when a bent route could reach it;
* **the price is the gate's** — distance plus mud, deep water, diagonal rule
  and creature-space Difficult Terrain, read through ``terrain.extra_ft``;
* **occupancy and walls refuse the same way the gate refuses**; a creature
  crossed on a straight line must be passable for this mover, and an occupied
  destination is never a legal stop;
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


def test_a_wall_blocks_the_straight_move_and_no_route_is_guessed() -> None:
    """墙后的格不在一次移动的可达集里：绕过去是另一次移动。

    投影与门禁回答同一个问题（一次 ``move`` 的直线位移），所以不再替
    任何人在一次点击里寻路；``move_cost_ft`` 仍只报直线价，墙由门禁拒绝。
    """

    combat = _combat_with({PLAYER: _at(4, 4)}, walls=[_short_wall()])

    assert spatial.wall_blocks(combat["board"], _at(4, 4), _at(4, 5), channel="move") is True

    cells = reachable_cells(combat, PLAYER, budget_ft=30)

    assert (4, 5) not in cells, "直线穿墙的格不可点"
    assert (4, 3) in cells and (3, 4) in cells, "同侧的格照常可达"
    assert move_cost_ft(combat, PLAYER, {"x": 4, "y": 5}) == 5


# --- occupancy -------------------------------------------------------------

def test_another_token_owns_its_cells() -> None:
    combat = _combat_with({PLAYER: _at(0, 0), ENEMY: _at(1, 1)})
    cells = reachable_cells(combat, PLAYER, budget_ft=20)

    assert (1, 1) not in cells, "被占的格不能作为终点"
    assert (1, 0) in cells
    assert (2, 2) not in cells, "未知占据者挡在直线上，不能穿过"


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

def test_mud_is_priced_on_the_same_straight_path_as_the_gate() -> None:
    """斜线穿过两格泥地（+10）：投影报的就是门禁收的 25 尺，没有更便宜的路线。"""

    combat = _combat_with(
        {PLAYER: _at(0, 0)},
        zones={"mud:1": _mud(1.5, 1.5), "mud:2": _mud(2.5, 2.5)},
    )
    cells = reachable_cells(combat, PLAYER, budget_ft=30)

    assert move_cost_ft(combat, PLAYER, {"x": 3, "y": 3}) == 25
    assert cells[(3, 3)] == 25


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
