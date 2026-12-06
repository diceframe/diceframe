"""Where a cone or a line opens from, and which apexes a cast may name.

S0-GEO6 把顶点从 footprint 中心挪到了边界：一个锥的 point of origin 是一个**点**，
而方块上的点就是它的边界点。这些规则放在这里而不是 `spatial` 里，原因有两条：

1. 「这个模板会不会罩住施法者自己」和「服务器能不能接受这个点」必须是同一份实现，
   否则候选表和校验层会在决定性的半格上给出不同答案；
2. `spatial` 已经是体积热点（>1500 行），新逻辑本该进新模块。

依赖只有单向：本模块用 `spatial` 的多边形基元，`spatial` 不在模块级反向导入
（唯一一处校验调用用函数内导入，理由写在那里）。
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from .spatial import DEFAULT_CELL_SIZE_FT, SpatialError, position_of
# 下划线的基元不是另一份实现：同一个裁剪面积既被这里的
# `turn_overlap_area` 用，也被 `area_intersects_position` 用。
from .spatial import (
    _AREA_TOUCH_EPSILON_FT2 as AREA_TOUCH_EPSILON_FT2,
    _footprint_rect,
    _polygon_rect_area,
    _rotated_shape,
)


def needs_corner_apex(area: Mapping[str, Any]) -> bool:
    """Whether this turned area opens from a **point** on the caster's footprint.

    A cone's and a line's point of origin is a point ("a 15-foot Cone originating
    from you", "a line emanating from you"), and a point on a square is one of its
    four corners.  A cube with ``origin_mode: face`` is the other family: it opens
    from a whole face, so its apex is an edge midpoint.  That difference is why
    this predicate exists next to ``needs_direction`` -- "does it turn" and "is its
    apex a corner" are not the same question, and answering the second with the
    first would put a cube's apex on a corner it does not have.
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
    return needs_corner_apex(area)


def footprint_corners(
    position: Mapping[str, Any],
) -> tuple[tuple[float, float], ...]:
    """The four grid intersections on a token's footprint, in a fixed order.

    NW, NE, SW, SE (y grows downward).  The order is the tie-break: a derivation
    that stops at the first clear point is deterministic, so the same board and
    the same angle always pick the same one.  A 1x1 token at (3, 4) gives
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

    The order is a **tie-break**, not a preference: ``turn_origin`` picks the
    clear apex closest to the aim, and there the bearings are what decide.  What
    the order settles is the exact tie -- a 45° aim sits midway between a
    midpoint and a corner -- and the candidate table's enumeration order, which
    is what makes a deterministic AI ladder deterministic.

    Eight points, eight directions: thirty-two of the sixty-four pairs survive
    ``turn_is_clear`` (corners 4x5, midpoints 4x3).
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

    With the apex on a corner, the three 45° directions pointing into that
    corner's quadrant sweep the cell (25% of it); the other five sweep exactly
    0 ft².  So this is a *geometric* filter, not a table of forbidden angles:
    the same predicate answers for any footprint size, cell size and shape.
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
    clear = [
        apex for apex in footprint_apexes(position)
        if turn_is_clear(area, position, apex, direction, cell=cell)
    ]
    if not clear:
        return None
    # `footprint_apexes` order is the tie-break: two apexes can be equally close
    # (a 45° aim sits exactly between two of them), and "whichever the loop found
    # first" has to be a property of the table, not of the caller.
    return min(
        clear,
        key=lambda apex: abs(_angle_delta(
            math.atan2(apex[1] - centre[1], apex[0] - centre[0]), aim,
        )),
    )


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
    point: Mapping[str, float], direction: float | None,
) -> None:
    """Hold an explicit ``area_origin`` to the candidate table's own rules.

    Two refusals, both before a slot is spent: the point must be an apex of the
    caster's footprint (edge midpoint or corner, ``footprint_apexes``), and the
    pair must not open through the caster's own cell (``turn_is_clear``).  A
    point that is not an apex is how "anywhere on the board" creeps back in; a
    pair that covers the caster is the self-hit this slice removes.
    """

    if not needs_corner_apex(area):
        # 贴面立方的顶点是“哪个面”，不是落点；它的验证在 `validation_spells` 那一侧。
        return
    if point is None:
        # 只给了角度：顶点由几何推导（`turn_origin`），这里没有“这个点合不合法”
        # 可判。实测漏过这一条：锥/线施放全部 TypeError，因为默认路径正是无点。
        return
    position = position_of(combat, str(actor_id))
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
