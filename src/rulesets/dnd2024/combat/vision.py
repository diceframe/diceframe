"""Who can see which cells: walls, light and senses, in one pure answer.

S0-GEO11.  ``visible_cells(combat, observer)`` is the first reader of the
light tiers GEO10 produced and of the ``sight`` wall channel W0 projected.  It
answers one observer-relative question -- "which cells can this creature see
right now" -- and is pure: nothing is written back to ``combat``, no event is
emitted, and the answer is not a fact of state (line spec §4.5).  It does not
fold light into ``effective_obscurement``; that is GEO12's single exit.

Six-step order (master spec §2.1, translated into this ruleset's vocabulary --
the order is the rule's priority, not an implementation detail):

1. Blindsight within range sees without light.  Walls still block: the 2024
   sense sees anything that is not behind Total Cover, and a ``sight`` wall is
   Total Cover.
2. Magical darkness cannot be pierced by darkvision.  Truesight within range
   sees through it; blindsight was already answered by step 1 (the shared
   ``effective_level`` has always put blindsight before the magical check).
   Devil's Sight is a class feature whose parameters say ``light_model`` and
   that is not automated yet, so it contributes no sense row today.
3. Each cell reads its own light tier from ``light.lit_cells``.  There is no
   ambient baseline on the board yet (GEO12 owns its projection), so a cell no
   lamp reaches is darkness; when ambient lands it feeds this same tier and
   nothing here changes shape.
4. Bright light leaves the cell clear (``none``) -> visible.
5. Dim light is ``lightly`` obscured -> still visible; the effect it carries
   is on sight-based Perception, not on whether a creature can be seen.
6. Darkness is ``heavily`` obscured -> visible only through a sense that
   reaches it: darkvision turns non-magical darkness within range into lightly
   obscured, and blindsight / truesight were answered by their own steps.

The tier-to-level mapping and the sense resolution both come from
``obscurement`` (``light_obscurement`` / ``effective_level``) so this function
cannot drift from ``effective_obscurement``.  Obstruction is asked on the
``sight`` wall channel with the same door overlay the other channels use, and
a creature always sees its own cells.
"""

from __future__ import annotations

from typing import Any, Mapping

from .board_terrain import board_cell_obscurement, footprint_cells
from .light import _board_shape, lit_cells
from .obscurement import (
    GRID_PROJECTION,
    best_obscurement,
    effective_level,
    light_obscurement,
    sense_map,
    zone_contains_cell,
)
from .spatial import is_grid, position_of
from .spatial_walls import (
    SpatialError,
    _anchor,
    door_overrides,
    point_as_position,
    wall_blocks,
)


def visible_cells(
    combat: Mapping[str, Any], observer: Mapping[str, Any],
) -> set[tuple[int, int]]:
    """The cells ``observer`` can see right now.

    ``observer`` is an actor view (or any mapping carrying ``actor_id`` and
    ``senses``).  The seat is read from ``combat['spatial_position']``; the
    senses go through ``obscurement.sense_map``, so a stat block's flat mapping
    and an actor view's declaration rows answer the same question.  Anything
    that is not a grid combat with a usable board and seat -- theater, an
    unplaced token, a malformed board -- answers the empty set rather than
    raising, matching the other derived readers (``reachable_cells``,
    ``lit_cells``).

    The answer is not a state fact: it is never stored, never emitted, and
    must only appear in an API response or this turn's render.
    """

    if not isinstance(combat, Mapping) or not isinstance(observer, Mapping):
        return set()
    if not is_grid(combat):
        return set()
    board = combat.get("board")
    if not isinstance(board, Mapping):
        return set()
    width, height, cell_size = _board_shape(board)
    if width <= 0 or height <= 0:
        return set()
    actor_id = str(observer.get("actor_id") or "")
    if not actor_id:
        return set()
    try:
        seat = position_of(combat, actor_id)
    except SpatialError:
        return set()
    senses = sense_map(observer.get("senses"))
    doors = door_overrides(combat)
    lit = lit_cells(combat)
    zones = [
        zone
        for zone in (combat.get("zones") or {}).values()
        if isinstance(zone, Mapping)
        and str(zone.get("projection") or "") == GRID_PROJECTION
    ]
    footprint = seat.get("footprint")
    own_cells = set(footprint_cells(
        (int(seat.get("x", 0) or 0), int(seat.get("y", 0) or 0)),
        footprint if isinstance(footprint, Mapping) else None,
    ))
    anchor_x, anchor_y = _anchor(seat)
    visible: set[tuple[int, int]] = set()
    for cx in range(width):
        for cy in range(height):
            cell = (cx, cy)
            if cell in own_cells:
                visible.add(cell)
                continue
            centre = point_as_position({"x": cx + 0.5, "y": cy + 0.5})
            if wall_blocks(board, seat, centre, channel="sight", doors=doors):
                continue
            distance = int(round(
                max(abs(anchor_x - (cx + 0.5)), abs(anchor_y - (cy + 0.5)))
                * cell_size
            ))
            level, magical = _cell_obscurement(
                combat, board, cell, lit.get(cell), zones,
            )
            resolved, _bypass = effective_level(
                level, magical=magical, senses=senses, distance_ft=distance,
            )
            if resolved != "heavily":
                visible.add(cell)
    return visible


def _cell_obscurement(
    combat: Mapping[str, Any],
    board: Mapping[str, Any],
    cell: tuple[int, int],
    tier: str | None,
    zones: list[Mapping[str, Any]],
) -> tuple[str, bool]:
    """Obscurement at one cell: light tier, covering zones, map marks, worst one.

    ``magical`` follows the existing exit: any covering magical zone makes the
    obscurement magical for the darkvision question.  The map's own marks
    (``board.terrain.obscured``) are read through ``board_terrain``; they are
    non-magical by contract.
    """

    levels = [light_obscurement(tier)]
    magical = False
    for zone in zones:
        if not zone_contains_cell(combat, zone, cell):
            continue
        levels.append(str(zone.get("level") or "none"))
        if zone.get("magical"):
            magical = True
    levels.append(board_cell_obscurement(board, cell))
    return best_obscurement(levels), magical
