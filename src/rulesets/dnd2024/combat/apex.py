"""Where a cone or a line opens from, and which apexes a cast may name.

S0-GEO6 把顶点从 footprint 中心挪到了边界：一个锥的 point of origin 是一个**点**，
而方块上的点就是它的边界点。这些规则放在这里而不是 `spatial` 里，原因有两条：

1. 「这个模板会不会罩住施法者自己」和「服务器能不能接受这个点」必须是同一份实现，
   否则候选表和校验层会在决定性的半格上给出不同答案；
2. `spatial` 已经是体积热点（>1500 行），新逻辑本该进新模块。

依赖只有单向：本模块用 `spatial` 的多边形基元，`spatial` 不反向导入本模块。
唯一一处需要「拿一个点名顶点去校验」的调用在 `validation_spells` 里显式发起——
架构审计把函数内导入也算作一条依赖边，绕不过去（S0-GEO6 §9.3）。
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from .spatial import DEFAULT_CELL_SIZE_FT, SpatialError, is_grid, position_of
# 下划线的基元不是另一份实现：同一个裁剪面积既被这里的
# `turn_overlap_area` 用，也被 `area_intersects_position` 用。
from .spatial import (
    _AREA_TOUCH_EPSILON_FT2 as AREA_TOUCH_EPSILON_FT2,
    _footprint_rect,
    _polygon_rect_area,
    _rotated_shape,
)

#: 会转的形状只有 8 个方向可挑（S0-GEO5 §3 D5）。
#:
#: 8 而不是 16 或自由角：相邻档位命中同一批人的情况太多（判定是"多边形 ∩ 足迹的
#: 正面积"），更细的档位唯一的效果是让"同一局面必选同一边"变脆。需要更细是实测
#: 之后的事，任务书 §6 记着这条未决。
AIM_DIRECTIONS: tuple[float, ...] = (0.0, 45.0, 90.0, 135.0, 180.0, 225.0, 270.0, 315.0)

# Two apexes count as equally close within this much of one radian (~5.7e-8 deg).
# It exists so the tie-break is a property of the table: without it the choice at
# 22.5° flipped with the sign of a rounding error (S0-GEO6 §9.1).
TIE_EPSILON_RAD = 1e-9


def needs_point_apex(area: Mapping[str, Any]) -> bool:
    """Whether this turned area opens from a **point** on the caster's footprint.

    A cone's and a line's point of origin is a point ("a 15-foot Cone originating
    from you", "a line emanating from you"), and a point on a square is one of its
    boundary points -- an edge midpoint or a corner, eight in all
    (``footprint_apexes``).  A cube with ``origin_mode: face`` is the other
    family: it opens from a whole face, so its apex is that face's midpoint and
    naming one is not a placement choice.  That difference is why this predicate
    exists next to ``needs_direction`` -- "does it turn" and "is its apex a point"
    are not the same question, and answering the second with the first would put a
    cube's apex on a corner it does not have.
    """

    if str(area.get("origin_mode") or "center") == "face":
        return False
    return str(area.get("shape") or "") in {"cone", "line"}


def needs_direction(area: Mapping[str, Any]) -> bool:
    """Whether this area needs an angle in addition to its source point.

    A cube that starts on the caster's face unfolds along a direction, and a cone
    or a line is defined as opening from a point in a direction.  A centred
    sphere, cube, cylinder or emanation does not turn, so an angle chosen for one
    of those means nothing.

    This is the only copy of that table.  ``validation_spells`` refuses an intent
    that leaves the angle out, ``view`` projects ``area_aim`` so the card stops
    inferring it from the shape, and the AI's candidate table picks its family
    from it.  Two copies is how "the panel asks for an aim" and "the server
    demands one" begin to disagree -- and the disagreement shows up as a cast
    the player cannot place (S0-GEO5 §3 D1).
    """

    if str(area.get("origin_mode") or "center") == "face":
        return True
    return needs_point_apex(area)


def footprint_corners(
    position: Mapping[str, Any],
) -> tuple[tuple[float, float], ...]:
    """The four grid intersections on a token's footprint, in a fixed order.

    NW, NE, SW, SE (y grows downward).  The order only settles exact ties (see
    ``footprint_apexes``): a 1x1 token at (3, 4) gives
    ``(3, 4) (4, 4) (3, 5) (4, 5)``; a 2x2 at (3, 4) gives
    ``(3, 4) (5, 4) (3, 6) (5, 6)``.

    Corners, not the centre, because a centre is not a grid intersection for a
    1x1 token -- while it *is* one for a 2x2, which is how the old rule ended up
    meaning two different things for two sizes (S0-GEO6 D1).
    """

    footprint = position.get("footprint") or {}
    width = max(1, int(footprint.get("w", 1) or 1))
    height = max(1, int(footprint.get("h", 1) or 1))
    x = float(position.get("x", 0) or 0)
    y = float(position.get("y", 0) or 0)
    return ((x, y), (x + width, y), (x, y + height), (x + width, y + height))


def footprint_edge_midpoints(
    position: Mapping[str, Any],
) -> tuple[tuple[float, float], ...]:
    """The four edge midpoints, N, W, E, S.

    These are what makes a cone's **axis** agree with the direction the player
    pointed at: from a corner, the axis is half a cell off the footprint centre
    (2.5 ft on a 5 ft grid), so "east" from a 1x1 token lands slightly north or
    south of where the card says it will.  From the east edge's midpoint, east is
    east.  Measured before choosing (S0-GEO6 §2 D1): the corner-only version
    shifted every even direction by half a cell, and no corner can fix that --
    pointing east from either western corner cuts through the caster's own cell.
    """

    footprint = position.get("footprint") or {}
    width = max(1, int(footprint.get("w", 1) or 1))
    height = max(1, int(footprint.get("h", 1) or 1))
    x = float(position.get("x", 0) or 0)
    y = float(position.get("y", 0) or 0)
    return (
        (x + width / 2.0, y),
        (x, y + height / 2.0),
        (x + width, y + height / 2.0),
        (x + width / 2.0, y + height),
    )


def footprint_apexes(
    position: Mapping[str, Any],
) -> tuple[tuple[float, float], ...]:
    """Every legal apex, edge midpoints first.

    The order is a **tie-break**, not a preference: ``turn_origin`` keeps the
    clear apex whose bearing is closest to the aim, and the bearings decide except
    at an exact tie.  The ties are real -- 22.5°, 112.5°, 292.5° and their mirrors
    sit precisely between a midpoint and a corner -- and there the first entry
    wins, which is why the order has to belong to this table rather than to
    whichever loop happens to read it.

    Eight points, eight directions.  A 15-ft cone keeps thirty-two of the
    sixty-four pairs (corners 4x5, midpoints 4x3); a 100-ft line keeps sixteen
    (corners 4x3, midpoints 4x1), because a strip narrow enough to pass beside the
    source cell still grazes it from a midpoint in seven of eight directions.
    """

    return (*footprint_edge_midpoints(position), *footprint_corners(position))


def turn_overlap_area(
    area: Mapping[str, Any],
    position: Mapping[str, Any],
    origin: tuple[float, float],
    direction: float,
    *,
    cell: int = DEFAULT_CELL_SIZE_FT,
) -> float:
    """How much of a turned template covers this token's own footprint, in ft².

    The same polygon ``area_intersects_position`` uses, measured against the
    *source* token rather than a target.  Deliberately one implementation: the
    candidate table asks "may this apex be offered" and the intent check asks
    "may this apex be accepted", and two copies would answer those differently
    exactly at the half cell that decides it.
    """

    placed = {**area, "direction_deg": float(direction)}
    shape = str(area.get("shape") or "cone")
    polygon = _rotated_shape(
        placed, shape, float(origin[0]) * cell, float(origin[1]) * cell,
    )
    x0, y0, x1, y1 = _footprint_rect(position, cell)
    return _polygon_rect_area(polygon, x0, y0, x1, y1)


def turn_is_clear(
    area: Mapping[str, Any],
    position: Mapping[str, Any],
    origin: tuple[float, float],
    direction: float,
    *,
    cell: int = DEFAULT_CELL_SIZE_FT,
) -> bool:
    """Whether this apex/angle pair leaves the source token's own cell untouched.

    The numbers are not one shape's, which is why this is a predicate and not a
    table.  A 15-ft cone from a corner sweeps three of the eight directions
    (6.25 / 16.67 / 6.25 ft² -- 25 / 66.7 / 25 percent of a 5-ft cell) and leaves
    five; from an edge midpoint it sweeps five (1.56 / 7.29 / 12.5 / 7.29 / 1.56)
    and leaves three.  A 100-ft line seven and five.  Every one of those answers
    comes out of the same clipped area, so a new footprint size, cell size or
    shape needs no second table.
    """

    return turn_overlap_area(
        area, position, origin, direction, cell=cell,
    ) <= AREA_TOUCH_EPSILON_FT2


def turn_origin(
    area: Mapping[str, Any],
    position: Mapping[str, Any],
    direction: float,
    *,
    cell: int = DEFAULT_CELL_SIZE_FT,
) -> tuple[float, float] | None:
    """The clear apex that sits closest to the direction the cast asked for.

    Pure geometry: it never looks at enemies, so the default apex a cast gets is
    the same whatever the fight looks like.

    *Closest*, not *first*, because the eight apexes sit on an eight-point
    bearing lattice around the footprint -- midpoints on the axes, corners on the
    diagonals -- and taking the first clear one is not the same as taking the
    nearest.  Measured over every integer degree: first-clear drifts 26.3° on
    average and up to 63°; nearest drifts 11.2° and never more than 22°.  A 63°
    drift is a cone that visibly goes somewhere else than where the player
    pointed, which is what this slice exists to stop.

    ``None`` means no apex is clear -- the caller must say so rather than quietly
    reuse the footprint centre, the placement this slice exists to remove.
    """

    centre = _footprint_centre(position)
    aim = math.radians(float(direction))
    # `footprint_apexes` order is the tie-break, and "first" has to be a property
    # of that table rather than of how the floats happened to land.  Two apexes
    # are equally close at 22.5°, 112.5°, 292.5° and their mirrors, and a bare
    # `<` resolves those by one ULP -- asymmetrically, so 22.5° kept the corner
    # while 337.5° kept the midpoint.  The panel keeps the earlier apex within
    # this same tolerance, so both sides now land on the same point.
    best: tuple[float, float] | None = None
    best_delta = math.inf
    for apex in footprint_apexes(position):
        if not turn_is_clear(area, position, apex, direction, cell=cell):
            continue
        delta = abs(_angle_delta(
            math.atan2(apex[1] - centre[1], apex[0] - centre[0]), aim,
        ))
        if delta < best_delta - TIE_EPSILON_RAD:
            best, best_delta = apex, delta
    return best


def _footprint_centre(
    position: Mapping[str, Any],
) -> tuple[float, float]:
    """The geometric centre of a token's footprint, in cells."""

    footprint = position.get("footprint") or {}
    width = max(1, int(footprint.get("w", 1) or 1))
    height = max(1, int(footprint.get("h", 1) or 1))
    x = float(position.get("x", 0) or 0)
    y = float(position.get("y", 0) or 0)
    return (x + width / 2.0, y + height / 2.0)


def _angle_delta(a: float, b: float) -> float:
    """Signed smallest angle from ``b`` to ``a``, in radians, within ±pi."""

    delta = (a - b) % (2 * math.pi)
    if delta > math.pi:
        delta -= 2 * math.pi
    return delta


def require_turned_apex(
    combat: Mapping[str, Any], actor_id: str, area: Mapping[str, Any],
    point: Mapping[str, float] | None, direction: float | None,
) -> None:
    """Hold an explicit ``area_origin`` to the candidate table's own rules.

    Two refusals, both before a slot is spent: the point must be an apex of the
    caster's footprint (edge midpoint or corner, ``footprint_apexes``), and the
    pair must not open through the caster's own cell (``turn_is_clear``).  A
    point that is not an apex is how "anywhere on the board" creeps back in; a
    pair that covers the caster is the self-hit this slice removes.

    A theater fight has no 2D apex to hold: its casts are judged by reach, so
    there is nothing to ask and nothing to refuse here.
    """

    if not needs_point_apex(area):
        # 贴面立方的顶点是“哪个面”，不是落点；它的验证在 `validation_spells` 那一侧。
        return
    if not is_grid(combat):
        # 剧场没有二维顶点。下面会解析施法者的格位，而一维战斗里根本没有格位：
        # 不在这里返回的话，锥与线在 theater 模式下都会被判成 INVALID_INTENT。
        return
    # 顶点要么被点名（下面两关），要么由 `turn_origin` 推导。两条路都要施法者的
    # 格位：没有格位就挑不出顶点，结算会在 `area_from_intent` 抛
    # `MISSING_AREA_ORIGIN`，而那是 500 不是 400。所以无点时也解析一次，让同一个
    # `try` 把它转成 `CombatIntentError`。
    position = position_of(combat, str(actor_id))
    if point is None:
        # 只给了角度：顶点由几何推导，这里没有“这个点合不合法”可判。
        return
    apex = (float(point["x"]), float(point["y"]))
    if apex not in footprint_apexes(position):
        raise SpatialError(
            "AREA_ORIGIN_NOT_AN_APEX",
            "a cone or line opens from an edge midpoint or corner of the caster's footprint",
        )
    if direction is None:
        # 没有角度就没有可判的配对；缺角度由 `needs_direction` 那条拒绝负责。
        return
    cell = int(
        (combat.get("board") or {}).get("cell_size") or DEFAULT_CELL_SIZE_FT
    )
    if not turn_is_clear(area, position, apex, direction, cell=cell):
        raise SpatialError(
            "AREA_ORIGIN_COVERS_CASTER",
            "this apex and direction would open through the caster's own cell",
        )
