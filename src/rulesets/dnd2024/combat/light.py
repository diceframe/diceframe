"""The lights a board carries, and what counts as one.

S0-GEO9.  A board frozen at ``combat.start`` names the lights that stood on the
map at that moment, so the rules can eventually answer "how bright is this
cell" (GEO10 ``lit_cells``, GEO11 ``visible_cells``, GEO12 obscurement) without
reading the Tactical Scene again -- reducing a save has no scene to read.  The
scene stays the authority for what a light *is* (ADR-0016); this module only
fixes the projected shape and refuses what it cannot read.  It never stores a
brightness level: the projection vocabulary is radii, and the
``bright``/``dim``/``dark`` judgement stays at the one exit that owns it,
``obscurement`` (line spec §3.2).

Units: radii are feet, straight from the scene's ``radius.{bright,dim}`` -- no
conversion, so a 20-ft torch stays 20.  ``x``/``y`` are grid cells (the
application service divides pixels by the grid size) and keep their fraction,
so a light sitting on a cell boundary stays on that boundary instead of being
snapped to a cell and shifting every distance by half a step.

S0-GEO10 reads those facts into per-cell tiers (``lit_cells`` -> ``"bright"``
or ``"dim"``, observer-free and never written back).  S0-GEO12 adds the board's
``ambient`` tier (projected from the scene once, ``normalize_ambient`` /
``board_ambient``) and the brightest-of helper the cell assembly uses.  The
tier-to-level judgement (bright -> none, dim -> lightly, dark -> heavily)
belongs to ``obscurement``, so this module names tiers and never stores them.
"""

from __future__ import annotations

import math
from typing import Any, Final, Mapping, NoReturn

from .spatial_walls import (
    SpatialError,
    _on_segment,
    _orientation,
    door_overrides,
    point_as_position,
    wall_blocks,
)
from .zone_walls import combat_zone_walls

#: The closed field set of one board light.  A key outside it is refused rather
#: than dropped: a typo such as ``bright_radius_ft`` would otherwise become a
#: light that silently lights nothing, and the board is machine-written, so a
#: wrong key can only come from a fixture or a hand-built board -- both want the
#: error.  (Walls keep the opposite habit, silently ignoring extra keys; they
#: predate this rule and their extra keys are prose, not radii.)
LIGHT_FIELDS: Final = frozenset({
    "id", "x", "y", "bright_radius", "dim_radius", "angle",
    "provides_vision", "blocked_by_walls",
})


def normalize_lights(raw: Any) -> list[dict[str, Any]]:
    """Validate one board's ``lights`` array.  Absent means no light at all.

    Every board written before S0-GEO9 has no such key, and replay must not
    invent a light for it; every board written after carries the array.
    """

    if raw is None:
        return []
    if not isinstance(raw, list):
        _fail("board.lights must be an array")
    lights: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, light in enumerate(raw):
        if not isinstance(light, Mapping):
            _fail(f"lights[{index}] must be an object")
        unknown = sorted(str(key) for key in light if key not in LIGHT_FIELDS)
        if unknown:
            _fail(f"lights[{index}] has unknown fields: {', '.join(unknown)}")
        # Identity, not decoration: two lights sharing an id would make the
        # board's lamp list ambiguous as soon as GEO10 addresses lights by id.
        light_id = light.get("id")
        if not isinstance(light_id, str) or not light_id.strip():
            _fail(f"lights[{index}].id must be a non-empty string")
        if light_id in seen_ids:
            _fail(f"lights[{index}].id duplicates {light_id!r}")
        seen_ids.add(light_id)
        lights.append({
            "id": light_id,
            "x": _finite(light.get("x"), f"lights[{index}].x"),
            "y": _finite(light.get("y"), f"lights[{index}].y"),
            "bright_radius": _non_negative(
                light.get("bright_radius"), f"lights[{index}].bright_radius",
            ),
            "dim_radius": _non_negative(
                light.get("dim_radius"), f"lights[{index}].dim_radius",
            ),
            # A direction is carried, not interpreted: a bullseye lantern does
            # not light a circle, and pointing that out is GEO10's job.
            "angle": _angle(light.get("angle"), f"lights[{index}].angle"),
            "provides_vision": _flag(
                light.get("provides_vision"), f"lights[{index}].provides_vision",
            ),
            "blocked_by_walls": _flag(
                light.get("blocked_by_walls"), f"lights[{index}].blocked_by_walls",
            ),
        })
    return lights


def _fail(message: str) -> NoReturn:
    raise SpatialError("INVALID_BOARD", message)


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(f"{label} must be a finite number")
    number = float(value)
    if not math.isfinite(number):
        _fail(f"{label} must be a finite number")
    return number


def _non_negative(value: Any, label: str) -> float:
    number = _finite(value, label)
    if number < 0:
        _fail(f"{label} must not be negative")
    return number


def _angle(value: Any, label: str) -> float:
    """FVTT's light angle, in degrees.  Absent is a full circle, like the scene."""

    if value is None:
        return 360.0
    number = _finite(value, label)
    if not 0.0 <= number <= 360.0:
        _fail(f"{label} must be within 0..360")
    return number


def _flag(value: Any, label: str) -> bool:
    if value is None:
        return False
    if not isinstance(value, bool):
        _fail(f"{label} must be a boolean")
    return value


# ---- ambient + tier vocabulary (S0-GEO12) --------------------------------

#: The three light tiers the rules name, brightest first.  ``lit_cells``
#: returns only the two a lamp can produce; a cell absent from it sits in the
#: board's ambient tier.  The tier-to-obscurement mapping stays in
#: ``obscurement.light_obscurement`` -- this module only names tiers.
LIGHT_TIERS: tuple[str, ...] = ("bright", "dim", "dark")

_LIGHT_RANK = {"bright": 0, "dim": 1, "dark": 2}


def normalize_ambient(raw: Any) -> str | None:
    """Validate ``board.ambient``; absent is allowed, unknown is refused."""

    if raw is None:
        return None
    if not isinstance(raw, str) or raw not in LIGHT_TIERS:
        _fail("board.ambient must be one of bright, dim, dark")
    return raw


def board_ambient(board: Mapping[str, Any]) -> str:
    """The board's baseline light tier.  Absence means daylight.

    Boards written before S0-GEO12 carry no ``ambient``; replaying them under
    darkness would make every old grid fight suddenly heavily obscured, so a
    missing key is ``"bright"`` -- no light judgement, the exact answer those
    saves had before light reached the obscurement exit.
    """

    value = board.get("ambient")
    return value if value in LIGHT_TIERS else "bright"


def brightest_tier(*tiers: str | None) -> str:
    """The brightest of ``tiers``; ``None`` and unknown values count as dark."""

    best = "dark"
    for tier in tiers:
        if tier in _LIGHT_RANK and _LIGHT_RANK[tier] < _LIGHT_RANK[best]:
            best = tier
    return best


# ---- derived lighting (S0-GEO10) -----------------------------------------

#: Kept below the smallest real distance step (a 1-ft grid is still 0.2 cells):
#: a centre landing exactly on a radius boundary is inside it, and float noise
#: from a scene radius such as ``20.0`` must not push it one cell out.
_BOUNDARY_EPSILON = 1e-9


def lit_cells(combat: Mapping[str, Any]) -> dict[tuple[int, int], str]:
    """Map each lit cell to its brightest tier: ``"bright"`` or ``"dim"``.

    S0-GEO10.  Pure and observer-free: the same board answers the same cells
    for every actor, and nothing is written back to ``combat`` (invariant I-4).
    A cell absent from the mapping is unlit; ``"bright"`` and ``"dim"`` are
    disjoint and a cell that receives both keeps the brighter one.

    Inputs are the board frozen at ``combat.start`` -- ``board.lights`` (GEO9)
    and ``board.walls`` -- plus the doors opened during this combat
    (``combat["doors"]``), so a door opened mid-fight lets light through the
    same way it lets a sword through.  Wall-shaped zones (``zone_walls``)
    contribute their centre line on the same ``light`` channel: a wall of
    fire blocks a lamp's glow, a wall of force does not.  ``ambient`` and
    ``provides_vision`` are deliberately out of scope: this function names
    only what the lamps themselves reach, while
    ``obscurement.cell_obscurement`` folds ambient and lamps into a level and
    GEO11 owns what a creature can see.

    Geometry rules (each one is a decision, not an accident):

    * A cell is judged at its centre, ``(x + 0.5, y + 0.5)`` in the cell space
      the walls already use -- the same point a token at cell ``(x, y)``
      anchors on.  The distance is the board's own metric (Chebyshev: diagonal
      counts one cell), so lighting agrees with range, cover and movement.
    * A radius is inclusive: a centre exactly ``bright_radius`` feet from the
      lamp is bright, exactly ``dim_radius`` is dim.
    * ``blocked_by_walls`` draws the segment from the lamp to the cell centre
      on the ``light`` wall channel -- not ``sight`` and not ``move``.
    * A lamp standing exactly on a wall segment is mounted on that wall: the
      wall it stands on does not block its own glow, or a sconce drawn on the
      wall line would light nothing at all.  Every other wall still does; the
      rule is applied to zone wall segments too.
    * A light whose ``angle`` is below 360 is treated as a full circle.  The
      board carries the aperture but no heading (the scene's ``rotation`` was
      not projected), and guessing a direction would be worse than stating the
      approximation.  Carrying a heading is a later slice with a board-contract
      change; this docstring is the contract until then.
    """

    board = combat.get("board")
    if not isinstance(board, Mapping):
        return {}
    width, height, cell_size = _board_shape(board)
    if width <= 0 or height <= 0:
        return {}
    doors = door_overrides(combat)
    walls = tuple(
        wall for wall in (board.get("walls") or ()) if isinstance(wall, Mapping)
    )
    zone_walls = combat_zone_walls(combat)
    cells: dict[tuple[int, int], str] = {}
    for light in board.get("lights") or ():
        if not isinstance(light, Mapping):
            continue
        lx, ly = float(light["x"]), float(light["y"])
        bright = float(light["bright_radius"])
        dim = float(light["dim_radius"])
        if bright <= 0.0 and dim <= 0.0:
            continue
        reach = max(bright, dim) / cell_size
        # Only the walls that can actually stop this lamp: a light that ignores
        # walls and the wall it is mounted on are filtered once, not per cell.
        blocking = (
            _walls_clear_of_light((*walls, *zone_walls), lx, ly)
            if light.get("blocked_by_walls") else ()
        )
        ray_board = {"walls": blocking}
        start = point_as_position({"x": lx, "y": ly})
        x_from = max(0, math.ceil(lx - 0.5 - reach - _BOUNDARY_EPSILON))
        x_to = min(width - 1, math.floor(lx - 0.5 + reach + _BOUNDARY_EPSILON))
        y_from = max(0, math.ceil(ly - 0.5 - reach - _BOUNDARY_EPSILON))
        y_to = min(height - 1, math.floor(ly - 0.5 + reach + _BOUNDARY_EPSILON))
        for cx in range(x_from, x_to + 1):
            for cy in range(y_from, y_to + 1):
                centre_x, centre_y = cx + 0.5, cy + 0.5
                feet = max(abs(lx - centre_x), abs(ly - centre_y)) * cell_size
                if feet <= bright + _BOUNDARY_EPSILON:
                    tier = "bright"
                elif feet <= dim + _BOUNDARY_EPSILON:
                    tier = "dim"
                else:
                    continue
                cell = (cx, cy)
                if cells.get(cell) == "bright":
                    continue
                if blocking and wall_blocks(
                    ray_board, start,
                    point_as_position({"x": centre_x, "y": centre_y}),
                    channel="light", doors=doors,
                ):
                    continue
                if tier == "bright" or cell not in cells:
                    cells[cell] = tier
    return cells


def _board_shape(board: Mapping[str, Any]) -> tuple[int, int, int]:
    """``(width, height, cell_size)`` when the board carries usable integers.

    A board that reached a derived reader has already survived
    ``normalize_board``; answering "no cells" for anything else keeps a theater
    or half-built combat from raising where its caller only wanted to paint.
    """

    width = board.get("width")
    height = board.get("height")
    cell_size = board.get("cell_size")
    if isinstance(width, bool) or not isinstance(width, int):
        return 0, 0, 0
    if isinstance(height, bool) or not isinstance(height, int):
        return 0, 0, 0
    if isinstance(cell_size, bool) or not isinstance(cell_size, int):
        return 0, 0, 0
    if width <= 0 or height <= 0 or cell_size <= 0:
        return 0, 0, 0
    return width, height, cell_size


def _walls_clear_of_light(
    walls: tuple[Mapping[str, Any], ...], lx: float, ly: float,
) -> tuple[Mapping[str, Any], ...]:
    """The walls that may stop a lamp at ``(lx, ly)``.

    A wall whose segment contains the lamp point is the surface the lamp hangs
    on: rays leaving the lamp touch it only at their origin, and counting that
    as a crossing would let a wall make its own sconce light nothing.  Segment
    arithmetic is the shared wall geometry, not a second intersection model.
    """

    kept: list[Mapping[str, Any]] = []
    for wall in walls:
        x0, y0 = float(wall["x0"]), float(wall["y0"])
        x1, y1 = float(wall["x1"]), float(wall["y1"])
        on_wall = (
            _orientation(x0, y0, x1, y1, lx, ly) == 0.0
            and _on_segment(x0, y0, x1, y1, lx, ly)
        )
        if not on_wall:
            kept.append(wall)
    return tuple(kept)
