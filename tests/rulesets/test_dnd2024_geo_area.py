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


@pytest.mark.parametrize("shape", ["cone", "line"])
def test_rotating_shapes_are_refused_until_step_three(shape: str) -> None:
    board = spatial.normalize_board(BOARD)
    with pytest.raises(spatial.SpatialError) as caught:
        spatial.area_intersects_position(board, _area(shape=shape), MEDIUM)
    assert caught.value.code == "AREA_SHAPE_UNSUPPORTED"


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
