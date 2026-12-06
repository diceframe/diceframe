"""S0-GEO6: a cone's and a line's apex is a point on the caster's footprint.

Before this slice the apex was the footprint **centre**, which meant the template
always covered the cell the caster stood in (12.5% of it at the centre, 25% from a
corner), and the only thing keeping the caster out of the damage was the data's
``subject: others``.  Two rules for one fact, re-argued every time a shape or a
size was added.

What is pinned here:

* the candidate table is 8 apexes x 8 directions, and exactly the pairs whose
  template does not open through the source cell survive (32 of 64);
* the survival test is geometry (``turn_is_clear``), not a table of forbidden
  angle numbers -- it answers the same for a 2x2 footprint and for a line;
* a cast that only chose a direction still gets a safe apex, derived
  deterministically, and the derivation prefers an edge midpoint so the axis
  agrees with the direction the player pointed at;
* an explicit ``area_origin`` is held to the same two rules, so the field is not
  a second, unverified way to place a template.

The theater branch is untouched: a 1D fight has no 2D apex, so it still uses
``subject: others`` to keep the caster out.  This slice only downgrades that rule
from "necessary" to "guard" on a board.
"""

from __future__ import annotations

import math

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import apex, spatial, targeting

from dnd2024_monk_common import SequenceRng

from test_dnd2024_aoe_damage_spells import _engine_and_cast, _hit, _saved, MIRA

CELL = 5
DIRECTIONS = (0.0, 45.0, 90.0, 135.0, 180.0, 225.0, 270.0, 315.0)
CONE = {"shape": "cone", "size_ft": 15}
LINE = {"shape": "line", "length_ft": 100, "width_ft": 5}


def _at(x: int, y: int, width: int = 1, height: int = 1) -> dict:
    return {"x": x, "y": y, "footprint": {"w": width, "h": height}}


# --- the candidate table ----------------------------------------------------


def test_a_cone_offers_thirty_two_of_sixty_four_pairs() -> None:
    """8 顶点 × 8 方向 = 64；只有不自交的 32 对进表。

    顶点与方向的分布必须一起钉住：只数总数会让「角多一个、中点少一个」这种
    此消彼长照样绿。
    """

    position = _at(3, 4)
    from_corner = sum(
        1 for corner in apex.footprint_corners(position) for d in DIRECTIONS
        if apex.turn_is_clear(CONE, position, corner, d)
    )
    from_midpoint = sum(
        1 for mid in apex.footprint_edge_midpoints(position) for d in DIRECTIONS
        if apex.turn_is_clear(CONE, position, mid, d)
    )

    # 角：指向该角所在象限的 3 个方向被筛掉，留 5 个。
    assert from_corner == 4 * 5
    # 边中点：沿边张开的那 5 个方向会切进格子，只剩垂直朝外的 3 个。
    assert from_midpoint == 4 * 3
    assert from_corner + from_midpoint == 32


def test_the_rejected_pairs_really_cover_the_source_cell() -> None:
    """被筛掉的 32 对不是「本来就没生成」，而是真的盖住了自己那格。"""

    position = _at(3, 4)
    clear, covered = [], []
    for point in apex.footprint_apexes(position):
        for degrees in DIRECTIONS:
            area = apex.turn_overlap_area(CONE, position, point, degrees)
            (clear if area <= 1e-6 else covered).append((point, degrees, area))

    assert len(clear) == 32
    assert len(covered) == 32
    # 每一对都真的盖住了一部分格子；其中角上的两个典型量是擦边 6.25 ft²
    # （一格的 25%）与对角 16.67 ft²。边中点还会出现更小的 1.56 / 7.29。
    assert all(area > 1e-6 for _, _, area in covered)
    assert {6.25, 16.67} <= {round(area, 2) for _, _, area in covered}


def test_the_survival_test_is_geometry_not_a_table() -> None:
    """同一个判据对 2×2、对线、对别的格子尺寸都给同一个答案。"""

    two_by_two = _at(3, 4, 2, 2)
    assert sum(
        1 for point in apex.footprint_apexes(two_by_two) for d in DIRECTIONS
        if apex.turn_is_clear(CONE, two_by_two, point, d)
    ) == 32
    # 线：每个边中点只剩垂直朝外的 1 个，每个角剩下 3 个 —— 4 + 12 = 16。
    assert sum(
        1 for point in apex.footprint_apexes(_at(3, 4)) for d in DIRECTIONS
        if apex.turn_is_clear(LINE, _at(3, 4), point, d)
    ) == 16
    # 换格子尺寸，仍然 32：判据里没有「5 尺一格」的假设。
    assert sum(
        1 for point in apex.footprint_apexes(_at(3, 4)) for d in DIRECTIONS
        if apex.turn_is_clear(CONE, _at(3, 4), point, d, cell=10)
    ) == 32


# --- the derived default ----------------------------------------------------


@pytest.mark.parametrize("degrees", DIRECTIONS)
def test_a_direction_alone_derives_an_apex_that_is_clear(degrees: float) -> None:
    """玩家只点方向时，默认顶点必须不自交，而且每次都选同一个。"""

    position = _at(3, 4)
    point = apex.turn_origin(CONE, position, degrees)

    assert point is not None
    assert point in apex.footprint_apexes(position)
    assert apex.turn_is_clear(CONE, position, point, degrees)
    assert apex.turn_origin(CONE, position, degrees) == point


CARDINAL_TO_MIDPOINT = {
    0.0: (4.0, 4.5),    # 东：东边中点，中轴正过格心
    90.0: (3.5, 5.0),   # 南
    180.0: (3.0, 4.5),  # 西
    270.0: (3.5, 4.0),  # 北
}
DIAGONAL_TO_CORNER = {
    45.0: (4.0, 5.0),    # 东南角
    135.0: (3.0, 5.0),   # 西南角
    225.0: (3.0, 4.0),   # 西北角
    315.0: (4.0, 4.0),   # 东北角
}


@pytest.mark.parametrize("degrees", DIRECTIONS)
def test_the_derived_apex_is_the_one_sitting_on_the_aim(degrees: float) -> None:
    """默认顶点取「方位最接近瞄准方向」的那个：正轴落在边中点，对角落在角上。

    这条是 D1 的实测理由。只按「第一个不自交」挑（边中点先、角后）时，斜向
    45° 会落在侧边中点，锥轴偏 45°；实测全角度平均偏 26.3°、最远 63°——玩家
    点哪儿锥朝别处。改成最近方位后平均 11.2°、上限 22°（八点方位格的量化误差）。
    """

    position = _at(3, 4)
    point = apex.turn_origin(CONE, position, degrees)

    expected = {**CARDINAL_TO_MIDPOINT, **DIAGONAL_TO_CORNER}[degrees]
    assert point == expected


def test_the_derived_apex_never_drifts_more_than_the_lattice() -> None:
    """连续角度下，顶点方位偏离瞄准方向不超过 22.5°（八点方位格的量化上限）。"""

    position = _at(3, 4)
    centre = (3.5, 4.5)
    worst = 0.0
    for degrees in range(360):
        point = apex.turn_origin(CONE, position, float(degrees))
        assert point is not None, degrees
        bearing = math.degrees(
            math.atan2(point[1] - centre[1], point[0] - centre[0])
        )
        delta = abs((bearing - degrees + 180) % 360 - 180)
        worst = max(worst, delta)
    assert worst <= 22.5


def test_a_two_by_two_caster_derives_from_its_outer_edge() -> None:
    position = _at(3, 4, 2, 2)

    for degrees in (0.0, 90.0, 180.0, 270.0):
        point = apex.turn_origin(CONE, position, degrees)
        assert point is not None
        assert point in apex.footprint_edge_midpoints(position)
        assert apex.turn_is_clear(CONE, position, point, degrees)
    # 斜向落在外层四角，不在中心那条十字上。
    for degrees in (45.0, 135.0, 225.0, 315.0):
        point = apex.turn_origin(CONE, position, degrees)
        assert point is not None
        assert point in apex.footprint_corners(position)
        assert apex.turn_is_clear(CONE, position, point, degrees)


# --- the cast path ----------------------------------------------------------


def test_a_cast_that_names_no_apex_still_keeps_the_caster_out() -> None:
    """只给方向施放锥：施法者既不在豁免名单里，也不掉血。

    这是本片真正的验收点——数据里那条 `subject: others` 还在，但它不再是
    「因为几何必然自伤」的补救；把 `turn_is_clear` 弄错，这条会先红。
    """

    _, _, resolved, events = _engine_and_cast(
        "spell:cone_of_cold", caster_cell=(4, 4),
        goblin_cells=[(12, 4), (4, 12)],
    )

    assert resolved is not None and resolved["ok"] is True, resolved
    assert MIRA not in _saved(events)
    assert MIRA not in [row[0] for row in _hit(events)]
    # 正东的哥布林在锥里，正南的不在——顶点换了、形状没换。
    assert set(_saved(events)) == {"enemy:goblin-1"}


def _cast_intent(spell_ref: str, **fields: object) -> dict:
    return {
        "intent_id": "probe-apex", "type": "cast_spell", "submitted_by": "gm",
        "actor_id": MIRA, "spell_ref": spell_ref, "slot_level": 5, **fields,
    }


@pytest.mark.parametrize(
    "origin, message",
    [
        ({"x": 4.5, "y": 4.5}, "edge midpoint or corner"),
        ({"x": 1.0, "y": 1.0}, "edge midpoint or corner"),
        ({"x": 4.0, "y": 4.0}, "open through the caster"),
    ],
)
def test_an_explicit_apex_is_held_to_the_candidate_rules(
    origin: dict, message: str,
) -> None:
    """`area_origin` 不是第二条无人校验的落点通道。

    三个反例：格心（不是顶点）、板子另一端（不是这个 footprint 的顶点）、
    东侧角朝东（顶点合法，但张开了自己那格）。
    """

    engine, instance, _, _ = _engine_and_cast(
        "spell:cone_of_cold", caster_cell=(4, 4),
        goblin_cells=[(12, 4), (4, 12)], cast=False,
    )
    combat = ruleset_runtime.state(instance)["combat"]
    resolved = engine.resolve_intent(
        instance,
        {
            **_cast_intent("spell:cone_of_cold", direction_deg=0.0, area_origin=origin),
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
        },
        SequenceRng([1] * 400),
    )

    assert resolved["ok"] is False, resolved
    assert message in str(resolved.get("error") or "")


def test_an_explicit_apex_that_obeys_the_rules_is_accepted() -> None:
    """合法的顶点要真的能用：西侧角朝西，锥不碰自己，也不越界。"""

    engine, instance, _, _ = _engine_and_cast(
        "spell:cone_of_cold", caster_cell=(4, 4),
        goblin_cells=[(12, 4), (4, 12)], cast=False,
    )
    resolved = engine.resolve_intent(
        instance,
        {
            **_cast_intent(
                "spell:cone_of_cold",
                direction_deg=0.0, area_origin={"x": 5.0, "y": 4.5},
            ),
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
        },
        SequenceRng([1] * 400),
    )

    assert resolved["ok"] is True, resolved


# --- projections ------------------------------------------------------------


def test_placement_fields_names_the_apex_only_where_it_is_a_point() -> None:
    """锥/线写 `area_origin`；贴面立方不写——它的顶点是「哪个面」。"""

    candidate = targeting.AreaCandidate(
        origin={"x": 3.5, "y": 4.0}, hostiles=(), allies=(), direction_deg=0.0,
    )

    cone = targeting.placement_fields(candidate, CONE)
    assert cone == {"direction_deg": 0.0, "area_origin": {"x": 3.5, "y": 4.0}}

    face_cube = {"shape": "cube", "size_ft": 15, "origin_mode": "face"}
    assert targeting.placement_fields(candidate, face_cube) == {"direction_deg": 0.0}
    # 不给 area 时退化成旧的两字段形态，调用方不能靠猜。
    assert targeting.placement_fields(candidate) == {"direction_deg": 0.0}


def test_theater_offers_no_apex_because_it_has_no_second_dimension() -> None:
    combat = {
        "position_mode": "theater",
        "positions": {"player:hero": 1, "enemy:a": 4},
    }

    assert targeting.area_candidates(
        combat, CONE, hostiles=["enemy:a"], allies=["player:hero"],
        caster_id="player:hero",
    ) == []
