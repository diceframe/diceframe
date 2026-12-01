"""S0-GEO1 step 1: areas are judged on the board, not on a line.

The pre-grid model answered "is he in the fog?" with ``|position - origin| <=
radius``.  On a tactical board that reads a coordinate the map never used, so a
fog cloud covered nobody (or everybody) depending on leftovers.  This slice
replaces that with the 2024 grid rule: the origin is a grid intersection, and a
cell is affected when the area covers at least half of it.

Three things are pinned here:

* the coverage rule itself (circle and box against cells, half-cell threshold);
* the two projections stay separate -- theater saves keep the one-dimensional
  answer byte for byte, and a grid zone is refused when it has no 2-D origin
  instead of silently falling back;
* cones and lines are refused rather than approximated, because their rotation
  support is step 3 and a silent 8-direction fallback would pass tests while
  being wrong at any other angle.
"""

from __future__ import annotations

import pytest

from src.rulesets.dnd2024.combat import spatial
from src.rulesets.dnd2024.combat.obscurement import zone_contains, zone_members
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import monk_draft

from test_dnd2024_channel_control import _inject
from test_dnd2024_grid_combat import BOARD, ENEMY, PLAYER, _combat, _start

RUNTIME = Dnd2024Runtime()


@pytest.fixture(scope="module")
def sheet() -> dict:
    return RUNTIME.finalize_character(None, monk_draft(RUNTIME))


def _zone_event(**overrides) -> dict:
    event = {
        "type": "dnd2024.zone.created", "zone_id": "fog:1", "kind": "sphere",
        "level": "heavily", "origin": 0, "radius_ft": 20, "magical": False,
        "spell_ref": "spell:fog_cloud", "caster_id": PLAYER,
        "concentration": True, "rounds_left": 10,
    }
    event.update(overrides)
    return event


# --- coverage -------------------------------------------------------------

def test_a_twenty_foot_sphere_covers_a_disc_not_a_square() -> None:
    """Chebyshev would give 81 cells; half-cell coverage gives the disc."""

    board = spatial.normalize_board(BOARD)
    cells = spatial.area_covered_cells(
        board, {"shape": "sphere", "size_ft": 20, "origin_point": {"x": 5, "y": 5}},
    )

    assert len(cells) == 52
    assert (5, 5) in cells and (4, 4) in cells
    assert (1, 1) not in cells, "20 尺外的角不应被覆盖"
    assert (8, 8) not in cells, "对角线角格覆盖不足一半"
    # 关于格交点 (5, 5) 对称：格 [i, i+1] 镜像到 [9-i, 10-i]。
    assert all((9 - i, 9 - j) in cells for i, j in cells)


def test_a_five_foot_sphere_lands_on_the_four_cells_around_the_intersection() -> None:
    board = spatial.normalize_board(BOARD)
    cells = spatial.area_covered_cells(
        board, {"shape": "sphere", "size_ft": 5, "origin_point": {"x": 5, "y": 5}},
    )

    assert cells == {(4, 4), (4, 5), (5, 4), (5, 5)}


def test_a_cube_is_its_edge_and_stays_axis_aligned() -> None:
    board = spatial.normalize_board(BOARD)
    cells = spatial.area_covered_cells(
        board, {"shape": "cube", "size_ft": 20, "origin_point": {"x": 5, "y": 5}},
    )

    assert cells == {
        (i, j) for i in range(3, 7) for j in range(3, 7)
    }


@pytest.mark.parametrize("shape", ["cone", "line"])
def test_rotating_shapes_are_refused_until_step_three(shape: str) -> None:
    board = spatial.normalize_board(BOARD)
    with pytest.raises(spatial.SpatialError) as caught:
        spatial.area_covered_cells(
            board, {"shape": shape, "size_ft": 15, "origin_point": {"x": 5, "y": 5}},
        )
    assert caught.value.code == "AREA_SHAPE_UNSUPPORTED"


def test_a_grid_area_without_an_origin_is_refused() -> None:
    board = spatial.normalize_board(BOARD)
    with pytest.raises(spatial.SpatialError) as caught:
        spatial.area_covered_cells(board, {"shape": "sphere", "size_ft": 20})
    assert caught.value.code == "MISSING_AREA_ORIGIN"


# --- membership on the board ---------------------------------------------

def test_a_grid_zone_is_judged_by_cells(sheet) -> None:
    engine, instance, _ = _start(sheet)
    # 原点放在敌人所在格的格心 (5.5, 5.5)；玩家在 (1, 1)，距离约 32 尺。
    _inject(engine, instance, [_zone_event(
        projection="grid_2d", origin_point={"x": 5.5, "y": 5.5},
    )])
    combat = _combat(instance)

    assert engine.obscurement_row(combat, ENEMY)["level"] == "heavily"
    assert engine.obscurement_row(combat, PLAYER)["level"] == "none"


def test_a_grid_zone_without_an_origin_raises_instead_of_covering_nobody(
    sheet,
) -> None:
    """半吊子的二维区域必须响亮地失败，不能退化成“谁都不在”。"""

    _, instance, _ = _start(sheet)
    combat = _combat(instance)
    zone = {"projection": "grid_2d", "shape": "sphere", "size_ft": 20}

    with pytest.raises(spatial.SpatialError) as caught:
        zone_contains(combat, zone, ENEMY)
    assert caught.value.code == "MISSING_AREA_ORIGIN"


def test_theater_zones_keep_the_one_dimensional_answer() -> None:
    combat = {
        "positions": {"a": 10, "b": 25, "c": 31},
        "zones": {},
    }
    zone = {"shape": "sphere", "radius_ft": 20, "origin": 10}

    assert zone_contains(combat, zone, "a") is True
    assert zone_contains(combat, zone, "b") is True
    assert zone_contains(combat, zone, "c") is False
    assert zone_members(combat, zone) == ["a", "b"]


def test_a_cube_uses_half_its_edge_in_the_one_dimensional_projection() -> None:
    combat = {"positions": {"edge": 7, "past": 8}}
    zone = {"shape": "cube", "size_ft": 15, "origin": 0}

    assert zone_contains(combat, zone, "edge") is True
    assert zone_contains(combat, zone, "past") is False
