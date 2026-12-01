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
    # 原点在敌人所在格的格交点 (5, 5)（2024 DMG 的位置口径）；玩家在 (1, 1)。
    _inject(engine, instance, [_zone_event(
        projection="grid_2d", origin_point={"x": 5, "y": 5},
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


# --- the origin is an intersection, and that difference is visible ---------
#
# A 20-foot sphere takes 52 cells around an intersection and 45 around a cell
# centre.  Both numbers are correct arithmetic; only one is the 2024 rule, and
# the difference is exactly the bug where a zone is judged around the middle of
# a token's cell instead of around the corner the spell is placed on.

def test_the_same_sphere_covers_fifty_two_cells_on_an_intersection_and_forty_five_on_a_centre() -> None:
    board = spatial.normalize_board(BOARD)
    on_intersection = spatial.area_covered_cells(
        board, {"shape": "sphere", "size_ft": 20, "origin_point": {"x": 5, "y": 5}},
    )
    on_centre = spatial.area_covered_cells(
        board,
        {"shape": "sphere", "size_ft": 20, "origin_point": {"x": 5.5, "y": 5.5}},
    )

    assert len(on_intersection) == 52
    assert len(on_centre) == 45


def test_an_actor_zone_origin_lands_on_the_intersection_not_the_cell_centre() -> None:
    combat = {"spatial_position": {ENEMY: {"x": 5, "y": 5, "footprint": {"w": 1, "h": 1}}}}

    assert spatial.zone_origin_point(combat, ENEMY) == {"x": 5.0, "y": 5.0}
    assert spatial.anchor_intersection({"x": 5, "y": 5, "footprint": {"w": 1, "h": 1}}) == {
        "x": 5.0, "y": 5.0,
    }


def test_the_origin_snap_is_a_choice_not_a_rule_of_the_geometry() -> None:
    """网格约定把原点放交点；放中心同样合法，几何两种都算得对。

    这条钉住的是分层：``area_covered_cells`` 收任意浮点原点，"放哪"由调用方
    决定。某天有了 targeting 意图，施法者可以自己选点，不需要改几何。
    """

    combat = {"spatial_position": {ENEMY: {"x": 5, "y": 5, "footprint": {"w": 1, "h": 1}}}}
    board = spatial.normalize_board(BOARD)

    on_intersection = spatial.zone_origin_point(
        combat, ENEMY, snap=spatial.ORIGIN_INTERSECTION,
    )
    on_centre = spatial.zone_origin_point(combat, ENEMY, snap=spatial.ORIGIN_CENTRE)

    assert on_intersection == {"x": 5.0, "y": 5.0}
    assert on_centre == {"x": 5.5, "y": 5.5}
    assert len(spatial.area_covered_cells(
        board, {"shape": "sphere", "size_ft": 20, "origin_point": on_intersection},
    )) == 52
    assert len(spatial.area_covered_cells(
        board, {"shape": "sphere", "size_ft": 20, "origin_point": on_centre},
    )) == 45


def test_an_arbitrary_point_is_a_legal_origin() -> None:
    """不在格上、也不在格心的点，几何照样接受（自由放置的最终形态）。"""

    board = spatial.normalize_board(BOARD)
    area = {"shape": "sphere", "size_ft": 20, "origin_point": {"x": 4.75, "y": 6.2}}

    cells = spatial.area_covered_cells(board, area)

    assert cells
    assert (4, 6) in cells
    assert spatial.snap_origin({"x": 4.75, "y": 6.2}, spatial.ORIGIN_CENTRE) == {
        "x": 4.75, "y": 6.2,
    }
    assert spatial.snap_origin({"x": 4.75, "y": 6.2}, spatial.ORIGIN_INTERSECTION) == {
        "x": 4.0, "y": 6.0,
    }


def test_an_unknown_origin_snap_is_refused() -> None:
    with pytest.raises(spatial.SpatialError) as caught:
        spatial.snap_origin({"x": 5, "y": 5}, "cell-centre-ish")
    assert caught.value.code == "INVALID_ORIGIN_SNAP"


def test_a_large_creature_anchors_its_zone_on_a_corner_of_its_footprint() -> None:
    """2×2 生物的格心 (6.0, 6.0) 已是格交点；取整不该把它再挪半格。"""

    position = {"x": 5, "y": 5, "footprint": {"w": 2, "h": 2}}

    assert spatial.anchor_intersection(position) == {"x": 6.0, "y": 6.0}


def test_a_multi_cell_creature_is_inside_when_one_of_its_cells_is() -> None:
    """占 4 格的生物压在一个只盖住它一格的小区域上：只看锚点格会整只漏掉。"""

    board = spatial.normalize_board(BOARD)
    # 5 尺球放在格交点 (7, 6)：正好覆盖 (6, 5)/(6, 6)/(7, 5)/(7, 6) 四格。
    area = {"shape": "sphere", "size_ft": 5, "origin_point": {"x": 7, "y": 6}}
    covered = spatial.area_covered_cells(board, area)

    position = {"x": 5, "y": 5, "footprint": {"w": 2, "h": 2}}
    assert covered & {(5, 5), (6, 5), (5, 6), (6, 6)} == {(6, 5), (6, 6)}
    assert (5, 5) not in covered, "锚点格必须不在区域里"
    assert spatial.area_contains_position(board, area, position) is True


def test_the_cast_path_refuses_a_grid_zone_when_the_anchor_has_no_cell() -> None:
    """没有格就拒绝施放，而不是落一个默认 theater_1d 的区域。"""

    from dnd2024_monk_common import SequenceRng
    from src.engine.modules import ruleset_runtime
    from test_dnd2024_combat import _instance as _castable

    engine, instance = _castable(wizard=True)
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    for bucket in canonical["spellcasting"]["class"].values():
        if (
            isinstance(bucket, list)
            and any(isinstance(item, str) and item.startswith("spell:") for item in bucket)
            and "spell:fog_cloud" not in bucket
        ):
            bucket.append("spell:fog_cloud")
    resolved_start = engine.resolve_intent(instance, {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [__import__("dnd2024_monk_common").goblin(position=5)],
        "player_positions": {"gm": 0},
        "board": {**BOARD, "walls": []},
        "spatial_positions": {PLAYER: {"x": 1, "y": 1}, ENEMY: {"x": 5, "y": 5}},
    }, SequenceRng([20, 1]))
    assert resolved_start["ok"] is True, resolved_start
    engine.apply_batch(instance, resolved_start["event_batch"])

    state = ruleset_runtime.state(instance)
    # The caster has a cell; the *target the zone is anchored on* does not.  The
    # older code wrote no origin here and the reducer filled in ``theater_1d``,
    # so the fog was silently judged on the 1-D ``positions`` axis.  Today the
    # transaction must be refused instead.
    state["combat"]["spatial_position"].pop(ENEMY)

    resolved = engine.resolve_intent(instance, {
        "intent_id": "cast-fog", "type": "cast_spell",
        "expected_version": int(ruleset_runtime.state(instance).get("version", 0)),
        "submitted_by": "gm", "actor_id": PLAYER,
        "spell_ref": "spell:fog_cloud", "slot_level": 1, "target_ids": [ENEMY],
    }, SequenceRng([]))

    assert resolved["ok"] is False, resolved
    # Whichever guard answers first, the transaction is refused: a grid zone is
    # either fully placed or not created at all.
    assert "MISSING_SPATIAL_POSITION" in str(resolved)


def test_a_grid_roster_with_a_cell_less_actor_raises_instead_of_dropping_it() -> None:
    """名单里的人没坐标时不能静默变少：那是"不在区域内"之外的另一个答案。"""

    board = {"id": "scene:chapel", "cell_size": 5}
    zone = {
        "projection": "grid_2d", "shape": "sphere", "size_ft": 20,
        "origin_point": {"x": 5, "y": 5},
    }
    reachable = {
        "board": board,
        "spatial_position": {PLAYER: {"x": 5, "y": 5, "footprint": {"w": 1, "h": 1}}},
    }
    unreachable = {
        "board": board,
        # The roster lists the enemy, but nothing on the board says where it is.
        "spatial_position": {PLAYER: {"x": 1, "y": 1}, ENEMY: None},
    }

    assert zone_members(reachable, zone) == [PLAYER]
    with pytest.raises(spatial.SpatialError) as caught:
        zone_members(unreachable, zone)
    assert caught.value.code == "MISSING_SPATIAL_POSITION"
