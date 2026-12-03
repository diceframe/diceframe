"""S0-GEO2: areas are judged against units, not against cells.

Step 1 (S0-GEO1) asked "does this cell end up at least half covered?" and ORed
the answers per creature.  That is the wrong judged object: a 3x3 creature then
becomes nine separate questions, and the OR makes big creatures easier to clip
than small ones.  This slice asks one question instead -- does the shape overlap
this token's footprint at all -- and drops the cell layer from the judgement
path entirely.

Four things are pinned here:

* **any positive overlap counts** (D5).  A template that merely touches the
  footprint edge is still a miss, because ``_AREA_TOUCH_EPSILON_FT2`` is
  numerical hygiene, not a threshold;
* **bigger is not harder to hit**.  A 5-ft cube overlaps 6% of a Gargantuan's
  footprint and that is a hit -- the relative-threshold candidate ("half the
  unit") would miss it, and we do not want it back by accident;
* **the two projections stay separate** -- theater saves keep the
  one-dimensional answer byte for byte, and a grid zone is refused when it has
  no 2-D origin instead of silently falling back;
* **the projection names the affected units**, so a UI can highlight them
  without re-deriving membership from geometry.
"""

from __future__ import annotations

import pytest

from src.rulesets.dnd2024.combat import spatial
from src.rulesets.dnd2024.combat.obscurement import (
    affecting_zones,
    zone_contains,
    zone_members,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import monk_draft

from test_dnd2024_channel_control import _inject
from test_dnd2024_grid_combat import BOARD, ENEMY, PLAYER, _combat, _start

RUNTIME = Dnd2024Runtime()


@pytest.fixture(scope="module")
def sheet() -> dict:
    return RUNTIME.finalize_character(None, monk_draft(RUNTIME))


#: 一格 5 尺；格坐标 (5, 5) 的底座是 25..30 尺见方。
MEDIUM = {"x": 5, "y": 5, "footprint": {"w": 1, "h": 1}}
LARGE = {"x": 5, "y": 5, "footprint": {"w": 2, "h": 2}}
GARGANTUAN = {"x": 5, "y": 5, "footprint": {"w": 4, "h": 4}}


def _zone_event(**overrides) -> dict:
    event = {
        "type": "dnd2024.zone.created", "zone_id": "fog:1", "kind": "sphere",
        "level": "heavily", "origin": 0, "radius_ft": 20, "magical": False,
        "spell_ref": "spell:fog_cloud", "caster_id": PLAYER,
        "concentration": True, "rounds_left": 10,
    }
    event.update(overrides)
    return event


def _area(**overrides) -> dict:
    area = {"shape": "sphere", "size_ft": 20, "origin_point": {"x": 5, "y": 5}}
    area.update(overrides)
    return area


# --- the judged object is the unit ----------------------------------------

def test_a_medium_unit_is_hit_when_the_edge_only_clips_it() -> None:
    """约 4 ft² 的擦碰：旧口径要求格内 12.5 ft²，会漏掉。"""

    board = spatial.normalize_board(BOARD)
    area = _area(origin_point={"x": 9.8, "y": 5})

    assert spatial.area_intersects_position(board, area, MEDIUM) is True


def test_a_five_foot_cube_still_reaches_a_gargantuan() -> None:
    """6.25% 覆盖也是命中——相对阈值（"半个单位"）会判不中。"""

    board = spatial.normalize_board(BOARD)
    area = _area(shape="cube", size_ft=5, origin_point={"x": 5.5, "y": 5.5})

    assert spatial.area_intersects_position(board, area, GARGANTUAN) is True


def test_a_five_foot_cube_on_an_intersection_hits_a_neighbour() -> None:
    """旧口径下这个立方体覆盖 0 格：一个真实存在的区域影响零人。"""

    board = spatial.normalize_board(BOARD)
    area = _area(shape="cube", size_ft=5, origin_point={"x": 5, "y": 5})

    assert spatial.area_intersects_position(board, area, MEDIUM) is True


def test_a_large_unit_clipped_on_one_corner_counts_as_hit_on_purpose() -> None:
    """6.25% 就把 2x2 判进来是 A 的定义，不是缺陷。

    上一轮的整份调研就是因为这个数字发起的。要改的是口径（GAP-63 里的
    选项层），不是这里：A 只判"碰没碰到"，不判"碰到多少"。
    """

    board = spatial.normalize_board(BOARD)
    area = _area(shape="cube", size_ft=5, origin_point={"x": 5, "y": 5})

    assert spatial.area_intersects_position(board, area, LARGE) is True


def test_a_template_that_only_touches_the_edge_does_not_hit() -> None:
    """半径 20 的球心在 (50, 25) 尺，与 30 尺那条边恰好相切，交面积为 0。"""

    board = spatial.normalize_board(BOARD)
    area = _area(origin_point={"x": 10, "y": 5})

    assert spatial.area_intersects_position(board, area, MEDIUM) is False


def test_a_tangent_with_an_arbitrary_origin_does_not_hit() -> None:
    """原点允许任意浮点（D8），所以相切的残差可以是**正**的一小撮。

    这个配置交面积算出来是 +2.8e-14 ft²：单纯写 ``> 0`` 会判命中，ε 就是为它
    留的。它挡的是浮点，不是覆盖率——0.01 ft² 的擦碰照样命中。
    """

    board = spatial.normalize_board(BOARD)
    area = _area(size_ft=37, origin_point={"x": -2.4, "y": 5.74})

    assert spatial.area_intersects_position(board, area, MEDIUM) is False


def test_a_fifteen_foot_cone_is_a_53_degree_triangle() -> None:
    """半角 atan(0.5)：15 尺处宽 15 尺。

    「宽」用单位判：正前方 5 尺偏一格还在里面，偏两格就出去了。这比数格更准，
    因为它问的是 token 的底座与三角形有没有正面积相交。
    """

    board = spatial.normalize_board(BOARD)
    cone = {
        "shape": "cone", "size_ft": 15, "direction_deg": 0,
        "origin_point": {"x": 5, "y": 5},
    }

    assert spatial.area_intersects_position(
        board, cone, {"x": 6, "y": 5, "footprint": {"w": 1, "h": 1}},
    ) is True, "正前方"
    assert spatial.area_intersects_position(
        board, cone, {"x": 6, "y": 4, "footprint": {"w": 1, "h": 1}},
    ) is True, "偏一格仍在 53° 内"
    assert spatial.area_intersects_position(
        board, cone, {"x": 6, "y": 3, "footprint": {"w": 1, "h": 1}},
    ) is False, "偏两格已在锥外"


def test_a_longer_cone_grows_without_changing_its_angle() -> None:
    """延长只加射程，不改张角：同一个远处目标，15 尺够不到、30 尺够得到。"""

    board = spatial.normalize_board(BOARD)
    far = {"x": 10, "y": 5, "footprint": {"w": 1, "h": 1}}
    short = {"shape": "cone", "size_ft": 15, "direction_deg": 0,
             "origin_point": {"x": 5, "y": 5}}
    longer = {"shape": "cone", "size_ft": 30, "direction_deg": 0,
              "origin_point": {"x": 5, "y": 5}}

    assert spatial.area_intersects_position(board, short, far) is False
    assert spatial.area_intersects_position(board, longer, far) is True


def test_a_line_of_width_five_reaches_two_columns() -> None:
    """5 尺宽的带居中在格交点上：两侧各占半格，所以相邻两列都算。

    按单位判，这条断言就变成"带子两侧的 token 都在里面、再往外一格就不在"。
    """

    board = spatial.normalize_board({"id": "scene:line", "width": 24, "height": 12,
                                     "cell_size": 5})
    line = {
        "shape": "line", "length_ft": 100, "width_ft": 5, "direction_deg": 0,
        "origin_point": {"x": 0, "y": 5},
    }

    assert spatial.area_intersects_position(
        board, line, {"x": 2, "y": 4, "footprint": {"w": 1, "h": 1}},
    ) is True
    assert spatial.area_intersects_position(
        board, line, {"x": 2, "y": 5, "footprint": {"w": 1, "h": 1}},
    ) is True
    assert spatial.area_intersects_position(
        board, line, {"x": 2, "y": 3, "footprint": {"w": 1, "h": 1}},
    ) is False


def test_a_line_without_a_direction_is_refused() -> None:
    board = spatial.normalize_board(BOARD)
    with pytest.raises(spatial.SpatialError) as caught:
        spatial.area_intersects_position(
            board,
            {"shape": "line", "length_ft": 60, "width_ft": 5,
             "origin_point": {"x": 0, "y": 5}},
            MEDIUM,
        )
    assert caught.value.code == "MISSING_AREA_DIRECTION"


def test_a_grid_area_without_an_origin_is_refused() -> None:
    board = spatial.normalize_board(BOARD)
    with pytest.raises(spatial.SpatialError) as caught:
        spatial.area_intersects_position(
            board, {"shape": "sphere", "size_ft": 20}, MEDIUM,
        )
    assert caught.value.code == "MISSING_AREA_ORIGIN"


# --- membership on the board ---------------------------------------------

def _grid_combat(*positions: tuple[str, dict], zones: dict | None = None) -> dict:
    return {
        "board": dict(BOARD),
        "spatial_position": {actor_id: dict(position) for actor_id, position in positions},
        "zones": zones or {},
    }


def test_zone_members_lists_multi_cell_units_in_a_stable_order() -> None:
    combat = _grid_combat(
        ("player:large", LARGE),
        ("enemy:far", {"x": 9, "y": 5, "footprint": {"w": 1, "h": 1}}),
    )
    zone = {
        "projection": "grid_2d", "shape": "cube", "size_ft": 5,
        "origin_point": {"x": 5.5, "y": 5.5},
    }

    assert zone_members(combat, zone) == ["player:large"]


def test_an_actor_without_a_cell_is_not_in_a_grid_zone() -> None:
    combat = _grid_combat(("player:large", LARGE))
    zone = {
        "projection": "grid_2d", "shape": "cube", "size_ft": 5,
        "origin_point": {"x": 5.5, "y": 5.5},
    }

    assert zone_contains(combat, zone, "enemy:ghost") is False


def test_affecting_zones_skips_an_ally_only_zone_for_an_enemy() -> None:
    zone = {
        "projection": "grid_2d", "shape": "sphere", "size_ft": 20,
        "origin_point": {"x": 5.5, "y": 5.5}, "beneficiaries": "allies",
    }
    combat = _grid_combat(
        ("player:gm", MEDIUM), ("enemy:goblin-1", MEDIUM), zones={"ward:1": zone},
    )

    assert affecting_zones(combat, "player:gm") == ["ward:1"]
    assert affecting_zones(combat, "enemy:goblin-1") == []


def test_a_grid_zone_is_judged_by_the_footprint(sheet) -> None:
    engine, instance, _ = _start(sheet)
    # 原点放在敌人所在格的格心 (5.5, 5.5)；玩家在 (1, 1)，距离约 32 尺。
    _inject(engine, instance, [_zone_event(
        projection="grid_2d", origin_point={"x": 5.5, "y": 5.5},
    )])
    combat = _combat(instance)

    assert engine.obscurement_row(combat, ENEMY)["level"] == "heavily"
    assert engine.obscurement_row(combat, PLAYER)["level"] == "none"


def test_the_actor_view_names_the_zones_that_affect_it(sheet) -> None:
    engine, instance, _ = _start(sheet)
    _inject(engine, instance, [_zone_event(
        projection="grid_2d", origin_point={"x": 5.5, "y": 5.5},
    )])
    combat = _combat(instance)

    assert engine._actor_view(instance, combat, ENEMY)["zones"] == ["fog:1"]
    assert engine._actor_view(instance, combat, PLAYER)["zones"] == []

    # 端到端契约回归：发往前端的 gameplay_view().combat.actors 必须透传 zones。
    projected = engine.gameplay_view(instance)["combat"]["actors"]
    by_id = {row["actor_id"]: row for row in projected}
    assert by_id[ENEMY]["zones"] == ["fog:1"]
    assert by_id[PLAYER]["zones"] == []


def test_allies_beneficiary_zone_respects_enemy_caster_side() -> None:
    combat = {
        "positions": {"player:gm": 0, "enemy:goblin-1": 0},
        "zones": {
            "enemy_ward": {
                "shape": "sphere", "radius_ft": 20, "origin": 0,
                "beneficiaries": "allies", "caster_id": "enemy:shaman-1",
            },
        },
    }
    assert affecting_zones(combat, "enemy:goblin-1") == ["enemy_ward"]
    assert affecting_zones(combat, "player:gm") == []


def test_empty_origin_point_dict_raises_missing_area_origin(sheet) -> None:
    _, instance, _ = _start(sheet)
    combat = _combat(instance)
    zone = {"projection": "grid_2d", "shape": "sphere", "size_ft": 20, "origin_point": {}}
    with pytest.raises(spatial.SpatialError) as caught:
        zone_contains(combat, zone, ENEMY)
    assert caught.value.code == "MISSING_AREA_ORIGIN"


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


def test_a_rotated_zone_keeps_its_geometry_once_it_is_stored(sheet) -> None:
    """锥的方向与线的宽必须随区域一起落盘。

    `apply_area_fields` 把它们写进 `zone.created`，reducer 原先只存
    shape / size / origin，于是区域一入库就丢了朝向：下一次判定要么抛
    `MISSING_AREA_DIRECTION`，要么按默认朝向给出另一个答案。这里断言
    的是"入了库还能算"，不是"事件里带了这个键"。
    """

    engine, instance, _ = _start(sheet)
    _inject(engine, instance, [
        _zone_event(
            zone_id="cone:1", kind="cone", shape="cone", size_ft=15,
            projection="grid_2d", origin_point={"x": 5.5, "y": 5.5},
            direction_deg=90,
        ),
        _zone_event(
            zone_id="line:1", kind="line", shape="line", size_ft=0,
            length_ft=60, width_ft=5,
            projection="grid_2d", origin_point={"x": 0.5, "y": 5.5},
            direction_deg=0,
        ),
    ])
    combat = _combat(instance)

    cone = combat["zones"]["cone:1"]
    assert cone["direction_deg"] == 90.0
    assert cone["size_ft"] == 15
    line = combat["zones"]["line:1"]
    assert (line["length_ft"], line["width_ft"]) == (60, 5)
    assert line["direction_deg"] == 0.0

    # 两个区域都能回答"谁在里面"，没有因为缺几何而抛错。
    assert isinstance(zone_contains(combat, cone, ENEMY), bool)
    assert isinstance(zone_contains(combat, line, ENEMY), bool)


# --- theater projection stays byte for byte -------------------------------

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


def test_a_cube_originating_from_you_only_extends_forward() -> None:
    """`thunderwave` 的立方贴在施法者身上，朝一个方向展开；居中立方则四面都有。

    按单位判：源点身后一格的 token 只在居中立方里，贴面立方碰不到它。
    """

    board = spatial.normalize_board(BOARD)
    behind = {"x": 4, "y": 5, "footprint": {"w": 1, "h": 1}}
    ahead = {"x": 6, "y": 5, "footprint": {"w": 1, "h": 1}}
    centred = {"shape": "cube", "size_ft": 15, "origin_point": {"x": 5, "y": 5}}
    face = {
        "shape": "cube", "size_ft": 15, "origin_mode": "face",
        "direction_deg": 0, "origin_point": {"x": 5, "y": 5},
    }

    assert spatial.area_intersects_position(board, centred, behind) is True, \
        "居中立方在源点身后也有"
    assert spatial.area_intersects_position(board, face, behind) is False, \
        "贴面立方不应当出现在源点身后"
    assert spatial.area_intersects_position(board, face, ahead) is True
