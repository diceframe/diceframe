"""Who can see which cells: walls, light and senses, in one pure answer.

S0-GEO11, extended by S0-GEO12.  ``visible_cells(combat, observer)`` is the
first reader of the light tiers GEO10 produced and of the ``sight`` wall
channel W0 projected.  It answers one observer-relative question -- "which
cells can this creature see right now" -- and is pure: nothing is written back
to ``combat``, no event is emitted, and the answer is not a fact of state (line
spec §4.5).  Its per-cell obscurement comes from ``obscurement.cell_obscurement``,
the same assembly ``effective_obscurement`` reads, so visibility and the
obscurement exit cannot disagree about light, ambient or map marks.

Six-step order (master spec §2.1, translated into this ruleset's vocabulary --
the order is the rule's priority, not an implementation detail):

1. Blindsight within range sees without light.  Walls still block: the 2024
   sense sees anything that is not behind Total Cover, and a ``sight`` wall is
   Total Cover.
2. Magical darkness cannot be pierced by darkvision.  Truesight within range
   sees through it, and so does Devil's Sight -- a regular sense row that
   peels off every Dim Light / Darkness source (magical or not) and leaves
   the cell's ``non_dark_level`` behind, so fog and map marks still stop it.
   Blindsight was already answered by step 1 (the shared ``effective_level``
   has always put blindsight before the magical check).
3. Each cell reads its own light tier: the board's ``ambient`` baseline
   (GEO12; absent means bright, so pre-GEO12 saves replay as they did)
   brightened by ``light.lit_cells``.  ``cell_obscurement`` combines light,
   covering ``grid_2d`` zones and the map's marks by taking the worst.
4. Bright light leaves the cell clear (``none``) -> visible.
5. Dim light is ``lightly`` obscured -> still visible; the effect it carries
   is on sight-based Perception, not on whether a creature can be seen.
6. Darkness is ``heavily`` obscured -> visible only through a sense that
   reaches it: darkvision turns non-magical darkness within range into lightly
   obscured, and blindsight / truesight were answered by their own steps.

The tier-to-level mapping and the sense resolution both come from
``obscurement`` (``light_obscurement`` / ``effective_level``) and the cell
assembly is shared with ``effective_obscurement``, so this function cannot
drift from the exit.  Obstruction is asked on the
``sight`` wall channel with the same door overlay the other channels use --
board walls and wall-shaped zone segments alike -- and a creature always sees
its own cells.
"""

from __future__ import annotations

from typing import Any, Mapping

from .board_terrain import footprint_cells
from .light import _board_shape, lit_cells
from .obscurement import cell_obscurement, effective_level, sense_map
from .spatial import is_grid, position_of
from .spatial_walls import (
    SpatialError,
    _anchor,
    door_overrides,
    point_as_position,
    wall_blocks,
)
from .zone_walls import combat_zone_walls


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
    zone_walls = combat_zone_walls(combat)
    lit = lit_cells(combat)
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
            if wall_blocks(
                board, seat, centre, channel="sight", doors=doors,
                extra_walls=zone_walls,
            ):
                continue
            distance = int(round(
                max(abs(anchor_x - (cx + 0.5)), abs(anchor_y - (cy + 0.5)))
                * cell_size
            ))
            cell_facts = cell_obscurement(combat, cell, lit=lit)
            resolved, _bypass = effective_level(
                cell_facts.level,
                magical=cell_facts.magical,
                senses=senses,
                distance_ft=distance,
                non_dark_level=cell_facts.non_dark_level,
            )
            if resolved != "heavily":
                visible.add(cell)
    return visible
